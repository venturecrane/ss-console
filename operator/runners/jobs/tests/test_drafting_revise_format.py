"""A change of formatting only (drafting/revise/format_run.py): made in the
filed file by code, filed as its new version, proven to change no word.

Every name, sentence and number is invented (Example / Exampletown). No test
makes a model call: the formatting read is scripted, so each test pins what
CODE does with its answer. Page counts are injected (LibreOffice is the seat's).
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from jobs import lane_proof
from jobs.drafting.outcome import DraftingHold
from jobs.drafting.revise import (
    checks,
    filed as filed_mod,
    format_ask as fa,
    format_keys as fk,
    format_rehearse as frh,
    format_run as fr,
    inplace,
    words,
)

from test_drafting_revise import (  # noqa: F401 - ``renderer`` is a pytest fixture, used by name only
    BRIEF,
    REQUEST,
    REVISE,
    RunClient,
    RunSeat,
    renderer,
    scripted_edit,
    scripted_read,
)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

EX1 = "Please make the margins 1 inch and use 12-point. It can go past 2 pages."
EX1_KEY = {
    "items": [
        {"quote": "make the margins 1 inch", "kind": "layout", "layout": {"page_margin_in": 1.0}},
        {"quote": "use 12-point", "kind": "layout", "layout": {"font_size_pt": 12}},
        {"quote": "It can go past 2 pages", "kind": "layout", "layout": {"page_limit": "none"}},
    ]
}
DOUBLE = "Double-space it."
DOUBLE_KEY = {"items": [{"quote": "Double-space it", "kind": "layout", "layout": {"line_spacing": 2.0}}]}
MIXED = "Double-space it and take out the second paragraph."
MIXED_KEY = {
    "items": [
        {"quote": "Double-space it", "kind": "layout", "layout": {"line_spacing": 2.0}},
        {"quote": "take out the second paragraph", "kind": "wording"},
    ]
}
GARAMOND = "Put it in Garamond."
GARAMOND_KEY = {"items": [{"quote": "Put it in Garamond", "kind": "format_unknown"}]}
PAGES_ONLY = "It can go past 2 pages."
PAGES_ONLY_KEY = {"items": [{"quote": "It can go past 2 pages", "kind": "layout", "layout": {"page_limit": "none"}}]}
TWO_PAGES = "Use 13-point. Keep it to 2 pages."
TWO_PAGES_KEY = {
    "items": [
        {"quote": "Use 13-point", "kind": "layout", "layout": {"font_size_pt": 13}},
        {"quote": "Keep it to 2 pages", "kind": "layout", "layout": {"page_limit": 2}},
    ]
}


def pages(before: int | None, after: int | None):
    """``measure_pages`` standing in for LibreOffice: the filed file and the changed one."""
    return lambda p, _work: after if p.parent.name == "out" else before


# ---- the reading: what counts as formatting only ---------------------------------------------
@pytest.mark.parametrize(
    "request_text, key, only",
    [
        (EX1, EX1_KEY, True),
        (DOUBLE, DOUBLE_KEY, True),
        (
            "Hi,\n\nDouble-space it. Thanks!\n\nPat\n\n> On Monday the Operator wrote: here is the draft",
            DOUBLE_KEY,
            True,
        ),
        (MIXED, MIXED_KEY, False),
        (GARAMOND, GARAMOND_KEY, True),  # formatting no key makes: it reaches the hold, never the wording walk
        ("Double-space it and fix the date in response 4.", DOUBLE_KEY, False),
        ('Double-space it and say "seven" in the opening.', DOUBLE_KEY, False),
    ],
)
def test_formatting_only_is_every_item_layout_and_nothing_else_asked(request_text, key, only) -> None:
    ask = fa.validate(key, request_text)
    assert fa.format_only(ask, request_text) is only


@pytest.mark.parametrize(
    "item, why",
    [
        ({"quote": "use 14-point", "kind": "layout", "layout": {"font_size_pt": 12}}, "12"),
        ({"quote": "make the margins 9 inches", "kind": "layout", "layout": {"page_margin_in": 9.0}}, "0.5 to 2.0"),
        ({"quote": "make it bigger", "kind": "layout", "layout": {"font_size_pt": 12}}, "12"),
        ({"quote": "words he never wrote", "kind": "layout", "layout": {"line_spacing": 2.0}}, "request"),
        ({"quote": "use 12-point", "kind": "layout", "layout": {"typeface": "Garamond"}}, "typeface"),
    ],
)
def test_an_answer_code_cannot_trust_is_refused(item, why) -> None:
    req = "Please use 12-point and make the margins 9 inches. Use 14-point. Make it bigger."
    with pytest.raises(fa.FormatAskError) as exc:
        fa.validate({"items": [item]}, req)
    assert any(why in p for p in exc.value.problems), exc.value.problems


def test_a_message_with_no_formatting_word_is_never_sent_to_the_model() -> None:
    assert fa.worth_asking(EX1) and fa.worth_asking(GARAMOND)
    assert not fa.worth_asking("Please add the two cites back to the statement of facts.")


def test_the_new_keys_stay_out_of_the_first_draft_style_keys() -> None:
    from jobs.drafting.revise import checklist

    assert not set(fk.REVISE_ONLY_KEYS) & set(checklist.LAYOUT_KEYS)
    assert set(fk.all_keys()) == set(checklist.LAYOUT_KEYS) | set(fk.REVISE_ONLY_KEYS)


# ---- the words: every word, tab and break, in every part --------------------------------------
def test_one_changed_word_anywhere_is_caught(tmp_path, renderer) -> None:
    blob = renderer(BRIEF, tmp_path / "brief.docx").read_bytes()
    assert words.same_words(blob, blob) == []
    bad = words.same_words(blob, frh.plant_word(blob))
    assert bad and "word/document.xml" in bad[0]


# ---- the change, made in the file --------------------------------------------------------------
def _sections(path: Path) -> list[Any]:
    import docx

    return inplace.sections(docx.Document(str(path)))


def test_margins_and_type_size_are_made_and_no_word_moves(tmp_path, renderer, monkeypatch) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 3))
    base = renderer(BRIEF, tmp_path / "brief.docx")
    ask = fa.validate({"items": [{"quote": "make the margins 1.5 inch", "kind": "layout",
                                  "layout": {"page_margin_in": 1.5}},
                                 {"quote": "use 13-point", "kind": "layout", "layout": {"font_size_pt": 13}}]},
                      "Please make the margins 1.5 inch and use 13-point.")  # fmt: skip
    rec = fr.make_one(base, tmp_path / "w" / "out" / "brief.docx", ask, "mediation_brief", 12)
    out = Path(rec["out"])
    assert rec["made"] == ["font_size_pt", "page_margin_in"]
    assert words.same_words(base.read_bytes(), out.read_bytes()) == []
    for sp in _sections(out):
        pg = sp.find(f"{_W}pgMar")
        assert all(pg.get(f"{_W}{s}") == "2160" for s in ("top", "right", "bottom", "left"))
    assert checks.check_docx(out, {"font_size_pt": 13, "page_margin_in": 1.5}, 12, 0) == []
    assert (rec["pages_before"], rec["pages_after"]) == (2, 3)
    # styles.xml is untouched: the size is set on the body's own runs.
    z0, z1 = zipfile.ZipFile(base), zipfile.ZipFile(out)
    assert z0.read("word/styles.xml") == z1.read("word/styles.xml")


def _letter(path: Path, closings: int = 1) -> Path:
    import docx

    d = docx.Document()
    for t in ("December 1, 2026", "Exampletown Insurance", "Re: Pat Example", "Dear Ms. Sample:",
              "We write about the claim.", "Please call us with any questions.",
              *(["Sincerely,"] * closings), "Lee Example"):  # fmt: skip
        d.add_paragraph(t)
    d.save(str(path))
    return path


def test_a_letter_with_no_headings_is_spaced_from_salutation_to_closing(tmp_path, monkeypatch) -> None:
    import docx

    monkeypatch.setattr(fr, "measure_pages", pages(1, 1))
    base = _letter(tmp_path / "letter.docx")
    rec = fr.make_one(base, tmp_path / "w" / "out" / "letter.docx", fa.validate(DOUBLE_KEY, DOUBLE),
                      "demand_letter", 12)  # fmt: skip
    assert rec["letter"] and rec["out"]
    paras = docx.Document(rec["out"]).paragraphs
    spaced = [p.text for p in paras if p.paragraph_format.line_spacing == 2.0]
    assert spaced == ["We write about the claim.", "Please call us with any questions."]


def test_a_letter_whose_closing_is_not_found_once_holds_unplaced(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(1, 1))
    base = _letter(tmp_path / "letter.docx", closings=2)
    with pytest.raises(DraftingHold, match="revise_format_unplaced"):
        fr.make_one(base, tmp_path / "w" / "out" / "letter.docx", fa.validate(DOUBLE_KEY, DOUBLE), "demand_letter", 12)


def test_a_file_that_already_reads_as_asked_is_not_filed_again(tmp_path, renderer, monkeypatch) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 2))
    base = renderer(BRIEF, tmp_path / "brief.docx")
    # The firm's authored body is 24 pt exactly (the testkit layout); ask for that.
    ask = fa.validate({"items": [{"quote": "use 24 pt spacing", "kind": "layout",
                                  "layout": {"line_spacing_pt": 24}}]}, "Please use 24 pt spacing.")  # fmt: skip
    assert fr.make_one(base, tmp_path / "w" / "out" / "brief.docx", ask, "mediation_brief", 12)["out"] == ""


# ---- refused up front ----------------------------------------------------------------------------
def _with_part(blob: bytes, name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(buf, "w") as out:
        for i in src.infolist():
            out.writestr(i, src.read(i.filename))
        out.writestr(name, data)
    return buf.getvalue()


def test_a_base_code_cannot_change_safely_is_refused_before_anything(tmp_path, renderer) -> None:
    blob = renderer(BRIEF, tmp_path / "brief.docx").read_bytes()
    lay = {"font_size_pt": 12}
    assert fr.unsupported(blob, lay) is None
    assert "not a Word file" in fr.unsupported(frh.PDF, lay)
    assert "tracked" in fr.unsupported(frh.plant_tracked(blob), lay)
    assert "comments" in fr.unsupported(_with_part(blob, "word/comments.xml", b"<x/>"), lay)


def test_new_margins_on_pleading_paper_are_refused(tmp_path, monkeypatch) -> None:
    from jobs.drafting.revise import layout as lay

    blob = _letter(tmp_path / "letter.docx").read_bytes()
    monkeypatch.setattr(lay, "paper_of", lambda b: "pleading")
    assert "pleading" in fr.unsupported(blob, {"page_margin_in": 1.0})
    assert fr.unsupported(blob, {"font_size_pt": 12}) is None


def test_an_unknown_ask_or_a_page_allowance_alone_holds_before_download() -> None:
    with pytest.raises(DraftingHold, match="revise_format_unsupported.*Garamond"):
        fr.upfront(fa.validate(GARAMOND_KEY, GARAMOND))
    with pytest.raises(DraftingHold, match="revise_unchanged"):
        fr.upfront(fa.validate(PAGES_ONLY_KEY, PAGES_ONLY))


@pytest.mark.parametrize("after, held", [(3, True), (None, True), (2, False)])
def test_a_page_limit_he_set_is_kept_or_nothing_is_filed(after, held) -> None:
    rec = {"out": "x.docx", "pages_before": 2, "pages_after": after}
    if held:
        with pytest.raises(DraftingHold, match="revise_format_unsupported"):
            fr.pages_held("Brief.docx", 2, rec)
    else:
        fr.pages_held("Brief.docx", 2, rec)
    fr.pages_held("Brief.docx", "none", {**rec, "pages_after": 9})  # "none" accepts growth


# ---- the $0 rehearsal ----------------------------------------------------------------------------
def test_the_rehearsal_passes_and_refuses_every_planted_control(tmp_path, renderer, monkeypatch) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 3))
    base = renderer(BRIEF, tmp_path / "brief.docx")
    rep = frh.rehearse(EX1, base, EX1_KEY, out=tmp_path / "r")
    assert rep["ok"], rep
    assert rep["controls"] == {"one_word_changed": True, "tracked_insertion": True, "pdf_base": True}
    assert not frh.rehearse(GARAMOND, base, GARAMOND_KEY, out=tmp_path / "g")["ok"]


def test_the_recognition_replay_fails_when_a_wording_request_is_called_formatting(tmp_path) -> None:
    for name, req, key, label in (("a", DOUBLE, DOUBLE_KEY, "format"), ("b", MIXED, MIXED_KEY, "wording")):
        d = tmp_path / name
        d.mkdir()
        (d / "request.txt").write_text(req)
        (d / "ask.json").write_text(json.dumps(key))
        (d / "label").write_text(label)
    assert frh.replay(tmp_path)["ok"]
    # The model, wrongly, calls the take-out a layout item: the residue still holds the verb.
    (tmp_path / "b" / "ask.json").write_text(json.dumps({"items": [MIXED_KEY["items"][0]]}))
    assert frh.replay(tmp_path)["ok"]
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "request.txt").write_text(DOUBLE)
    (tmp_path / "c" / "ask.json").write_text(json.dumps(DOUBLE_KEY))
    (tmp_path / "c" / "label").write_text("wording")  # a hand label code disagrees with
    rep = frh.replay(tmp_path)
    assert not rep["ok"] and rep["wording_called_format"] == ["c"]


# ---- the lane key ------------------------------------------------------------------------------
def test_a_formatting_only_revision_is_its_own_kind_of_job() -> None:
    env = {"document_class": "mediation_brief", "revise": REVISE}
    assert lane_proof.lane_key("drafting", env) == "document-drafter.revise_mediation_brief"
    key = lane_proof.lane_key("drafting", {**env, "format_only": True})
    assert key == fr.KEY and lane_proof.KEY_RE.match(key)


# ---- the whole job, off the seat ---------------------------------------------------------------
class FormatClient(RunClient):
    """The run's model client: the formatting read answers ``ask``; the rest as RunClient."""

    def __init__(self, ask: dict, *a: Any) -> None:
        super().__init__(*a)
        self.ask = ask

    def _create(self, **params: Any) -> Any:
        from types import SimpleNamespace

        if "about a document already filed" not in json.dumps(params.get("system")):
            return super()._create(**params)
        self.stages.append("revise-ask")
        usage = SimpleNamespace(input_tokens=800, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        text = json.dumps(self.ask)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage)


def _job(tmp_path: Path, renderer, request: str, ask: dict, layout: dict | None = None):
    from drafting_testkit import envelope
    from jobs_testkit import PRICING

    from jobs.demand import deliver
    from jobs.drafting.revise.run import ReviseRun

    from drafting_testkit import make_inputs

    if not (tmp_path / "inputs").is_dir():
        make_inputs(tmp_path / "inputs")
    filed = renderer(BRIEF, tmp_path / "filed-src.docx", layout).read_bytes()
    notes = deliver.render_plain("# Attorney notes\n\nThe filed draft's notes.\n", tmp_path, "n.docx", "Example")
    notes_b = notes.read_bytes()
    seat = RunSeat({"draft-0001": filed, "notes-0001": notes_b})
    files = [
        {"role": "draft", "file_id": "draft-0001", "name": "Brief.docx", "size": len(filed),
         "sha256": hashlib.sha256(filed).hexdigest()},
        {"role": "attorney_notes", "file_id": "notes-0001", "name": "Brief - attorney notes.docx",
         "size": len(notes_b), "sha256": hashlib.sha256(notes_b).hexdigest()},
    ]  # fmt: skip
    jd = tmp_path / "jobs" / "01JCCCCCCCCCCCCCCCCCCCCCCC"
    jd.mkdir(parents=True)
    env = {**envelope(job_id=jd.name), "request_text": request, "slug": "example", "month_cents_used": 0,
           "allowance_remaining": 0, "revise": {**REVISE, "files": files}}  # fmt: skip
    (jd / "job.json").write_text(json.dumps(env))
    (jd / "envelope.json").write_text(json.dumps(env))
    (tmp_path / "pricing.json").write_text(json.dumps(PRICING))
    key = {"items": []}
    client = FormatClient(ask, scripted_edit(), scripted_read(), key)
    r = ReviseRun(jd, inputs_dir=str(tmp_path / "inputs"), pricing=str(tmp_path / "pricing.json"),
                  seat_factory=lambda: seat, client=client, log=lambda m: None)  # fmt: skip
    return r, seat, client, jd


@pytest.fixture
def proven(monkeypatch):
    monkeypatch.setattr(fr, "proven", lambda run_dir=None: True)


def test_example_margins_type_size_and_more_pages_are_filed(tmp_path, renderer, monkeypatch, proven) -> None:
    import docx

    monkeypatch.setattr(fr, "measure_pages", pages(2, 3))
    r, seat, client, jd = _job(tmp_path, renderer, EX1, EX1_KEY)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.stages == ["revise-ask"]  # one read; nothing written by a model
    assert seat.sent == ["draft-0001"]  # the attorney notes are not filed again
    assert v.proof["format_only"] is True and v.proof["review"] == "code_only"
    assert '"make the margins 1 inch": made.' in v.proof["changes"]
    assert "3 pages now; it was 2." in v.proof["changes"]
    new = seat.files["draft-0001"][-1]
    assert words.same_words(seat.files["draft-0001"][0], new) == []
    d = docx.Document(io.BytesIO(new))
    assert all(sp.find(f"{_W}pgMar").get(f"{_W}left") == "1440" for sp in inplace.sections(d))
    assert json.loads((jd / "envelope.json").read_text())["format_only"] is True


def test_example_double_space_is_filed(tmp_path, renderer, monkeypatch, proven) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 4))
    # The testkit firm's body is 24 pt exactly, double at 12 pt: this brief was filed single-spaced.
    r, seat, _client, _jd = _job(tmp_path, renderer, DOUBLE, DOUBLE_KEY, {"line_spacing_pt": 14})
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert seat.sent == ["draft-0001"]
    # No page ask, but the pages grew: filed, and the reply says so.
    assert "4 pages now; it was 2." in v.proof["changes"]


def test_example_garamond_holds_and_files_nothing(tmp_path, renderer, monkeypatch, proven) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 2))
    r, seat, _client, _jd = _job(tmp_path, renderer, GARAMOND, GARAMOND_KEY)
    v = r.run()
    assert v.outcome == "held" and v.reason.startswith("revise_format_unsupported"), v.reason
    assert seat.sent == []


def test_example_a_page_allowance_alone_changes_nothing(tmp_path, renderer, monkeypatch, proven) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 2))
    r, seat, _client, _jd = _job(tmp_path, renderer, PAGES_ONLY, PAGES_ONLY_KEY)
    v = r.run()
    assert v.outcome == "held" and v.reason.startswith("revise_unchanged"), v.reason
    assert seat.sent == []


def test_a_change_over_the_page_limit_he_set_files_nothing(tmp_path, renderer, monkeypatch, proven) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(2, 3))
    r, seat, _client, _jd = _job(tmp_path, renderer, TWO_PAGES, TWO_PAGES_KEY)
    v = r.run()
    assert v.outcome == "held" and "3 pages, over the 2 asked" in v.reason, v.reason
    assert seat.sent == []


# ---- a request that is not formatting only walks exactly as before ----------------------------
def test_a_seat_where_the_path_is_unproven_never_asks(tmp_path, renderer) -> None:
    r, _seat, client, _jd = _job(tmp_path, renderer, DOUBLE, DOUBLE_KEY)
    assert fr.taken(r) is False
    assert "revise-ask" not in client.stages and not (r.data / fr.ASK).exists()


def test_a_wording_request_files_the_same_draft_with_the_path_on_or_off(tmp_path, renderer, monkeypatch) -> None:
    """The pin: a request that is not formatting-only gives the same filed
    brief whether or not the formatting path is proven on the seat."""
    from test_drafting_revise import KEY

    key = {"items": [i for i in KEY["items"] if i["kind"] != "formatting"]}
    wording = {"items": [{"quote": "Please", "kind": "wording"}]}

    def run(where: Path, on: bool) -> tuple[bytes, bytes, list[str]]:
        where.mkdir()
        monkeypatch.setattr(fr, "proven", lambda run_dir=None: on)
        r, seat, client, _jd = _job(where, renderer, REQUEST, wording)
        client.checklist = key
        v = r.run()
        assert v.outcome == "delivered", (v.stage, v.reason)
        return seat.files["draft-0001"][-1], seat.files["notes-0001"][-1], client.stages

    off_d, off_n, off_s = run(tmp_path / "off", False)
    on_d, on_n, on_s = run(tmp_path / "on", True)
    assert words.sequence(off_d) == words.sequence(on_d)
    assert words.sequence(off_n) == words.sequence(on_n)
    assert "revise-ask" not in off_s
    assert [s for s in on_s if s != "revise-ask"] == off_s


def test_unknown_names_nothing_in_a_set_notes_when_the_request_was_formatting_only(tmp_path) -> None:
    from types import SimpleNamespace

    run = SimpleNamespace(data=tmp_path)
    assert fr.with_unmade(run, "notes\n") == "notes\n"
    (tmp_path / fr.ASK).write_text(json.dumps({"asked": True, "format_only": False,
                                               "ask": fa.validate(MIXED_KEY, MIXED).to_dict()}))  # fmt: skip
    got = fr.with_unmade(run, "notes\n")
    assert '"Double-space it": not made' in got and "take out" not in got


def test_letter_body_needs_one_salutation_and_one_closing(tmp_path) -> None:
    import docx

    assert [p.text for p in filed_mod.letter_body(docx.Document(str(_letter(tmp_path / "a.docx"))))] == [
        "We write about the claim.",
        "Please call us with any questions.",
    ]
    with pytest.raises(filed_mod.Unplaced):
        filed_mod.letter_body(docx.Document(str(_letter(tmp_path / "b.docx", closings=2))))


def test_a_failed_proof_names_the_word(tmp_path, renderer) -> None:
    blob = renderer(BRIEF, tmp_path / "brief.docx").read_bytes()
    ed = inplace.open_filed(tmp_path / "brief.docx")
    lost = fr.proof(ed, inplace.snapshot(ed), blob, frh.plant_word(blob))
    assert any(x.startswith("a word changed") for x in lost)


# ---- a set of filed responses ------------------------------------------------------------------
TYPE = "Use 13-point type in the responses."
TYPE_KEY = {"items": [{"quote": "Use 13-point type", "kind": "layout", "layout": {"font_size_pt": 13}}]}
MARGINS = "Make the margins 1.5 inches in the responses."
MARGINS_KEY = {"items": [{"quote": "Make the margins 1.5 inches", "kind": "layout", "layout": {"page_margin_in": 1.5}}]}


class AskOnly:
    """The run's model client where the formatting read is the only call there may be."""

    def __init__(self, ask: dict) -> None:
        from types import SimpleNamespace

        self.ask, self.calls = ask, []
        self.messages = SimpleNamespace(create=self._create, stream=None)

    def _create(self, **params: Any) -> Any:
        from types import SimpleNamespace

        assert "about a document already filed" in json.dumps(params.get("system")), "a call beyond the read"
        self.calls.append("revise-ask")
        usage = SimpleNamespace(input_tokens=800, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(self.ask))],
                               stop_reason="end_turn", usage=usage)  # fmt: skip


def _set_run(tmp_path: Path, seat: Any, request: str, ask: dict):
    from drafting_testkit import envelope, make_inputs
    from jobs_testkit import PRICING
    from test_drafting_revise_set import _units

    from jobs.drafting.revise.set_run import ReviseSetRun

    jd = tmp_path / "jobs" / "01JDDDDDDDDDDDDDDDDDDDDDDD"
    jd.mkdir(parents=True)
    units = _units(seat)
    env = {**envelope(job_id=jd.name, cls="discovery_response"), "request_text": request, "slug": "example",
           "month_cents_used": 0, "allowance_remaining": 0,
           "revise": {"prior_job_id": units[0]["prior_job_id"], "folder_id": "folder-0001", "units": units}}  # fmt: skip
    (jd / "job.json").write_text(json.dumps(env))
    (tmp_path / "pricing.json").write_text(json.dumps(PRICING))
    client = AskOnly(ask)
    run = ReviseSetRun(jd, inputs_dir=str(make_inputs(tmp_path / "inputs")), pricing=str(tmp_path / "pricing.json"),
                       seat_factory=lambda: seat, client=client, log=lambda m: None)  # fmt: skip
    return run, client


def test_a_set_takes_the_change_in_every_response_and_files_each_in_place(tmp_path, monkeypatch, proven) -> None:
    from test_drafting_revise_set import _three

    from jobs.drafting.revise import versions

    monkeypatch.setattr(versions, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(fr, "measure_pages", pages(3, 3))
    seat = _three()
    run, client = _set_run(tmp_path, seat, MARGINS, MARGINS_KEY)
    v = run.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.calls == ["revise-ask"]
    assert sorted(seat.sent) == ["file-form", "file-rfp", "file-special"]
    for fid in seat.sent:
        assert words.same_words(seat.files[fid][0], seat.files[fid][-1]) == []
    assert v.proof["format_lines"] == ['"Make the margins 1.5 inches": made.']


def test_type_size_on_a_response_with_no_heading_or_salutation_holds_unplaced(tmp_path, monkeypatch, proven) -> None:
    """The body a type size lays on is found by a heading or a salutation; a
    document with neither is never guessed at."""
    from test_drafting_revise_set import _three

    monkeypatch.setattr(fr, "measure_pages", pages(3, 3))
    seat = _three()
    run, _client = _set_run(tmp_path, seat, TYPE, TYPE_KEY)
    v = run.run()
    assert v.outcome == "held" and v.reason.startswith("revise_format_unplaced"), v.reason
    assert "no heading or salutation" in v.reason and seat.sent == []


def test_a_set_response_saved_by_the_firm_mid_job_holds_every_upload(tmp_path, monkeypatch, proven) -> None:
    """Every response is proven before the first upload; one the firm saved
    meanwhile holds the whole filing, so no response is filed beside it."""
    from test_drafting_revise_set import _three

    from jobs.drafting.revise import versions

    monkeypatch.setattr(versions, "PAUSE_SECONDS", 0)
    seat = _three()

    def measure(p: Path, _work: Path) -> int:
        if p.parent.name == "out" and len(seat.files["file-form"]) == 1:
            seat.files["file-form"].append(b"the firm's own save")
        return 3

    monkeypatch.setattr(fr, "measure_pages", measure)
    run, _client = _set_run(tmp_path, seat, MARGINS, MARGINS_KEY)
    v = run.run()
    assert v.outcome in ("held", "failed") and "revise_base_moved" in (v.reason or ""), (v.outcome, v.reason)
    assert seat.sent == []


# ---- a letter: the letterhead table keeps its place, the stage takes values -------------------
LETTER_MARGINS = "Make the margins 1.5 inches and use 13-point."
LETTER_MARGINS_KEY = {
    "items": [
        {"quote": "Make the margins 1.5 inches", "kind": "layout", "layout": {"page_margin_in": 1.5}},
        {"quote": "use 13-point", "kind": "layout", "layout": {"font_size_pt": 13}},
    ]
}


def _letterhead_letter(path: Path) -> Path:
    """An invented letter under a letterhead table: 1-inch margins, the table at
    the margin with no indent of its own, its text 9-point."""
    import docx
    from docx.shared import Inches, Pt

    d = docx.Document()
    for s in d.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(1)
    t = d.add_table(rows=1, cols=2)
    for cell, text in zip(t.rows[0].cells, ("Example Firm LLP", "100 Sample Street")):
        cell.paragraphs[0].add_run(text).font.size = Pt(9)
    for text in ("December 1, 2026", "Re: Pat Example", "Dear Ms. Sample:", "We write about the claim.",
                 "Please call us with any questions.", "Sincerely,", "Lee Example"):  # fmt: skip
        d.add_paragraph(text)
    d.save(str(path))
    return path


def _table(path: Path) -> Any:
    import docx

    return docx.Document(str(path)).element.body.find(f"{_W}tbl")


def test_new_margins_keep_the_letterhead_table_where_it_was_on_the_page(tmp_path, monkeypatch) -> None:
    """FALSIFIER: move the margins and leave the table's indent, and its left
    edge moves half an inch right: the proof refuses and the read-back names it."""
    import docx

    from jobs.drafting.revise import table_place

    monkeypatch.setattr(fr, "measure_pages", pages(1, 1))
    base = _letterhead_letter(tmp_path / "letter.docx")
    ask = fa.validate(LETTER_MARGINS_KEY, LETTER_MARGINS)
    rec = fr.make_one(base, tmp_path / "w" / "out" / "letter.docx", ask, "demand_letter", 12, "letter")
    out = Path(rec["out"])
    assert rec["letter"] and rec["made"] == ["font_size_pt", "page_margin_in"]
    ind = _table(out).find(f"{_W}tblPr/{_W}tblInd")
    assert (ind.get(f"{_W}w"), ind.get(f"{_W}type")) == ("-720", "dxa")  # 1.5 in - 1 in, back
    edges = (table_place.left_edges(docx.Document(str(base)).element.body),
             table_place.left_edges(docx.Document(str(out)).element.body))  # fmt: skip
    assert edges == ([1440], [1440])
    # The firm's table keeps its own type: 9-point, as filed; the letter's text is 13.
    assert {r.get(f"{_W}val") for r in _table(out).iter(f"{_W}sz")} == {"18"}
    assert words.same_words(base.read_bytes(), out.read_bytes()) == []
    assert checks.check_docx(out, fk.edits(ask.layout()), 12, 0, "demand_letter", letter=True, base=base) == []


def test_a_table_left_where_the_margin_pushed_it_is_caught_on_read_back(tmp_path) -> None:
    import docx
    from docx.shared import Inches

    base = _letterhead_letter(tmp_path / "letter.docx")
    d = docx.Document(str(base))
    for s in d.sections:
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Inches(1.5)
    pushed = tmp_path / "pushed.docx"
    d.save(str(pushed))
    probs = checks.check_docx(pushed, {"page_margin_in": 1.5}, 12, 0, "demand_letter", letter=True, base=base)
    assert probs == ["table 1 moved 720 twips"]


def _letter_inputs(tmp_path: Path, seat: Any, sha: str) -> Any:
    return fr.Inputs(
        seat=seat, matter_id="matter-1", folder_id="folder-0001",
        files=({"role": "draft", "file_id": "file-letter", "name": "Demand Letter.docx", "sha256": sha},),
        request=LETTER_MARGINS, data=tmp_path / "data", log=lambda m: None,
        ask=fa.validate(LETTER_MARGINS_KEY, LETTER_MARGINS), body="letter", cls="demand_letter",
    )  # fmt: skip


def test_the_stage_takes_values_and_files_a_letter_with_a_file_id_per_file(tmp_path, monkeypatch) -> None:
    """A demand letter (no drafting run) calls the stage with values; the proof
    names each filed file's id and code-only review, and the reply its lines."""
    from test_drafting_revise_set import SetSeat

    from jobs.drafting.revise import versions

    monkeypatch.setattr(versions, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(fr, "measure_pages", pages(1, 1))
    blob = _letterhead_letter(tmp_path / "letter.docx").read_bytes()
    seat = SetSeat({"file-letter": ("Demand Letter.docx", blob)})
    inp = _letter_inputs(tmp_path, seat, hashlib.sha256(blob).hexdigest())
    res = fr.walk_format(inp)
    assert res.outcome == "delivered", res.reason
    assert seat.sent == ["file-letter"] and [f["file_id"] for f in res.proof["files"]] == ["file-letter"]
    assert res.proof["review"] == "code_only" and res.folder_id == "folder-0001"
    assert res.lines == ['"Make the margins 1.5 inches": made.', '"use 13-point": made.']
    assert words.same_words(blob, seat.files["file-letter"][-1]) == []
    again = fr.walk_format(inp)  # walked again from its data, it files nothing twice
    assert again.outcome == "delivered" and seat.sent == ["file-letter"]


def test_the_stage_returns_a_hold_as_a_value(tmp_path) -> None:
    from test_drafting_revise_set import SetSeat

    seat = SetSeat({"file-letter": ("Demand Letter.docx", b"%PDF-1.7 not a word file")})
    res = fr.walk_format(_letter_inputs(tmp_path, seat, ""))
    assert res.outcome == "held" and res.reason.startswith("revise_format_unsupported") and seat.sent == []
    assert isinstance(res.error, DraftingHold)


def test_the_rehearsal_takes_a_letter_body(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(fr, "measure_pages", pages(1, 1))
    base = _letterhead_letter(tmp_path / "letter.docx")
    key, req = tmp_path / "key.json", tmp_path / "request.txt"
    key.write_text(json.dumps(LETTER_MARGINS_KEY))
    req.write_text(LETTER_MARGINS)
    frh.main(["--request", str(req), "--base", str(base), "--key", str(key), "--out", str(tmp_path / "w"),
              "--class", "demand_letter", "--body", "letter"])  # fmt: skip
    rep = json.loads((tmp_path / "w" / "format-rehearsal.json").read_text())
    assert rep["case"]["outcome"] == "filed" and rep["case"]["letter"], rep
