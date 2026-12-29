"""Every picture inside the API's limits, through the real Doorway, alone and in a batch. Every picture is invented."""

from __future__ import annotations

import base64
import io
import struct
from types import SimpleNamespace as NS
from typing import Any

import pytest
from PIL import Image, ImageFile, JpegImagePlugin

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


def fitted(data: bytes, kind: str, said: list[str] | None = None) -> dict[str, Any]:
    """The picture as a request of more than twenty sends it."""
    source = {"type": "base64", "media_type": f"image/{kind}", "data": base64.b64encode(data).decode()}
    messages = turn(*[picture(9, 9)] * PS.MANY, {"type": "image", "source": source})
    return pictures(PS.fit({"messages": messages}, (said if said is not None else []).append))[-1]


def saved(image: Image.Image, kind: str, **kw: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, kind, **kw)
    return out.getvalue()


@pytest.mark.parametrize("clear", [False, True])
def test_a_greyscale_of_sixteen_bits_keeps_its_greys(clear: bool) -> None:
    ramp = Image.new("I;16", (2400, 600), 16_000)
    ramp.paste(Image.new("I;16", (1200, 600), 48_000), (1200, 0))
    got = opened(fitted(saved(ramp, "PNG", **({"transparency": 1} if clear else {})), "png"))
    left, right = (got.convert("L").getpixel((x, 250)) for x in (300, 1700))
    assert max(got.size) == PS.MANY_SIDE and abs(left - 62) < 4 and abs(right - 187) < 4  # type: ignore[operator]


@pytest.mark.parametrize(
    ("mode", "dot", "grey"), [("I", 32_768, 127), ("I;16B", 32_768, 127), ("F", 32_768, 127), ("I", 200, 200)]
)
def test_the_other_deep_greyscales_are_scaled_too(mode: str, dot: float, grey: int) -> None:
    got = PS._drawn(Image.new(mode, (2400, 600), dot))
    assert got.size == (2000, 500) and abs(got.getpixel((900, 250))[0] - grey) < 3


@pytest.mark.parametrize("lost", [1, 40, 0.3])
def test_a_photograph_cut_short_is_still_drawn_smaller(lost: float) -> None:
    whole = saved(Image.effect_noise((3000, 2000), 60).convert("RGB"), "JPEG")
    before = ImageFile.LOAD_TRUNCATED_IMAGES
    cut = whole[: -int(lost if lost >= 1 else len(whole) * lost)]
    assert opened(fitted(cut, "jpeg")).size == (2000, 1333)
    assert ImageFile.LOAD_TRUNCATED_IMAGES is before is False  # a setting of the whole process, never touched


def test_a_photograph_past_pillows_own_limit_is_drawn_smaller_and_what_memory_cannot_hold_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1_400_000)  # so that 3000 by 2000 is past twice it
    large, said = Image.new("RGB", (3000, 2000), "red"), []
    assert opened(fitted(saved(large, "JPEG"), "jpeg", said)).size == (2000, 1333)
    bomb = saved(large, "PNG")
    assert fitted(bomb, "png", said)["source"]["data"] == base64.b64encode(bomb).decode()
    assert "1 picture(s) could not be drawn smaller" in said[-1] and "DecompressionBombError" in said[-1]
    monkeypatch.undo()
    monkeypatch.setattr(PS, "MOST_MEMORY", 3000 * 2000 * 4 - 1)
    for kind, kw in (("PNG", {}), ("JPEG", {"progressive": True})):
        data = saved(large, kind, **kw)
        assert fitted(data, kind.lower(), said)["source"]["data"] == base64.b64encode(data).decode()
        assert "3000 by 2000 is too large to open here" in said[-1]
    assert opened(fitted(saved(large, "JPEG"), "jpeg")).size == (2000, 1333)


@pytest.mark.parametrize("raised", [struct.error("bad"), KeyError(3), RecursionError()])
def test_damaged_notes_leave_the_picture_as_it_is_stored(monkeypatch: pytest.MonkeyPatch, raised: Exception) -> None:
    def broken(_self: Any) -> Any:
        raise raised

    whole = saved(Image.new("RGB", (3000, 2000)), "JPEG")
    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "getexif", broken)
    assert opened(fitted(whole, "jpeg")).size == (2000, 1333)


def test_notes_cut_short_in_the_file_itself_do_not_stop_it() -> None:
    noted = saved(Image.new("RGB", (3000, 2000)), "JPEG", exif=b"Exif\0\0II*\0\x08\0\0\0\x05\0\x12\x01\x03")
    assert opened(fitted(noted, "jpeg")).size == (2000, 1333)


def test_no_picture_stops_a_request_whatever_it_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_data: bytes) -> Any:
        raise MemoryError

    monkeypatch.setattr(PS, "_opened", broken)
    said: list[str] = []
    params = {"messages": turn(*[picture(3000, 2000)] * (PS.MANY + 1))}
    assert PS.fit(params, said.append) is params
    assert len(said) == 1 and "21 picture(s) could not be drawn smaller" in said[0] and "MemoryError" in said[0]
