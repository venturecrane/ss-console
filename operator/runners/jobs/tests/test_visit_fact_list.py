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
GAP_SYS = "You check one part of the record of ONE medical visit"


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
    """The doorway: an extract answered from `rows` by the chunk's first file, its gap pass from `gaps` (none
    by default), a write by `writer(request)`."""

    def __init__(self, rows: dict[str, list[dict[str, Any]]], writer: Callable[[dict[str, Any]], list[dict]],
                 gaps: dict[str, list[dict[str, Any]]] | None = None):  # fmt: skip
        self.rows, self.writer, self.gap_rows = rows, writer, gaps or {}
        self.extracts: list[str] = []
        self.gaps: list[str] = []
        self.writes: list[dict[str, Any]] = []

    def call(self, stage: str, *, system: str, messages: list[dict[str, Any]], **_kw: Any) -> NS:
        text = messages[0]["content"]
        m = re.search(r"=== FILE: (.+?) \(", text)
        key = m.group(1) if m else ""
        if system.startswith(EXTRACT_SYS):
            self.extracts.append(text)
            rows = self.rows[key]
            if isinstance(rows, list):  # a chunk lists only the rows on its own pages
                rows = [r for r in rows if f"[p.{r['p']}]" in text]
            reply = json.dumps({"rows": rows, "codes": ["S13.4XXA"]})
        elif system.startswith(GAP_SYS):
            self.gaps.append(text)
            reply = json.dumps({"rows": [r for r in self.gap_rows.get(key, []) if f"[p.{r['p']}]" in text]})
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
    assert {json.loads(u)["chunk"] for u in usage} == {"1", "1.g1", "1.write"}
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


def test_a_shorter_answer_that_drops_a_row_is_kept_and_the_row_appended_by_code(tmp_path: Path) -> None:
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
    assert rec and rec["shorten_refused"] == 0 and rec["over_ceiling"] == 0
    assert rec["appended_after_shorten"] == ["R2"] and rec["write_groups"] == 1
    entry = CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0]
    assert "Neck Neck" not in entry and "Trapezius spasm" in entry, entry


THIRTY = {"a.pdf": list(range(1, 31))}
SPREAD = {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 15),
                    row("cervical strain", "a.pdf", 28, "impression")]}  # fmt: skip


def chunk_labels(d: Path) -> set[str]:
    return {json.loads(u)["chunk"] for u in (d / "usage.jsonl").read_text(encoding="utf-8").splitlines()}


def test_a_thirty_page_packet_is_read_in_three_chunks_and_written_to_one_map_file(tmp_path: Path) -> None:
    c = Client(SPREAD, each)
    sr, d = unit(tmp_path, [("v001", THIRTY)], c)
    assert run(sr, d) == 0
    assert len(c.extracts) == 3 and len(c.gaps) == 3
    assert all(t.startswith("[visit v001 | date of service") for t in c.extracts), "each chunk carries the header"
    assert sorted(len(re.findall(r"(?m)^\[p\.\d+\]", t)) for t in c.extracts) == [6, 12, 12]
    assert (d / "map-01.md").is_file() and not (d / "map-02.md").exists()
    assert facts_of(c.writes[0]) == ["neck pain", "trapezius spasm", "cervical strain"]
    assert chunk_labels(d) == {"1.x1", "1.x2", "1.x3", "1.g1", "1.g2", "1.g3", "1.write"}


def test_gap_rows_are_appended_and_merged(tmp_path: Path) -> None:
    gaps = {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("paraspinal tenderness", "a.pdf", 2)]}
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each, gaps)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1, 2]})], c)
    assert run(sr, d) == 0
    assert '"fact": "neck pain"' in c.gaps[0], "the gap request lists the rows found so far"
    assert facts_of(c.writes[0]) == ["neck pain", "paraspinal tenderness"]
    rec = CF.read(d, "v001")
    assert rec and rec["gap_rows"] == 2 and rec["rows_extracted"] == 3 and rec["rows_after_merge"] == 2


def test_an_empty_gap_answer_costs_one_call_and_changes_nothing(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert len(c.gaps) == 1 and facts_of(c.writes[0]) == ["neck pain"]
    assert CF.read(d, "v001")["gap_rows"] == 0  # type: ignore[index]


def test_both_levers_off_read_each_packet_whole_once(tmp_path: Path) -> None:
    c = Client(SPREAD, each)
    sr, d = unit(tmp_path, [("v001", THIRTY)], c)
    sr.cfg = FirmConfig(Path("f"), {**sr.cfg.data, "levers": {"visit_extract_pages": 0, "visit_gap_pass": False}})
    assert run(sr, d) == 0
    assert len(c.extracts) == 1 and not c.gaps and len(re.findall(r"(?m)^\[p\.\d+\]", c.extracts[0])) == 30
    assert chunk_labels(d) == {"1", "1.write"}
    assert facts_of(c.writes[0]) == ["neck pain", "trapezius spasm", "cervical strain"]


def test_a_resume_reuses_every_chunk_answer(tmp_path: Path) -> None:
    c = Client(SPREAD, each)
    sr, d = unit(tmp_path, [("v001", THIRTY)], c)
    assert run(sr, d) == 0
    calls = (len(c.extracts), len(c.gaps), len(c.writes))
    assert run(sr, d) == 0
    assert (len(c.extracts), len(c.gaps), len(c.writes)) == calls


def test_the_projection_counts_the_chunks_and_the_gap_pass() -> None:
    from jobs.medchron import visit_price as VP

    class Pricing:
        def price_row(self, r: dict[str, Any]) -> float:
            return (int(r.get("in") or 0) * 4 + int(r.get("out") or 0) * 20) / 1e6

    def priced(levers: dict[str, Any]) -> float:
        c = FirmConfig(Path("f"), {**cfg().data, "chronology": {"visits": "visit_first", "visit_writer": "fact_list"},
                                   "levers": levers})  # fmt: skip
        return VP.packets_usd([75_000], c, Pricing())

    whole, chunked, gapped = priced({"visit_extract_pages": 0, "visit_gap_pass": False}), priced(
        {"visit_gap_pass": False}), priced({})  # fmt: skip
    assert whole < chunked < gapped, "three chunks carry three system prompts; the gap pass is one call a chunk"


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


def test_one_dose_in_two_packets_shares_a_key_and_reaches_the_write_once(tmp_path: Path) -> None:
    # a key merge needs one category and one row's words inside the other's (facts_merge, review 2026-12-05)
    key = {"concept": "ibuprofen", "status": "given", "value": "400 mg"}
    c = Client({"a.pdf": [{**row("ibuprofen 400 mg by mouth", "a.pdf", 1, "medication"), **key}],
                "b.pdf": [{**row("ibuprofen 400 mg", "b.pdf", 2, "medication"), **key}]}, each)  # fmt: skip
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


# ---- review findings 7 to 10 -------------------------------------------------------------
def test_a_row_stated_but_not_named_is_attached_and_its_pages_cited(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        return [{"heading": HEAD, "text": "Neck pain. Trapezius spasm.", "rows": ["R1"]}]  # states R2, names R1

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 4)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1, 4]})], c)
    assert run(sr, d) == 0
    rec = CF.read(d, "v001")
    assert rec and rec["code_appended"] == [] and rec["attached"] == ["R2"]
    entry = CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0]
    assert "Neck pain. Trapezius spasm. (FILE: a.pdf, p. 1, 4)" in entry, entry


def test_a_stray_number_the_accepted_shorter_answer_dropped_is_not_held(tmp_path: Path) -> None:
    def writer(req: dict[str, Any]) -> list[dict[str, Any]]:
        got = each(req)
        if req["task"] in ("write", "repair"):
            got[0]["text"] += " For 5 days. " + " ".join(["Neck"] * 60) + "."
        return got

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint"), row("trapezius spasm", "a.pdf", 1)]}, writer)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert [w["task"] for w in c.writes] == ["write", "repair", "shorten"]
    rec = CF.read(d, "v001")
    assert rec and rec["shortened"] == 1 and not rec["shorten_refused"] and rec["stray_after_repair"] == []
    assert CF.held_numbers(d, "v001") == []


class OffChunk(Client):
    """Chunk 1's extract also returns a row on a page only chunk 2 shows."""

    def call(self, stage: str, *, system: str, messages: list[dict[str, Any]], **kw: Any) -> NS:
        got = super().call(stage, system=system, messages=messages, **kw)
        text = messages[0]["content"]
        if system.startswith(EXTRACT_SYS) and "[p.1]" in text:
            reply = json.loads(got.text)
            reply["rows"].append(row("deltoid spasm", "a.pdf", 20))
            got.text = json.dumps(reply)
        return got


def test_a_chunk_row_on_a_page_the_chunk_does_not_show_is_dropped_and_counted(tmp_path: Path) -> None:
    c = OffChunk(SPREAD, each)
    sr, d = unit(tmp_path, [("v001", THIRTY)], c)
    assert run(sr, d) == 0
    assert "deltoid spasm" not in facts_of(c.writes[0])
    rec = CF.read(d, "v001")
    assert rec and rec["rows_unparsed"] == 1


def test_left_out_pages_that_are_not_one_run_are_each_listed() -> None:
    from jobs.medchron import left_out as LO
    from jobs.medchron.visits import fact_rows as FR

    packet = "=== FILE: a.pdf (fileId f1) ===\n[p.2]\nx\n[p.3]\nx\n[p.5]\nx\n"
    reply = {"left_out": [{"class": "consent", "file": "a.pdf", "p": [2, 3, 5]}]}
    text = FR.map_text(packet, reply, "", "", set(), True)
    assert {(r["file"], r["page"]) for r in LO.split(text)[1]} == {("a.pdf", 2), ("a.pdf", 3), ("a.pdf", 5)}, text
