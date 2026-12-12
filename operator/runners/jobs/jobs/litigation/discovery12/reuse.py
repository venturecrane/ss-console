"""A part of a case is read again only when its papers change (2026-12-11;
measured: $42 to $191 a status-list run, $417 for five runs in one cycle).

**A chunk is reused on its own.** ``carry`` reuses a whole case only while
every paper is unchanged, so one new paper on a large case read every chunk of
it again. Each chunk now has its own key (``chunk_key``: ``carry.key`` over that
chunk alone, so a one-chunk case's chunk key IS its case key), and a delivered
run keeps each chunk's audited result under it (``carry.record``'s
``chunks``). A later run puts a kept chunk's result in place of its three passes
(``place``); only the chunks whose papers changed are read. ``batch.chunk``
packs oldest first so a new paper changes only the newest chunk. A kept chunk
holding a "not yet due" answer whose day has passed is read again, as a case is.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..tools import dump
from . import batch, carry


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
