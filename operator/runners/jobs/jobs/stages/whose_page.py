"""Whose page is it: a model looking at the page PICTURE says whose record it is. Paid, one page per request.

WHY (2026-11-22). Nine entries citing a household member's pages were delivered in two chronologies; text rules
(labelled dates of birth and "Patient:" names) caught none of them. A paid proof on the page pictures (Opus 5.5,
one page per request, this prompt) caught 15 of 15 other-person pages and read 0 of 77 client pages as another
person's, at about $0.0134 a look.

The drafting lane's exhibit reads ask it (``drafting/exhibit_reads.py``, ``exhibit_stage.py``): the model reads,
code decides. The answer carries no name or date (the prompt forbids it, and only the codes are kept). The
chronology review that first asked it went with the seat's chronology run (2026-12-12).
"""

from __future__ import annotations

import hashlib
import json
import re

from ..medchron.prompts import raw
from ..medchron.config import IDENTITY_MODEL

PROMPT = "whose-page-system"
#: The model the proof measured.
DEFAULT_MODEL = IDENTITY_MODEL
MAX_TOKENS = 400
SUBJECTS = ("client", "other", "both", "none", "unreadable")
BASES = ("dob", "name", "dob_and_name", "account", "none")
UNREADABLE = "unreadable"
#: One look, priced for the limits: a page picture and the short system
#: prompt in, a one-line answer out. At Opus 5.5's rates ($4/$20 per
#: million) this is about $0.0132, against $0.0134 measured on the proof.
LOOK_IN_TOKENS, LOOK_OUT_TOKENS = 2_800, 100
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)


def system() -> str:
    return raw(PROMPT).strip()


def prompt_sha() -> str:
    return hashlib.sha256(system().encode()).hexdigest()[:12]


def parse(text: str) -> str | None:
    """The reply's subject, or None when it is not the answer asked for: a
    code fence is stripped, then the JSON must be an object with a known
    subject and basis."""
    m = _FENCE.match(text or "")
    try:
        got = json.loads(m.group(1) if m else text or "")
    except ValueError:
        return None
    if not isinstance(got, dict) or got.get("subject") not in SUBJECTS or got.get("basis") not in BASES:
        return None
    return str(got["subject"])
