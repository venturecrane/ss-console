"""What the firm-rules stage could not confirm, as attorney-notes lines and as
the delivered reason (rule keeper R1, 2026-12-04).

The stage never halts a request over one of the firm's rules: a rule it could
not confirm on a response is a LEFT row (``types.Left``) with one of
:data:`CODES`, and the document is delivered with a line naming the rule by its
own stored words. The lines are code's fixed phrasing around those words, never
model text and never the firm's wording made up: they say "not confirmed"
and why, never "left as drafted" or "as filed", which a revision with other
changes made would make false (review R1 F3, F5).

One writer for both lanes: a first draft's notes (``stage``) and a revision's
(``revise/notes_book.unit_lines``).

The delivered reason (:func:`compose`) is today's reason, byte for byte, when
no firm rule was left. When one was, a short mark of codes and counts follows
it (a defect code when there is one, :data:`DEFECTS`, else ``rule_left``), and
the free text before it is cut so the whole fits :data:`LIMIT` with every code
whole; the hourly triage names every SMD code in it
(``work_health_drafting.carried``, ``noted``). ``rule_left`` never pages SMD.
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
#: The after-draft check (``check.py``): a rule a reader found unmet that code
#: cannot make, and a check whose answer code refused.
UNMET_CHECKED = "rule_unmet_checked"
UNCHECKED_CHECK = "rule_unchecked_check"
#: The left reasons this module words, grouped by rule (every other left reason
#: keeps its own per-response line, ``stage.NOTES``).
CODES = (SHARED, UNCHECKED_GRID, UNCHECKED_READ, UNMET_CONFLICT, UNMET_RECHECK, UNMET_CHECKED, UNCHECKED_CHECK)
#: The left reasons that are a defect of ours, named in the delivered reason
#: first, in this order (``work_health_drafting``: each named every time).
DEFECTS = (UNMET_CONFLICT, UNMET_RECHECK, UNCHECKED_READ, UNCHECKED_GRID, UNMET_CHECKED, UNCHECKED_CHECK)
#: A delivered job with a firm rule left and no defect.
RULE_LEFT = "rule_left"

#: Each code's line. ``{items}``: "Response 3" or "Responses 3, 4"; ``{rule}``:
#: the rule named by its stored words.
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
    UNMET_RECHECK: "{rule} was not confirmed on {items_lower}; no change the firm's rules ask was made in this document.",
    UNMET_CHECKED: "{items}: {rule} was checked after drafting and is not met; it asks a change code cannot make.",
    UNCHECKED_CHECK: "{rule} was not confirmed on this document; the check after drafting could not be read.",
}
#: A firm rule's row left for one of the makers' own reasons (``stage.NOTES``
#: words the request's and the letter's): worded here, by the rule's words.
FIRM_LINES: dict[str, str] = {
    "phrase_missing": (
        "{items}: {rule} was not confirmed; the firm's standard wording has no sentence for the objection it asks."
    ),
    "exhibit_unresolved": "{items}: {rule} was not confirmed; the exhibit it names could not be matched to a file.",
    "no_transition": (
        "{items}: {rule} was not confirmed; the response has no transition and the firm's standard wording has none."
    ),
    "no_paragraph": "{items}: {rule} was not confirmed; the response has no sentence to place it by.",
    "empties_paragraph": "{items}: {rule} was not confirmed; removing the sentence would leave a paragraph empty.",
}
#: What a clause that is not a recorded rule is named by.
_ASKED = {"email": "the change the request asks", "letter": "the change the other side's letter asks"}
_SENTENCE_END = re.compile(r"[.!?][\"”')\]]*(?=\s|$)")
#: A short capitalised word before a full stop is an abbreviation ("Cal.",
#: "Proc.", "No."), never a sentence's end (review R1-8). A number before one
#: ends a sentence ("Request No. 5. Always ..."); a decimal ("2031.240") has no
#: space after its stop, so it never matches a sentence end at all.
_ABBREV = re.compile(r"\b[A-Z][A-Za-z]{0,4}$")
CAP = 160


def words(text: str) -> str:
    """A rule's stored words, capped at its first sentence's end and at
    :data:`CAP` characters (at a word, "..." marking the cut), quoted so the
    notes checks read them as quoted (``wording._QUOTED``)."""
    t = " ".join(str(text or "").split())
    for m in _SENTENCE_END.finditer(t):
        if not (m.group().startswith(".") and _ABBREV.search(t[: m.start()])):
            t = t[: m.end()]
            break
    if len(t) > CAP:
        t = t[:CAP].rsplit(" ", 1)[0].rstrip(",;:") + "..."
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


def worded(code: str, source: str) -> bool:
    """Whether this module words a row left: one of :data:`CODES`, or a firm
    rule's row of :data:`FIRM_LINES`. The rest keep ``stage.NOTES``'s line."""
    return code in CODES or (firm(source) and code in FIRM_LINES)


def lines(rows: Iterable[tuple[str, str, str]], rules: dict[str, dict[str, Any]]) -> list[str]:
    """One line per (code, rule) for ``rows`` of (item, reason, source) this
    module words (:func:`worded`), in the order first seen; one line in all for
    an unread rule set. Rows of any other reason are not this module's."""
    groups: dict[tuple[str, str], list[str]] = {}
    for item, code, source in rows:
        if worded(code, source):
            groups.setdefault((code, "" if code == UNCHECKED_READ else source), []).append(str(item))
    out = []
    for (code, source), items in groups.items():
        it = _items(items)
        said = name(source, rules) if source else ""
        line = {**FIRM_LINES, **LINES}[code].format(items=it, items_lower=it[0].lower() + it[1:], rule=said)
        out.append(line[0].upper() + line[1:])
    return out


def firm(source: str) -> bool:
    """Whether a left row is the firm's rule (never the request's or a letter's ask)."""
    return str(source).startswith("rule:")


#: The delivered reason's length: the ledger keeps no more (``outcome``).
LIMIT = 480
#: An exhibit hold's part of a reason that carries a mark (review N4, B).
PART = 200


def mark(rows: Iterable[tuple[str, str, str, str]]) -> str | None:
    """The firm-rule rows left, as (document, item, reason, source), as codes
    and counts only, never free text: the defect when there is one, else
    ``rule_left``, then each reason left with its count. None when no firm row."""
    counts: dict[str, int] = {}
    for _d, _i, c, s in rows:
        if firm(s):
            counts[c] = counts.get(c, 0) + 1
    if not counts:
        return None
    lead = next((c for c in DEFECTS if c in counts), RULE_LEFT)
    return f"{lead}: " + ", ".join(f"{c} {n}" for c, n in counts.items())


def compose(rows: Iterable[tuple[str, str, str, str]], hold: str | None, other: str | None) -> str | None:
    """A delivered verdict's reason: an exhibit ``hold`` (SMD's), then ``other``
    (the lane's own reason: what the firm is told and what else SMD owes), then
    the firm-rule :func:`mark`. With no firm row it is today's reason exactly
    (review R2-A). With one, the hold's text is cut to :data:`PART` and
    ``other``'s to what is left of :data:`LIMIT`, so every code stays whole."""
    m = mark(rows)
    if m is None:
        return "; ".join(x for x in (hold, other) if x) or None
    hold = hold[:PART] if hold else None
    room = LIMIT - len(m) - 2 - (len(hold) + 2 if hold else 0)
    other = other[: max(room, 0)] if other else None
    return "; ".join(x for x in (hold, other, m) if x)


def reason(rows: Iterable[tuple[str, str, str, str]], other: str | None) -> str | None:
    """:func:`compose` with no exhibit hold (a revision)."""
    return compose(rows, None, other)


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
