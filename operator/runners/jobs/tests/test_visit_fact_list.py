"""The fact-list writer's path (``stages/compose_facts``) at $0, with a scripted client.

Each packet's extract is scripted as rows; the write is scripted as a function
of the request, so each test states what the model "answers". What it proves:
rows of one fact printed in two packets reach the write as one row, rows
whose numbers or negation differ stay two, no word of a row is changed by
code (a garbled one reaches the write as printed); a missing row and a stray
number each go to one repair; an answer over its ceiling is asked once to be
shorter; a large visit is written in requests over disjoint rows; a resume
pays nothing; the map files are the shape assemble reads.

Every name, word and number here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any, Callable

import pytest

from jobs.medchron.config import FirmConfig
from jobs.medchron.visits import fact_write as FW
from jobs.stages import compose_facts as CF, compose_visits as CV

HEAD = "History of Present Illness"
MENU = [HEAD, "Physical Examination", "Assessment and Plan"]
DATE, ISO, FAC = "03/04/2025", "2025-03-04", "Northgate Clinic"
EXTRACT_SYS = "You read one part of the record of ONE medical visit"


def cfg() -> FirmConfig:
    return FirmConfig(Path("firm.yaml"), {
        "format": {"subsections": MENU},
        "models": {"tiers": {"composition": "model-c", "judgment": "model-j"}},
        "chronology": {"visits": "visit_first"},
        "levers": {},
    })  # fmt: skip


def packet(vid: str, files: dict[str, list[int]], part: int = 1, parts: int = 1) -> str:
    head = f"[visit {vid} | date of service {DATE} | {FAC} | every print of this one visit follows"
    head += f"; part {part} of {parts}]" if parts > 1 else "]"
    body = [head]
    for n, (name, pages) in enumerate(files.items(), 1):
        body.append(f"=== FILE: {name} (fileId f{n}) ===")
        body += [f"[p.{p}]\nThe tendernes was noted. Tenderness over the trapezius. Tenderness again. Tenderness"
                 for p in pages]  # fmt: skip
    return "\n".join(body) + "\n"


class Client:
    """The doorway: an extract answered from `rows` by packet text, a write by `writer(request)`."""

    def __init__(self, rows: dict[str, list[dict[str, Any]]], writer: Callable[[dict[str, Any]], list[dict]]):
        self.rows, self.writer = rows, writer
        self.extracts: list[str] = []
        self.writes: list[dict[str, Any]] = []

    def call(self, stage: str, *, system: str, messages: list[dict[str, Any]], **_kw: Any) -> NS:
        text = messages[0]["content"]
        if system.startswith(EXTRACT_SYS):
            self.extracts.append(text)
            key = re.search(r"=== FILE: (.+?) \(", text).group(1)  # type: ignore[union-attr]
            reply = json.dumps({"rows": self.rows[key], "codes": ["S13.4XXA"]})
        else:
            req = json.loads(text)
            self.writes.append(req)
            reply = json.dumps({"paragraphs": self.writer(req)})
        return NS(text=reply, stop_reason="end_turn", usage=NS(input_tokens=len(text) // 4, output_tokens=50))


def each(req: dict[str, Any]) -> list[dict[str, Any]]:
    """Every row in a paragraph of its own, as written."""
    return [{"heading": HEAD, "text": f"{r['fact'][:1].upper()}{r['fact'][1:]}.", "rows": [r["id"]]}
            for r in req["rows"]]  # fmt: skip


def row(fact: str, file: str, p: int, cat: str = "exam", neg: bool = False) -> dict[str, Any]:
    return {"cat": cat, "fact": fact, "neg": neg, "file": file, "p": p}


def unit(tmp_path: Path, packets: list[tuple[str, dict[str, list[int]]]], client: Client) -> tuple[NS, Path]:
    d = tmp_path / "slug" / "runs" / "u1"
    (d / "visit-packets").mkdir(parents=True)
    rows = []
    for i, (vid, files) in enumerate(packets, 1):
        mine = [p for p in packets if p[0] == vid]
        part = sum(1 for p in packets[:i] if p[0] == vid)
        (d / "visit-packets" / f"{i:03d}.txt").write_text(packet(vid, files, part, len(mine)), encoding="utf-8")
        rows.append({"i": i, "kind": "visit", "vid": vid, "part": part, "parts": len(mine),
                     "file": f"visit-packets/{i:03d}.txt", "chars": 900})  # fmt: skip
    visits = [{"vid": v, "date": ISO, "facility": FAC} for v in dict.fromkeys(p[0] for p in packets)]
    (d / "visits.json").write_text(json.dumps({"packets": rows, "visits": visits}), encoding="utf-8")
    (d / "form.json").write_text(json.dumps({"visits": "visit_first", "visit_writer": "fact_list"}), encoding="utf-8")
    log: list[str] = []
    sr = NS(doorway=client, cfg=cfg(), slug_dir=tmp_path / "slug", unit=NS(unit="u1"), log=log.append)
    return sr, d


def run(sr: NS, d: Path) -> int:
    rows = json.loads((d / "visits.json").read_text(encoding="utf-8"))["packets"]
    return CF.run(sr, d, rows)  # type: ignore[arg-type]


def facts_of(req: dict[str, Any]) -> list[str]:
    return [r["fact"] for r in req["rows"]]


def test_one_fact_in_two_packets_and_two_categories_reaches_the_write_once(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("cervical strain", "a.pdf", 1, "impression"), row("BP 124/88", "a.pdf", 1, "vital")],
                "b.pdf": [row("Final diagnosis: cervical strain", "b.pdf", 4, "history")]}, each)  # fmt: skip
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v001", {"b.pdf": [4]})], c)
    assert run(sr, d) == 0, sr
    assert len(c.extracts) == 2 and not any("entry written so far" in t for t in c.extracts), "each part on its own"
    assert len(c.writes) == 1 and facts_of(c.writes[0]) == ["cervical strain", "BP 124/88"]
    rec = CF.read(d, "v001")
    assert rec and rec["rows_extracted"] == 3 and rec["rows_after_merge"] == 2
    assert rec["rows"][0]["cites"] == [["f1", "a.pdf", 1], ["f1", "b.pdf", 4]], "the second print's page kept"
    first = (d / "map-01.md").read_text(encoding="utf-8")
    assert CV.entries_of(first) and CV.counts(d, json.loads((d / "visits.json").read_text())["packets"]) == []
    assert "(FILE: a.pdf, p. 1) (FILE: b.pdf, p. 4)" in first and f"{ISO} | {FAC} | S13.4XXA | a.pdf" in first
    assert "none in this chunk" in (d / "map-02.md").read_text(encoding="utf-8").split("## INDEX")[0]
    assert "=== FILE: b.pdf (fileId f1) === | entries: 1" in (d / "map-02.md").read_text(encoding="utf-8")


def test_different_numbers_and_a_negative_stay_separate_rows(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("pain 7/10", "a.pdf", 1, "complaint"), row("loss of consciousness", "a.pdf", 1)],
                "b.pdf": [row("pain 6/10", "b.pdf", 2, "complaint"),
                          row("loss of consciousness", "b.pdf", 2, neg=True)]}, each)  # fmt: skip
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v001", {"b.pdf": [2]})], c)
    assert run(sr, d) == 0
    assert sorted(facts_of(c.writes[0])) == sorted(["pain 7/10", "loss of consciousness", "pain 6/10",
                                                   "loss of consciousness"])  # fmt: skip
    assert [r["neg"] for r in c.writes[0]["rows"]].count(True) == 1


def test_no_word_of_a_row_is_mended_by_code(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("tendernes over the trapezius at C5x7", "a.pdf", 1)]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert facts_of(c.writes[0]) == ["tendernes over the trapezius at C5x7"]


def test_a_missing_row_goes_to_one_repair_and_comes_back(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        got = each(req)
        return got if req["task"] == "repair" else got[:1]

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "repair"] and c.writes[1]["missing"] == ["R2"]
    rec = CF.read(d, "v001")
    assert rec and rec["repaired"] == 1 and rec["missing_after_repair"] == [] and CF.held_numbers(d, "v001") == []


def test_a_stray_duration_in_words_is_caught_and_held_when_the_repair_keeps_it(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"heading": HEAD, "text": "Neck pain for three days.", "rows": ["R1"]}]

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert c.writes[1]["task"] == "repair" and c.writes[1]["stray"]
    held = CF.held_numbers(d, "v001")
    assert held and held[0]["kind"] == "number"


def test_an_answer_over_its_ceiling_is_asked_once_to_be_shorter(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        got = each(req)
        if req["task"] == "write":
            got[0]["text"] += " " + " ".join(["Neck"] * 40) + "."
        return got

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "shorten"] and c.writes[1]["paragraphs"]
    rec = CF.read(d, "v001")
    assert rec and rec["shortened"] == 1 and rec["over_ceiling"] == 0 and rec["words"] <= rec["ceiling"] * FW.OVER


def test_a_large_visit_is_written_in_requests_over_disjoint_rows(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(FW, "SPLIT_AT", 2)
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1),
                          row("cervical strain", "a.pdf", 1, "impression"), row("ice and rest", "a.pdf", 1, "plan")]},
               each)  # fmt: skip
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    ids = [[r["id"] for r in w["rows"]] for w in c.writes]
    assert len(ids) == 4 and sum(len(x) for x in ids) == 4 and len({i for x in ids for i in x}) == 4
    text = (d / "map-01.md").read_text(encoding="utf-8")
    assert CV.entries_of(text)[0].index("Neck pain") < CV.entries_of(text)[0].index("Ice and rest")


def test_a_resume_pays_nothing(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    first = (d / "map-01.md").read_text(encoding="utf-8")
    calls = len(c.extracts) + len(c.writes)
    usage = (d / "usage.jsonl").read_text(encoding="utf-8").splitlines()
    assert {json.loads(u)["chunk"] for u in usage} == {"1", "1.write"}
    assert run(sr, d) == 0
    assert len(c.extracts) + len(c.writes) == calls, "every answer read from visit_answers/"
    assert (d / "map-01.md").read_text(encoding="utf-8") == first


def test_a_packet_with_nothing_medical_lists_no_rows(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v001", {"b.pdf": [3]})], c)
    assert run(sr, d) == 0
    assert "| nothing extractable: no medical fact of this visit" in (d / "map-02.md").read_text(encoding="utf-8")


def test_an_extract_that_never_validates_fails_resumable(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    c.rows = {"a.pdf": "not rows"}  # type: ignore[dict-item]
    assert run(sr, d) == 75
    assert len(c.extracts) == 2 and not (d / "map-01.md").exists()


@pytest.mark.parametrize("writer, form", [("fact_list", "fact_list"), ("prose", "prose")])
def test_the_writer_is_recorded_at_the_first_map_and_kept(tmp_path: Path, writer: str, form: str) -> None:
    from jobs.medchron import form as FORM

    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], Client({}, each))
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    sr.cfg = FirmConfig(Path("f"), {**sr.cfg.data, "chronology": {"visits": "visit_first", "visit_writer": writer}})
    assert FORM.visit_writer(sr) == form
    sr.cfg = cfg()
    assert FORM.visit_writer(sr) == form, "a resumed job keeps the writer it began with"


def test_a_row_the_repair_still_misses_is_written_by_code_under_its_category_with_its_own_citation(
    tmp_path: Path,
) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        return each(req)[:1]  # never states R2, not even when asked to repair

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 3)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1, 3]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "repair"]
    rec = CF.read(d, "v001")
    assert rec and rec["missing_after_repair"] == ["R2"] and rec["code_appended"] == ["R2"]
    entry = CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0]
    assert "Trapezius spasm. (FILE: a.pdf, p. 3)" in entry, entry


def test_a_repair_that_runs_long_is_then_shortened(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        got = each(req)
        if req["task"] == "write":
            return got[:1]
        if req["task"] == "repair":
            got[0]["text"] += " " + " ".join(["Neck"] * 60) + "."
        return got

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "repair", "shorten"], "length is measured after the repair"
    rec = CF.read(d, "v001")
    assert rec and rec["over_ceiling"] == 0 and rec["words"] <= rec["ceiling"] * FW.OVER


def test_a_shorter_answer_that_drops_a_row_is_refused_and_the_longer_one_kept_and_counted(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        got = each(req)
        if req["task"] == "write":
            got[0]["text"] += " " + " ".join(["Neck"] * 60) + "."
            return got
        return got[:1]  # the shorten drops R2

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "shorten"]
    rec = CF.read(d, "v001")
    assert rec and rec["shorten_refused"] == 1 and rec["over_ceiling"] == 1
    assert "Trapezius spasm" in CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0]


def test_a_row_carries_its_canonical_key_and_a_missing_or_unknown_field_reads_empty() -> None:
    from jobs.medchron.visits import fact_rows as FR

    packet = "[visit v001 | date of service 03/04/2025 | Northgate Clinic]\n=== FILE: a.pdf (fileId f1) ===\n[p.1]\nx\n"
    reply = {"rows": [{**row("Advil 400 mg", "a.pdf", 1, "medication"), "concept": " Ibuprofen ", "side": "upper",
                       "status": "given", "value": "400 mg", "when": "09:30"},
                      row("neck pain", "a.pdf", 1, "complaint")]}  # fmt: skip
    rows, bad = FR.rows_of(reply, packet, "p1")
    assert bad == 0
    assert FR.key_fields(rows[0]) == {"concept": "ibuprofen", "site": "", "side": "", "status": "given",
                                      "value": "400 mg", "when": "09:30"}  # fmt: skip
    assert FR.key_fields(rows[1]) == dict.fromkeys(("concept", "site", "side", "status", "value", "when"), "")


def test_a_brand_and_its_generic_in_two_packets_share_a_concept_and_reach_the_write_once(tmp_path: Path) -> None:
    key = {"concept": "ibuprofen", "status": "given", "value": "400 mg"}
    c = Client({"a.pdf": [{**row("Advil 400 mg by mouth", "a.pdf", 1, "medication"), **key}],
                "b.pdf": [{**row("ibuprofen 400 mg", "b.pdf", 2, "treatment"), **key}]}, each)  # fmt: skip
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v001", {"b.pdf": [2]})], c)
    assert run(sr, d) == 0
    assert len(c.writes[0]["rows"]) == 1
    rec = CF.read(d, "v001")
    assert rec and rec["rows"][0]["concept"] == "ibuprofen" and len(rec["rows"][0]["cites"]) == 2


def test_a_unit_whose_packets_already_have_prose_maps_keeps_the_prose_writer(tmp_path: Path) -> None:
    from jobs.medchron import form as FORM

    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], Client({}, each))
    (d / "form.json").write_text(json.dumps({"visits": "visit_first"}), encoding="utf-8")
    (d / "map-01.md").write_text("## ENTRIES\n", encoding="utf-8")
    assert FORM.visit_writer(sr) == "prose"
