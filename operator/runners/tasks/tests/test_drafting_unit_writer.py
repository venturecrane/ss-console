"""A touched unit's pack (``response_scope``): ranked by the unit's words and read from its records; a production unit reads the inventory. Every value invented."""

from __future__ import annotations

import json
from pathlib import Path

from tasks.drafting import response_scope as rs

#: The digest of every request a first draft's compose and format repair sent
#: for the fixed inputs below, taken on the code before ``write_units`` existed
#: (feat/job-runner-reader at 684fce379). A change to it changes what every
#: first draft sends the model.
#: A 40+ character quotation the record does not hold: the mechanical check refuses it.


#: An audit that finds nothing: no rows, and the closing tally.


#: A cap no test run here reaches.


# ---- 4. no records in scope, over the cap ---------------------------------------------------------------


def _corpus(tmp_path: Path, files: list[tuple[str, str, str, list[str]]]) -> Path:
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True, exist_ok=True)
    rows = []
    for fid, name, folder, pages in files:
        p = data / "text" / f"{fid}.txt"
        p.write_text("".join(f"[p.{i}]\n{t}\n" for i, t in enumerate(pages, 1)), encoding="utf-8")
        rows.append({"id": fid, "name": name, "folder": folder, "ext": ".pdf", "pages": len(pages),
                     "transcribe": [], "text_path": str(p), "chars": 0, "source_path": str(p)})  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return data


def test_a_touched_pack_is_ranked_by_the_units_words_and_reads_the_records(tmp_path):
    data = _corpus(tmp_path, [("m", "ER record.pdf", "/Medical", ["Seen for neck pain at the clinic."])])
    rs.scope(data, None, [{"key": "", "variant": "special_interrogatories"}])
    pack = rs.touched_pack(data, "special_interrogatories", "State each provider.", "Add the clinic visit.")
    assert "neck pain" in pack.text and pack.pages_read == 1 and rs.hold_reason(pack) is None
    assert rs.unit_terms("SPECIAL INTERROGATORY: Identify the Exampletown clinic visit") == ["exampletown", "clinic"]


def test_a_production_unit_reads_the_inventory_and_an_empty_file_holds(tmp_path):
    data = _corpus(tmp_path, [("m", "ER record.pdf", "/Medical", ["Seen."])])
    rs.scope(data, None, [{"key": "", "variant": "requests_for_production"}])
    pack = rs.touched_pack(data, "requests_for_production", "x", "y")
    assert "| ER record.pdf |" in pack.text and rs.hold_reason(pack) is None
    (data / "scope.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    assert rs.hold_reason(rs.touched_pack(data, "requests_for_production", "x", "y")) == "unread"
