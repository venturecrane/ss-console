"""Whether a held set is told to the firm (``served_holds.TELL_FIRM``, 2026-12-02).

Off (the default until the owner decides): the other sets deliver with the
delivery lines only; a held set says nothing in the reply or the attorney
notes, and stays on SMD's owed list (``job_notes.owed_sets``) and in the
finder's report. On: today's lines. Every name and number here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from test_drafting_served_find import CLIENT, Fake, matter, rfp, run, srog, values

from jobs import job_notes
from jobs.drafting import served, served_find, served_holds as holds, unit_holds

RFP_READ = {"DEMAND FOR PRODUCTION AND INSPECTION": values("requests_for_production", 19)}
HELD_LABEL = "Responses to Special Interrogatories, Set One"


def _job(tmp_path: Path) -> tuple[Path, list[dict]]:
    """Two served sets; the first held (its requests do not number as their count)."""
    data, jd = matter(tmp_path, [{"id": "s1", "name": "s.pdf", "pages": srog(4)},
                                 {"id": "p1", "name": "p.pdf", "pages": rfp()}])  # fmt: skip
    run(data, jd, Fake({"SPECIAL": values("special_interrogatories", 5), **RFP_READ}))
    got = served.read(jd, [CLIENT])
    plan = served.plan_units(got)
    names = {
        p["key"]: "Responses to Requests for Production.docx" for p in plan if got[p["served"]].label != HELD_LABEL
    }
    return jd, served.outcomes(got, plan, names)


def _sentences() -> list[str]:
    """Every sentence a held set can give the firm: each reason's fixed opening,
    the reply lines and the attorney-notes lines."""
    fixed = [holds._fixed(t) for t in (*holds.REVIEW, *holds.PREPARED)]
    return [*fixed, "held for SMD", served.BEING_PREPARED, "We are reviewing", "not in this delivery"]


def _firm_read(jd: Path, rows: list[dict], data: Path) -> list[str]:
    """What the firm reads: the reply's served lines, the finder's attorney-notes
    lines and the held sets' attorney-notes lines."""
    notes = json.loads((jd / served_find.REPORT).read_text()).get("attorney_notes") or []
    return [*served.reply_lines(rows), *notes, *unit_holds.note_lines(data)]


def test_off_by_default_until_the_owner_decides() -> None:
    assert holds.TELL_FIRM is False


def test_off_the_held_set_says_nothing_to_the_firm_and_stays_on_smds_list(tmp_path: Path) -> None:
    jd, rows = _job(tmp_path)
    held = next(r for r in rows if r["set"] == HELD_LABEL)
    assert held[served.FIRM] is False and held["status"] == served.BEING_PREPARED
    assert served.reply_lines(rows) == ['Responses to Requests for Production, Set One: filed as '
                                        '"Responses to Requests for Production.docx".']  # fmt: skip
    assert HELD_LABEL in job_notes.owed_sets(rows)  # SMD's owed list and page still name it
    row = next(r for r in json.loads((jd / served_find.REPORT).read_text())["candidates"] if r.get("id") == "s1")
    assert row["verdict"] == "held"  # and the finder's report


def test_off_a_set_held_after_its_audit_says_nothing_either(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / unit_holds.HOLDS).write_text(json.dumps({"set-1": {"label": HELD_LABEL, "reason": "audit_unrepaired: x"}}))
    rows = unit_holds.mark([{"set": HELD_LABEL, "drafted_by": "operator", "status": served.FILED, "document": "a"}],
                           [{"key": "set-1", "served": 0}], data)  # fmt: skip
    assert rows[0][served.FIRM] is False and unit_holds.note_lines(data) == []
    assert served.reply_lines(rows) == [] and job_notes.owed_sets(rows) == [HELD_LABEL]


def test_off_no_hold_sentence_reaches_anything_the_firm_reads(tmp_path: Path) -> None:
    """The guard: any hold sentence in the reply or the attorney notes while off fails here."""
    jd, rows = _job(tmp_path)
    data = tmp_path / "unit"
    data.mkdir()
    (data / unit_holds.HOLDS).write_text(json.dumps({"set-1": {"label": HELD_LABEL, "reason": "audit_unrepaired: x"}}))
    read = _firm_read(jd, rows, data)
    assert [s for s in _sentences() if any(s in line for line in read)] == []


def test_on_the_firm_reads_todays_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(holds, "TELL_FIRM", True)
    jd, rows = _job(tmp_path)
    assert served.FIRM not in next(r for r in rows if r["set"] == HELD_LABEL)
    assert f"{HELD_LABEL}: {served.BEING_PREPARED}." in served.reply_lines(rows)
    notes = json.loads((jd / served_find.REPORT).read_text())["attorney_notes"]
    assert any('"s.pdf": held for SMD.' in n for n in notes)
