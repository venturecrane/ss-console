"""An answer key's visits found in a practice run by their pages, never by an id. Every name here is invented."""

from __future__ import annotations

import json
from pathlib import Path

from document_deliverables.support import chron_keymatch as km

ED, PT = "Northgate_ED_Record.pdf", "Desert_Bloom_PT_Notes.pdf"


def _old_run(tmp: Path) -> Path:
    """An old route run folder: two key visits, v001 over ED pp. 1-2 and v002 over PT p. 1, under the pull's ids."""
    run = tmp / "old"
    (run / "visit-packets").mkdir(parents=True)
    packets = {
        "001.txt": f"[visit v001 | ...]\n\n=== FILE: 77aa {ED} (fileId 77aa) ===\n[p.1]\nx\n[p.2]\ny\n",
        "002.txt": f"[visit v002 | ...]\n\n=== FILE: 88bb {PT} (fileId 88bb) ===\n[p.1]\nz\n",
        "003.txt": "[residual]\n\n=== FILE: 99cc Bill.pdf (fileId 99cc) ===\n[p.4]\nw\n",
    }
    rows = []
    for i, (name, text) in enumerate(packets.items(), 1):
        (run / "visit-packets" / name).write_text(text)
        vid = {"001.txt": "v001", "002.txt": "v002"}.get(name, "")
        rows.append({"i": i, "kind": "visit" if vid else "residual", "vid": vid, "file": f"visit-packets/{name}"})
    (run / "visits.json").write_text(json.dumps({"form": "visit_first", "packets": rows, "visits": []}))
    return run


#: The kind's run numbers its visits its own way: its v002 is the key's v001, and it cut the key's v002 in two.
RUN = [
    {"vid": "v001", "date": "2025-04-09", "pages": [[PT, 1]], "entry": "PT later half."},
    {"vid": "v002", "date": "2025-03-04", "pages": [[ED, 1], [ED, 2]], "entry": "ED entry."},
    {"vid": "v003", "date": "2025-04-02", "pages": [[PT, 1], [PT, 2]], "entry": "PT first half."},
]


def test_a_key_visit_is_found_by_its_pages_not_its_id(tmp_path: Path) -> None:
    entries, report = km.match(km.key_pages_from_run(_old_run(tmp_path), ["v001", "v002"]), RUN)
    assert entries["v001"] == "ED entry." and report["v001"]["run_visits"] == ["v002"]
    assert report["v001"]["key_pages"] == report["v001"]["key_pages_held"] == 2


def test_a_key_visit_cut_in_two_is_scored_on_both_halves_in_date_order(tmp_path: Path) -> None:
    entries, report = km.match(km.key_pages_from_run(_old_run(tmp_path), ["v002"]), RUN)
    assert report["v002"]["run_visits"] == ["v003", "v001"]
    assert entries["v002"] == "PT first half.\n\nPT later half."
    assert report["v002"]["run_pages_not_in_key"] == 1


def test_a_key_visit_no_run_visit_holds_has_no_entry_and_names_its_pages(tmp_path: Path) -> None:
    key = tmp_path / "key.json"
    key.write_text(json.dumps({"v009": [["Other.pdf", 3]]}))
    out = tmp_path / "out"
    visits = tmp_path / "visits.json"
    visits.write_text(json.dumps(RUN))
    assert km.main(["--visits", str(visits), "--key-pages", str(key), "--vids", "v009", "--out", str(out)]) == 0
    assert (out / "entries" / "v009.md").read_text() == "\n"
    report = json.loads((out / "match.json").read_text())
    assert report["v009"]["run_visits"] == [] and report["v009"]["key_pages_in_no_run_visit"] == [["other.pdf", 3]]
