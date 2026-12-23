"""The checking agent's row files (check_agent.py): the bound of two send-backs, the quote file, and the one-check-at-
a-time lock of a row.

THE BOUND (:func:`bound`, ``<home>/check-seen.json``). Each refusal by its key (the question's: for facts the page's
side of the dispute and the disputed value, facts_dispute ``dispute_key``, never a paragraph number, so a rewording or a
renumbering does not reset it; and, for a valued fact, its page's side alone, ``page_key``, so a new wrong value at each
revision still ends; the higher of the two counts stands) to ``[count, digest, ending]``: the count rises only when the staged file's content
or the lead's ending (the handover result the check was given) differs from the one last counted, so a fix attempt
or a new ending each count once, and the lead's own idle re-check of the same file and result never advances it. Past
check_questions ``REFUSALS`` it stands as the question's note. A check that read every unit drops the keys of its
question it did not find again, except one it could not confirm for want of room (``held``).

THE QUOTE FILE (:func:`quotes`, ``<home>/facts-check.txt``): one numbered line per refusal and standing note, the
lines of every question in order (each question's ``say`` names its own line); written or removed on every path a
check returns by, so a ``say`` never points at a stale line.

THE LOCK (:func:`row_lock`): one check of a row at a time; a second concurrent one is told so, and pays nothing.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from workrunner_adapters.check_questions import REFUSALS, Question

SEEN, QUOTES, LOCK = "check-seen.json", "facts-check.txt", ".check.lock"


def seen(home: Path) -> dict[str, list[Any]]:
    """``check-seen.json`` as ``{key: [count, digest, ending]}``; an older entry has no digest or ending."""
    try:
        got = json.loads((home / SEEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[Any]] = {}
    for k, v in got.items() if isinstance(got, dict) else []:
        if type(v) is int:
            out[k] = [v, "", ""]
        elif isinstance(v, list) and len(v) in (2, 3) and type(v[0]) is int and all(isinstance(x, str) for x in v[1:]):
            out[k] = [v[0], v[1], v[2] if len(v) == 3 else ""]
    return out


def bound(home: Path, q: Question, refusals: list[dict[str, Any]], whole: bool, offset: int = 0, ending: str = "",
          held: frozenset[str] | set[str] = frozenset()
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:  # fmt: skip
    """(refusals still sent back, those that stand as notes, the quote lines), the lines numbered from ``offset + 1``
    (module doc). ``held``: keys of refusals this check could not settle (no room to confirm), kept as they were."""
    before, now = seen(home), {}
    mine = f"{q.name}:"
    out, stands, quotes = [], [], []
    for r in refusals:
        digest, n = str(r.get("_digest", "")), 0
        for k in [mine + str(r["key"]), *([mine + str(r["_page_key"])] if r.get("_page_key") else [])]:
            if k not in now:  # the same sentence in two paragraphs is one fact: one count, each sent back
                count, was, ended = before.get(k, [0, "", ""])
                c = count if count and digest and was == digest and ended == ending else count + 1
                now[k] = [min(c, REFUSALS + 1), digest, ending]
            n = max(n, now[k][0])  # the dispute's count, or its page's (a new wrong value each time)
        quotes.append(q.quote(r) if q.quote else "")
        at = f"Line {offset + len(quotes)} of {QUOTES} in this row's folder gives what the page prints."
        if n > REFUSALS:
            keep = {x: r[x] for x in ("file", "part", "paragraph", "section", "table", "reference", "page", "what")
                    if x in r}  # fmt: skip
            stands.append({"code": q.stands, **keep, "was": r["code"], "say": f"{q.stands_say} {at}".strip()})
        else:
            out.append({**r, "say": f"{r.get('say', '')} {at} Sent back {n} of {REFUSALS}.".strip()})
    kept = {k: v for k, v in before.items() if not (whole and k.startswith(mine) and k[len(mine) :] not in held)} | now
    (home / SEEN).write_text(json.dumps(kept), encoding="utf-8")
    return out, stands, quotes


def quotes(home: Path, lines: list[str]) -> None:
    """The quote file: one numbered line each; gone when there are none."""
    path = home / QUOTES
    if not lines:
        path.unlink(missing_ok=True)
        return
    path.write_text("".join(f"{n}. {t}\n" for n, t in enumerate(lines, 1)), encoding="utf-8")


@contextlib.contextmanager
def row_lock(home: Path) -> Iterator[bool]:
    """Yields whether this is the row's only check now (an exclusive lock, never waited for)."""
    with open(home / LOCK, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


__all__ = ["LOCK", "QUOTES", "SEEN", "bound", "quotes", "row_lock", "seen"]
