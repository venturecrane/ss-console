"""A redo from saved work whose old job folder is gone (2026-12-05). Synthetic values.

The delivered job's data files name its page text, raw files and attachments
by absolute paths into its own job folder. Once that folder is wiped and the
redo runs from a saved copy (``redo_form --saved-work``), every such path
names a file that no longer exists, and ``visit_cut`` crashed on the first
one. Proved here:

* the seed points every path into another job's ``data/<slug>/`` at the same
  file in the redo's own folder, in every data file and key that holds one;
* a path whose file the saved work does not hold refuses the redo before
  anything is staged or queued (the dry run too), naming how many and the
  first three, never a stage crash;
* the dry run's projection reads page text the way the redo will, so a
  missing file is a refusal there, never a quiet fallback.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jobs.hand_delivery import Refused
from jobs.medchron import dag, redo_form, redo_plan, redo_seed

from test_medchron_redo import OLD, SEAT, TOKEN, _delivered_work, _fake_convert, _own_work, _redo_d, filed  # noqa: F401 - filed is a pytest fixture, used by name

GONE = f"/run/smd-jobs/jobs/{OLD}/data/example"


def _old_paths(src: Path, extra: str | None = None) -> None:
    """The saved copy's data files, each naming files by the wiped job folder."""
    (src / "text" / "d-2.txt").write_text("page two text")
    (src / "msg_pdfs").mkdir(exist_ok=True)
    (src / "msg_pdfs" / "a1.pdf").write_text("pdf")
    unit = [{"id": "d-1", "text_path": f"{GONE}/text/d-1.txt", "path": f"{GONE}/raw/f1.pdf", "compose": True},
            {"id": "d-2", "text_path": f"{GONE}/text/d-2.txt", "path": f"{GONE}/msg_pdfs/a1.pdf"}]  # fmt: skip
    if extra:
        unit.append({"id": "d-3", "text_path": f"{GONE}/{extra}"})
    (src / "units" / "alpha.json").write_text(json.dumps(unit))
    (src / "extracted.jsonl").write_text(
        "".join(json.dumps({"id": u["id"], "text_path": u["text_path"], "pages": 1}) + "\n" for u in unit)
    )
    (src / "raw_manifest.jsonl").write_text(
        json.dumps({"id": "f1", "ok": True, "local_path": f"{GONE}/raw/f1.pdf"}) + "\n"
    )
    (src / "msg_manifest.jsonl").write_text(json.dumps({"id": "a1", "path": f"{GONE}/msg_pdfs/a1.pdf"}) + "\n")
    (src / "billing_docs.json").write_text(json.dumps({"docs": [{"id": "d-2", "path": f"{GONE}/text/d-2.txt"}]}))
    (src / "scan_queue.json").write_text(
        json.dumps([{"id": "d-1", "pages": [{"page": 1, "partial": f"{GONE}/raw/f1.pdf"}]}])
    )


def _paths(root: Path) -> list[str]:
    """Every absolute path string in the JSON and JSONL files under ``root``."""
    out: list[str] = []

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.startswith("/"):
            out.append(o)

    for p in root.rglob("*"):
        if p.suffix == ".json":
            walk(json.loads(p.read_text()))
        elif p.suffix == ".jsonl":
            for line in p.read_text().splitlines():
                walk(json.loads(line))
    return out


def test_the_seed_points_every_saved_path_into_the_redos_own_folder(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    _old_paths(src)
    assert not Path(GONE).exists()
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "jobs" / "NEW" / "data" / "example"
    assert redo_seed.seed(staged, slug, ["alpha"], [x.name for x in dag.stages_from(redo_seed.FROM_STAGE)])
    got = [p for p in _paths(slug) if "/data/example/" in p]
    assert len(got) == 10, got  # units 4, extracted 2, raw 1, msg 1, billing 1, scan 1
    for p in got:
        assert p.startswith(f"{slug}/") and Path(p).is_file(), p
    assert json.loads((slug / "units" / "alpha.json").read_text())[0]["text_path"] == f"{slug}/text/d-1.txt"


def test_saved_work_missing_a_named_file_is_refused_before_anything_is_staged(
    tmp_path: Path, filed: dict[str, Any]
) -> None:
    src = _delivered_work(tmp_path)
    _own_work(src)
    _old_paths(src, extra="text/d-3.txt")
    assert redo_seed.missing(src) == ["text/d-3.txt"]
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    with pytest.raises(redo_seed.SeedMissing, match=r"the saved work is missing 1 file \(text/d-3.txt\)"):
        redo_seed.stage(src, staged, ["alpha"])
    assert not staged.exists()
    with pytest.raises(Refused, match=r"the saved work is missing 1 file \(text/d-3.txt\)"):
        redo_form.plan(_redo_d(tmp_path), OLD, by="Sam", source="x", cap=150, work=str(src),
                       convert=_fake_convert(3), seat_factory=SEAT)  # fmt: skip


def test_the_dry_run_reads_page_text_as_the_redo_will_and_refuses_a_missing_one(tmp_path: Path) -> None:
    src = _delivered_work(tmp_path)
    _old_paths(src)
    read = redo_plan._read(src)
    assert read({"text_path": f"{GONE}/text/d-2.txt"}) == "page two text"
    (src / "text" / "d-2.txt").unlink()
    with pytest.raises(FileNotFoundError):
        read({"text_path": f"{GONE}/text/d-2.txt"})
