"""``visit_cut``'s labelling under the cap, and a redo's incident dates. $0,
every value invented.

* the labelling projection (``visits.label_price``) counts each labelling
  request with no saved answer and reuses every saved one;
* ``visit_cut`` asks the paid stages' check (``StageRun.before_paid``) about
  that projection before its first labelling request; a cap it would pass
  holds it before any request is made;
* a redo's projection (``redo_plan.project``) and ``redo_form --dry-run``
  carry the labelling line, and its dollars count in the total;
* ``redo_form --incident-date`` rides the redo block, as real dates only.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs import limits as limits_mod
from jobs.medchron import config as config_mod, redo_form, redo_plan
from jobs.medchron.visits import label_price as LP
from jobs.stages import saved_answers as SA
from test_visit_price import NOTE, Pricing, _saved


class Recording(LP.Pending):
    """``Pending``, keeping each unsaved request's text."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.asked: list[tuple[str, list[int]]] = []

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        from jobs.medchron.visits import labels as L

        before = self.due_requests
        got = super().answers(f, batch)
        if self.due_requests > before:
            self.asked.append((L.render(f, batch), [p.number for p in batch]))
        return got


def _files(saved: Path) -> list[dict[str, Any]]:
    return [
        {**f, "text_path": str(saved / "text" / "f1.txt")}
        for f in json.loads((saved / "units" / "alpha.json").read_text())
    ]


PAGES = [
    NOTE.format(d="03/04/2025"),
    "Continued note, no heading. Range of motion improving.",
    NOTE.format(d="03/11/2025"),
]


def test_the_projection_counts_unsaved_requests_and_reuses_saved_ones(tmp_path: Path, firm_config_path: Path) -> None:
    from jobs.medchron.visits.cut import cut

    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path, PAGES)
    run = saved / "runs" / "alpha"
    due = LP.due(_files(saved), cfg, run, Pricing())
    assert due.requests >= 1 and due.pages >= 1 and due.usd > 0
    assert "labeller projected $" in due.line() and f"{due.pages} record pages" in due.line()
    # Save an answer for every request it counted: the same cut now pays for nothing.
    from jobs import llm

    lab = Recording(run, llm.model_for(cfg, LP.IX.TIER))
    cut(_files(saved), cfg, labels=lab)
    for user, pages in lab.asked:
        path = SA.saved_path(run / LP.IX.DIR, LP.IX.KIND, lab.system, lab.model, user)
        path.parent.mkdir(parents=True, exist_ok=True)
        answer = {"pages": [{"page": n, "dates": []} for n in pages]}
        path.write_text(json.dumps({"text": json.dumps(answer), "stop_reason": "end_turn"}))
    again = LP.due(_files(saved), cfg, run, Pricing())
    assert (again.requests, again.pages, again.usd) == (0, 0, 0.0)


def _stage(saved: Path, cfg: Any, client: Any, cap: float | None) -> tuple[Any, list[tuple[str, float]]]:
    """A StageRun for the saved unit, its ``before_paid`` bound to real limits
    as the driver binds it (``Driver._before_paid``)."""
    from jobs.stages.base import StageRun

    (saved / "units" / "alpha.json").write_text(json.dumps(_files(saved)))
    (saved / "runs" / "alpha" / "form.json").write_text(json.dumps({"visits": "visit_first"}))
    asked: list[tuple[str, float]] = []

    def before_paid(stage: str, projected: Any) -> None:
        usd = float(projected(Pricing()))
        asked.append((stage, usd))
        lim = limits_mod.Limits(cap_usd=cap or 0.0, monthly_budget_usd=1000.0, usd_per_scanned_page=0.01,
                                usd_per_audit_claim=0.01)  # fmt: skip
        lim.check_before_paid(projected_usd=usd, spent_usd=0.0, stage=stage)

    sr = StageRun(job=None, cfg=cfg, unit=NS(unit="alpha", dob=None), slug_dir=saved, decided={},  # type: ignore[arg-type]
                  log=lambda _m: None, seat_factory=lambda: None, client_factory=lambda: client,  # type: ignore[arg-type]
                  before_paid=before_paid if cap is not None else None)  # fmt: skip
    return sr, asked


def test_a_cap_the_labelling_would_pass_holds_visit_cut_before_any_request(
    tmp_path: Path, firm_config_path: Path
) -> None:
    from test_visit_first_path import StandInWriter

    from jobs.stages import visit_cut

    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path, PAGES)
    usd = LP.due(_files(saved), cfg, saved / "runs" / "alpha", Pricing()).usd
    assert usd > 0
    client = StandInWriter("Subjective")
    sr, asked = _stage(saved, cfg, client, cap=usd / 2)
    with pytest.raises(limits_mod.LimitHold) as held:
        visit_cut.run(sr)
    assert held.value.setting == limits_mod.CAP_SETTING and "visit_cut" in held.value.reason
    assert asked == [("visit_cut", pytest.approx(usd))]
    assert not client.index, "no labelling request is made past the cap"
    # Under the cap: the same check passes and the stage labels and cuts.
    client = StandInWriter("Subjective")
    sr, asked = _stage(saved, cfg, client, cap=usd * 2)
    assert visit_cut.run(sr) == 0 and client.index and asked == [("visit_cut", pytest.approx(usd))]
    # Off the driver (no hook) nothing is asked.
    sr, asked = _stage(_saved(tmp_path / "b", PAGES), cfg, StandInWriter("Subjective"), cap=None)
    assert visit_cut.run(sr) == 0 and asked == []


def test_the_driver_binds_the_paid_check_for_visit_cut() -> None:
    from jobs.medchron import driver

    seen: list[dict[str, Any]] = []
    drv = NS(pricing=Pricing(), budget=NS(refresh=lambda: 1.5),
             limits=NS(check_before_paid=lambda **k: seen.append(k)))  # fmt: skip
    driver.Driver._before_paid(drv, "visit_cut", lambda pricing: pricing.price_row({"in": 1_000_000}))  # type: ignore[arg-type]
    assert seen == [{"projected_usd": 4.0, "spent_usd": 1.5, "stage": "visit_cut"}]


def test_a_redos_projection_prices_its_labelling(tmp_path: Path, firm_config_path: Path, monkeypatch) -> None:
    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path, PAGES)
    monkeypatch.setattr(redo_plan, "money", lambda _c, c, _m: (c, Pricing()))
    got = redo_plan.project(saved, ["alpha"], cfg, 1000.0, "01M8TBR8000000000000000000", 0)
    row = got["units"]["alpha"]
    assert row["label_usd"] > 0 and row["labelling"].startswith("labeller projected $")
    assert got["labelling"].startswith("labeller projected $")
    assert "a floor, not an estimate" in got["floor"], "pages with no saved label make the map figure a floor"
    want = row["label_usd"] + row["map_usd"] + row["check_usd"] + row["after_usd"]
    assert got["total_usd"] == pytest.approx(want, abs=0.02)


def _dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cfg: Any, saved: Path, extra: list[str]) -> list[Any]:
    from test_medchron_redo_guards import _main_with

    sent: list[Any] = []
    _main_with(tmp_path, monkeypatch, lambda _d, r: sent.append(r) or {"accepted": True, "job_id": "J2"})
    req = {"work": {"source": str(saved), "units": ["alpha"]}, "action": "medchron_job_submit",
           "redo": {"of": "01M8TBR8000000000000000000", "staging": "tok-0001"}}  # fmt: skip
    monkeypatch.setattr(redo_form, "plan", lambda *a, **k: req)
    monkeypatch.setattr(config_mod, "load", lambda _p: cfg)
    monkeypatch.setattr(redo_plan, "project", PROJECT)
    monkeypatch.setattr(redo_plan, "money", lambda _c, c, _m: (c, Pricing()))
    monkeypatch.setattr(redo_form, "estimate", lambda *a, **k: {})
    monkeypatch.setattr(redo_form, "old_envelope", lambda *a, **k: {})
    monkeypatch.setattr(redo_form, "broker_check", lambda *a, **k: None)
    sent.append(redo_form.main(["01M8TBR8000000000000000000", "--by", "Sam", "--source", "x", "--cap", "150", *extra]))
    return sent


PROJECT = redo_plan.project


def test_the_dry_run_prints_the_labelling_line(tmp_path, firm_config_path, monkeypatch, capsys) -> None:
    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path / "w", PAGES)
    assert _dry_run(tmp_path, monkeypatch, cfg, saved, ["--dry-run"])[-1] == 0
    out = json.loads(capsys.readouterr().out)
    assert out["projection"]["labelling"].startswith("labeller projected $")
    assert out["projection"]["units"]["alpha"]["label_usd"] > 0


def test_incident_dates_ride_the_redo_block(tmp_path, firm_config_path, monkeypatch, capsys) -> None:
    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path / "w", PAGES)
    extra = [
        "--dry-run",
        "--incident-date",
        "2026-03-09",
        "--incident-date",
        "2025-11-03",
        "--incident-date",
        "2026-03-09",
    ]
    assert _dry_run(tmp_path, monkeypatch, cfg, saved, extra)[-1] == 0
    assert json.loads(capsys.readouterr().out)["request"]["redo"]["incident_dates"] == ["2025-11-03", "2026-03-09"]
    assert _dry_run(tmp_path / "b", monkeypatch, cfg, saved, ["--incident-date", "03/09/2026"])[-1] == 2
    assert "not a YYYY-MM-DD date" in capsys.readouterr().err
    with pytest.raises(redo_form.Refused):
        redo_form.incident_dates(["2026-02-30"])
