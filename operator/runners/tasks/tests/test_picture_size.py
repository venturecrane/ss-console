"""Every picture inside the API's limits, through the real Doorway, alone and in a batch. Every picture is invented."""

from __future__ import annotations

import base64
import io
from types import SimpleNamespace as NS
from typing import Any

import pytest
from PIL import Image

from tasks import ledger as ledger_mod, llm, picture_size as PS

MODEL = "claude-sonnet-5"


def picture(wide: int, tall: int, kind: str = "JPEG", turned: int = 0) -> dict[str, Any]:
    image, out = Image.new("RGB", (wide, tall), "white"), io.BytesIO()
    image.paste((255, 0, 0), (0, 0, wide // 4, tall // 4))  # one red corner: which way up it is can be read back
    exif = Image.Exif()
    if turned:
        exif[0x0112] = turned
    image.save(out, kind, exif=exif)
    data = base64.b64encode(out.getvalue()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": f"image/{kind.lower()}", "data": data}}


def opened(block: dict[str, Any]) -> Image.Image:
    got = Image.open(io.BytesIO(base64.b64decode(block["source"]["data"])))
    assert block["source"]["media_type"] == f"image/{str(got.format).lower()}"
    return got


def turn(*blocks: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"role": "user", "content": [{"type": "text", "text": "Read these."}, *blocks]}]


def pictures(params: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for m in params["messages"] for b in m["content"] if b["type"] == "image"]


class Client:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        usage = NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
        self.said = NS(content=[NS(type="text", text="ok")], stop_reason="end_turn", usage=usage)
        self.messages = NS(create=self.create, batches=NS(create=self.batch, retrieve=self.ended, results=self.results))

    def create(self, **params: Any) -> Any:
        self.sent.append(params)
        return self.said

    def batch(self, requests: list[dict[str, Any]]) -> Any:
        self.sent += [r["params"] for r in requests]
        self.ids = [r["custom_id"] for r in requests]
        return NS(id="msgbatch_1")

    def ended(self, _id: str) -> Any:
        return NS(processing_status="ended")

    def results(self, _id: str) -> Any:
        return [NS(custom_id=i, result=NS(type="succeeded", message=self.said)) for i in self.ids]


def door(tmp_path: Any, client: Any, **kw: Any) -> llm.Doorway:
    return llm.Doorway(ledger=ledger_mod.Ledger(tmp_path / "ledger.jsonl"), client=client, log=lambda _l: None, **kw)


@pytest.mark.parametrize("size", [(4000, 1848), (1848, 4000), (3000, 3000), (2001, 900)])
@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_one_large_picture_among_many_is_drawn_smaller_and_no_other_is_touched(
    tmp_path: Any, size: tuple[int, int], kind: str
) -> None:
    client, page = Client(), picture(1275, 1650)
    messages = turn(*[page] * PS.MANY, picture(*size, kind))
    before = [dict(b) for b in messages[0]["content"]]
    door(tmp_path, client).call("read", model=MODEL, messages=messages, max_tokens=100)
    *pages, large = pictures(client.sent[0])
    wide, tall = opened(large).size
    assert max(wide, tall) == PS.MANY_SIDE and abs(wide / tall - size[0] / size[1]) < 0.01
    assert pages == [page] * PS.MANY and messages[0]["content"] == before


def test_the_batch_is_held_to_the_same_and_each_request_alone(tmp_path: Any) -> None:
    client, large, page = Client(), picture(4000, 1848), picture(900, 1200)
    items = [llm.Item("many", turn(*[page] * PS.MANY, large)), llm.Item("few", turn(large, page))]
    door(tmp_path, client, batch_stages=frozenset({"read"}), poll_s=0.0).batch_call(
        "read", items, lambda *_a: None, model=MODEL, max_tokens=100, batch_dir=tmp_path / "b"
    )
    many, few = client.sent
    assert max(opened(pictures(many)[-1]).size) == PS.MANY_SIDE and pictures(few) == [large, page]


def test_a_request_the_api_takes_goes_out_as_it_was_built(tmp_path: Any) -> None:
    client, large = Client(), picture(4000, 1848)
    messages = turn(*[large] * PS.MANY)  # twenty is not more than twenty
    door(tmp_path, client).call("read", model=MODEL, messages=messages, max_tokens=100)
    assert client.sent[0]["messages"] == messages
    params = {"messages": messages}
    assert PS.fit(params, print) is params


def test_pictures_of_earlier_turns_and_of_a_tools_answer_count_and_a_cache_mark_stays() -> None:
    page, large = picture(900, 1200), {**picture(4000, 1848), "cache_control": {"type": "ephemeral"}}
    answer = {"type": "tool_result", "tool_use_id": "t", "content": [large, page]}
    messages = [
        *turn(*[page] * (PS.MANY - 1)),
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": [answer]},
    ]
    got = PS.fit({"messages": messages}, lambda _l: None)["messages"]
    drawn = got[2]["content"][0]["content"][0]
    assert max(opened(drawn).size) == PS.MANY_SIDE and drawn["cache_control"] == {"type": "ephemeral"}
    assert got[1] == messages[1]


def test_a_photograph_on_its_side_is_stood_up_before_its_own_note_of_that_is_lost() -> None:
    page, on_its_side = picture(900, 1200), picture(4000, 2000, turned=6)
    got = opened(pictures(PS.fit({"messages": turn(*[page] * PS.MANY, on_its_side)}, lambda _l: None))[-1])
    assert got.size == (1000, 2000) and got.getpixel((980, 20))[1] < 60 < got.getpixel((20, 20))[1]  # type: ignore[index]


@pytest.mark.parametrize("limit", ["side", "bytes"])
def test_one_picture_alone_is_held_to_what_any_picture_may_be(monkeypatch: pytest.MonkeyPatch, limit: str) -> None:
    alone = picture(8200, 400) if limit == "side" else picture(3000, 2000, "PNG")
    if limit == "bytes":
        monkeypatch.setattr(PS, "ONE_B64", len(alone["source"]["data"]) - 1)
    got = opened(pictures(PS.fit({"messages": turn(alone)}, lambda _l: None))[0])
    assert max(got.size) == PS.MANY_SIDE


def test_a_clear_background_is_paper_and_never_black() -> None:
    out = io.BytesIO()
    Image.new("RGBA", (2400, 600), (0, 0, 0, 0)).save(out, "PNG")
    data = base64.b64encode(out.getvalue()).decode()
    clear = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}
    got = pictures(PS.fit({"messages": turn(*[clear] * (PS.MANY + 1))}, lambda _l: None))
    assert opened(got[0]).getpixel((5, 5)) == (255, 255, 255)


def test_what_cannot_be_read_here_is_left_for_the_api_to_answer() -> None:
    broken = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}
    linked = {"type": "image", "source": {"type": "url", "url": "https://example.test/a.png"}}
    params = {"messages": turn(*[broken] * PS.MANY, linked)}
    assert PS.fit(params, print) is params
