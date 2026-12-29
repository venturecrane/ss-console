"""The re-review of PR #4357: a recipe dropped or bared a date and the
read-back did not notice. The class, fixed as one: the read-back looks for
every date the case holds whatever the recipe prints (``printpage.held_dates``),
every section carrying a date always prints (``layout.DATED``), and a date
whose Source column is left out carries its source inline. The five
re-review repros, then the rules they stand for. Invented data only."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

from tasks.litigation import layout, printout, printpage

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "litigation_printout" / "today.json").read_text())
AS_OF = dt.date.fromisoformat(FIXTURE["as_of"])
FIRM_RECIPE: dict[str, Any] = {
    "title": "Upcoming Dates",
    "sections": ["dates", "defendants", "disc_responses_due", "depositions"],
    "sourced_dates": True,
    "no_suit": "No complaint filed (settled before suit)",
    "dates": {"next_row": False, "label_column": False, "kinds": ["trial", "msc", "cmc", "mediation", "hearing"]},
    "defendants": {"columns": ["Defendant", "FILED", "Sent out for service", "Served", "Answered"]},
}


def _lay(**body: Any) -> layout.Layout:
    assert layout.validate(body) == []
    return layout.of({layout.KEY: body})


def _case() -> dict[str, Any]:
    return copy.deepcopy(FIXTURE["cases"]["court_only"]["shown"][0])


def _build(tmp_path: Path, ms: list[dict[str, Any]], lay: layout.Layout) -> tuple[Path, str]:
    out = tmp_path / "x.pdf"
    printout.build(ms, out, AS_OF, layout=lay)
    return out, "\n".join(printout.text_of(out))


def _flat(t: str) -> str:
    return "".join(t.split())


# ---- the five repros ------------------------------------------------------------------------------
def test_sent_out_for_service_never_prints_bare(tmp_path: Path):
    m = _case()
    m["defendants"] = [{"name": "Acme Corp", "status": "Served",
                        "sent_for_service": {"date": "2026-02-03", "source": {"name": "Process server email.pdf"}}}]  # fmt: skip
    lay = _lay(**{**FIRM_RECIPE, "defendants": {"columns": ["Defendant", "Sent out for service", "Served", "FILED"]}})
    _out, text = _build(tmp_path, [m], lay)
    assert "2026-02-03" in text
    assert "Process server email.pdf" in text, "the sent-out date prints with no source beside it"


def test_legacy_discovery_dates_are_not_dropped_by_the_recipe(tmp_path: Path):
    m = _case()
    m["discovery_propounded"] = [{"set": "RFP Set One", "served_on": "Defendant Acme",
                                  "date": "2026-04-17", "source": {"name": "RFP1.pdf"}}]  # fmt: skip
    lay = _lay(**FIRM_RECIPE)
    out, text = _build(tmp_path, [m], lay)
    assert "2026-04-17" in text and printout.check(out, [m], lay) == []


def test_a_recipe_cannot_drop_the_next_court_date(tmp_path: Path):
    m = _case()
    nxt = m["next_court_date"]["date"]
    lay = _lay(sections=["defendants"])
    out, text = _build(tmp_path, [m], lay)
    assert nxt in text and printout.check(out, [m], lay) == []


def test_read_back_checks_the_complaint_filed_date(tmp_path: Path, monkeypatch):
    m = _case()
    m["complaint_filed"] = {"date": "2025-09-09", "source": {"name": "Complaint.pdf"}}
    # FILED (the firm's second markup) prints the complaint's date too: a recipe without it.
    lay = _lay(
        **{**FIRM_RECIPE, "defendants": {"columns": ["Defendant", "Sent out for service", "Served", "Answered"]}}
    )
    real = printpage._facts
    monkeypatch.setattr(printpage, "_facts",
                        lambda mm, ll: [(k, "" if k == "Complaint filed" else v) for k, v in real(mm, ll)])  # fmt: skip
    out, text = _build(tmp_path, [m], lay)
    assert "2025-09-09" not in text
    assert printout.check(out, [m], lay) != [], "the complaint date is gone and the read-back passes"


def test_no_suit_line_is_not_asserted_of_a_case_that_has_not_yet_settled():
    m = copy.deepcopy(FIXTURE["cases"]["merged"]["shown"][-1])
    m["case_status"] = {"value": "Not filed"}
    m.pop("complaint_filed", None)
    m["notes"] = "Has not yet settled; demand out."
    lay = _lay(no_suit=FIRM_RECIPE["no_suit"])
    assert "settled before suit" not in printpage.suit_line(m, lay)


# ---- the rules ------------------------------------------------------------------------------------
def test_the_read_back_looks_for_every_held_date_whatever_the_recipe(tmp_path: Path):
    """The expected set is the case's values; a recipe never shrinks it."""
    m = _case()
    m["complaint_filed"] = {"date": "2025-09-09", "source": {"name": "Complaint.pdf"}}
    m["defendants"] = [{"name": "Acme Corp", "served": {"date": "2026-02-05"}, "answered": {"date": "2026-03-05"}}]
    m["discovery_served_on_client"] = [{"set": "Set One", "served_by": "Acme", "date": "2026-04-01",
                                        "responses_served": {"value": "yes", "date": "2026-05-01"}}]  # fmt: skip
    small, full = _lay(sections=["dates"]), layout.DEFAULT
    want = {"2025-09-09", "2026-02-05", "2026-03-05", "2026-04-01", "2026-05-01", m["next_court_date"]["date"]}
    assert want <= {d for d, _s in printpage.held_dates(m, small)}
    assert {d for d, _s in printpage.held_dates(m, small)} == {d for d, _s in printpage.held_dates(m, full)}


def test_the_read_back_catches_a_date_printed_without_its_source(tmp_path: Path, monkeypatch):
    m = _case()
    m["defendants"] = [{"name": "Acme Corp", "served": {"date": "2026-02-05", "source": {"name": "POS Acme.pdf"}}}]
    lay = _lay(sourced_dates=True, defendants={"columns": ["Defendant", "Served"]})
    out, _text = _build(tmp_path, [m], lay)
    assert printout.check(out, [m], lay) == []
    monkeypatch.setattr(printpage, "inline", lambda v, _s: str(v["date"]))  # a build that bares it
    out, text = _build(tmp_path, [m], lay)
    assert "POS Acme.pdf" not in text
    assert any("printed without their source" in p for p in printout.check(out, [m], lay))


def test_a_left_out_source_column_puts_the_source_inline(tmp_path: Path):
    m = _case()
    m["defendants"] = [{"name": "Acme Corp", "served": {"date": "2026-02-05", "source": {"name": "POS Acme.pdf"}}}]
    _out, text = _build(tmp_path, [m], _lay(defendants={"columns": ["Defendant", "Served"]}))
    assert "2026-02-05 (POS Acme.pdf)" in " ".join(text.split())


def test_served_keeps_its_method_and_adds_its_source_once(tmp_path: Path):
    m = _case()
    served = {"date": "2026-02-05", "method": "personal", "source": {"name": "POS Acme.pdf"}}
    m["defendants"] = [{"name": "Acme Corp", "served": served, "answered": {"date": "2026-03-05"}}]
    inline = _lay(sourced_dates=True, defendants={"columns": ["Defendant", "Served", "Answered"]})
    _out, text = _build(tmp_path, [m], inline)
    said = " ".join(text.split())
    assert "2026-02-05 (personal; POS Acme.pdf)" in said and "2026-03-05 (source not recorded)" in said
    column = _lay(sourced_dates=True)  # every defendant column, the Source columns too
    _out, text = _build(tmp_path, [m], column)
    assert "2026-02-05 (personal)" in " ".join(text.split()) and _flat(text).count("POSAcme.pdf") == 1


def test_settled_before_suit_reads_a_recorded_settlement_only():
    m = copy.deepcopy(FIXTURE["cases"]["merged"]["shown"][-1])
    m.update(case_status={"value": "Not filed"}, notes="Settled before suit.", defendants=[{"name": "Acme"}])
    m.pop("complaint_filed", None)
    lay = _lay(no_suit=FIRM_RECIPE["no_suit"])
    assert printpage.suit_line(m, lay) == "No complaint filed"
    m["defendants"] = [{"name": "Acme", "status": "Settled"}]
    assert printpage.suit_line(m, lay) == FIRM_RECIPE["no_suit"]
    m["defendants"].append({"name": "Beta", "settled": {"date": "2026-01-01"}})
    assert printpage.suit_line(m, lay) == FIRM_RECIPE["no_suit"]
    m["defendants"].append({"name": "Gamma", "status": "Served"})
    assert printpage.suit_line(m, lay) == "No complaint filed"
