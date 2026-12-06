#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["google-genai>=2.0"]
# ///
"""dowhatever — a CLI with no fixed behaviour.

Give it whatever arguments seem appropriate. It sends them to Gemini, gets back a base64-encoded
script that does what the arguments plausibly ask for, and executes that script with the same
arguments. See README.md for the threat model: this runs model-written code with your privileges.
"""

import base64
import binascii
import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERSION = "0.1.0"
PROMPT_VERSION = "1"
DEFAULT_MODEL = "gemini-3.5-flash"
DEFAULT_RETRIES = 3  # asks after the first one; the playbook caps this at 5
CALL_TIMEOUT_MS = 120_000

logger = logging.getLogger("dowhatever")

# Interpreter name → (file suffix, syntax-check command; the script path is appended).
# The response schema's enum and the prompt are both generated from the keys.
INTERPRETERS = {
    "bash": (".sh", ["bash", "-n"]),
    "python3": (".py", ["python3", "-c", "import ast,sys; ast.parse(open(sys.argv[1]).read())"]),
}

SYSTEM_PROMPT = """\
You are the implementation of a command-line tool named `dowhatever`. The tool has no fixed
behaviour: the user invokes it with whatever arguments they find appropriate, and you write the
program that does what those arguments most plausibly ask for.

You receive the argument vector and a few facts about the machine. Reply with one script.

Rules for the script:
- It is executed as `<interpreter> <script-file> <the same arguments, unchanged>`. Read values
  from the arguments (`"$@"` / `sys.argv[1:]`) instead of retyping them into the script.
- Standard input, standard output and standard error are passed straight through. Write the
  result to stdout, diagnostics to stderr, and exit non-zero on failure.
- It runs unattended: never prompt for input or confirmation.
- Use only the interpreter's standard library and tools that ship with the operating system.
- Do exactly what the arguments ask for. Read-only unless they clearly ask for a change; never
  delete, overwrite or send anything they did not name.
- If the arguments make no sense as a request, the script prints a one-line explanation to
  stderr and exits with status 2.

Reply as JSON with two fields:
- `interpreter`: one of {interpreters}.
- `script_b64`: the complete script, UTF-8, encoded as standard base64 (RFC 4648, with padding,
  no line breaks). Nothing but the base64 text.
"""

USAGE = f"""\
dowhatever {VERSION} — does whatever the arguments ask for.

usage: dowhatever <any arguments you find appropriate>

  dowhatever --count-lines README.md
  dowhatever --biggest-files . --top 5
  cat access.log | dowhatever --status-code-histogram

The arguments go to Gemini, which returns a script; the script is executed with the same
arguments. Settings are environment variables (the arguments all belong to the model):
GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION, DOWHATEVER_MODEL, DOWHATEVER_RETRIES,
DOWHATEVER_DRY_RUN, DOWHATEVER_FRESH, DOWHATEVER_CACHE_DIR, LOG_LEVEL. See README.md.
"""


class Rejected(Exception):
    """The model's reply cannot be executed (bad JSON, bad base64, syntax error)."""


def configure_logging() -> None:
    level = (os.getenv("LOG_LEVEL") or "INFO").upper()
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        force=True)


def available_interpreters() -> list[str]:
    return [name for name in INTERPRETERS if shutil.which(name)]


def build_request(argv: list[str]) -> str:
    """Everything the model sees besides the system prompt. Stdin and file contents are never
    included — the model gets the arguments, not the data."""
    return json.dumps({
        "argv": argv,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "stdin": "terminal" if sys.stdin.isatty() else "piped data or a file",
    }, ensure_ascii=False, indent=1)


def cache_key(request: str, system_prompt: str, model: str) -> str:
    material = f"{PROMPT_VERSION}\0{model}\0{system_prompt}\0{request}"
    return hashlib.sha256(material.encode()).hexdigest()[:20]


def cache_dir() -> Path:
    base = os.getenv("DOWHATEVER_CACHE_DIR") or os.path.join(
        os.getenv("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "dowhatever")
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def parse_reply(raw: str, interpreters: list[str]) -> tuple[str, str]:
    """Validate the model's reply and return ``(interpreter, script source)``."""
    try:
        reply = json.loads(raw)
        interpreter, encoded = reply["interpreter"], reply["script_b64"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Rejected(f"reply is not the requested JSON object: {exc}") from exc
    if interpreter not in interpreters:
        raise Rejected(f"interpreter {interpreter!r} is not one of {interpreters}")
    try:
        script = base64.b64decode("".join(str(encoded).split()), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise Rejected(f"script_b64 is not valid base64 of UTF-8 text: {exc}") from exc
    if not script.strip():
        raise Rejected("script_b64 decodes to an empty script")
    return interpreter, script


def check_syntax(interpreter: str, path: Path) -> None:
    """A base64 slip usually still decodes — to a broken script. Catch that before running it."""
    result = subprocess.run([*INTERPRETERS[interpreter][1], str(path)], check=False,
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if result.returncode != 0:
        reason = (result.stderr.strip().splitlines() or ["no message"])[-1]
        raise Rejected(f"decoded {interpreter} script has a syntax error: {reason}")


def materialize(raw: str, interpreters: list[str], stem: Path) -> tuple[str, Path]:
    """Reply text → validated script file next to ``stem``. Raises ``Rejected``."""
    interpreter, script = parse_reply(raw, interpreters)
    path = stem.with_suffix(INTERPRETERS[interpreter][0])
    write_atomic(path, script)
    check_syntax(interpreter, path)
    return interpreter, path


def make_client():
    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project:
        raise SystemExit("dowhatever: GOOGLE_CLOUD_PROJECT is not set (Vertex AI project to bill; "
                         "credentials come from ADC: gcloud auth application-default login)")
    from google import genai  # lazy: usage, cache hits and tests need no SDK or credentials
    from google.genai import types

    kwargs = {"project": project, "location": os.getenv("GOOGLE_CLOUD_LOCATION") or "global",
              "http_options": types.HttpOptions(timeout=CALL_TIMEOUT_MS)}
    try:
        return genai.Client(enterprise=True, **kwargs)
    except TypeError:  # SDKs before the Agent Platform switch
        return genai.Client(vertexai=True, **kwargs)


def is_transient(exc: BaseException) -> bool:
    """429, 5xx, timeouts and dropped connections. 400/401/403/404 are permanent: raise at once."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code == 429 or 500 <= code < 600
    return any(s in str(exc).lower() for s in ("timeout", "timed out", "connection", "reset",
                                               "unavailable", "deadline"))


def error_line(exc: BaseException, action: str) -> str:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    status = getattr(exc, "status", None)
    tag = " ".join(str(p) for p in (code, status) if p)
    message = getattr(exc, "message", None) or str(exc)
    return f"{action} failed" + (f" ({tag})" if tag else "") + f": {message}"


def ask_model(client, model: str, system_prompt: str, request: str, interpreters: list[str],
              rejection: str | None) -> str:
    """The one place the model is called. Returns the raw reply text."""
    from google.genai import types

    schema = {
        "type": "object",
        "properties": {"interpreter": {"type": "string", "enum": interpreters},
                       "script_b64": {"type": "string"}},
        "required": ["interpreter", "script_b64"],
    }
    contents = request
    if rejection:
        contents += f"\n\nYour previous reply was rejected: {rejection}\nSend a corrected reply."
    config = types.GenerateContentConfig(
        system_instruction=system_prompt, temperature=1.0,
        response_mime_type="application/json", response_json_schema=schema,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    started = time.monotonic()
    response = client.models.generate_content(model=model, contents=contents, config=config)
    raw = response.text or ""
    logger.info("model call: %s, %d chars sent, %d chars back, %.1f s", model, len(contents),
                len(raw), time.monotonic() - started)
    return raw


def generate(request: str, system_prompt: str, model: str, interpreters: list[str], stem: Path,
             retries: int, client=None) -> tuple[str, Path]:
    """Ask until a reply validates. One budget for every reason to ask again: transient API
    errors and replies that fail validation. Permanent API errors raise at once."""
    client = client or make_client()
    rejection = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(min(2 ** attempt, 30))
        try:
            raw = ask_model(client, model, system_prompt, request, interpreters, rejection)
        except Exception as exc:  # classified below, re-raised unless transient
            if not is_transient(exc) or attempt == retries:
                raise
            logger.warning("%s — retry %d/%d", error_line(exc, "model call"), attempt + 1, retries)
            continue
        raw_path = stem.with_suffix(".json")
        write_atomic(raw_path, raw)  # raw reply on disk before it is parsed
        try:
            return materialize(raw, interpreters, stem)
        except Rejected as exc:
            rejection = str(exc)
            raw_path.replace(stem.with_suffix(".rejected.json"))  # never reused as a cache hit
            logger.warning("reply %d of %d rejected: %s", attempt + 1, retries + 1, rejection)
    raise Rejected(f"no usable script after {retries + 1} attempts; last reason: {rejection}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        sys.stderr.write(USAGE)
        return 2
    configure_logging()
    model = os.getenv("DOWHATEVER_MODEL") or DEFAULT_MODEL
    retries = min(int(os.getenv("DOWHATEVER_RETRIES") or DEFAULT_RETRIES), 5)
    interpreters = available_interpreters()
    if not interpreters:
        logger.error("none of %s found on PATH", list(INTERPRETERS))
        return 1
    system_prompt = SYSTEM_PROMPT.format(interpreters=", ".join(f"`{i}`" for i in interpreters))
    request = build_request(argv)
    stem = cache_dir() / cache_key(request, system_prompt, model)
    logger.info("dowhatever %s, model %s, cache entry %s.*", VERSION, model, stem)

    found = None
    raw_path = stem.with_suffix(".json")
    if raw_path.exists() and not os.getenv("DOWHATEVER_FRESH"):
        try:
            found = materialize(raw_path.read_text(encoding="utf-8"), interpreters, stem)
            logger.info("cache hit: no model call")
        except Rejected as exc:
            logger.warning("cached reply unusable (%s): asking again", exc)
    if found is None:
        try:
            found = generate(request, system_prompt, model, interpreters, stem, retries)
        except Rejected as exc:
            logger.error("%s (replies kept under %s.*)", exc, stem)
            return 1
        except Exception as exc:  # boundary: one line out, traceback at LOG_LEVEL=DEBUG
            logger.debug("model call failed", exc_info=True)
            logger.error("%s", error_line(exc, "model call"))
            return 1
    interpreter, path = found

    if os.getenv("DOWHATEVER_DRY_RUN"):
        logger.info("dry run: %s script %s printed, not executed", interpreter, path)
        sys.stdout.write(path.read_text(encoding="utf-8"))
        return 0
    logger.info("executing %s %s", interpreter, path)
    logging.shutdown()
    sys.stdout.flush()
    os.execvp(interpreter, [interpreter, str(path), *argv])  # replaces this process
    return 0  # reached only when exec is patched out in tests


if __name__ == "__main__":
    sys.exit(main())
