"""A visit the fact-list writer finds no row for (``compose_facts``, A VISIT WITH NO ROW).

Invented values only: files a.pdf / b.pdf, visits v001 / v002, a clinic of no
real name.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

from jobs.stages import compose_facts as CF, compose_visits as CV
from jobs.stages.limitations_rules import NO_FACT_SAY, _no_fact_lines

from test_visit_fact_list import EXTRACT_SYS, Client, each, facts_of, row, run, unit


def _rows(d: Path) -> list[dict[str, Any]]:
    return json.loads((d / "visits.json").read_text(encoding="utf-8"))["packets"]


def admin(d: Path, i: int) -> None:
    """Packet `i`'s pages made a proof of service: no care heading or sentence, no drug, no labelled value."""
    p = d / "visit-packets" / f"{i:03d}.txt"
    lines = p.read_text(encoding="utf-8").splitlines()
    out = [
        x if x.startswith(("[visit ", "=== FILE", "[p.")) else "Proof of service by mail on all parties." for x in lines
    ]
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def test_a_visit_with_no_medical_fact_is_not_held_and_its_pages_are_named(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4, 5, 6]})], c)
    admin(d, 2)
    assert run(sr, d) == 0
    assert CF.NO_FACT in (d / "map-02.md").read_text(encoding="utf-8")
    assert CV.counts(d, _rows(d)) == []
    rec = CF.read(d, "v002")
    assert rec and rec["no_fact"] and rec["no_fact_pages"] == [["b.pdf", [4, 5, 6]]] and "held" not in rec
    assert len(c.writes) == 1, "no write request for a visit with no row"
    lines = _no_fact_lines(tmp_path / "slug", "u1")
    assert lines[1] == NO_FACT_SAY and "b.pdf" in lines[2] and "4-6" in lines[2]
    assert _no_fact_lines(tmp_path / "slug", None) == lines


def test_a_two_part_visit_whose_first_part_has_no_row_carries_one_entry_in_its_first_map(tmp_path: Path) -> None:
    c = Client({"a.pdf": [], "b.pdf": [row("neck pain", "b.pdf", 7, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v001", {"b.pdf": [7]})], c)
    assert run(sr, d) == 0
    first, second = ((d / f"map-0{i}.md").read_text(encoding="utf-8") for i in (1, 2))
    assert "Neck pain." in first and "Neck pain." not in second
    assert CV.counts(d, _rows(d)) == []
    assert _no_fact_lines(tmp_path / "slug", "u1") == []


class OffPage(Client):
    """Every extract answer names page 99, which no chunk shows, until `good_after` answers have been given."""

    def __init__(self, good_after: int, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.good_after = good_after

    def call(self, stage: str, *, system: str, messages: list[dict[str, Any]], **kw: Any) -> NS:
        got = super().call(stage, system=system, messages=messages, **kw)
        if system.startswith(EXTRACT_SYS) and len(self.extracts) <= self.good_after:
            got.text = json.dumps({"rows": [row("shoulder spasm", "a.pdf", 99)]})
        return got


def test_every_row_dropped_is_asked_once_more_and_the_better_answer_is_written(tmp_path: Path) -> None:
    c = OffPage(1, {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert len(c.extracts) == 2 and c.extracts[1].endswith(CF.RETRY_NOTE)
    assert facts_of(c.writes[0]) == ["neck pain"]
    assert CV.counts(d, _rows(d)) == []
    usage = {json.loads(u)["chunk"] for u in (d / "usage.jsonl").read_text(encoding="utf-8").splitlines()}
    assert "1.r" in usage
    calls = len(c.extracts) + len(c.writes) + len(c.gaps)
    assert run(sr, d) == 0 and len(c.extracts) + len(c.writes) + len(c.gaps) == calls, "a resume pays nothing"


def test_every_row_dropped_twice_holds_the_map_naming_why(tmp_path: Path) -> None:
    c = OffPage(99, {"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert len(c.extracts) == 2, "one retry, never more"
    assert not c.writes
    holds = CV.counts(d, _rows(d))
    assert len(holds) == 1 and holds[0]["entries"] == 0 and "outside its request" in holds[0]["why"]
    rec = CF.read(d, "v001")
    assert rec and "held" in rec and not rec.get("no_fact")
    assert CF.NO_FACT not in (d / "map-01.md").read_text(encoding="utf-8")
    assert _no_fact_lines(tmp_path / "slug", "u1") == []
    calls = len(c.extracts) + len(c.gaps)
    assert run(sr, d) == 0 and len(c.extracts) + len(c.gaps) == calls, "a resume pays nothing"


def test_a_chunk_with_rows_kept_is_not_asked_again(tmp_path: Path) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")]}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]})], c)
    assert run(sr, d) == 0
    assert len(c.extracts) == 1 and not any(x.endswith(CF.RETRY_NOTE) for x in c.extracts)


def test_visit_check_does_not_count_a_no_fact_visit_as_one_without_an_entry(tmp_path: Path) -> None:
    from jobs.stages import visit_check as VC

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)
    admin(d, 2)
    assert run(sr, d) == 0
    (d / "entries.md").write_text(CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0] + "\n",
                                  encoding="utf-8")  # fmt: skip
    rec = json.loads((d / "visits.json").read_text(encoding="utf-8"))
    assert VC.plan(d, rec, keep=False).empty == []
    (d / "visit_facts" / "v002.json").unlink()
    assert VC.plan(d, rec, keep=False).empty == ["v002"], "without the no-fact record it is a visit without an entry"


def test_a_visit_with_no_row_whose_page_carries_care_goes_to_the_prose_writer(tmp_path: Path, monkeypatch) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)  # b.pdf prints "tenderness"
    assert CF.care_on((d / "visit-packets" / "002.txt").read_text(encoding="utf-8"))
    sent: list[list[int]] = []
    monkeypatch.setattr(CV, "_compose", lambda sr, d, rows, *a: sent.append([int(r["i"]) for r in rows]) or 0)
    assert CV._write(sr, d, _rows(d), "system", 1000) == 0  # type: ignore[arg-type]
    assert sent == [[2]], "one prose request, for that visit's packet only"
    rec = CF.read(d, "v002")
    assert rec and rec["to_prose"] and not rec.get("no_fact")
    assert not (d / "map-02.md").exists(), "the prose writer writes its map"
    assert _no_fact_lines(tmp_path / "slug", "u1") == []


def test_a_job_held_at_map_on_no_row_visits_resumes_to_the_end_paying_nothing_again(
    tmp_path: Path, monkeypatch
) -> None:
    from jobs.medchron import redo
    from jobs.stages import visit_recut as RV

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)
    admin(d, 2)
    (d / RV.RECORD).write_text("{}\n", encoding="utf-8")  # the one re-cut pass already used

    def before_the_fix(ctx, vid, mine, got, replies):  # the old code: an empty entry, no record
        from jobs.medchron import left_out as LO
        from jobs.medchron.visits import fact_rows as FR

        for p, text in zip(mine, got["texts"]):
            LO.write_map(ctx.d, f"map-{int(p['i']):02d}.md", FR.map_text(text, replies[int(p["i"])], "", "", set(),
                                                                         ctx.omit), ctx.omit, text)  # fmt: skip
        return {}

    monkeypatch.setattr(CF, "_no_row", before_the_fix)
    assert CV.run(sr, d, "system", 1000) == CV.EXIT_HELD  # type: ignore[arg-type]
    assert (d / CV.HOLDS).is_file()
    calls = len(c.extracts) + len(c.gaps) + len(c.writes)
    monkeypatch.undo()
    assert CV.run(sr, d, "system", 1000) == 0  # type: ignore[arg-type]
    assert len(c.extracts) + len(c.gaps) + len(c.writes) == calls, "every saved answer reused"
    assert not (d / CV.HOLDS).exists()
    assert (redo.visit_counts(d) or {}).get("no_medical_content") == 1


def test_a_cover_sheets_cc_line_alone_is_not_care_and_beside_a_second_signal_it_is() -> None:
    head = "[visit v002 | date of service 03/04/2025 | a clinic]\n=== FILE: b.pdf (fileId f2) ===\n[p.4]\n"
    assert not CF.care_on(head + "Fax cover sheet\nCc: Records Department\nPages: 3\n")
    assert CF.care_on(head + "Cc: Records Department\nAssessment: cervical strain\n")
    assert CF.care_on(head + "Tenderness over the trapezius.\n")


def _prose_writes(text: str) -> Any:
    def compose(sr, d, rows, *a):  # the prose writer's map for each packet it was sent
        for r in rows:
            (d / f"map-{int(r['i']):02d}.md").write_text(text, encoding="utf-8")
        return 0

    return compose


def test_a_care_guard_visit_the_prose_writer_finds_no_entry_in_is_left_out_not_held(
    tmp_path: Path, monkeypatch
) -> None:
    from jobs.stages import visit_check as VC

    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)
    none = "## ENTRIES\nnone in this chunk\n\n## INDEX\nnone in this chunk\n\n## FILES-SEEN\nb.pdf | nothing\n"
    monkeypatch.setattr(CV, "_compose", _prose_writes(none))
    assert CV._write(sr, d, _rows(d), "system", 1000) == 0  # type: ignore[arg-type]
    rec = CF.read(d, "v002")
    assert rec and rec["no_fact"] and rec["no_fact_pages"] == [["b.pdf", [4]]]
    assert CF.NO_FACT in (d / "map-02.md").read_text(encoding="utf-8")
    assert CV.counts(d, _rows(d)) == []
    (d / "entries.md").write_text(CV.entries_of((d / "map-01.md").read_text(encoding="utf-8"))[0] + "\n",
                                  encoding="utf-8")  # fmt: skip
    assert VC.plan(d, json.loads((d / "visits.json").read_text(encoding="utf-8")), keep=False).empty == []


def test_a_care_guard_visit_the_prose_writer_could_not_read_is_left_out_but_never_called_read(
    tmp_path: Path, monkeypatch
) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)
    unread = "## ENTRIES\nnone in this chunk\n\n## FILES-SEEN\nb.pdf | nothing extractable: not read (refused)\n"
    monkeypatch.setattr(CV, "_compose", _prose_writes(unread))
    assert CV._write(sr, d, _rows(d), "system", 1000) == 0  # type: ignore[arg-type]
    rec = CF.read(d, "v002")
    assert rec and rec["no_fact"] and rec["no_fact_pages"] == []
    assert _no_fact_lines(tmp_path / "slug", "u1") == []


def test_a_care_guard_visit_the_prose_writer_wrote_keeps_its_entry(tmp_path: Path, monkeypatch) -> None:
    c = Client({"a.pdf": [row("neck pain", "a.pdf", 1, "complaint")], "b.pdf": []}, each)
    sr, d = unit(tmp_path, [("v001", {"a.pdf": [1]}), ("v002", {"b.pdf": [4]})], c)
    one = "## ENTRIES\n03/04/2025\nA clinic | History\n\nTenderness was noted. (FILE: b.pdf, p. 4)\n\n## INDEX\nx\n"
    monkeypatch.setattr(CV, "_compose", _prose_writes(one))
    assert CV._write(sr, d, _rows(d), "system", 1000) == 0  # type: ignore[arg-type]
    assert not (CF.read(d, "v002") or {}).get("no_fact")
    assert "Tenderness was noted." in (d / "map-02.md").read_text(encoding="utf-8")
