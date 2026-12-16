"""The hand-over's general kind, ``as_asked``: its closed result, its two code-proven revision modes, the
answer's quotes, the second read's closed list, and the five steps through a stand-in Ctx.

Every document is invented (``packs/law_ca/tests/revise_support.py``); no client file is used.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.general.handover import answer, conform, flow, result, second_read, words
from packs.law_ca import wordxml
from packs.law_ca.tests import revise_support as docs
from records_contract.filing_check import Checks
from workrunner.api import Done, NeedHelp
from workspace_broker import handover

EMAIL = (
    "Please change the answer to number 5 to say Yes, on March 3, 2024. "
    "Also the brief is not properly formatted, please make all appropriate corrections."
)
GOOD = {
    "quote": "change the answer to number 5",
    "file": "Responses.docx",
    "target": "item:5",
    "part": "answer",
    "kind": "replace",
    "text": "Yes, on March 3, 2024.",
}


# -- the closed result ---------------------------------------------------------------------------------


def test_the_result_is_read_in_its_closed_shape() -> None:
    got = result.parse({"outcome": "done", "form": "revision", "changes": [GOOD]})
    assert got.changes[0].target == "item:5"
    assert result.parse({"outcome": "could_not", "could_not": {"code": "outside_the_file"}}).could_not == (
        "outside_the_file"
    )


@pytest.mark.parametrize(
    "raw",
    [
        {"outcome": "done", "form": "revision", "changes": [GOOD], "recipient": "a@b.example"},
        {"outcome": "done", "form": "answer", "answer": [{"sentence": "x", "quote": "x", "file": "f", "page": 1}],
         "reply": "Thanks"},
        {"outcome": "done", "form": "revision", "changes": [{**GOOD, "matter": "M-9"}]},
        {"outcome": "could_not", "could_not": {"code": "i_could_not"}},
        {"outcome": "done", "form": "letter"},
        {"outcome": "done", "form": "revision", "changes": [{**GOOD, "kind": "rewrite"}]},
        {"outcome": "done", "form": "answer", "answer": [{"sentence": "x", "quote": "x", "file": "f", "page": 0}]},
        [],
    ],
)  # fmt: skip
def test_a_result_with_a_field_for_a_recipient_a_matter_or_reply_words_or_an_unlisted_code_is_refused(raw) -> None:
    """FALSIFIER: accept an extra key and the agent can name a recipient, a matter or the words."""
    with pytest.raises(result.Malformed):
        result.parse(raw)


def test_the_workspace_and_the_seat_hold_the_same_could_not_codes() -> None:
    assert set(result.COULD_NOT) | set(result.CODE_COULD_NOT) | {"deadline"} == set(handover.COULD_NOT)
    from workrunner_adapters import handover_job

    assert handover_job.COULD_NOT == handover.COULD_NOT - {"deadline"}
    declared = flow_stops()
    assert set(result.COULD_NOT) | set(result.CODE_COULD_NOT) <= declared


def flow_stops() -> set[str]:
    from workrunner.core.registry import Registry

    kind = Registry([Path(__file__).resolve().parents[1] / "kinds"]).get("as_asked")
    assert kind is not None
    return set(kind.decl.stops)


# -- words: the agent decides the units, code proves only those moved ----------------------------------


def _change(**over: Any) -> result.Change:
    return result.parse({"outcome": "done", "form": "revision", "changes": [{**GOOD, **over}]}).changes[0]


def test_a_words_change_quoting_the_email_is_written_and_proven() -> None:
    out = words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change()], "law_ca")
    assert "March 3, 2024." in wordxml.text_of(wordxml.read_xml(out["Responses.docx"]))


def test_a_change_whose_quote_is_not_in_the_email_is_refused() -> None:
    with pytest.raises(words.Refused, match="quote_not_in_email"):
        words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change(quote="number 4")], "law_ca")


def test_one_change_that_fails_its_proof_and_nothing_is_written() -> None:
    """All or none: a good change beside one naming a unit the file lacks writes nothing."""
    bad = _change(target="item:9")
    with pytest.raises(words.Refused, match="apply_no_such_unit"):
        words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change(), bad], "law_ca")


def test_no_pattern_list_gates_what_may_change() -> None:
    """The email says "number 5", not "Interrogatory No. 5": named.py's patterns would not pin it. The
    agent's reading decides the unit, the second read judges it, and code proves only it moved."""
    out = words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change()], "law_ca")
    assert out


def test_a_change_to_a_file_not_delivered_or_an_unknown_pack_is_refused() -> None:
    with pytest.raises(words.Refused, match="file_not_delivered"):
        words.revise(EMAIL, {"Other.docx": docs.responses()}, [_change()], "law_ca")
    with pytest.raises(words.Refused, match="no_engine"):
        words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change()], "os")
    with pytest.raises(words.Refused, match="kind_not_applied"):
        words.revise(EMAIL, {"Responses.docx": docs.responses()}, [_change(kind="exhibit_add")], "law_ca")


# -- conform format: only formatting moved, and the firm's format check now passes -----------------------

SINGLE = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'


def _single_spaced() -> bytes:
    data = docs.responses()
    return wordxml.with_xml(data, wordxml.read_xml(data).replace(docs.DOUBLE, SINGLE))


def _double_spacing_check(data: bytes) -> list[str]:
    """A stand-in for the firm's format check: its examples are double spaced."""
    return ["format_differs"] if SINGLE in wordxml.read_xml(data) else []


def test_a_restyle_that_moves_formatting_only_and_passes_the_format_check_is_proven() -> None:
    conform.prove_conform(_single_spaced(), docs.responses(), _double_spacing_check)


def _swap(data: bytes, old: str, new: str) -> bytes:
    xml = wordxml.read_xml(data)
    assert old in xml
    return wordxml.with_xml(data, xml.replace(old, new, 1))


def _with_part(data: bytes, name: str, content: bytes) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as out:
        for info in source.infolist():
            out.writestr(info, content if info.filename == name else source.read(info.filename))
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (lambda d: _swap(d, "Mesa Clinic", "Mesa Klinic"), "words_moved"),
        (lambda d: _swap(d, "State whether fact number 1", "State whether fact number one"), "words_moved"),
        (lambda d: _with_part(d, "word/styles.xml", b"<w:styles/>"), "part_changed"),
        (lambda d: _swap(d, '<w:tblStyle w:val="TableGrid"/>', '<w:tblStyle w:val="Plain"/>'), "not_only_formatting"),
    ],
)
def test_a_restyle_that_moves_a_word_or_anything_but_formatting_is_refused(make, code) -> None:
    """FALSIFIER: compare only text and a changed word, style part or table slips through as formatting."""
    with pytest.raises(conform.Unconformed, match=code):
        conform.prove_conform(_single_spaced(), make(docs.responses()), _double_spacing_check)


def test_a_restyle_the_format_check_still_fails_is_refused() -> None:
    with pytest.raises(conform.Unconformed, match="format_still_fails"):
        conform.prove_conform(_single_spaced(), _swap(docs.responses(), docs.DOUBLE, SINGLE), _double_spacing_check)


SMALLER = docs.PLAIN.replace('w:val="24"', 'w:val="18"')


def _written_again(data: bytes) -> bytes:
    """The same file as a program that opens and saves it writes it: every part's XML again, its declaration in other
    quotes, the package's lists in another order and without the types of files it does not hold."""
    out = {n: zipfile.ZipFile(io.BytesIO(data)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(data)).namelist()}
    for name, xml in out.items():
        head, _, rest = xml.partition("?>")
        out[name] = (
            head.replace('"', "'") + "?>\n" + rest.replace("/>", " />").replace("PLAINTIFF'S", "PLAINTIFF&apos;S")
        )
    types = out["[Content_Types].xml"]
    unused = '<Default Extension="png" ContentType="image/png"/>'
    first = types.index("<Default")
    cut = types.index("<Override")
    out["[Content_Types].xml"] = types[:first] + types[cut:].replace("</Types>", types[first:cut] + "</Types>")
    assert unused not in out["[Content_Types].xml"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, xml in out.items():
            z.writestr(name, xml)
    return buffer.getvalue()


def _holding(data: bytes) -> bytes:
    """``data`` whose list of types names one more kind of file than it holds, as a firm's own files do."""
    old = zipfile.ZipFile(io.BytesIO(data)).read("[Content_Types].xml")
    return _with_part(
        data,
        "[Content_Types].xml",
        old.replace(b"<Override", b'<Default Extension="png" ContentType="image/png"/><Override', 1),
    )


def test_a_look_the_firm_asked_for_is_proven_whatever_the_format_check_thought_of_the_file() -> None:
    """FALSIFIER: ask that the check failed before, and "make the table text smaller" on a file it finds nothing wrong
    with is refused every time."""
    live = docs.responses()
    assert _double_spacing_check(live) == []
    conform.prove_conform(live, _swap(live, docs.PLAIN, SMALLER), _double_spacing_check)


def test_the_same_parts_written_another_way_are_no_change_and_a_changed_one_still_is() -> None:
    """Unseen: the restyled file saved by a program that writes the whole package again. FALSIFIER: compare bytes and
    every file so saved is refused for parts nobody changed."""
    live = _holding(docs.responses())
    new = _written_again(_swap(live, docs.PLAIN, SMALLER))
    conform.prove_conform(live, new, _double_spacing_check)
    style = zipfile.ZipFile(io.BytesIO(new)).read("word/styles.xml").replace(b"<w:b />", b"<w:i />")
    assert b"<w:i />" in style
    types = (
        zipfile.ZipFile(io.BytesIO(new)).read("[Content_Types].xml").replace(b"document.main+xml", b"template.main+xml")
    )
    rels = zipfile.ZipFile(io.BytesIO(new)).read("_rels/.rels").replace(b"word/document.xml", b"word/styles.xml")
    for name, part in (("word/styles.xml", style), ("[Content_Types].xml", types), ("_rels/.rels", rels)):
        with pytest.raises(conform.Unconformed, match="part_changed"):
            conform.prove_conform(live, _with_part(new, name, part), _double_spacing_check)
    with pytest.raises(conform.Unconformed, match="words_moved"):
        conform.prove_conform(live, _swap(new, "Mesa Clinic", "Mesa Klinic"), _double_spacing_check)


@pytest.mark.parametrize(
    "make",
    [
        lambda d: d,
        _written_again,
        lambda d: _swap(d, docs.BOLD, docs.BOLD.replace("<w:b/>", '<w:b/><w:lang w:val="en-US"/><w:noProof/>')),
        lambda d: _swap(d, "<w:pPr/>", "<w:pPr><w:rPr/></w:pPr>"),
    ],
)
def test_a_file_in_which_nothing_a_reader_sees_changed_is_refused(make) -> None:
    """The live file itself, saved again, or with only a language or an empty property added."""
    live = docs.responses()
    with pytest.raises(conform.Unconformed, match="nothing_restyled"):
        conform.prove_conform(live, make(live), lambda _d: [])


# -- the answer: every quote found by code on its page --------------------------------------------------

PAGES = {("Notice.pdf", 2): "The deposition of the witness is set for March 4, 2025 at 10:00 a.m. in Phoenix."}


def _page(file: str, page: int) -> str | None:
    return PAGES.get((file, page))


def _said(sentence: str, quote: str, page: int = 2) -> result.Sentence:
    return result.Sentence(sentence, quote, "Notice.pdf", page)


def test_an_answer_whose_quotes_are_on_their_pages_passes() -> None:
    s = _said("The deposition is set for March 4, 2025 at 10:00 a.m.", "set for March 4, 2025 at 10:00 a.m.")
    assert answer.check([s], "When is the deposition?", _page) == []


@pytest.mark.parametrize(
    ("sentence", "code"),
    [
        (_said("The deposition is set for March 5, 2025.", "set for March 5, 2025"), "quote_not_on_page"),
        (_said("The deposition is set for March 4, 2025.", "set for March 4, 2025", page=3), "page_unreadable"),
        (_said("It is set for March 4, 2025 in Tucson.", "set for March 4, 2025"), "name_not_quoted"),
        (_said("It is set for March 4, 2026.", "set for March 4, 2025"), "number_not_quoted"),
        (_said("Is it set for March 4, 2025?", "set for March 4, 2025"), "not_a_statement"),
        (_said("We cannot find the date of March 4, 2025.", "set for March 4, 2025"), "not_a_statement"),
    ],
)
def test_an_answer_sentence_that_fails_any_check_blocks_the_answer(sentence, code) -> None:
    """FALSIFIER: skip the page lookup and an answer citing a page that does not say it is sent."""
    found = answer.check([sentence], "When is the deposition?", _page)
    assert code in {f["code"] for f in found}


# -- the second read's closed list -------------------------------------------------------------------


def test_the_second_reads_listed_codes_block_advisory_does_not_and_any_other_word_blocks() -> None:
    v = second_read.read({"findings": [{"code": "advisory", "say": "note"}]})
    assert not v.blocks and v.advisory[0]["code"] == "advisory"
    assert second_read.read({"findings": [{"code": "left_undone"}]}).blocks
    assert second_read.read({"findings": [{"code": "looks_off"}]}).blocking[0]["code"] == "unlisted"
    assert second_read.read(None).blocking[0]["code"] == "check_unreadable"
    assert second_read.read({"findings": "none"}).blocks


# -- the five steps, through a stand-in Ctx ---------------------------------------------------------------


class Ctx:
    """The runner's Ctx as a step sees it: scripted agent runs, laid-out inputs, kept bytes, staged effects."""

    def __init__(self, tmp: Path, runs: dict[str, dict[str, Any]], *, delivered: dict[str, bytes] | None = None):
        self.tmp, self.runs, self.store, self.effects, self.results, self.calls = tmp, runs, {}, [], {}, []
        self.briefs: dict[str, str] = {}
        for name in ("request", "matter_files", "delivered", "firm_base", "examples"):
            (tmp / name).mkdir(parents=True, exist_ok=True)
        (tmp / "request" / "request.txt").write_text(EMAIL)
        for name, data in (delivered or {}).items():
            (tmp / "delivered" / name).write_bytes(data)
        (tmp / "text").mkdir(exist_ok=True)
        (tmp / "text" / "Notice.pdf.txt").write_text("cover page\f" + PAGES[("Notice.pdf", 2)])
        self.ins = {"row": "01JHANDOVER000000000000000", "matter": "M-1", "pack": "law_ca", "library_class": ""}

    def inputs(self) -> dict[str, Any]:
        return self.ins

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "library":
            return {"base": 1, "examples": 1}
        if target == "file_text":
            return {"path": str(self.tmp / "text" / f"{query['file']}.txt")}
        return {"path": str(self.tmp / target)}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.store[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.store[ref["sha256"]]

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs[call_key] = brief
        run = self.runs[call_key]
        files = [self.keep(name, data) for name, data in run.get("files", {}).items()]
        for name, value in run.get("json", {}).items():
            files.append(self.keep(name, json.dumps(value).encode()))
        return {"ok": True, "files": files, "usage_micros": 0}

    def result_of(self, step_id: str) -> Any:
        return self.results[step_id]

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append((key, target, payload))

    def should_pause(self) -> bool:
        return False


def _run(ctx: Ctx) -> Any:
    for step in ("gather", "work", "check", "code_check", "file"):
        out = flow.STEPS[step](ctx)
        if not isinstance(out, Done):
            return out
        ctx.results[step] = out.result
    return out


CLEAN = {"json": {"check.json": {"findings": []}}}
ANSWERED = {
    "json": {
        "result.json": {
            "outcome": "done",
            "form": "answer",
            "answer": [
                {
                    "sentence": "The deposition is set for March 4, 2025 at 10:00 a.m.",
                    "quote": "set for March 4, 2025 at 10:00 a.m.",
                    "file": "Notice.pdf",
                    "page": 2,
                }
            ],
        }
    }
}
REVISED = {"json": {"result.json": {"outcome": "done", "form": "revision", "changes": [GOOD]}}}


def test_a_checked_answer_runs_through_every_step_and_files_nothing(tmp_path) -> None:
    ctx = Ctx(tmp_path, {"work": ANSWERED, "check": CLEAN})
    out = _run(ctx)
    assert isinstance(out, Done) and out.result["form"] == "answer" and ctx.effects == []


def test_an_answer_whose_quote_is_not_on_its_page_is_not_sent(tmp_path) -> None:
    wrong = json.loads(json.dumps(ANSWERED))
    wrong["json"]["result.json"]["answer"][0]["quote"] = "set for March 9, 2025"
    out = _run(Ctx(tmp_path, {"work": wrong, "check": CLEAN}))
    assert isinstance(out, NeedHelp) and out.stop_code == "answer_not_found"


def test_a_revision_is_never_filed_while_a_part_of_the_shared_check_is_missing(tmp_path, monkeypatch) -> None:
    """A pack that supplies no format or marks part (filing_check: a missing part blocks): nothing is filed."""
    monkeypatch.setattr(flow.checks_mod, "pack_checks", lambda pack, ex, **_: Checks(examples=tuple(ex)))
    ctx = Ctx(tmp_path, {"work": REVISED, "check": CLEAN}, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "check_blocked" and "check_unavailable" in out.tried
    assert ctx.effects == []


def _all_parts(pack: str, examples: Any, **_: Any) -> Checks:
    return Checks(format=lambda n, d, e: [], marks=lambda d: [], cut=None, examples=tuple(examples))


def test_a_proven_revision_passing_the_shared_check_is_filed_once_as_a_new_version(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    ctx = Ctx(tmp_path, {"work": REVISED, "check": CLEAN}, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, Done) and out.result["filed"] == 1
    ((key, target, payload),) = ctx.effects
    assert (key, target, payload["revises"], payload["matter"]) == ("file_document:0", "M-1", "Responses.docx", "M-1")


def test_a_blocking_second_read_gets_one_re_ask_then_ends_check_blocked(tmp_path, monkeypatch) -> None:
    """FALSIFIER: act on the checker's words instead of its codes, or skip the recheck, and this fails."""
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    blocking = {"json": {"check.json": {"findings": [{"code": "left_undone", "file": "Responses.docx"}]}}}
    runs = {"work": REVISED, "check": blocking, "rework": REVISED, "recheck": blocking}
    ctx = Ctx(tmp_path, runs, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "check_blocked" and out.tried == "left_undone"
    assert ctx.calls == ["work", "check", "rework", "recheck"] and ctx.effects == []


def test_a_re_ask_that_clears_the_finding_goes_on_to_filing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    blocking = {"json": {"check.json": {"findings": [{"code": "not_what_was_asked"}]}}}
    runs = {"work": REVISED, "check": blocking, "rework": REVISED, "recheck": CLEAN}
    ctx = Ctx(tmp_path, runs, delivered={"Responses.docx": docs.responses()})
    assert isinstance(_run(ctx), Done) and len(ctx.effects) == 1


def test_an_unproven_change_is_asked_again_once_then_ends_change_not_proven(tmp_path) -> None:
    bad = {"json": {"result.json": {"outcome": "done", "form": "revision", "changes": [{**GOOD, "target": "item:9"}]}}}
    ctx = Ctx(tmp_path, {"work": bad, "work-again": bad}, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "change_not_proven" and ctx.calls == ["work", "work-again"]


def test_the_agents_could_not_code_ends_the_work_and_a_malformed_result_is_a_failed_run(tmp_path) -> None:
    gave_up = {"json": {"result.json": {"outcome": "could_not", "could_not": {"code": "legal_judgment_needed"}}}}
    assert _run(Ctx(tmp_path / "a", {"work": gave_up})).stop_code == "legal_judgment_needed"
    odd = {"json": {"result.json": {"outcome": "done", "form": "answer", "answer": [], "to": "x@y.example"}}}
    assert _run(Ctx(tmp_path / "b", {"work": odd})).stop_code == "work_failed"


def test_every_work_run_of_an_instructed_revision_is_told_legal_judgment_is_not_its_ending(
    tmp_path, monkeypatch
) -> None:
    """The case seen (12-14): a first work run on an instructed set revision ended legal_judgment_needed.
    The variation it was not built from: the re-ask after a blocking second read sends its own brief, the
    findings appended. Every brief the agent is given for the work carries the definition, the re-ask's
    included; the second reader's briefs judge the work and carry none of it.
    FALSIFIER: build the re-ask's brief from anything but WORK_BRIEF and the rework run loses the rule."""
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    blocking = {"json": {"check.json": {"findings": [{"code": "left_undone", "file": "Responses.docx"}]}}}
    runs = {"work": REVISED, "check": blocking, "rework": REVISED, "recheck": CLEAN}
    ctx = Ctx(tmp_path, runs, delivered={"Responses.docx": docs.responses()})
    assert isinstance(_run(ctx), Done)
    rule = "Never use it for a revision the email instructs."
    assert [k for k, brief in ctx.briefs.items() if rule in " ".join(brief.split())] == ["work", "rework"]
    assert "left_undone" in ctx.briefs["rework"] and ctx.calls == ["work", "check", "rework", "recheck"]


def test_a_new_document_needs_the_firms_base_and_example_of_its_class(tmp_path) -> None:
    made = {
        "files": {"Letter.docx": docs.brief()},
        "json": {"result.json": {"outcome": "done", "form": "new_document",
                                 "documents": [{"path": "Letter.docx", "library_class": "letter"}]}},
    }  # fmt: skip
    ctx = Ctx(tmp_path, {"work": made})
    assert _run(ctx).stop_code == "no_library_example"  # laid out for no class: nothing is drafted


def test_a_format_request_restyles_formatting_only_and_is_filed_once_proven(tmp_path, monkeypatch) -> None:
    """The request that started this: "not properly formatted, please make all appropriate corrections"."""
    checks = Checks(format=lambda n, d, e: _double_spacing_check(d), marks=lambda d: [], examples=())
    monkeypatch.setattr(flow.checks_mod, "pack_checks", lambda pack, ex, **_: checks)
    change = {"quote": "please make all appropriate corrections", "file": "Brief.docx", "kind": "conform_format"}
    restyle = {"files": {"Brief.docx": docs.responses()},
               "json": {"result.json": {"outcome": "done", "form": "revision", "changes": [change]}}}  # fmt: skip
    ctx = Ctx(tmp_path, {"work": restyle, "check": CLEAN}, delivered={"Brief.docx": _single_spaced()})
    assert isinstance(_run(ctx), Done) and ctx.effects[0][2]["revises"] == "Brief.docx"


def test_a_format_request_that_moves_a_word_is_asked_once_more_then_not_filed(tmp_path, monkeypatch) -> None:
    checks = Checks(format=lambda n, d, e: _double_spacing_check(d), marks=lambda d: [], examples=())
    monkeypatch.setattr(flow.checks_mod, "pack_checks", lambda pack, ex, **_: checks)
    change = {"quote": "please make all appropriate corrections", "file": "Brief.docx", "kind": "conform_format"}
    moved = _swap(docs.responses(), "Mesa Clinic", "Mesa Klinic")
    restyle = {"files": {"Brief.docx": moved},
               "json": {"result.json": {"outcome": "done", "form": "revision", "changes": [change]}}}  # fmt: skip
    ctx = Ctx(tmp_path, {"work": restyle, "work-again": restyle}, delivered={"Brief.docx": _single_spaced()})
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "change_not_proven" and out.tried == "words_moved"
    assert ctx.effects == []


# -- filing's order and the second read's own errors (the workspace's $0 proof, 2026-12-10) -------------


def test_the_filed_bytes_are_the_scrubbed_bytes_the_check_read(tmp_path, monkeypatch) -> None:
    """FALSIFIER: check the scrubbed bytes but file the raw ones and a mark the check never saw is filed."""
    seen: list[bytes] = []

    def parts(pack: str, examples: Any, **_: Any) -> Checks:
        return Checks(
            format=lambda n, d, e: seen.append(d) or [],
            marks=lambda d: ["SMD"] if b"SMD-MARK" in d else [],
            examples=tuple(examples),
            ready=lambda d: d.replace(b"SMD-MARK", b""),
        )

    monkeypatch.setattr(flow.checks_mod, "pack_checks", parts)
    monkeypatch.setattr(flow.words, "revise", lambda *a, **k: {"Responses.docx": docs.responses() + b"SMD-MARK"})
    ctx = Ctx(tmp_path, {"work": REVISED, "check": CLEAN}, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, Done) and out.result["filed"] == 1
    ((_key, _target, payload),) = ctx.effects
    assert ctx.store[payload["sha256"]] == docs.responses() == seen[0]


def test_the_shared_check_is_given_the_handed_over_document_class(tmp_path, monkeypatch) -> None:
    kinds: list[str] = []

    def parts(pack: str, examples: Any, *, kind: str = "") -> Checks:
        kinds.append(kind)
        return _all_parts(pack, examples)

    monkeypatch.setattr(flow.checks_mod, "pack_checks", parts)
    ctx = Ctx(tmp_path, {"work": REVISED, "check": CLEAN}, delivered={"Responses.docx": docs.responses()})
    ctx.ins["library_class"] = "discovery_set"
    assert isinstance(_run(ctx), Done) and kinds == ["discovery_set"]


def test_a_second_read_that_could_not_read_an_input_is_an_input_error_never_a_judgment(tmp_path, monkeypatch) -> None:
    """FALSIFIER: read cannot_read as a blocking judgment and the work is asked again for nothing it did."""
    monkeypatch.setattr(flow.checks_mod, "pack_checks", _all_parts)
    unread = {"json": {"check.json": {"findings": [{"code": "cannot_read", "file": "request/request.txt"}]}}}
    ctx = Ctx(tmp_path, {"work": REVISED, "check": unread}, delivered={"Responses.docx": docs.responses()})
    out = _run(ctx)
    assert isinstance(out, NeedHelp) and out.stop_code == "inputs_unreadable" and out.tried == "check:cannot_read"
    assert ctx.calls == ["work", "check"] and ctx.effects == []


def test_the_second_read_reads_cannot_read_as_its_own_code() -> None:
    v = second_read.read({"findings": [{"code": "cannot_read", "file": "made/x.docx"}]})
    assert v.blocks and v.cannot_read and not any(f["code"] == "left_undone" for f in v.blocking)
    assert not v.judged and not second_read.read(None).judged and not second_read.read({"findings": "none"}).judged
    assert second_read.read({"findings": [{"code": "left_undone"}]}).judged
    assert not second_read.read({"findings": [{"code": "left_undone"}]}).cannot_read
    assert "cannot_read" in flow.CHECK_BRIEF


def test_the_format_proof_reads_against_the_firms_examples(tmp_path, monkeypatch) -> None:
    """FALSIFIER: hand the format check no examples and it settles nothing, so every restyle proves."""
    given: list[tuple[bytes, ...]] = []

    def fmt(name: str, data: bytes, examples: Any) -> list[str]:
        given.append(tuple(examples))
        return _double_spacing_check(data)

    monkeypatch.setattr(
        flow.checks_mod, "pack_checks", lambda pack, ex, **_: Checks(format=fmt, marks=lambda d: [], examples=tuple(ex))
    )
    change = {"quote": "please make all appropriate corrections", "file": "Brief.docx", "kind": "conform_format"}
    restyle = {"files": {"Brief.docx": docs.responses()},
               "json": {"result.json": {"outcome": "done", "form": "revision", "changes": [change]}}}  # fmt: skip
    ctx = Ctx(tmp_path, {"work": restyle, "check": CLEAN}, delivered={"Brief.docx": _single_spaced()})
    (tmp_path / "examples" / "Example.docx").write_bytes(docs.responses())
    assert isinstance(_run(ctx), Done)
    assert given and all(g == (docs.responses(),) for g in given)
