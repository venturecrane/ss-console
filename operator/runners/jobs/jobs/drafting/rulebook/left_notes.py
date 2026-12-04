"""What the firm-rules stage could not confirm, as attorney-notes lines and as
the delivered reason (rule keeper R1, 2026-12-04).

The stage never halts a request over one of the firm's rules: a rule it could
not confirm on a response is a LEFT row (``types.Left``) with one of
:data:`CODES`, and the document is delivered with a line naming the rule by its
own stored words. The lines are code's fixed phrasing around those words, never
model text and never the firm's wording made up: they say "not confirmed",
except where the whole document went out as given, where "left as drafted" (or
"as filed") is true.

One writer for both lanes: a first draft's notes (``stage``) and a revision's
(``revise/notes_book.unit_lines``).

The delivered reason (:func:`reason`) leads with a defect code when there is one
(:data:`DEFECTS`), so the hourly triage's first-colon read and the 480-character
cut never hide it; a left row and nothing worse ends ``rule_left``, which never
pages SMD (``work_health_drafting.noted``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

SHARED = "shared_sentence"
UNCHECKED_GRID = "rule_unchecked_grid"
UNCHECKED_READ = "rule_unchecked_read"
UNMET_CONFLICT = "rule_unmet_conflict"
UNMET_RECHECK = "rule_unmet_recheck"
#: The left reasons this module words, grouped by rule (every other left reason
#: keeps its own per-response line, ``stage.NOTES``).
CODES = (SHARED, UNCHECKED_GRID, UNCHECKED_READ, UNMET_CONFLICT, UNMET_RECHECK)
#: The left reasons that are a defect of ours, named in the delivered reason
#: first, in this order (``work_health_drafting``: each named every time).
DEFECTS = (UNMET_CONFLICT, UNMET_RECHECK, UNCHECKED_READ, UNCHECKED_GRID)
#: A delivered job with a firm rule left and no defect.
RULE_LEFT = "rule_left"

#: Each code's line. ``{items}``: "Response 3" or "Responses 3, 4"; ``{rule}``:
#: the rule named by its stored words; ``{word}``: "drafted" or "filed".
LINES: dict[str, str] = {
    SHARED: (
        "{items}: {rule} was not confirmed; the sentence the rule would remove also says something else, "
        "so it was left."
    ),
    UNCHECKED_GRID: "{rule} was not confirmed on this document; which responses it applies to could not be checked.",
    UNCHECKED_READ: "The firm's rules were not checked on this document.",
    UNMET_CONFLICT: (
        "{items}: {rule} was not confirmed; it would contradict what the response says or another of the firm's rules."
    ),
    UNMET_RECHECK: "{rule} was not confirmed on {items_lower}, and this document is left as {word}.",
}
#: What a clause that is not a recorded rule is named by.
_ASKED = {"email": "the change the request asks", "letter": "the change the other side's letter asks"}
_SENTENCE_END = re.compile(r"[.!?][\"”')\]]*(?=\s|$)")


def words(text: str) -> str:
    """A rule's stored words, capped at its first sentence's end, quoted so
    the notes checks read them as quoted (``wording._QUOTED``)."""
    t = " ".join(str(text or "").split())
    m = _SENTENCE_END.search(t)
    t = t[: m.end()] if m else t
    t = re.sub(r"[{}]{2,}", "", t).replace('"', "'").replace("“", "'").replace("”", "'")
    return f'"{t}"'


def name(source: str, rules: dict[str, dict[str, Any]]) -> str:
    """How a line names the rule behind a row: the firm's rule by its stored
    words (its id when none are stored), or the request or letter that asked."""
    if source in _ASKED:
        return _ASKED[source]
    rid = source.removeprefix("rule:")
    text = str((rules.get(rid) or {}).get("text") or "")
    return f"the firm's rule {words(text)}" if text.strip() else f"the firm's rule {rid}"


def _items(numbers: list[str]) -> str:
    nums = [n for n in dict.fromkeys(numbers) if n]
    return ("Response " if len(nums) == 1 else "Responses ") + ", ".join(nums)


def lines(rows: Iterable[tuple[str, str, str]], rules: dict[str, dict[str, Any]], word: str) -> list[str]:
    """One line per (code, rule) for ``rows`` of (item, reason, source) whose
    reason is one of :data:`CODES`, in the order first seen; one line in all
    for an unread rule set. Rows of any other reason are not this module's."""
    groups: dict[tuple[str, str], list[str]] = {}
    for item, code, source in rows:
        if code in CODES:
            groups.setdefault((code, "" if code == UNCHECKED_READ else source), []).append(str(item))
    out = []
    for (code, source), items in groups.items():
        it = _items(items)
        said = name(source, rules) if source else ""
        line = LINES[code].format(items=it, items_lower=it[0].lower() + it[1:], rule=said, word=word)
        out.append(line[0].upper() + line[1:])
    return out


def firm(source: str) -> bool:
    """Whether a left row is the firm's rule (never the request's or a letter's ask)."""
    return str(source).startswith("rule:")


def reason(rows: Iterable[tuple[str, str, str, str]], other: str | None) -> str | None:
    """A delivered verdict's reason from the firm-rule rows left, as (document,
    item, reason, source), around ``other`` (the lane's own reason): a defect
    first, then ``other``, then ``rule_left`` when a rule was left and nothing
    worse. None when nothing was left and ``other`` is None."""
    mine = [r for r in rows if firm(r[3])]
    said = "; ".join(f"{d} No. {i} ({c}, {s})" if i else f"{d} ({c}, {s})" for d, i, c, s in mine)
    codes = {r[2] for r in mine}
    lead = next((c for c in DEFECTS if c in codes), None)
    head = f"{lead}: {said}"[:300] if lead else None
    tail = f"{RULE_LEFT}: {said}"[:300] if mine and not lead else None
    return "; ".join(x for x in (head, other, tail) if x) or None


#: Where a first draft's gate keeps each unit's firm-rule rows left (one file per
#: unit: units gate at once), for the delivered reason (:func:`kept`).
DIR = "rulebook/left"


def keep(data: Path, key: str, rows: Iterable[tuple[str, str, str]]) -> None:
    """Unit ``key``'s rows left, as (item, reason, source); a unit with none
    keeps no file (a gate done again that leaves nothing removes its own)."""
    from .reading import save

    stem = re.sub(r"[^\w.-]", "_", key) or "doc"
    p = Path(data) / DIR / f"{stem}.json"
    got = [list(r) for r in rows]
    if got:
        save(p, json.dumps({"key": key, "left": got}))
    else:
        p.unlink(missing_ok=True)


def kept(data: Path) -> list[tuple[str, str, str, str]]:
    """Every unit's rows left (:func:`keep`), as (document, item, reason, source)."""
    out: list[tuple[str, str, str, str]] = []
    d = Path(data) / DIR
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out += [(str(raw.get("key") or p.stem), str(i), str(c), str(s)) for i, c, s in raw.get("left") or []]
    return out
