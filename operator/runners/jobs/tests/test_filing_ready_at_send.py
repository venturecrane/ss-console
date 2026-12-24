"""A standing-folder filing makes its bytes ready at the last step before they leave, and records their hash after
(review of #4869): a resume across the release that added the hidden-data reset files the ready bytes (here: the
thumbnail gone), not the raw ones whose hash an earlier attempt recorded before any send. Only bytes a send already
took keep what they were. What depends on where the file came from was decided by the route that knows it.
Every name, id and byte is invented."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

from jobs import filing
from jobs_testkit import FakeSeat

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml", f"<w:document {W}><w:body><w:p><w:r><w:t>List</w:t></w:r></w:p></w:body></w:document>"
        )
        z.writestr("docProps/thumbnail.jpeg", b"a picture of the first page")
    return buf.getvalue()


def test_a_hash_recorded_before_any_send_is_not_a_reason_to_file_raw_bytes(tmp_path: Path) -> None:
    raw, local = _docx(), tmp_path / "List.docx"
    local.write_bytes(raw)
    record = tmp_path / "delivery.json"
    record.write_text(json.dumps({"name": "List.docx", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}))
    seat = FakeSeat([], [], {})
    try:
        filing.file_into_standing_folder(seat, "M-1", "Lists", local, tmp_path, lambda _l: None, pause=0, tries=1)
    except filing.FilingFailed:
        pass  # the fake's read-back may stay short; what was sent and recorded is the point
    blob = local.read_bytes()
    assert [s["size"] for s in seat.sent if s.get("name") == "List.docx"] == [len(blob)]
    doc = json.loads(record.read_text())
    assert "docProps/thumbnail.jpeg" not in zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert doc["sha256"] == hashlib.sha256(blob).hexdigest() != hashlib.sha256(raw).hexdigest()
