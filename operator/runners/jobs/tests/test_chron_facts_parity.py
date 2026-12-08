"""The chronology kind's copy of the fact list (``packs/law_ca/chronology/facts``) does what the old route did.

The pack may import only the standard library, ``workrunner.api`` and itself, so the old route's fact list
(``jobs/medchron/visits`` and ``jobs/stages/compose_facts.py``) was copied into it. Until the old route is
removed, this test runs the same made-up fixtures through both copies and asserts the same output: the
number, sentence and negation readings, the merge, the verdicts, the chunks, the parsed rows, every request
the runs are given, and the written entry. It is deleted with the old route.

The one difference is by decision (2026-12-07, ``facts/finish.py``): a sentence still stating a row wrongly
after the repair, or holding a number no row holds, is removed by the new copy and kept by the old one (which
held the job at its page check). ``test_the_one_difference_is_the_decided_one`` pins it.

Every name, word and number here is invented.
"""

from __future__ import annotations

import json
import re
from dataclasses import astuple
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any, Callable

import pytest

from jobs.medchron.config import FirmConfig
from jobs.medchron.visits import (
    fact_chunks as FK,
    fact_rows as FR,
    fact_write as FW,
    facts_check as FC,
    facts_merge as FM,
)
from jobs.stages import compose_facts as CF, compose_visits as CV, visit_check_negation as ON, visit_check_rules as OR
from packs.law_ca.chronology.facts import (
    check as NC,
    finish as NF,
    negation as NN,
    numbers as NUM,
    reading as RD,
    rows as NR,
    visit as NV,
    write as NW,
)

HEAD = "History of Present Illness"
MENU = [HEAD, "Physical Examination", "Assessment and Plan"]
DATE, ISO, FAC = "03/04/2025", "2025-03-04", "Northgate Clinic"
EXTRACT_SYS = "You read one part of the record of ONE medical visit"
GAP_SYS = "You check one part of the record of ONE medical visit"
HD = NW.Headings(tuple(MENU))

TEXTS = [
    "BP 128/84 at 0800, seen 05-Sep-2024, C6-7 disc bulge, pain 6 /10 (Exhibit 3 - p. 4).",
    "Jan 5, 2025 at 8:15 pm, ibuprofen 1,200 mg, follow up 02/03/25 (FILE: a.pdf, p. 3). Call 602-555-0100.",
    "L5-S1 protrusion, C67 narrowing, 67 y ear old, temperature 98.60, vitals 68,21.",
    "Negative for redness, swelling, and itching. No fever, but neck stiffness.",
    "Denies:\nchest pain, shortness of breath or nausea. Lumbar spine: no tenderness.",
    "No fever, chills, or neck stiffness. Strain of muscle of neck without fracture, initial encounter.",
    "The patient is alert and oriented, no acute distress, without numbness in the hands",
    "Pulse 88 beats per minute. Respiratory rate 18 breaths per minute. Pain three days.",
    "Low suspicion for fracture. Tendernes over the trapezius at C5x7; not limited to the neck.",
]


@pytest.mark.parametrize("text", TEXTS)
def test_numbers_sentences_and_negations_read_the_same(text: str) -> None:
    assert NUM.number_keys(text) == OR.number_keys(text, v1=True)
    assert NN.sentences(text) == OR.sentences(text)
    assert [NN.parts(s) for s in NN.sentences(text)] == [OR.parts(s, v1=True) for s in OR.sentences(text)]
    assert NN.content(text) == ON.content(text) and NN.key(text) == ON.key(text)
    assert NN.carried(NN.sentences(text)) == ON.carried(OR.sentences(text))
    for objs in [("fever",), ("redness", "itching"), ("tenderness", "lumbar"), ("numbness", "hand"), ("chest",)]:
        assert NN.negated_in(objs, text) == OR.negated_in(objs, text, v1=True), objs


def _rows(mod: Any, specs: list[tuple]) -> list[Any]:
    return [mod.Row(*s[:4], s[4] if len(s) > 4 else (), **(s[5] if len(s) > 5 else {})) for s in specs]


A, B, C = ("f1", "a.pdf", 1), ("f2", "b.pdf", 4), ("f1", "a.pdf", 2)
ROW_SPECS = [
    ("r1", "impression", "cervical strain", False, (A,)),
    ("r2", "history", "Final diagnosis: cervical strain", False, (B,)),
    ("r3", "vital", "Triage vitals: BP 124/88 sitting", False, (A,)),
    ("r4", "vital", "BP 124/88", False, (B,)),
    ("r5", "vital", "BP 130/90", False, (C,)),
    ("r6", "medication", "ibuprofen 400 mg by mouth", False, (A,), {"concept": "ibuprofen", "value": "400 mg"}),
    ("r7", "medication", "ibuprofen 400 mg", False, (B,), {"concept": "ibuprofen", "value": "400 mg"}),
    ("r8", "exam", "loss of consciousness", True, (A,)),
    ("r9", "exam", "loss of consciousness", False, (B,)),
    ("r10", "complaint", "pain", False, (C,)),
    ("r11", "complaint", "neck pain radiating to the left shoulder", False, (C,)),
    ("r12", "exam", "tenderness of the lumbar spine", False, (A,), {"site": "lumbar spine"}),
    ("r13", "exam", "no tenderness of the lumbar spine", True, (B,), {"site": "lumbar spine"}),
    ("r14", "plan", "follow up in three days", False, (C,)),
    ("r15", "plan", "follow up in 3 days", False, (A,), {"when": "3 days"}),
]
ENTRIES = [
    "Cervical strain. BP 124/88 and later 130/90. Ibuprofen 400 mg by mouth was given.",
    "No loss of consciousness. Neck pain radiating to the left shoulder. Follow up in three days.",
    "Lumbar spine: no tenderness. Pain was reported. BP 142/90 at 14:05.",
    "There was tenderness of the lumbar spine.\n\nCervical strain was diagnosed. Cervical strain was diagnosed again.",
]


def test_the_merge_keeps_the_same_rows_in_the_same_order() -> None:
    old, old_stats = FM.merge(_rows(FM, ROW_SPECS))
    new, new_stats = NR.merge(_rows(NR, ROW_SPECS))
    assert [astuple(r) for r in new] == [astuple(r) for r in old] and new_stats == old_stats
    assert len(new) < len(ROW_SPECS), "the fixture merges something"


@pytest.mark.parametrize("entry", ENTRIES)
def test_the_checks_give_the_same_verdicts(entry: str) -> None:
    old, new = _rows(FM, ROW_SPECS), _rows(NR, ROW_SPECS)
    paras = [p for p in entry.split("\n\n") if p]
    assert [NC.verdict(r, paras, new) for r in new] == [FC.verdict(r, paras, old) for r in old]
    assert [r.id for r in NC.missing_rows(new, entry)] == [r.id for r in FC.missing_rows(old, entry)]
    assert NC.stray_numbers(new, entry, [DATE]) == FC.stray_numbers(old, entry, [DATE])
    assert NC.repeats(entry) == FC.repeats(entry) and NC.words(entry) == FC.words(entry)
    assert NC.ceiling(new) == FC.ceiling(old)
    np = [NW.Para(HEAD, p, ["r1"]) for p in paras]
    op = [FW.Para(HEAD, p, ["r1"]) for p in paras]
    assert NW.restated(new, np) == FW.restated(old, op)


# ---- the whole path, as the old stage runs it and as a kind's steps call it --------------------------------
def cfg() -> FirmConfig:
    return FirmConfig(Path("firm.yaml"), {
        "format": {"subsections": MENU},
        "models": {"tiers": {"composition": "model-c", "judgment": "model-j"}},
        "chronology": {"visits": "visit_first"},
        "levers": {},
    })  # fmt: skip


def packet(vid: str, files: dict[str, list[int]]) -> str:
    body = [f"[visit {vid} | date of service {DATE} | {FAC} | every print of this one visit follows]"]
    for n, (name, pages) in enumerate(files.items(), 1):
        body.append(f"=== FILE: {name} (fileId f{n}) ===")
        body += [f"[p.{p}]\nTenderness over the trapezius was noted on page {p}." for p in pages]
    return "\n".join(body) + "\n"


def row(fact: str, file: str, p: int, cat: str = "exam", neg: bool = False, **key: str) -> dict[str, Any]:
    return {"cat": cat, "fact": fact, "neg": neg, "file": file, "p": p, **key}


def each(req: dict[str, Any]) -> list[dict[str, Any]]:
    """Every row in a paragraph of its own, as written; a negative row as a negative."""
    out = []
    for r in req["rows"]:
        text = f"no {r['fact']}" if r["neg"] else r["fact"]
        out.append({"heading": HEAD, "text": f"{text[:1].upper()}{text[1:]}.", "rows": [r["id"]]})
    return out


class Client:
    """The runs, scripted: a facts run answered from `rows` by the chunk's first file, a gap run from `gaps`, a
    write by `writer(request)`. Every request is recorded."""

    def __init__(self, rows: dict[str, list[dict[str, Any]]], writer: Callable[[dict[str, Any]], list[dict]],
                 gaps: dict[str, list[dict[str, Any]]] | None = None):  # fmt: skip
        self.rows, self.writer, self.gap_rows = rows, writer, gaps or {}
        self.extracts: list[str] = []
        self.gaps: list[str] = []
        self.writes: list[dict[str, Any]] = []

    def answer(self, kind: str, text: str) -> dict[str, Any]:
        m = re.search(r"=== FILE: (.+?) \(", text)
        key = m.group(1) if m else ""
        if kind == "facts":
            self.extracts.append(text)
            return {"rows": [r for r in self.rows.get(key, []) if f"[p.{r['p']}]" in text], "codes": ["S13.4XXA"]}
        if kind == "gap":
            self.gaps.append(text)
            return {"rows": [r for r in self.gap_rows.get(key, []) if f"[p.{r['p']}]" in text]}
        req = json.loads(text)
        self.writes.append(req)
        return {"paragraphs": self.writer(req)}

    def call(self, stage: str, *, system: str, messages: list[dict[str, Any]], **_kw: Any) -> NS:
        text = messages[0]["content"]
        kind = "facts" if system.startswith(EXTRACT_SYS) else "gap" if system.startswith(GAP_SYS) else "write"
        reply = json.dumps(self.answer(kind, text))
        return NS(text=reply, stop_reason="end_turn", usage=NS(input_tokens=len(text) // 4, output_tokens=50))


def old_route(tmp_path: Path, files: list[dict[str, list[int]]], client: Client) -> str:
    d = tmp_path / "slug" / "runs" / "u1"
    (d / "visit-packets").mkdir(parents=True)
    packets = []
    for i, f in enumerate(files, 1):
        (d / "visit-packets" / f"{i:03d}.txt").write_text(packet("v001", f), encoding="utf-8")
        packets.append({"i": i, "kind": "visit", "vid": "v001", "part": i, "parts": len(files),
                        "file": f"visit-packets/{i:03d}.txt", "chars": 900})  # fmt: skip
    visits = [{"vid": "v001", "date": ISO, "facility": FAC}]
    (d / "visits.json").write_text(json.dumps({"packets": packets, "visits": visits}), encoding="utf-8")
    (d / "form.json").write_text(json.dumps({"visits": "visit_first", "visit_writer": "fact_list"}), encoding="utf-8")
    sr = NS(doorway=client, cfg=cfg(), slug_dir=tmp_path / "slug", unit=NS(unit="u1"), log=lambda _m: None)
    assert CF.run(sr, d, packets) == 0  # type: ignore[arg-type]
    return CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0]


def new_route(files: list[dict[str, list[int]]], client: Client) -> tuple[str, NF.Written]:
    found = []
    for i, f in enumerate(files, 1):
        text = packet("v001", f)
        chunks = []
        for k, ch in enumerate(RD.chunks(text), 1):
            facts = RD.valid(client.answer("facts", ch))
            assert facts is not None
            if NV.again(facts, ch):
                facts = RD.valid(client.answer("facts", ch + NV.AGAIN_NOTE))
            gap = RD.valid(client.answer("gap", NV.gap_input(ch, facts, k)))
            chunks.append(NV.Chunk(ch, facts, gap))
        found.append(NV.packet_rows(text, chunks, f"p{i}"))
    rows, _ = NV.visit_rows(found)

    def ask(user: str, parse: Any, _key: str) -> Any:
        return parse(client.answer("write", user), 0)

    w = NF.write_rows(ask, rows, HD, "v001", NC.WORDS_PER_ROW, [DATE, ISO])
    return NW.entry(DATE, FAC, w.paras, {r.id: r for r in rows}), w


def _repair_misses_r2(req: dict[str, Any]) -> list[dict[str, Any]]:
    return each(req) if req["task"] == "repair" else each(req)[:1]


def _long_then_short(req: dict[str, Any]) -> list[dict[str, Any]]:
    got = each(req)
    if req["task"] == "write":
        got[0]["text"] += " " + " ".join(["Neck"] * 60) + "."
        return got
    return got[:1]


SPREAD = {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 15),
                    row("cervical strain", "a.pdf", 28, "impression")]}  # fmt: skip
DOSE = {"concept": "ibuprofen", "status": "given", "value": "400 mg"}
CASES = {
    "one fact in two packets": (
        {"a.pdf": [row("cervical strain", "a.pdf", 1, "impression"), row("BP 124/88", "a.pdf", 1, "vital")],
         "b.pdf": [row("Final diagnosis: cervical strain", "b.pdf", 4, "history")]},
        [{"a.pdf": [1]}, {"b.pdf": [4]}], each, None),
    "numbers and a negative stay apart": (
        {"a.pdf": [row("pain 7/10", "a.pdf", 1, "complaint"), row("loss of consciousness", "a.pdf", 1)],
         "b.pdf": [row("pain 6/10", "b.pdf", 2, "complaint"), row("loss of consciousness", "b.pdf", 2, neg=True)]},
        [{"a.pdf": [1]}, {"b.pdf": [2]}], each, None),
    "a dose keyed in two packets": (
        {"a.pdf": [row("ibuprofen 400 mg by mouth", "a.pdf", 1, "medication", **DOSE)],
         "b.pdf": [row("ibuprofen 400 mg", "b.pdf", 2, "medication", **DOSE)]},
        [{"a.pdf": [1]}, {"b.pdf": [2]}], each, None),
    "thirty pages in three chunks": (SPREAD, [{"a.pdf": list(range(1, 31))}], each, None),
    "gap rows appended and merged": (
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, [{"a.pdf": [1, 2]}], each,
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("paraspinal tenderness", "a.pdf", 2)]}),
    "a row off its chunk's pages": (
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("deltoid spasm", "a.pdf", 40)]},
        [{"a.pdf": [1, 2]}], each, None),
    "a repair that adds the missing row": (
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]},
        [{"a.pdf": [1]}], _repair_misses_r2, None),
    "a row the repair still misses": (
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 3)]},
        [{"a.pdf": [1, 3]}], lambda req: each(req)[:1], None),
    "a long answer shortened, a dropped row appended": (
        {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]},
        [{"a.pdf": [1]}], _long_then_short, None),
}  # fmt: skip


@pytest.mark.parametrize("name", list(CASES))
def test_the_whole_path_asks_the_same_and_writes_the_same_entry(tmp_path: Path, name: str) -> None:
    rows, files, writer, gaps = CASES[name]
    old_c, new_c = Client(rows, writer, gaps), Client(rows, writer, gaps)
    old = old_route(tmp_path, files, old_c)
    new, _ = new_route(files, new_c)
    assert sorted(new_c.extracts) == sorted(old_c.extracts), "the same pages to each facts run"
    assert sorted(new_c.gaps) == sorted(old_c.gaps), "the same pages and listed rows to each gap run"
    assert new_c.writes == old_c.writes, "the same write, repair and shorten requests"
    assert new == old, (new, old)


def test_a_large_visit_is_written_in_the_same_disjoint_requests(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(FW, "SPLIT_AT", 2)
    monkeypatch.setattr(NW, "SPLIT_AT", 2)
    rows = {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1),
                      row("cervical strain", "a.pdf", 1, "impression"), row("ice and rest", "a.pdf", 1, "plan")]}  # fmt: skip
    old_c, new_c = Client(rows, each), Client(rows, each)
    old = old_route(tmp_path, [{"a.pdf": [1]}], old_c)
    new, w = new_route([{"a.pdf": [1]}], new_c)
    assert len(old_c.writes) == 4 and new_c.writes == old_c.writes and w.groups == 4
    assert new == old


def test_the_one_difference_is_the_decided_one(tmp_path: Path) -> None:
    """A stray number the repair keeps: the old copy keeps its sentence (and holds the job later); the new one
    removes it and appends the row plainly."""

    def writer(_req: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"heading": HEAD, "text": "Neck pain for three days.", "rows": ["R1"]}]

    rows = {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}
    old_c, new_c = Client(rows, writer), Client(rows, writer)
    old = old_route(tmp_path, [{"a.pdf": [1]}], old_c)
    new, w = new_route([{"a.pdf": [1]}], new_c)
    assert new_c.writes == old_c.writes and [q["task"] for q in new_c.writes] == ["write", "repair"]
    assert "Neck pain for three days." in old
    assert "three days" not in new and "Neck pain. (FILE: a.pdf, p. 1)" in new, new
    assert w.stray_removed == ["3"] and w.appended == ["R1"] and w.stray == []


WRITE_RULE = (
    "with the Write tool, at exactly that full path (never through Bash: cat, echo, tee or a redirect is refused)"
)
#: (old prompt, new brief, [(the new brief's words, the old prompt's words)]): only the run model's lines differ.
BRIEFS = [
    ("visit-extract-system", "facts", [
        ("Read inputs/pages.txt. It opens with `[visit ...]`", "The request opens with `[visit ...]`"),
        ("Another run may hold other pages of the same visit; code joins the lists of every run of the visit and "
         "keeps each fact once. Give each fact ONCE across these pages:",
         "Another request may hold other pages of the same visit; code joins the lists of every request of the "
         "visit and keeps each fact once. Give each fact ONCE across this request:"),
        (f"OUTPUT: write one file, {{out_dir}}/rows.json, and nothing else, {WRITE_RULE}. It holds ONE JSON "
         "object, no code fence. No em dashes in your own words.",
         "OUTPUT: ONE JSON object, nothing else, no code fence. No em dashes in your own words."),
    ]),
    ("visit-gap-system", "gap", [
        ("inputs/pages.txt holds the pages, then, after the line", "The request holds the pages, then, after the line"),
    ]),
    ("visit-write-system", "write_visit", [
        ("Read inputs/request.json, which holds:", "You receive JSON:"),
        (f"OUTPUT: write one file, {{out_dir}}/write.json, and nothing else, {WRITE_RULE}. It holds ONE JSON "
         "object, no code fence, no preamble:", "OUTPUT: ONE JSON object, nothing else, no code fence, no preamble:"),
    ]),
    ("visit-check-repair-system", "repair", [
        ("Read inputs/request.json, which holds four lists, and sometimes a `shorten` object:",
         "You receive JSON with four lists, and sometimes a `shorten` object:"),
        (f"Output: write one file, {{out_dir}}/repair.json, and nothing else, {WRITE_RULE}. It holds JSON only, "
         "no commentary, no code fence:", "Output: return JSON only, no commentary, no code fence:"),
    ]),
]  # fmt: skip


@pytest.mark.parametrize(("old", "new", "pairs"), BRIEFS, ids=[b[1] for b in BRIEFS])
def test_the_briefs_keep_the_old_prompts_words(
    old: str, new: str, pairs: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobs.medchron import prompts
    from packs.law_ca.chronology import common

    monkeypatch.setattr(common, "BRIEFS", "v4")
    text = common.brief(new, "v4")
    for mine, theirs in pairs:
        assert text.count(mine) == 1, mine
        text = text.replace(mine, theirs)
    assert text == prompts.raw(old)


def test_the_old_heading_reader_never_matched_a_heading_spelled_with_and() -> None:
    """The new copy differs here on purpose (``write.Headings``)."""
    from jobs.stages.merge_falsify import Headings

    assert Headings(("Assessment and Plan",)).canon_heading("Assessment and Plan") is None
    assert NW.Headings(("Assessment and Plan",)).canon_heading("Assessment and Plan") == "Assessment and Plan"


# ---- the page check that ran after the write --------------------------------------------------------------
EX = 7
PAGE_TEXT = {
    (EX, 1): "Emergency Department note 03/04/2025.\nChief Complaint: neck pain after a collision.\n"
    "Vital signs: BP 132/84, HR 88, RR 16, SpO2 98%.\nPatient denies loss of consciousness, headache or\nnausea.\n",
    (EX, 2): "Physical Exam:\nNeck: no swelling, no deformity; paraspinal tenderness at C6-7.\n"
    "Assessment: cervical strain. Cyclobenzaprine 10 mg by mouth given at 9:40 PM.\nPain 6 /10.\n",
    (EX, 3): "Discharge: ibuprofen 600 mg every 6 hours. Follow up in 2 weeks. Temp 98.6 F.\n",
}
HEAD_LINES = "03/04/2025\nNorthgate Medical Center | Emergency"
GOOD = "Neck pain after a collision; BP 132/84, HR 88."


def _cite(*pages: int) -> str:
    return f"(Exhibit {EX} - p. {', '.join(map(str, pages))})"


PAGE_CASES = {
    "a faithful entry asks nothing": [
        f"Neck pain after a collision; BP 132/84, HR 88. Denies loss of consciousness. {_cite(1)}",
        f"Paraspinal tenderness at C6-7, no swelling. Cervical strain; cyclobenzaprine 10 mg given. {_cite(2)}",
    ],
    "a value on another kept page is widened by code": [
        f"Neck pain after a collision; BP 132/84. Ibuprofen 600 mg every 6 hours. {_cite(1)}",
    ],
    "a number on no page is repaired": [f"Neck pain; BP 132/84 and HR 92. {_cite(1)}"],
    "a citation of no page of the visit is repaired": [f"Cervical strain. {_cite(9)}"],
    "a negation and a finding are reported, never asked": [
        f"No neck pain. Loss of consciousness was reported. {_cite(1)}",
    ],
    "an uncited paragraph is repaired": ["Cervical strain was diagnosed."],
}


def _old_entry(paras: list[str]) -> Any:
    from jobs.stages import visit_check as VC

    return VC.Entry([HEAD_LINES, *paras], "merged.md")


def _replier(fixed: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A scripted repair: the first paragraph rewritten as `fixed` on page 1, the rest dropped."""

    def answer(req: dict[str, Any]) -> dict[str, Any]:
        ids = [p["id"] for p in req["paragraphs"]]
        return {"replace": [{"id": ids[0], "t": fixed, "pages": [f"E{EX}-p1"]}], "add": [], "drop": ids[1:]}

    return answer


def _page_runs(paras: list[str], words: int = 0, fixed: str = GOOD) -> tuple[tuple[list[str], Any, list[str]], ...]:
    from jobs.stages import visit_check as VC
    from packs.law_ca.chronology.pagecheck import check as PC, entry as PE

    out = []
    for mod, entry, pages_cls in ((VC, _old_entry(paras), VC.VisitPages),
                                  (PC, PE.Entry([HEAD_LINES, *paras], "merged.md"), PE.VisitPages)):  # fmt: skip
        v = pages_cls("v001", "2025-03-04", "Northgate Medical Center", dict(PAGE_TEXT), words=words)
        seen: list[str] = []
        answer = _replier(fixed)

        def ask(user: str, validate: Any, _key: str, seen: list[str] = seen, answer: Any = answer) -> Any:
            seen.append(user)
            return validate(answer(json.loads(user)), 0)

        r = mod.run_visit(entry, v, {"a.pdf": EX}, ask, "v001")
        out.append((seen, r, entry.blocks))
    return tuple(out)


def _result(r: Any) -> dict[str, Any]:
    keep = ("problems", "missed", "widened", "repaired", "accepted", "rejected", "words", "long", "dropped",
            "removed", "unsent")  # fmt: skip
    return {k: getattr(r, k) for k in keep}


@pytest.mark.parametrize("name", list(PAGE_CASES))
def test_the_page_check_asks_the_same_and_leaves_the_same_entry(name: str) -> None:
    (old_seen, old_r, old_blocks), (new_seen, new_r, new_blocks) = _page_runs(PAGE_CASES[name])
    assert new_seen == old_seen and new_blocks == old_blocks and _result(new_r) == _result(old_r), name


def test_the_page_cases_cover_a_widening_a_repair_and_a_report() -> None:
    runs = {n: _page_runs(p)[1] for n, p in PAGE_CASES.items()}
    assert not runs["a faithful entry asks nothing"][0] and not runs["a faithful entry asks nothing"][1].problems
    assert runs["a value on another kept page is widened by code"][1].widened == 1
    assert runs["a number on no page is repaired"][1].repaired and runs["a number on no page is repaired"][1].accepted
    reported = runs["a negation and a finding are reported, never asked"]
    assert not reported[0] and {p["kind"] for p in reported[1].problems} >= {"negation", "finding"}


def test_a_long_entry_is_shortened_the_same_way() -> None:
    paras = [f"Neck pain after a collision; BP 132/84, HR 88. {_cite(1)}",
             f"Neck pain after a collision; BP 132/84, HR 88. {_cite(1)}"]  # fmt: skip
    (old_seen, old_r, old_blocks), (new_seen, new_r, new_blocks) = _page_runs(paras, words=5)
    assert old_seen and "shorten" in json.loads(old_seen[0]) and old_r.dropped == 1
    assert new_seen == old_seen and new_blocks == old_blocks and _result(new_r) == _result(old_r)


def test_a_repair_that_is_still_wrong_or_loses_a_value_changes_nothing() -> None:
    wrong = _page_runs(PAGE_CASES["a number on no page is repaired"], fixed="Neck pain; BP 132/84 and HR 94.")
    assert wrong[0][1].rejected == 1 and wrong[0][2] == wrong[1][2] and _result(wrong[0][1]) == _result(wrong[1][1])
    paras = [f"Neck pain after a collision; BP 132/84, HR 88. {_cite(1)}",
             f"Neck pain after a collision; BP 132/84, HR 88. {_cite(1)}"]  # fmt: skip
    lost = _page_runs(paras, words=5, fixed="Neck pain after a collision.")
    assert lost[0][1].rejected >= 1 and "HR 88" in lost[0][2][1], "a shortening that loses a value is refused"
    assert lost[1][2] == lost[0][2] and _result(lost[1][1]) == _result(lost[0][1])


def test_a_request_too_large_to_send_leaves_the_entry_as_code_checked_it() -> None:
    from jobs.request_size import RequestTooLarge as OldTooLarge
    from jobs.stages import visit_check as VC
    from packs.law_ca.chronology.pagecheck import check as PC, entry as PE

    paras = PAGE_CASES["a number on no page is repaired"]
    got = []
    for mod, entry, pages_cls, exc in ((VC, _old_entry(paras), VC.VisitPages, OldTooLarge(stage="s", model="m", custom_id=None, measured=1, limit=0, max_tokens=0)),
                                       (PC, PE.Entry([HEAD_LINES, *paras], "m"), PE.VisitPages, PC.RequestTooLarge())):  # fmt: skip
        v = pages_cls("v001", "2025-03-04", "Northgate Medical Center", dict(PAGE_TEXT))

        def ask(_u: str, _v: Any, _k: str, exc: Exception = exc) -> Any:
            raise exc

        r = mod.run_visit(entry, v, {"a.pdf": EX}, ask, "v001")
        got.append((_result(r), entry.blocks))
    assert got[0] == got[1] and got[1][0]["unsent"] is True


#: Dates in every spelling the old reader read. The pack's one date reader (``chronology.values``, the cut's)
#: differs from the old one on five shapes by decision (a dotted date, the first of a range, a two-digit year
#: above 40, a year before 1900, an impossible date); none of them is here.
DATED = TEXTS + ["14-Jan-2026, 04Mar2025, 3/ 4/ 2025, 14-Jun-202502:15 PM, 4th March 2025, 1/5/25, 31 Dec 2024."]


@pytest.mark.parametrize("text", DATED + list(PAGE_TEXT.values()))
def test_the_page_readings_are_the_same(text: str) -> None:
    from jobs.medchron.visits.signals import date_spans
    from packs.law_ca.chronology.pagecheck import reading as PRD
    from packs.law_ca.chronology.values import date_spans as new_spans

    assert new_spans(text) == date_spans(text)
    from jobs.stages import visit_check_negation as OLDN
    from packs.law_ca.chronology.facts import negation as NEWN
    from packs.law_ca.chronology.pagecheck import rules as PR

    assert PRD.number_keys(text) == OR.number_keys(text) and PRD.key_pool(text) == OR.key_pool(text)
    assert PRD.values(text) == OR.values(text) and NUM.cites_of(text, {"a.pdf": 7}) == OR.cites_of(text, {"a.pdf": 7})
    assert [NN.parts(s, page=True) for s in NN.sentences(text)] == [OR.parts(s) for s in OR.sentences(text)]
    for objs in [("fever",), ("redness", "itching"), ("tenderness", "lumbar"), ("numbness", "hand"), ("chest",)]:
        assert NN.negated_in(objs, text, page=True) == OR.negated_in(objs, text), objs
    assert [NEWN.objects(s) for s in NN.sentences(text)] == [OLDN.objects(s) for s in OR.sentences(text)]
    assert PR.items_of(text, regions=True) == OR.items_of(text, regions=True)
    assert PR.clinical_negations(text) == OR.clinical_negations(text)
    entry = "Neck pain; BP 132/84, HR 88. No headache. Cyclobenzaprine 10 mg."
    assert PR.misses(entry, [text]) == OR.misses(entry, [text])
    pages = {(EX, 1): text}
    paras = [f"{entry} {_cite(1)}", "Uncited."]
    assert PR.fabrication(paras, pages, {"a.pdf": EX}) == OR.fabrication(paras, pages, {"a.pdf": EX})


def test_the_chunk_and_reply_readers_agree() -> None:
    text = packet("v001", {"a.pdf": list(range(1, 15)), "b.pdf": [3, 4]})
    assert RD.chunks(text) == FK.chunks(text) and RD.chunks(text, 0) == FK.chunks(text, 0)
    reply = {"rows": [row("neck pain", "a.pdf", 1, "complaint", concept=" Neck Pain ", side="upper"),
                      row("BP 124/88", "b.pdf", 3, "vitals"), row("x", "c.pdf", 1), {"cat": "nope"}, "junk"],
             "codes": ["S13.4XXA", 7], "left_out": [{"class": "consent", "file": "a.pdf", "p": [2]}]}  # fmt: skip
    assert RD.valid(reply) == FR.valid(reply) and RD.valid([1]) == FR.valid([1]) and RD.valid({}) is None
    new, bad = RD.rows_of(reply, text, "p1")
    old, obad = FR.rows_of(reply, text, "p1")
    assert [astuple(r) for r in new] == [astuple(r) for r in old] and bad == obad == 3
    assert RD.on_pages(reply["rows"], text) == FR.on_pages(reply["rows"], text)
    assert RD.headers(text) == FR.headers(text) and RD.pages(text) == FR.pages(text)
    assert RD.codes([reply]) == FR.codes([reply])
    assert RD.gap_request(text, new) == FK.gap_request(text, old)
    assert NV.AGAIN_NOTE == CF.RETRY_NOTE
