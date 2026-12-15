"""The second agent's note in a document job (workrunner core/second.py), and code's guard on what it clears.

When a draft or revision run fails (``work_failed``, marked ``second = true`` in each kind.toml), the runner
may consult a second agent, which sends the step back to run again with a short note for the drafter. Here:

- ``with_note``: the note joins the drafter's brief (a draft or a revision run, never a check run), only while
  the step's newest clearance is the second agent's (``Ctx.second_note``); a person's words never do.
- ``shorter``: a rerun the second agent cleared is never filed with less than the run it set aside. Code
  compares the new result.json with the held run's: fewer documents, fewer listed requests or fewer exhibits
  is the stop ``shorter_than_held`` (a person looks). A hold is never cleared by producing less.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

#: How the note is put to the drafter, after the task: plain words about how to do the task, nothing more.
NOTE = (
    "\n\nAn earlier run of this task did not finish. A reviewer who looked at that run says, about how to do "
    "the task (never a fact about the matter):\n{note}\n"
)
RESULT = "result.json"

Counts = tuple[int, int, int]


def note_of(second: dict[str, Any] | None) -> str | None:
    """The note itself, or None when the step's newest clearance is not the second agent's."""
    note = (second or {}).get("note")
    return note if isinstance(note, str) and note.strip() else None


def with_note(brief: str, second: dict[str, Any] | None) -> str:
    """The drafter's brief with the second agent's note, or as it was."""
    note = note_of(second)
    return brief + NOTE.format(note=note) if note else brief


def counts(
    result: dict[str, Any], listed: Callable[[dict[str, Any]], list[dict[str, Any]]], exhibits: Callable[..., list]
) -> Counts:
    """(documents, listed requests, exhibits) a result.json names."""
    docs = listed(result)
    requests = sum(len(d["requests"]) for d in docs if isinstance(d.get("requests"), list))
    return len(docs), requests, len(exhibits(result))


def held_counts(
    second: dict[str, Any] | None,
    read: Callable[[Any], bytes],
    listed: Callable[[dict[str, Any]], list[dict[str, Any]]],
    exhibits: Callable[..., list],
) -> Counts | None:
    """The most each count reached across the result.json files of the runs the second agent set aside, or
    None when it cleared nothing or those runs left no readable result.json."""
    if note_of(second) is None:
        return None
    found: list[Counts] = []
    for ref in (second or {}).get("held") or []:
        if not isinstance(ref, dict) or str(ref.get("name", "")).rsplit("/", 1)[-1] != RESULT:
            continue
        try:
            value = json.loads(read(ref))
        except Exception:  # noqa: BLE001 - a held file that cannot be read compares with nothing
            continue
        if isinstance(value, dict):
            found.append(counts(value, listed, exhibits))
    if not found:
        return None
    return (max(c[0] for c in found), max(c[1] for c in found), max(c[2] for c in found))


def shorter(now: Counts, held: Counts | None) -> str | None:
    """The tried line when the rerun names fewer of anything than the held run, else None."""
    if held is None:
        return None
    words = ("documents", "requests", "exhibits")
    less = [f"{w} {n} < {h}" for w, n, h in zip(words, now, held, strict=True) if n < h]
    return "; ".join(less) or None
