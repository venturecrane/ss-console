"""The extracted pages' one writer (``extracted.jsonl``), and demand's page-reading rules under their old names."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.matter_file.papers.readable import (  # demand's rules (``matter/readable``), under the names it always used
    CONTROL_THRESHOLD as CONTROL_THRESHOLD,
    MIN_PAGE_CHARS as MIN_PAGE_CHARS,
    glyph_junk as glyph_junk,
    junk_page as junk_page,
    not_english as not_english,
)


def write_extracted(data: Path, rows: list[dict[str, Any]]) -> None:
    tmp = data / "extracted.jsonl.tmp"
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(data / "extracted.jsonl")
