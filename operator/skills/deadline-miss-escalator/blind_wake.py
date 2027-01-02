"""What the escalator hands the EMITTED_WAKE row about a decided wake.

The row itself is written by ``skill_helpers.try_write_emitted_wake`` (shared
with the verification tracker since the 2026-09-25 review); this skill hands it
``plan_counts`` below, which caps the way the wake line caps and fingerprints
the digest. A wake with no decision behind it is ``failure_note.py``, which both
skills carry.

Sibling module, path-loaded by ``pre_run.py`` (module-size ratchet:
``tests/operator-module-size.test.ts``), resolved from the synced skill dir
like ``dispatch_envelope.py`` and ``broker_writer.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # The skill's own pre_run module, which loads this file beside itself at
    # runtime; a type-only import so the WakeDecision annotation names a real
    # class (pyright 2026-09-10: it was an undefined name).
    from pre_run import WakeDecision

import hashlib
import json

#: Mirrors pre_run._MAX_SERIALIZED_PLANS. Duplicated deliberately: the
#: sibling must load standalone, and a drift here shows up as a plan-count
#: disagreement between the row and the wake line, which the escalator
#: suite asserts field for field.
_MAX_SERIALIZED_PLANS = 50


def plan_counts(decision: "WakeDecision") -> dict:
    """The cap's own accounting, computed the one way ``_emit_wake`` computes it.

    Duplicating the slice in the audit path would let the row and the wake line
    disagree about how much was handed over — a discrepancy nobody would look
    for, in the one record kept to catch discrepancies.
    """
    counts: dict = {}
    if decision.plans:
        emitted = len(decision.plans[:_MAX_SERIALIZED_PLANS])
        counts = {
            "plans_total": len(decision.plans),
            "plans_emitted": emitted,
            "plans_truncated": emitted < len(decision.plans),
        }
    if decision.digest is not None:
        # ss #2405: the projection's fingerprint + headline counts go on the
        # EMITTED_WAKE row, so a post-hoc audit pass can diff the SENT digest
        # against what the gate projected — the copy-verbatim contract's
        # enforcement seam (a SKILL.md sentence alone is the mechanism that
        # already failed).
        canonical = json.dumps(decision.digest, sort_keys=True, separators=(",", ":"))
        counts["digest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        counts["digest_needs_you"] = len(decision.digest.get("needs_you") or [])
        admin = decision.digest.get("admin_confirms") or {}
        counts["digest_admin_total"] = int(admin.get("total") or 0)
    return counts
