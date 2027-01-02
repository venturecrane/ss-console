"""What proves one installed rule a duplicate of another (2026-12-02, review r28).

Reach alone proves nothing: two rules of the same reach may say different
things. A retire is allowed on one proof only, read off the rules' stored words
(``wording.json``, the text the kinds read): ``same_words``, the two texts equal
once spacing, case and curly quotes are folded (``rule_record_words.fold``).

A rule that only seems to point back at another ("this applies to every
response") is NOT retired: no list of harmless words can tell a pointer from a
new instruction ("Please send us each draft" passed one), so such a rule is a
case for the firm to state again, never for SMD to retire (review r28).

The root intake makes the same check on the vault's own copy
(``establish_intake/retire.py``), so the broker's word alone deletes nothing.

``rules_without_code`` (the firm's drafting file, read by root and sent by the
command): a retired id, or an id it replaces, that a task stops on must leave
the survivor stopping on at least the same set types, or the stop is lost.

The fingerprint is the first 12 hex of the sha256 of the retired rule's folded
words: the dry run prints it, ``--confirm`` must name it (``--expect``), so a
mistyped id is never confirmed blind. Ids and digests only; never a rule's words.

THE FIRM'S LATEST WORD (review r28, item 5). A task ranks two rules by when each
was said (``at``). Retiring the NEWER copy would leave only the older date, so
a different rule stated between the two copies would outrank what the firm said
last. So when the retired copy is newer, the survivor takes its date and its
place in the list (what the tasks' own ``firm_wording.fold`` does with two rows
of the same words). ``later`` says which; a date that cannot be read refuses.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from core.knowledge_base.rule_record_words import fold

SAME_WORDS = "same_words"


def fingerprint(text: Any) -> str:
    return hashlib.sha256(fold(str(text or "")).encode("utf-8")).hexdigest()[:12]


def match(retired: dict[str, Any], survivor: dict[str, Any]) -> str | None:
    """``same_words``, or None when nothing proves a duplicate."""
    gone, kept = fold(str(retired.get("text") or "")), fold(str(survivor.get("text") or ""))
    return SAME_WORDS if gone and gone == kept else None


def _when(at: Any) -> datetime | None:
    try:
        got = datetime.fromisoformat(str(at or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def later(retired: dict[str, Any], survivor: dict[str, Any]) -> bool | None:
    """True when the retired copy was said after the survivor, False when not,
    None when either date cannot be read."""
    gone, kept = _when(retired.get("at")), _when(survivor.get("at"))
    return None if gone is None or kept is None else gone > kept


def lost_stops(listed: Any, retired: dict[str, Any], survivor: dict[str, Any]) -> list[str]:
    """Each set type a ``rules_without_code`` entry stops on for the retired rule
    (its id or an id it replaces) that no entry for the survivor stops on."""
    entries = [e for e in listed or [] if isinstance(e, dict)]

    def stops(rule: dict[str, Any]) -> set[str]:
        ids = {str(rule.get("rule_id") or ""), *map(str, rule.get("aliases") or ())}
        return {str(t) for e in entries if str(e.get("rule_id")) in ids for t in e.get("set_types") or ()}

    return sorted(stops(retired) - stops(survivor))


__all__ = ["SAME_WORDS", "fingerprint", "later", "lost_stops", "match"]
