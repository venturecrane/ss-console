"""One page's transcription request, and the reading of its reply.

Every page is one independent request. Every page's reply carries a REQUIRED
field, ``HANDWRITING: yes|no``; a page with any handwritten value is marked
``[handwritten]``, and a reply missing the field is treated as handwritten. A
page that cannot be transcribed is recorded as such (``FAILED`` / ``REFUSED``),
never silently dropped.
"""

from __future__ import annotations

import base64
import re
from typing import Any

from tasks import llm
from document_deliverables.matter_file.papers import policy as matter_policy

MAX_TOKENS = 8000
IMAGE_B64_LIMIT = 4_500_000  # the API judges the encoded size
#: The chronology's transcription prompt (its row in ``matter/policy``).
SYSTEM = matter_policy.RECORD_SYSTEM
USER_TEXT = matter_policy.RECORD_USER_TEXT
FAILED = "[page transcription failed]"
REFUSED = "[page transcription refused]"
HANDWRITING = re.compile(r"^\s*HANDWRITING:\s*(yes|no)\s*$", re.I | re.M)


def split_handwriting_field(text: str) -> tuple[str | None, str]:
    """(``yes``/``no`` or None when the reply carries no field, the reply with
    the field line removed). The chronology turns
    the field into its page mark (:func:`handwriting_field`)."""
    m = HANDWRITING.search(text[:200]) if text else None
    if m is None:
        return None, text
    return m.group(1).lower(), (text[: m.start()] + text[m.end() :]).strip("\n")


def handwriting_field(text: str) -> str:
    """The transcription with its required HANDWRITING field turned into the
    page mark downstream reads (``update/handwritten.MARK`` first, or
    nothing). A reply WITHOUT the field is marked handwritten: the field is
    required, a model that drops it was not asked an optional question, and
    an unmarked handwritten page is the defect this exists for (a flowsheet
    whose blood pressure read 102/102 for 142/102, 2026-10-13)."""
    if text in (FAILED, REFUSED):
        return text
    answer, body = split_handwriting_field(text)
    return body if answer == "no" else "[handwritten]\n" + body


def render_page(page: Any, log, name: str, pno: int) -> str:
    """Base64 PNG of one page, stepped down until it fits the API limit.

    The predictor is rendered pixel area, not source bytes: a phone photo
    opened as a document gets upscaled by its DPI metadata (1448x2573 became
    2263x4021, 17 MB of base64 against a 5 MB limit), and a photograph's PNG
    entropy can encode a 2000px render past the limit anyway. So cap the
    dimensions, then check the ENCODED size and step down until it fits."""
    rect = page.rect
    base = 150 * max(rect.width, rect.height) / 72.0
    b64 = ""
    for cap in (2000.0, 1500.0, 1100.0, 800.0):
        dpi = int(150 * min(1.0, cap / base)) if base > 0 else 150
        pix = page.get_pixmap(dpi=max(dpi, 30))
        b64 = base64.b64encode(pix.tobytes("png")).decode()
        if len(b64) <= IMAGE_B64_LIMIT:
            break
        log(f"  {name[:30]} p{pno}: render at cap {cap:.0f} encodes to {len(b64) / 1e6:.1f} MB, stepping down")
    return b64


def page_item(rec: dict[str, Any], pno: int, b64: str) -> llm.Item:
    return llm.Item(
        custom_id=f"{rec['id']}-p{pno}",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                    {"type": "text", "text": USER_TEXT},
                ],
            }
        ],
        meta={"id": rec["id"], "page": pno, "name": rec["name"]},
    )


def _image_bytes(item: llm.Item) -> int:
    """The encoded picture an item carries (``page_item``)."""
    return len(item.messages[0]["content"][0]["source"]["data"])
