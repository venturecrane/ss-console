"""The $0 proof that page reading renders the same pages, in the same order, as
main's code did (``tools/transcribe_proof.py``). Its model is a stub that keeps
each call's page ids and the sha256 of each image it was given. All content is
invented."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from jobs_testkit import make_pdf
from test_page_memory_bounded import _noise_scan

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "transcribe_proof.py"


def _tool():
    spec = importlib.util.spec_from_file_location("transcribe_proof", TOOL)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["transcribe_proof"] = mod
    spec.loader.exec_module(mod)
    return mod


def _demand_job(tmp: Path) -> Path:
    job = tmp / "job"
    (job / "data" / "text").mkdir(parents=True)
    (job / "pulled").mkdir()
    rows = []
    for rid, pdf, want in (("f1", _noise_scan(6), "all"), ("f2", make_pdf(["typed", "", "typed"]), [2])):
        src = job / "pulled" / f"{rid}.pdf"
        src.write_bytes(pdf)
        text = job / "data" / "text" / f"{rid}.txt"
        text.write_text("", encoding="utf-8")
        rows.append(
            {"id": rid, "name": f"Example {rid}", "source_path": str(src), "pages": 6 if want == "all" else 3}
            | {"transcribe": want, "text_path": str(text)}
        )
    (job / "data" / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return job


def _visit_set(tmp: Path) -> Path:
    slug = tmp / "example-matter"
    (slug / "raw").mkdir(parents=True)
    queue, manifest = [], []
    for fid, pdf in (("s1", _noise_scan(5)), ("s2", make_pdf(["", ""]))):
        p = slug / "raw" / f"{fid}.pdf"
        p.write_bytes(pdf)
        manifest.append({"id": fid, "name": f"Example {fid}", "ok": True, "path": str(p), "sha256": fid * 8})
        queue.append({"id": fid, "name": f"Example {fid}", "scan": True})
    (slug / "scan_queue.json").write_text(json.dumps(queue), encoding="utf-8")
    (slug / "raw_manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in manifest), encoding="utf-8")
    return slug


def _before(path: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


@pytest.mark.parametrize("lane", ["demand", "vision"])
def test_the_proof_finds_the_same_pages_and_writes_nothing_to_the_inputs(
    tmp_path: Path, lane: str, monkeypatch
) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    tool = _tool()
    inputs = _demand_job(tmp_path) if lane == "demand" else _visit_set(tmp_path)
    before = _before(inputs)
    out = tool.prove(lane, inputs, old_code=ROOT, new_code=ROOT, workers=1, cap_mb=3072, new_only=False)
    assert _before(inputs) == before, "the proof wrote into the job's inputs"
    pages = 7 if lane == "demand" else 7
    assert out["pages"] == pages and out["calls_old"] == out["calls_new"] == pages
    assert out["same_pages"] == 1 and out["capped_old"] == 0 and out["capped_new"] == 0
    assert out["peak_old_mb"] > 0 and out["peak_new_mb"] > 0


def test_the_proof_sees_a_page_rendered_differently(tmp_path: Path, monkeypatch) -> None:
    """A code tree whose renderer changes one pixel is not the same pages."""
    import shutil

    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    tool = _tool()
    other = tmp_path / "other"
    shutil.copytree(ROOT / "jobs", other / "jobs")
    vision = other / "jobs" / "stages" / "vision.py"
    text = vision.read_text(encoding="utf-8")
    vision.write_text(text.replace("dpi = int(150 *", "dpi = int(149 *", 1), encoding="utf-8")
    out = tool.prove("demand", _demand_job(tmp_path), old_code=other, new_code=ROOT, workers=1, cap_mb=3072)
    assert out["calls_old"] == out["calls_new"] and out["same_pages"] == 0


def test_the_new_path_runs_alone(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    out = _tool().prove("vision", _visit_set(tmp_path), new_code=ROOT, workers=1, cap_mb=3072, new_only=True)
    assert out["calls_new"] == out["pages"] == 7 and out["capped_new"] == 0
    assert "peak_old_mb" not in out and "same_pages" not in out


def test_the_printed_line_is_codes_only(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JOBS_TEXTCACHE_DIR", raising=False)
    tool = _tool()
    out = tool.prove("demand", _demand_job(tmp_path), old_code=ROOT, new_code=ROOT, workers=1, cap_mb=3072)
    line = tool.line("demand", out)
    assert line.startswith("lane=demand ") and "Example" not in line and "f1" not in line
    assert all("=" in part for part in line.split())
