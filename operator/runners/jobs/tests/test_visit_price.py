"""What the visit-first writer and its check are projected to cost
(``medchron/visit_price``, ``projection.stage_usd``, ``redo_plan``). $0, every
value invented (plan chron-visit-first, "6. Config and interplay").

* outside the visit-first form neither stage carries a projection (a map of
  windows never did; visit_check spends nothing there);
* in it, ``map`` is the packets not yet written, priced from their size until
  ten are written, then from what those ten cost (and again every ten);
* ``visit_check`` is a fixed share of the writer's spend, written and to come;
* a redo's projection refuses pages that cut to no visit, and prices every
  packet plus what the delivered job spent from the merge on.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import config as config_mod, projection, redo_plan, visit_price as VP


class Pricing:
    """$4 in and $20 out per million tokens, any model (the composition tier's
    rate the plan's bill used)."""

    def price_row(self, row: dict[str, Any]) -> float:
        return (int(row.get("in") or 0) * 4 + int(row.get("out") or 0) * 20) / 1e6


def _unit(tmp_path: Path, chars: list[int], form: str = "visit_first") -> Path:
    slug = tmp_path / "example"
    run = slug / "runs" / "alpha"
    run.mkdir(parents=True)
    (run / "form.json").write_text(json.dumps({"visits": form}))
    rows = [{"i": i, "kind": "visit", "vid": f"v{i}", "chars": c, "file": f"visit-packets/{i:03d}.txt"}
            for i, c in enumerate(chars, 1)]  # fmt: skip
    (run / "visits.json").write_text(
        json.dumps({"form": "visit_first", "counts": {"visits": len(chars)}, "packets": rows})
    )
    return slug


def _written(slug: Path, i: int, tokens_in: int, tokens_out: int) -> None:
    run = slug / "runs" / "alpha"
    (run / f"map-{i:02d}.md").write_text("## ENTRIES\n" + "x" * 200)
    with (run / "usage.jsonl").open("a") as f:
        f.write(json.dumps({"chunk": i, "in": tokens_in, "out": tokens_out, "stop": "end_turn"}) + "\n")


def test_no_projection_outside_the_visit_first_form(tmp_path: Path, firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    slug = _unit(tmp_path, [4000, 4000], form="each_writeup")
    assert VP.map_usd(slug, "alpha", cfg, Pricing()) is None
    assert VP.check_usd(slug, "alpha", cfg, Pricing()) is None


def test_the_writer_is_priced_from_its_packets_before_ten_are_written(tmp_path: Path, firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    slug = _unit(tmp_path, [4000, 8000, 4000])
    each = VP.packets_usd([4000], cfg, Pricing())
    want = VP.packets_usd([4000, 8000, 4000], cfg, Pricing())
    assert VP.map_usd(slug, "alpha", cfg, Pricing()) == pytest.approx(want)
    assert VP.check_usd(slug, "alpha", cfg, Pricing()) == pytest.approx(VP.CHECK_SHARE * want)
    # A bigger packet costs more: priced by size, not by count.
    assert VP.packets_usd([8000], cfg, Pricing()) > each
    # One written: the rest are still priced by size; the written one by its bill.
    _written(slug, 1, 3000, 2000)
    spent, rest = VP.writer_usd(
        slug / "runs" / "alpha", json.loads((slug / "runs" / "alpha" / "visits.json").read_text()), cfg, Pricing()
    )
    assert spent == pytest.approx(0.052) and rest == pytest.approx(VP.packets_usd([8000, 4000], cfg, Pricing()))


def test_after_ten_packets_the_rest_is_priced_from_what_they_cost(tmp_path: Path, firm_config_path: Path) -> None:
    """The falsifier for the size estimate: ten written packets that cost far
    more than their size suggests reprice the other two at their mean."""
    cfg = config_mod.load(str(firm_config_path))
    slug = _unit(tmp_path, [4000] * 12)
    for i in range(1, 11):
        _written(slug, i, 50_000, 40_000)  # $1.00 each
    assert VP.map_usd(slug, "alpha", cfg, Pricing()) == pytest.approx(2.0)
    assert VP.check_usd(slug, "alpha", cfg, Pricing()) == pytest.approx(VP.CHECK_SHARE * 12.0)
    # Nine written: still the size estimate.
    slug9 = _unit(tmp_path / "nine", [4000] * 12)
    for i in range(1, 10):
        _written(slug9, i, 50_000, 40_000)
    assert VP.map_usd(slug9, "alpha", cfg, Pricing()) == pytest.approx(VP.packets_usd([4000] * 3, cfg, Pricing()))


def test_the_projection_names_map_and_visit_check(tmp_path: Path, firm_config_path: Path) -> None:
    cfg = config_mod.load(str(firm_config_path))
    slug = _unit(tmp_path, [4000, 4000])
    drv = NS(slug_dir=slug, cfg=cfg, pricing=Pricing(), log=lambda _m: None, job=NS(update=False))
    ctx = NS(unit=NS(unit="alpha"))
    got = {n: projection.stage_usd(drv, NS(name=n), ctx, slug / "extracted.jsonl") for n in ("map", "visit_check")}
    assert got["map"] == pytest.approx(VP.packets_usd([4000, 4000], cfg, Pricing()))
    assert got["visit_check"] == pytest.approx(VP.CHECK_SHARE * got["map"])
    # A projection that cannot be computed is unprojected, never fatal.
    (slug / "runs" / "alpha" / "visits.json").write_text(json.dumps({"form": "visit_first", "packets": [{"i": "x"}]}))
    assert projection.stage_usd(drv, NS(name="map"), ctx, slug / "extracted.jsonl") is None


# -- a redo's projection before it starts -------------------------------------------------

NOTE = "SUNRISE PHYSICAL THERAPY\nDaily Note\nDate of Service: {d}\nNeck pain three of ten, improved rotation."


def _saved(tmp_path: Path, pages: list[str]) -> Path:
    saved = tmp_path / "saved"
    (saved / "text").mkdir(parents=True)
    (saved / "units").mkdir()
    (saved / "runs" / "alpha").mkdir(parents=True)
    (saved / "text" / "f1.txt").write_text("".join(f"[p.{k}]\n{p}\n" for k, p in enumerate(pages, 1)))
    unit = [{"id": "f1", "name": "therapy", "ext": ".pdf", "text_path": "/elsewhere/text/f1.txt"}]
    (saved / "units" / "alpha.json").write_text(json.dumps(unit))
    rows = [
        {"stage": "map", "model": "m", "in": 1_000_000, "out": 0},
        {"stage": "audit", "model": "m", "in": 250_000, "out": 0},
    ]
    (saved / "runs" / "alpha" / "usage-ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return saved


def _project(saved: Path, cfg: Any, monkeypatch: pytest.MonkeyPatch, cap: float = 1000.0) -> dict[str, Any]:
    monkeypatch.setattr(redo_plan, "money", lambda _c, c, _m: (c, Pricing()))
    return redo_plan.project(saved, ["alpha"], cfg, cap, "01M8TBR8000000000000000000", 0)


def test_a_redo_is_priced_from_its_visits_and_the_delivered_jobs_later_spend(
    tmp_path: Path, firm_config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path, [NOTE.format(d="03/04/2025"), NOTE.format(d="03/11/2025")])
    got = _project(saved, cfg, monkeypatch)
    row = got["units"]["alpha"]
    assert got["refused"] is None and row["visits"]["visits"] == 2 and row["visits"]["packets"] == 2
    # The delivered job's audit is paid again; its writer is not counted (the redo writes anew).
    assert row["after_usd"] == pytest.approx(1.0)
    assert row["check_usd"] == pytest.approx(VP.CHECK_SHARE * row["map_usd"], abs=0.01)
    want = row["label_usd"] + row["map_usd"] * (1 + VP.CHECK_SHARE) + 1.0  # the labelling counts too
    assert got["total_usd"] == pytest.approx(want, abs=0.01)
    # Over the limit: refused before anything is staged.
    over = _project(saved, cfg, monkeypatch, cap=0.5)
    assert over["refused"] and "over the limit" in over["refused"]
    with pytest.raises(redo_plan.Refused):
        redo_plan.check(over)


def test_a_redo_whose_pages_cut_to_no_visit_is_refused(
    tmp_path: Path, firm_config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = config_mod.load(str(firm_config_path))
    saved = _saved(tmp_path, ["A page with no date and no provider heading at all."])
    got = _project(saved, cfg, monkeypatch)
    assert got["refused"] and "no visit" in got["refused"]
