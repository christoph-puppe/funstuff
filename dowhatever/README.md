# dowhatever

A CLI with no fixed behaviour. You give it the arguments you find appropriate; it sends them to
Gemini, asks for a script (returned base64-encoded) that does what the arguments plausibly mean,
and executes that script.

```console
$ dowhatever --count-lines dowhatever.py --and-words
Lines: 298, Words: 1440

$ printf 'b\na\nc\na\n' | dowhatever --unique --sorted --reverse --uppercase
C
B
A

$ dowhatever --exit-with-status 7; echo $?
7
```

**It runs model-written code with your privileges.** Read [Threat model](#threat-model) first.

## Quickstart

Needs [`uv`](https://docs.astral.sh/uv/) (it installs the one dependency, `google-genai`, on first
run), `bash` and/or `python3`, and a Google Cloud project with Vertex AI enabled.

```bash
gcloud auth application-default login          # once; not needed in Cloud Shell
export GOOGLE_CLOUD_PROJECT=<your-project>
ln -s "$PWD/dowhatever.py" ~/.local/bin/dowhatever

DOWHATEVER_DRY_RUN=1 dowhatever --biggest-files . --top 5   # prints the script, runs nothing
dowhatever --biggest-files . --top 5                        # runs exactly the script you just read
```

Without arguments it prints its usage and version and calls no model.

## How it works

1. **Request.** The model receives the argument vector, the OS name and whether stdin is a
   terminal or piped. Nothing else: no stdin content, no file content, no directory listing, no
   environment.
2. **Reply.** Structured output with two fields: `interpreter` (`bash` or `python3`, limited to
   what is on `PATH`) and `script_b64`.
3. **Validation, in code.** Strict base64 decode, UTF-8 decode, then a syntax check with the
   target interpreter (`bash -n` / `ast.parse`). A base64 slip usually still decodes, just to a
   broken script; the syntax check catches that. A rejected reply is asked for again with the
   reason attached.
4. **Execution.** `exec <interpreter> <script> <your arguments>`. The script replaces the
   `dowhatever` process, so stdin, stdout, stderr, signals and the exit status are the script's
   own.

**Cache.** Replies are stored under `~/.cache/dowhatever/`, keyed by a hash over everything that
shapes the script (request, system prompt, prompt version, model). The same arguments on the same
OS run the same script again without a model call, so a script reviewed with `DOWHATEVER_DRY_RUN`
is the script the next run executes. Per key there are up to three files:

| File | Content |
|---|---|
| `<key>.json` | the accepted model reply, raw. This is the cache entry. |
| `<key>.sh` / `<key>.py` | the decoded script, rewritten from the `.json` on every run |
| `<key>.rejected.json` | the last reply that failed validation, kept for inspection |

Nothing is deleted automatically; `rm -r ~/.cache/dowhatever` empties it.

## Configuration

Every command-line argument belongs to the model, so all settings are environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | none, required | Vertex AI project that is billed. Credentials come from ADC. |
| `GOOGLE_CLOUD_LOCATION` | `global` | Vertex AI location, e.g. `europe-west3`. |
| `DOWHATEVER_MODEL` | `gemini-3.5-flash` | Model id. Must be a Gemini 3.x model (the call sets a thinking level). |
| `DOWHATEVER_RETRIES` | `3` | Further asks after the first, for transient API errors (429, 5xx, timeouts) and rejected replies together. Capped at 5. 400/401/403/404 are never retried. |
| `DOWHATEVER_DRY_RUN` | unset | Any value: print the script to stdout, execute nothing. |
| `DOWHATEVER_FRESH` | unset | Any value: ignore the cache entry and ask the model again. |
| `DOWHATEVER_CACHE_DIR` | `$XDG_CACHE_HOME/dowhatever`, else `~/.cache/dowhatever` | Where replies and scripts are kept. |
| `LOG_LEVEL` | `INFO` | Log level on stderr. `WARNING` silences the per-run lines; `DEBUG` shows the HTTP wire log and full tracebacks. |

Logs go to stderr; stdout carries only the script's output (or the script itself in a dry run).
The version (`0.1.0`) is in the first log line of every run and in the usage text.

## Threat model

- **The script runs as you**, with your files, credentials and network. There is no sandbox and
  no confirmation step. What the system prompt asks of the model (read-only unless the arguments
  ask for a change, nothing destructive beyond what was named, no extra dependencies) is a
  request, not a control. For a sandbox, run it in a container or as a throwaway user.
- **Review path:** `DOWHATEVER_DRY_RUN=1` first, then the same command without it. The second run
  is a cache hit and executes what you read. This holds as long as the cache directory is yours
  alone: whoever can write `<key>.json` there decides what runs.
- **Injection surface is the argument vector only.** Data on stdin or in files never reaches the
  model, so it cannot steer the generator. Arguments built from untrusted input can: don't put
  `dowhatever` behind `xargs`, a web form or another agent's output.
- **What leaves the machine:** the arguments, the OS name and release, and the stdin state, sent
  to Vertex AI in your project. Don't pass secrets as arguments. They also land in the cache key
  material and, if the script is written carelessly, in `<key>.sh`.
- **Non-determinism:** the first run for a set of arguments may guess your meaning differently
  than you did. After that the cache pins it until the prompt, model or arguments change.

## Tests

Offline, with a fake client in place of Gemini and `exec` patched out:

```bash
uv run --with pytest --with google-genai pytest -q
uvx ruff check --line-length 110 .
```
