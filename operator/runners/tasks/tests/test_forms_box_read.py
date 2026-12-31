"""The box read: a served form whose checks the $0 pixel read cannot read is
read box by box, controls in every call, and is drafted by the Operator when
every read agrees (``forms/box_read.py``, ``forms/read_stage.py``).

The shape (2026-12-02, eight requests on file): a served form set whose checks
are drawn on pages the pixel read cannot register was held for SMD every time.
Every name, number and reply here is invented; no model is called.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pytest

from tasks.drafting import served as served_mod, served_holds as holds
from tasks.drafting.forms import box_read, checkbox, reader, read_stage
from tasks.drafting.outcome import DraftingFailed
from tasks.limits import LimitHold

import forms_tool

SOURCE = forms_tool.build_catalog().SOURCE
WANT = ["2.1", "2.2", "6.1", "6.4", "8.1"]
SEED_SOURCE = "f1"


@pytest.fixture(scope="module")
def blank() -> dict[int, np.ndarray]:
    return dict(enumerate(checkbox.render_pages(SOURCE.read_bytes(), dpi=150)))


def _mark(pages: dict[int, np.ndarray], keys: Iterable[str]) -> dict[int, np.ndarray]:
    out = {p: a.copy() for p, a in pages.items()}
    geo = checkbox.geometry()
    for k in keys:
        b = geo[k]
        img = out[b.page]
        s = img.shape[1] / 612.0
        x0, y0, x1, y1 = (int(round(v * s)) for v in b.widget)
        img[y0:y1, x0:x1] = 0
    return out


def _skew(pages: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
    """A print scanned back in, two degrees off: the pixel read registers no page."""
    from PIL import Image

    return {p: np.asarray(Image.fromarray(a.astype(np.uint8)).rotate(2, fillcolor=255)) for p, a in pages.items()}


def _texts() -> list[str]:
    return [f"DISC-001 [Rev. January 1, 2024] Page {i} of 8" for i in range(1, 9)]


def _reply(nums: list[str]) -> str:
    return "CHECKED:\n" + "\n".join(nums) + "\nDEFINITION:\n4(a)(1)\nADDITIONS:\nNONE\nUNREADABLE:\nNONE"


_KEYS = re.compile(r"Image (\d) keys: (.+)")
_PAGE = re.compile(r"Image 1 is page (\d+) of")


class Door:
    """The two readers reply ``readers``; the box read answers each box from
    ``truth`` and each control from the seed code chose it by. ``lie`` names
    pages (1-based) whose FIRST attempt answers every control wrongly;
    ``unsure`` names keys answered "cannot tell"."""

    def __init__(self, readers: list[str], truth: set[str], *, lie: Iterable[int] = (), unsure: Iterable[str] = (),
                 always_lie: Iterable[int] = ()) -> None:  # fmt: skip
        self.readers, self.truth = list(readers), set(truth)
        self.lie, self.unsure, self.always_lie = set(lie), set(unsure), set(always_lie)
        self.calls: list[str] = []
        self.tries: dict[int, int] = {}

    def call(self, stage: str, **kw: Any) -> Any:
        self.calls.append(stage)
        text = self.readers.pop(0) if stage in read_stage.STAGES else self._boxes(kw["messages"][0]["content"])

        class R:
            pass

        r = R()
        r.text = text  # type: ignore[attr-defined]
        return r

    def _boxes(self, content: list[dict[str, Any]]) -> str:
        prompt = content[-1]["text"]
        page = int(_PAGE.search(prompt).group(1))  # type: ignore[union-attr]
        attempt = self.tries.get(page, 0)
        self.tries[page] = attempt + 1
        keys = {m.group(1): [k.strip() for k in m.group(2).split(",")] for m in _KEYS.finditer(prompt)}
        controls = box_read.controls_for(f"{SEED_SOURCE}:0:{page - 1}:{attempt}")
        wrong = page in self.always_lie or (page in self.lie and attempt == 0)
        out = {k: (box_read.CANNOT_TELL if k in self.unsure else
                   box_read.CHECKED if k in self.truth else box_read.NOT_CHECKED) for k in keys["1"]}  # fmt: skip
        for c in controls:
            right = c.answer
            out[c.key] = (box_read.NOT_CHECKED if right == box_read.CHECKED else box_read.CHECKED) if wrong else right
        return json.dumps(out)


def _task(tmp: Path, *, held: bool = False, count: int | None = 5) -> Path:
    s: dict[str, Any] = {"set_type": "form_interrogatories", "set_number": 1, "propounding_party": "Def Example",
                         "responding_party": "Pat Example", "drafted_by": "smd" if held else "operator",
                         "source": SEED_SOURCE}  # fmt: skip
    if count is not None:
        s["request_count"] = count
    if held:  # as the finder writes a form held for its count (``served_holds.FORM_COUNT``)
        s.update(held=holds.FORM_COUNT, paper="invented.pdf")
    (tmp / "served.json").write_text(json.dumps({"sets": [s]}))
    if held:
        row = {"id": SEED_SOURCE, "name": "invented.pdf", "kind": "served", "kept": True,
               "held_for_smd": "the form's checks are drawn, not text, and the $0 pixel read could not read them"}  # fmt: skip
        notes = [holds.note_line("invented.pdf", holds.FORM_COUNT), '"other.pdf": held for SMD. A reason.']
        (tmp / read_stage.FOUND).write_text(json.dumps({"candidates": [row], "attorney_notes": notes}))
    return tmp


def _read(tmp: Path, door: Door, images: Any, **kw: Any) -> list[str]:
    return read_stage.read_served_form(None, tmp, 0, door, "model-x", texts=_texts(), images=images,
                                       encode=lambda _i: b"png", **kw)  # fmt: skip


# ---- the read itself ------------------------------------------------------------------------


def test_controls_are_fixed_by_their_seed_and_half_are_marked() -> None:
    a, b = box_read.controls_for("s:1:0"), box_read.controls_for("s:1:0")
    assert a == b and len(a) == box_read.CONTROLS
    assert sum(1 for c in a if c.mark) == box_read.CONTROLS // 2
    assert box_read.controls_for("s:1:1") != a  # a second attempt gets new controls


def test_the_control_page_draws_each_mark_and_leaves_each_empty_box_empty() -> None:
    controls = box_read.controls_for("invented")
    img = box_read.control_image(controls)
    s = img.shape[1] / 612.0
    for i, c in enumerate(controls):
        x, y = 120.0 + (i % 2) * 220.0, 130.0 + (i // 2) * 90.0
        inside = img[int((y + 1.5) * s) : int((y + 7.5) * s), int((x + 1.5) * s) : int((x + 7.5) * s)]
        ink = float((inside < checkbox.DARK).mean())
        assert (ink > 0.1) if c.mark else (ink == 0.0), (c, ink)


def test_the_keys_asked_are_the_catalogues_boxes_on_that_page() -> None:
    cat = read_stage.load()
    assert box_read.page_items(cat, 0) == ["4(a)(1)"]
    every = [k for p in box_read.box_pages(cat) for k in box_read.page_items(cat, p)]
    assert sorted(every) == sorted(checkbox.geometry(cat))  # every box once, nothing the model chose


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        '{"2.1": "checked"}',  # a key missing
        '{"2.1": "checked", "K1": "checked", "9.9": "checked"}',  # a key not asked
        '{"2.1": "maybe", "K1": "checked"}',  # a value outside the closed list
    ],
)
def test_a_reply_outside_the_closed_shape_is_a_failed_read(reply: str) -> None:
    with pytest.raises(box_read.ReplyError):
        box_read.parse(reply, ["2.1", "K1"])


def test_a_cannot_tell_on_a_control_misses_it() -> None:
    controls = [box_read.Control("K1", "x"), box_read.Control("K2", "")]
    assert box_read.missed({"K1": "cannot_tell", "K2": "not_checked"}, controls) == ["K1"]


# ---- the read stage: a form the pixel read cannot register ----------------------------------


def test_a_skewed_form_is_read_box_by_box_and_used_when_every_read_agrees(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    assert checkbox.pixel_read(images).unreadable_pages == tuple(range(8))  # the shape: the pixel read is blind
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"})
    assert _read(_task(tmp_path), door, images) == WANT
    assert door.calls == [*read_stage.STAGES, *[box_read.STAGE] * 8]  # one call per page, controls in each
    rec = read_stage.records(tmp_path)["0"]
    assert rec["outcome"] == "agreed" and rec["boxes"]["refused_pages"] == []


def test_without_the_box_read_every_blind_page_is_named_unseen(tmp_path: Path, blank: Any) -> None:
    """Reconcile with no box read keeps the old reason: the blind pages had no
    source but the two readers."""
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    pixel = checkbox.pixel_read(images)
    r = reader.parse_reply(_reply(WANT))
    rec = reader.reconcile(r, r, pixel)
    assert any("could not register" in x for x in rec.to_smd)


def test_a_box_read_that_disagrees_with_the_readers_holds_the_set(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    door = Door([_reply(WANT), _reply(WANT)], {*WANT[:-1], "4(a)(1)"})  # the box read sees 8.1 empty
    with pytest.raises(DraftingFailed, match=r"^form_unconfirmed: .*8\.1: checked by reader A, reader B; not by box"):
        _read(_task(tmp_path), door, images)


def test_cannot_tell_on_any_box_keeps_the_hold(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"}, unsure={"6.4"})
    with pytest.raises(DraftingFailed, match=r"could not tell whether 6\.4 is checked"):
        _read(_task(tmp_path), door, images)
    assert "checked" not in json.loads((tmp_path / "served.json").read_text())["sets"][0]


def test_a_call_that_misses_a_control_is_refused_and_asked_once_more(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"}, lie={3})
    assert _read(_task(tmp_path), door, images) == WANT
    assert door.calls.count(box_read.STAGE) == 9 and door.tries[3] == 2
    attempts = read_stage.records(tmp_path)["0"]["boxes"]["attempts"]
    assert any("control" in a.get("refused", "") and a["page"] == 3 for a in attempts)


def test_a_page_whose_every_call_misses_its_controls_holds_the_set(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"}, always_lie={3})
    with pytest.raises(DraftingFailed, match=r"box read of form page\(s\) 3 missed its controls"):
        _read(_task(tmp_path), door, images)


def test_a_pixel_read_that_registers_and_agrees_spends_nothing_on_the_box_read(tmp_path: Path, blank: Any) -> None:
    door = Door([_reply(WANT), _reply(WANT)], set())
    assert _read(_task(tmp_path), door, _mark(blank, [*WANT, "4(a)(1)"])) == WANT
    assert box_read.STAGE not in door.calls


def test_a_pixel_read_that_sees_nothing_checked_is_set_aside_for_the_box_read(tmp_path: Path, blank: Any) -> None:
    """Marks too light for the pixel read: it registers every page and finds
    nothing, which no served form is; every page is read box by box."""
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"})
    assert _read(_task(tmp_path), door, dict(blank)) == WANT
    assert door.calls.count(box_read.STAGE) == 8


# ---- a set the finder held for no count -----------------------------------------------------


def test_a_held_form_set_agreed_by_every_read_becomes_the_operators_with_its_count(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    _read(_task(tmp_path, held=True, count=None), Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"}), images)
    raw = json.loads((tmp_path / "served.json").read_text())["sets"][0]
    assert (raw["drafted_by"], raw["request_count"], raw["checked"]) == ("operator", len(WANT), WANT)
    (s,) = served_mod.read(tmp_path, ["Pat Example"], form_by_operator=True)  # the plan's validator takes it
    assert s.drafted_by == "operator" and s.request_count == len(WANT)
    row = json.loads((tmp_path / read_stage.FOUND).read_text())["candidates"][0]
    assert "held_for_smd" not in row and "pixel read" in row["held_then_read"]
    assert "held" not in raw and "paper" not in raw  # an Operator set is never held
    notes = json.loads((tmp_path / read_stage.FOUND).read_text())["attorney_notes"]
    assert notes == ['"other.pdf": held for SMD. A reason.']  # only the lifted paper's note goes


def test_read_found_reads_a_set_the_finder_held_and_leaves_smds_own_alone(tmp_path: Path) -> None:
    jd = _task(tmp_path, held=True, count=None)
    raw = json.loads((jd / "served.json").read_text())
    assert read_stage._held_for_count(jd, raw["sets"][0])
    (jd / read_stage.FOUND).unlink()  # no finder report: a set SMD wrote as its own
    assert not read_stage._held_for_count(jd, raw["sets"][0])


def test_a_held_set_the_box_read_cannot_settle_stays_smds(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    door = Door([_reply(WANT), _reply(WANT)], {*WANT, "4(a)(1)"}, unsure={"2.1"})
    with pytest.raises(DraftingFailed):
        _read(_task(tmp_path, held=True, count=None), door, images)
    raw = json.loads((tmp_path / "served.json").read_text())["sets"][0]
    assert raw["drafted_by"] == "smd" and "request_count" not in raw


def test_a_set_this_task_already_held_is_not_read_again_on_a_resume(tmp_path: Path) -> None:
    """2026-12-02 review: a finder-held set whose box read failed keeps its
    finder row, so every resume read it again, and paid again. Its own
    ``form-read.json`` record says it was held: the read stage skips it.
    FALSIFIER: drop the record check and the doorway is called."""
    jd = _task(tmp_path, held=True, count=None)
    other = {"set": 0, "held_for_smd": "form_unconfirmed: invented", "source": "another-paper"}
    assert not read_stage._held_before(other, json.loads((jd / "served.json").read_text())["sets"][0])
    read_stage.save_record(jd, {**other, "source": SEED_SOURCE})

    class Never:
        def __getattr__(self, _name: str) -> Any:
            raise AssertionError("the held set was read again")

    got = read_stage.read_found(tmp_path, jd, Never(), "model-x", by_operator=True, log=lambda _m: None)
    assert got == []


# ---- priced before spend --------------------------------------------------------------------


def test_the_read_is_priced_before_any_call_and_a_read_past_the_cap_is_held(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    asked: list[tuple[str, int, int]] = []

    def price(stage: str, tin: int, tout: int) -> None:
        asked.append((stage, tin, tout))
        raise LimitHold("per_job_cap_usd", "per_job_cap_usd: this run's projected cost would exceed the cap")

    door = Door([], set())
    with pytest.raises(DraftingFailed, match=r"^form_unconfirmed: reading its boxes would pass the cap"):
        _read(_task(tmp_path), door, images, price=price)
    assert door.calls == [] and asked == [(box_read.STAGE, *read_stage.plan_tokens(8))]


def test_the_projection_covers_every_attempt_of_every_page() -> None:
    tin, tout = box_read.plan_tokens(8)
    assert tout == 8 * box_read.ATTEMPTS * box_read.MAX_TOKENS
    assert tin == 8 * box_read.ATTEMPTS * (2 * box_read.IMAGE_TOKENS + box_read.TEXT_TOKENS)
    assert read_stage.plan_tokens(0)[0] < read_stage.plan_tokens(8)[0]


def test_the_task_prices_the_read_at_the_models_rate_against_what_it_has_spent() -> None:
    """``read_stage.pricer`` is what the plan stage passes (``served_plan._find_served``)."""

    class Rate:
        input_per_million_cents, output_per_million_cents = 300.0, 1500.0

    class Pricing:
        def rate_for(self, model: str) -> Rate:
            assert model == "model-x"
            return Rate()

    class Budget:
        def refresh(self) -> float:
            return 2.5

    seen: list[dict[str, Any]] = []

    class Limits:
        def check_before_paid(self, **kw: Any) -> None:
            seen.append(kw)
            if kw["projected_usd"] > 1:
                raise LimitHold("per_job_cap_usd", "per_job_cap_usd: over")

    price = read_stage.pricer(Pricing(), "model-x", Budget(), Limits())
    price(box_read.STAGE, 100_000, 10_000)  # $0.30 in + $0.15 out
    assert seen == [{"projected_usd": pytest.approx(0.45), "spent_usd": 2.5, "stage": box_read.STAGE}]
    with pytest.raises(LimitHold):
        price(box_read.STAGE, 1_000_000, 0)  # $3.00: past the fake's line
