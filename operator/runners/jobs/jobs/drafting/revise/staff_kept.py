"""A staff edit made while a change was made is never lost (review r9, 2026-12-02).

Staff saved a document while the revision ran, and the change rewrites a
response they edited. CODE checks every sentence they wrote in it is still
there; a response that would lose one is named in ``held_for_smd`` and the job
stops before any upload (``set_run._plan``), the firm told nothing."""

from __future__ import annotations

from typing import Any

from ..paper import target as tg
from . import sections

#: The version a unit's plan was first made on, kept by ``set_run._rebase``
#: before staff's newer save is read over it.
PREV_MD = "base.prev.md"


def _said(text: str) -> list[str]:
    """A response's sentences as a reader sees them, without their end marks."""
    return [x.rstrip(".!?").strip() for x in sections.sentences(tg.plain(text))]


def check(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    """Drop the change from each response that would lose a staff sentence and
    name it in ``plan["held_for_smd"]``. FALSIFIER: the test with a plan that
    rewrites the staff's response files it without their sentence."""
    p = run._udir(k) / PREV_MD
    if not p.is_file():
        return
    try:
        was_doc: tg.Document | None = tg.read(p.read_text(encoding="utf-8"), run._hint(k))
    except tg.ResponsesUnread:
        was_doc = None  # unread: every sentence of the response counts as the staff's
    was = was_doc.by_number() if was_doc else {}
    for r in doc.responses:
        if r.number not in bodies:
            continue
        before = set(_said(was_doc.text_of(was[r.number]))) if was_doc and r.number in was else set()
        now = set(_said("\n\n".join(bodies[r.number])))  # whole sentences: one folded into a rewrite is lost
        lost = [x for x in _said(doc.text_of(r)) if x not in before and x not in now]
        if lost:
            del bodies[r.number]
            plan["why_changed"].pop(r.number, None)
            plan.setdefault("held_for_smd", []).append(r.number)
            run.log(f"  {run.units[k]['name']}: response {r.number}: the change would lose a staff edit; held for SMD")


__all__ = ["PREV_MD", "check"]
