"""The print-mode model adapter against a fake command: one JSON object per turn, one retry, never a clean read when unusable.

No real model is called: the command is a small script written to tmp_path
that answers from a list of replies, one per run.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from workrunner_adapters.model_cli import DEFAULT_COMMAND, CliModel, ModelUnusable, parse_reply
from workrunner_adapters.rehearse import run_case

CASE = Path(__file__).resolve().parents[2] / "packs" / "law_ca" / "tests" / "cases" / "01_special_interrogatories_22"

FAKE = """\
import json, sys
from pathlib import Path
here = Path(sys.argv[1])
n = int((here / "n").read_text()) if (here / "n").exists() else 0
(here / "n").write_text(str(n + 1))
(here / f"prompt-{n}.txt").write_text(sys.stdin.read())
replies = json.loads((here / "replies.json").read_text())
sys.stdout.write(replies[min(n, len(replies) - 1)])
"""


def _command(tmp_path: Path, replies: list[str]) -> str:
    (tmp_path / "fake.py").write_text(FAKE)
    (tmp_path / "replies.json").write_text(json.dumps(replies))
    return f"{sys.executable} {tmp_path / 'fake.py'} {tmp_path}"


def _envelope(reply: object, tokens: int = 7) -> str:
    return json.dumps({"result": json.dumps(reply), "usage": {"input_tokens": tokens, "output_tokens": 2}})


REQUEST = {
    "brief": "read the papers",
    "tools": [{"name": "list_files", "description": "list", "input_schema": {"type": "object"}}],
    "messages": [
        {"role": "assistant", "tool_call": {"id": "t1", "name": "list_files", "input": {}}},
        {
            "role": "tool",
            "tool_call_id": "t1",
            "result": {"ref": {"name": "files.json", "sha256": "a" * 64, "size": 2}},
        },
    ],
}


def _kept(idem_key: str, ref: dict) -> bytes:
    return b"[]"


def test_a_tool_call_comes_back_with_its_token_usage_and_the_kept_text_in_the_prompt(tmp_path: Path) -> None:
    call = {"tool_call": {"name": "open_pages", "input": {"file": "f01", "first": 1, "last": 1}}}
    model = CliModel(command=_command(tmp_path, [_envelope(call)]), kept=_kept)
    reply = model.call("k", REQUEST)
    assert reply.content == call
    assert reply.usage == {"input_tokens": 7, "output_tokens": 2}
    assert reply.cost_micros == 0 and model.price(REQUEST) == 0
    prompt = (tmp_path / "prompt-0.txt").read_text()
    assert "[files.json]\n[]" in prompt and "list_files" in prompt


def test_one_malformed_reply_is_asked_again_and_the_second_is_used(tmp_path: Path) -> None:
    good = {"finish": {"candidates": []}}
    model = CliModel(
        command=_command(tmp_path, ["sure, here it is", "```json\n" + json.dumps(good) + "\n```"]), kept=_kept
    )
    assert model.call("k", REQUEST).content == good
    assert "Reply again" in (tmp_path / "prompt-1.txt").read_text()
    assert not model.unusable


def test_two_malformed_replies_make_the_adapter_unusable(tmp_path: Path) -> None:
    model = CliModel(command=_command(tmp_path, [_envelope({"neither": 1}), "not json"]), kept=_kept)
    with pytest.raises(ModelUnusable):
        model.call("k", REQUEST)
    assert model.unusable


def test_a_case_whose_model_never_answers_well_is_could_not_run_never_read(tmp_path: Path) -> None:
    (tmp_path / "cmd").mkdir()
    command = _command(tmp_path / "cmd", ["no"])
    observed = run_case(CASE, tmp_path / "state", lambda ask, kept: CliModel(command=command, kept=kept), timeout_s=60)
    assert observed["outcome"] == {"kind": "could_not_run", "code": "model_unusable"}
    assert observed["reading"] is None


def test_parse_reply_takes_exactly_one_shape() -> None:
    assert parse_reply('{"finish": 1}') == {"finish": 1}
    assert parse_reply('{"tool_call": {"name": "x", "input": {}}}') is not None
    assert parse_reply('{"finish": 1, "tool_call": {}}') is None
    assert parse_reply('{"tool_call": {"input": {}}}') is None
    assert parse_reply("[1]") is None


def test_the_default_command_turns_every_tool_off() -> None:
    assert DEFAULT_COMMAND[:2] == ("claude", "-p")
    assert DEFAULT_COMMAND[DEFAULT_COMMAND.index("--tools") + 1] == ""
