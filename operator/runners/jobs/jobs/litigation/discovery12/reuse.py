"""Two costs of the breakdown's reads, cut without touching what is checked
(2026-12-11; measured: $42 to $191 a run, $417 for five runs in one cycle).

**A chunk is reused on its own.** ``carry`` reuses a whole case only while
every paper is unchanged, so one new paper on a large case read every chunk of
it again. Each chunk now has its own key (``chunk_key``: ``carry.key`` over that
chunk alone, so a one-chunk case's chunk key IS its case key), and a delivered
run keeps each chunk's audited result under it (``carry.record``'s
``chunks``). A later run puts a kept chunk's result in place of its three passes
(``place``); only the chunks whose papers changed are read. ``batch.chunk``
packs oldest first so a new paper changes only the newest chunk. A kept chunk
holding a "not yet due" answer whose day has passed is read again, as a case is.

**Verify and audit get the cited papers whole, the rest by their openings.**
The three passes of a chunk run as three batches hours apart, so no prompt
cache can carry a chunk (up to 360,000 characters) from one to the next; each
pass sent it in full. A check pass now gets every paper the result cites in
full, and every other paper of the chunk by its first ``OPENING`` characters
(its caption and title: what it is, which set it answers), so an empty section
or a "no" response can still be checked against what the chunk holds.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..tools import dump
from . import batch, carry

#: Characters of an uncited paper a check pass sees: its caption and title.
OPENING = 3000
MORE = "\n[... the rest of this paper is not sent to this check; the result cites nothing in it ...]"
NOTE = (
    "\nThe papers the result cites are given whole; every other paper of this part is given by its opening, "
    "enough to see what it is and which set it serves."
)
#: The audit's effort, said: claude-opus-5-5's default, which the lane-prefixed
#: stage name never got from the doorway's table (``llm.EFFORT_DEFAULTS``).
EFFORT = {"audit": "medium"}


def cited(result: Any) -> set[str]:
    """Every file id a result's sources name."""
    out: set[str] = set()
    if isinstance(result, dict):
        src = result.get("source")
        if isinstance(src, dict) and src.get("file_id"):
            out.add(str(src["file_id"]))
        for v in result.values():
            out |= cited(v)
    elif isinstance(result, list):
        for v in result:
            out |= cited(v)
    return out


def excerpted(ctx: Any, docs: list[tuple[int, str]], result: dict[str, Any]) -> list[tuple[int, str]]:
    """A check pass's papers: the cited whole, the others by their openings."""
    ids = cited(result)
    out = []
    for n, text in docs:
        whole = str(ctx.refs[n].get("id")) in ids or len(text) <= OPENING
        out.append((n, text if whole else text[:OPENING] + MORE))
    return out


def chunk_key(ctx: Any, docs: list[tuple[int, str]], how: str) -> str:
    return carry.key(ctx, [docs], how)


def place(run: Any, mid: str, saved: dict[str, Any] | None, how: str, today: dt.date) -> list[int]:
    """Write a kept chunk's audited result as this run's audit answer for
    every chunk whose key a saved record holds; returns those chunk numbers."""
    kept = (saved or {}).get("chunks") or {}
    if not kept:
        return []
    ctx, parts = run._chunks(mid)
    done = []
    for k, docs in enumerate(parts):
        res = kept.get(chunk_key(ctx, docs, how))
        if not isinstance(res, dict) or carry._stale(res, today):
            continue
        dump(run._mfile(mid, batch.FILE.format(p="audit", k=k)), {"result": res, "overturns": [], "kept": True})
        done.append(k)
    return done


def chunks_of(run: Any, mid: str, how: str) -> dict[str, Any]:
    """Each chunk's audited result this run holds, under its chunk key."""
    ctx, parts = run._chunks(mid)
    out = {}
    for k, docs in enumerate(parts):
        got = run._mjson(mid, batch.FILE.format(p="audit", k=k))
        if isinstance(got, dict) and isinstance(got.get("result"), dict):
            out[chunk_key(ctx, docs, how)] = got["result"]
    return out
