"""The print-mode model adapter against a fake command: one JSON object per turn, one retry, page images
shown as image blocks, and never a clean read when the model is unusable.

No real model is called: the command is a small script written to tmp_path
that answers from a list of replies, one per run, and keeps what it was sent.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters.model_cli import DEFAULT_COMMAND, CliModel, ModelUnusable, parse_reply, unwrap
from workrunner_adapters.rehearse import run_case

CASE = Path(__file__).resolve().parents[2] / "packs" / "law_ca" / "tests" / "cases" / "01_special_interrogatories_22"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

FAKE = """\
import json, sys
from pathlib import Path
here = Path(sys.argv[1])
n = int((here / "n").read_text()) if (here / "n").exists() else 0
(here / "n").write_text(str(n + 1))
(here / f"stdin-{n}.txt").write_text(sys.stdin.read())
replies = json.loads((here / "replies.json").read_text())
sys.stdout.write(replies[min(n, len(replies) - 1)])
"""


def _command(where: Path, replies: list[str]) -> str:
    where.mkdir(parents=True, exist_ok=True)
    (where / "fake.py").write_text(FAKE)
    (where / "replies.json").write_text(json.dumps(replies))
    return f"{sys.executable} {where / 'fake.py'} {where}"


def _stream(reply: object, tokens: int = 7, *, error: bool = False) -> str:
    """What --output-format stream-json prints: event lines, the last one the result."""
    lines = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}},
        {
            "type": "result",
            "is_error": error,
            "result": json.dumps(reply),
            "usage": {"input_tokens": tokens, "output_tokens": 2},
        },
    ]
    return "".join(json.dumps(line) + "\n" for line in lines)


def _request(name: str = "files.json") -> dict[str, Any]:
    return {
        "brief": "read the papers",
        "tools": [{"name": "list_files", "description": "list", "input_schema": {"type": "object"}}],
        "messages": [
            {"role": "assistant", "tool_call": {"id": "t1", "name": "list_files", "input": {}}},
            {"role": "tool", "tool_call_id": "t1", "result": {"ref": {"name": name, "sha256": "a" * 64, "size": 2}}},
        ],
    }


def _text_kept(idem_key: str, ref: dict) -> bytes:
    return b"[]"


def _image_kept(idem_key: str, ref: dict) -> bytes:
    return PNG


def _sent(where: Path, n: int) -> list[dict[str, Any]]:
    message = json.loads((where / f"stdin-{n}.txt").read_text())
    assert message["type"] == "user" and message["message"]["role"] == "user"
    return message["message"]["content"]


def test_a_tool_call_comes_back_with_its_token_usage_and_the_kept_text_in_the_message(tmp_path: Path) -> None:
    call = {"tool_call": {"name": "open_pages", "input": {"file": "f01", "first": 1, "last": 1}}}
    model = CliModel(command=_command(tmp_path, [_stream(call)]), kept=_text_kept)
    reply = model.call("k", _request())
    assert reply.content == call
    assert reply.usage == {"input_tokens": 7, "output_tokens": 2}
    assert reply.cost_micros == 0 and model.price(_request()) == 0
    texts = " ".join(b["text"] for b in _sent(tmp_path, 0) if b["type"] == "text")
    assert "[files.json]\n[]" in texts and "list_files" in texts


def test_a_page_image_is_sent_as_an_image_block(tmp_path: Path) -> None:
    model = CliModel(command=_command(tmp_path, [_stream({"finish": 1})]), kept=_image_kept)
    model.call("k", _request("f02-page-3.png"))
    images = [b for b in _sent(tmp_path, 0) if b["type"] == "image"]
    assert len(images) == 1 and images[0]["source"]["media_type"] == "image/png"


def test_text_input_cannot_show_a_page_image_so_the_case_needs_one(tmp_path: Path) -> None:
    model = CliModel(command=_command(tmp_path, [_stream({"finish": 1})]), kept=_image_kept, input_mode="text")
    with pytest.raises(ModelUnusable):
        model.call("k", _request("f02-page-3.png"))
    assert model.unusable == "scan_needs_image"
    assert not (tmp_path / "stdin-0.txt").exists()  # the command was never run


def test_one_malformed_reply_is_asked_again_and_the_second_is_used(tmp_path: Path) -> None:
    good = {"finish": {"candidates": []}}
    fenced = json.dumps({"type": "result", "result": "```json\n" + json.dumps(good) + "\n```"})
    model = CliModel(command=_command(tmp_path, ["sure, here it is", fenced]), kept=_text_kept)
    assert model.call("k", _request()).content == good
    assert "Reply again" in _sent(tmp_path, 1)[-1]["text"]
    assert not model.unusable


def test_two_malformed_replies_make_the_adapter_unusable(tmp_path: Path) -> None:
    model = CliModel(command=_command(tmp_path, [_stream({"neither": 1}), "not json"]), kept=_text_kept)
    with pytest.raises(ModelUnusable):
        model.call("k", _request())
    assert model.unusable == "malformed_reply"


def test_an_error_result_is_unusable_not_a_reply(tmp_path: Path) -> None:
    model = CliModel(command=_command(tmp_path, [_stream({"finish": 1}, error=True)]), kept=_text_kept)
    with pytest.raises(ModelUnusable):
        model.call("k", _request())
    assert model.unusable == "model_error"


def test_a_case_whose_model_never_answers_well_is_could_not_run_never_read(tmp_path: Path) -> None:
    command = _command(tmp_path / "cmd", ["no"])
    observed = run_case(CASE, tmp_path / "state", lambda ask, kept: CliModel(command=command, kept=kept), timeout_s=60)
    assert observed["outcome"] == {"kind": "could_not_run", "code": "malformed_reply"}
    assert observed["reading"] is None


def test_parse_reply_takes_exactly_one_shape() -> None:
    assert parse_reply('{"finish": 1}') == {"finish": 1}
    assert parse_reply('{"tool_call": {"name": "x", "input": {}}}') is not None
    assert parse_reply('{"finish": 1, "tool_call": {}}') is None
    assert parse_reply('{"tool_call": {"input": {}}}') is None
    assert parse_reply("[1]") is None


def test_unwrap_reads_plain_text_one_object_and_stream_lines() -> None:
    assert unwrap("plain")[0] == "plain"
    assert unwrap(json.dumps({"result": "x", "usage": {"input_tokens": 3}})) == (
        "x",
        {"input_tokens": 3, "output_tokens": 0},
    )
    assert unwrap(_stream({"finish": 2}))[0] == json.dumps({"finish": 2})


def test_the_default_command_turns_every_tool_and_server_off_and_takes_images() -> None:
    assert DEFAULT_COMMAND[:2] == ("claude", "-p")
    assert "--tools=" in DEFAULT_COMMAND and "--tools" not in DEFAULT_COMMAND  # the equals form the workspace needs
    assert "--strict-mcp-config" in DEFAULT_COMMAND and "--no-session-persistence" in DEFAULT_COMMAND
    assert DEFAULT_COMMAND[DEFAULT_COMMAND.index("--input-format") + 1] == "stream-json"
