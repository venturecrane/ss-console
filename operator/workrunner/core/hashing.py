"""Canonical JSON and the hashes the memo keys on. Builder A owns this file.

``step_input_hash`` is the plan's input hash: the step's rev, the values of
its reads, the result hash of each step in its after, and what it consumed
(answers, clearance). The fingerprints of library documents a step read are
known only after it runs; they are saved with the result and compared when a
re-run decides whether the result still holds (builder A).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical(value: Any) -> str:
    """One spelling per value: sorted keys, no spaces, unicode as itself."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_of(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def step_input_hash(
    rev: int, reads: dict[str, Any], after_hashes: dict[str, str], consumed: dict[str, Any] | None = None
) -> str:
    return sha256_of({"rev": rev, "reads": reads, "after": after_hashes, "consumed": consumed or {}})


def request_hash(request: dict[str, Any]) -> str:
    return sha256_of(request)
