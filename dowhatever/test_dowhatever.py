"""Offline tests: a fake client stands in for Gemini, exec is patched out."""

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import dowhatever as dw


def reply(script: str, interpreter: str = "bash") -> str:
    return json.dumps({"interpreter": interpreter,
                       "script_b64": base64.b64encode(script.encode()).decode()})


class FakeClient:
    """Returns the queued replies in order; an exception in the queue is raised instead."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, *, model, contents, config):
        self.seen.append(contents)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(text=item)


class ApiError(Exception):
    def __init__(self, code):
        super().__init__(f"api error {code}")
        self.code = code


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("DOWHATEVER_CACHE_DIR", str(tmp_path))
    for name in ("DOWHATEVER_DRY_RUN", "DOWHATEVER_FRESH", "DOWHATEVER_MODEL", "DOWHATEVER_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dw.time, "sleep", lambda _s: None)


def use(monkeypatch, client):
    monkeypatch.setattr(dw, "make_client", lambda: client)
    executed = []
    monkeypatch.setattr(dw.os, "execvp", lambda prog, args: executed.append((prog, args)))
    return executed


def test_parse_reply_accepts_valid_and_rejects_broken():
    assert dw.parse_reply(reply("echo hi\n"), ["bash"]) == ("bash", "echo hi\n")
    with pytest.raises(dw.Rejected, match="base64"):
        dw.parse_reply(json.dumps({"interpreter": "bash", "script_b64": "not base64!"}), ["bash"])
    with pytest.raises(dw.Rejected, match="interpreter"):
        dw.parse_reply(reply("print(1)", "perl"), ["bash", "python3"])
    with pytest.raises(dw.Rejected, match="JSON"):
        dw.parse_reply("here is your script", ["bash"])


def test_run_executes_script_with_the_original_arguments(monkeypatch, tmp_path):
    executed = use(monkeypatch, FakeClient(reply('echo "$@"\n')))
    assert dw.main(["--say", "hello world"]) == 0
    (prog, args), = executed
    assert prog == "bash" and args[2:] == ["--say", "hello world"]
    assert Path(args[1]).read_text() == 'echo "$@"\n'


def test_second_run_is_a_cache_hit_without_a_model_call(monkeypatch):
    client = FakeClient(reply("echo one\n"))
    executed = use(monkeypatch, client)
    dw.main(["--same"])
    dw.main(["--same"])  # the queue is empty: a second call would raise IndexError
    assert len(client.seen) == 1 and len(executed) == 2
    assert executed[0] == executed[1]


def test_fresh_asks_again(monkeypatch):
    client = FakeClient(reply("echo one\n"), reply("echo two\n"))
    executed = use(monkeypatch, client)
    dw.main(["--same"])
    monkeypatch.setenv("DOWHATEVER_FRESH", "1")
    dw.main(["--same"])
    assert len(client.seen) == 2 and Path(executed[1][1][1]).read_text() == "echo two\n"


def test_dry_run_prints_and_does_not_execute(monkeypatch, capsys):
    executed = use(monkeypatch, FakeClient(reply("echo hi\n")))
    monkeypatch.setenv("DOWHATEVER_DRY_RUN", "1")
    assert dw.main(["--hi"]) == 0
    assert capsys.readouterr().out == "echo hi\n" and executed == []


def test_rejected_reply_is_retried_with_the_reason(monkeypatch):
    client = FakeClient(reply("if then fi (\n"), reply("print('ok')\n", "python3"))
    executed = use(monkeypatch, client)
    assert dw.main(["--x"]) == 0
    assert "syntax error" in client.seen[1] and "rejected" in client.seen[1]
    assert executed[0][0] == "python3"


def test_gives_up_after_the_retry_budget_and_executes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("DOWHATEVER_RETRIES", "1")
    client = FakeClient("garbage", "garbage")
    executed = use(monkeypatch, client)
    assert dw.main(["--x"]) == 1
    assert len(client.seen) == 2 and executed == []
    # nothing a later run would take as a cache hit
    assert [p.name for p in tmp_path.glob("*.json") if ".rejected" not in p.name] == []


def test_transient_error_is_retried_permanent_is_not(monkeypatch):
    client = FakeClient(ApiError(503), reply("echo hi\n"))
    executed = use(monkeypatch, client)
    assert dw.main(["--a"]) == 0 and len(executed) == 1

    client = FakeClient(ApiError(403), reply("echo hi\n"))
    executed = use(monkeypatch, client)
    assert dw.main(["--b"]) == 1
    assert len(client.seen) == 1 and executed == []


def test_no_arguments_prints_usage_without_a_model_call(monkeypatch, capsys):
    use(monkeypatch, FakeClient())
    assert dw.main([]) == 2
    assert "usage: dowhatever" in capsys.readouterr().err
