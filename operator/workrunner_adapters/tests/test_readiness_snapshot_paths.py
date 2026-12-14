"""A laid-out file that names its own folder, served from a snapshot into another replay's folder (2026-12-13).

The quick run's demand_letter replay crashed (FileNotFoundError at shutil copyfile): the demand's own pull writes
the absolute path of each pulled file into its index (extracted.jsonl ``source_path``, ``text_path``), and the
snapshot served that index as the build wrote it, naming the build's folder, gone by then. A served file now names
the replay's own folder, as a read's answer always did; a file that is not text is kept byte for byte. Every file
here is invented.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_snapshot as snapshot

PDF = b"%PDF-1.4\n\xff\xfe invented scan\n"


class PullSeat:
    """The demand lane's pull as the seat answers it: the files laid out, and an index naming each by its path."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        dest = Path(args["dest"])
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "scan.pdf").write_bytes(PDF + str(dest).encode())  # a binary file that happens to hold the path
        rows = [{"id": "d1", "source_path": str(dest / "scan.pdf"), "text_path": str(dest / "text" / "d1.txt"),
                 "transcribe": True}]  # fmt: skip
        (dest / "text").mkdir(exist_ok=True)
        (dest / "text" / "d1.txt").write_text("invented text")
        (dest / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        return {"ok": True, "listed": 1, "selected": 1}


def _pull(door: snapshot.Door, root: Path) -> dict[str, Any]:
    return door("demand_pull", {"matter_id": "m-7", "firm_dir": str(root / "firm"), "client_emails": [],
                                "dest": str(root / "home" / "inputs" / "layout")})  # fmt: skip


def test_a_served_index_names_the_replays_own_files_and_a_binary_file_is_kept_as_it_was(tmp_path: Path) -> None:
    built, served, snap = tmp_path / "build" / "work", tmp_path / "replay" / "07", tmp_path / "snap"
    snap.mkdir()
    _pull(snapshot.Door(PullSeat(), built, snap, "record"), built)
    kept_pdf = (built / "home" / "inputs" / "layout" / "scan.pdf").read_bytes()
    shutil.rmtree(tmp_path / "build")  # the build's folder is gone before any replay, as in a real sweep

    got = _pull(snapshot.Door(object(), served, snap, "serve"), served)
    assert got == {"ok": True, "listed": 1, "selected": 1}
    layout = served / "home" / "inputs" / "layout"
    (row,) = [json.loads(line) for line in (layout / "extracted.jsonl").read_text().splitlines()]
    assert Path(row["source_path"]) == layout / "scan.pdf" and Path(row["source_path"]).is_file()
    assert Path(row["text_path"]).read_text() == "invented text"
    shutil.copy2(row["source_path"], tmp_path / "copied.pdf")  # the copy the demand's lay-out makes, now found
    assert (layout / "scan.pdf").read_bytes() == kept_pdf  # not text: byte for byte, never rewritten
    assert str(tmp_path / "build") not in (layout / "extracted.jsonl").read_text()


def test_a_snapshot_of_the_old_format_is_rebuilt(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"format": 1, "built_at": 0}))
    assert not snapshot.ready(tmp_path)  # its files may name the build's folder: never served again


def test_a_rewritten_file_keeps_its_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "extracted.jsonl"
    path.write_bytes(b'{"source_path": "/build/work/a.pdf"}\r\n{"source_path": "/build/work/b.pdf"}\r\n')
    snapshot._kept_text(path, [("/build/work", "<replay-root>")])
    assert path.read_bytes() == b'{"source_path": "<replay-root>/a.pdf"}\r\n{"source_path": "<replay-root>/b.pdf"}\r\n'
