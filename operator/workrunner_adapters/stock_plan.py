"""The library keeper's choices from what it has read, as pure functions (stock_keeper.py, 2026-12-21).

What to judge, what the library already holds, and the picks to submit, built on the jobs runner's own rules
(``jobs.firmbase.own_papers``: ``kinds``, ``candidates``, ``plan``; ``jobs.firmbase.uploader``: ``Written``,
``own_owner``). No I/O and no seat call: the keeper reads, these decide, the keeper writes.

* :func:`wanted`: each kind's candidate files (named as the kind, not as unfinished) not yet judged at their
  version, each with what the seat needs to judge it: its ids, version, owner, whether it sits in the firm's
  Document Library (a copy the Operator put there on purpose, ``library_copy``) and the write record's rows
  for that file alone.
* :func:`held_items`: the examples the library holds that came from a firm's matter, to judge again.
* :func:`planned`: per kind, the judged picks newest first, less every file already submitted or refused,
  planned against the ledger (held and retired ids and digests, three per kind, set type and attorney counting
  what is held and what waits to install, :data:`BYTE_CAP` per kind counting what is held).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: Examples per (kind, set type, attorney).
TARGET = 3
#: The most bytes of examples per kind, held and planned together.
BYTE_CAP = 4 * 1024 * 1024
#: The submitted answers that hold a slot until the ledger shows the file.
HOLDING = ("installed", "accepted_pending_install", "timeout", "sending")


def recent_years() -> int:
    from jobs.firmbase.hunt import RECENT_YEARS

    return int(RECENT_YEARS)


@dataclass(frozen=True)
class Context:
    """What judging a file needs besides the file: the roster's attorneys, the write record, the Operator's
    own owner id (or None), the digests known to be the firm's own files, the Document Library's location."""

    roster: list[str]
    written: Any
    owner: str | None
    firm: frozenset[str]
    library: Mapping[str, str]


def written(rows: Iterable[Mapping[str, Any]], read: bool) -> Any:
    from jobs.firmbase.uploader import Written

    return Written.from_rows(rows) if read else Written.unread()


def owner(rows: Sequence[Mapping[str, Any]], record: Any, first_ts: str) -> tuple[str | None, str]:
    """The Operator's own owner id and its code (``uploader.own_owner``): the owners of the files it created,
    and of the files outside them saved before its write record began."""
    from jobs.firmbase.uploader import own_owner

    created = [r.get("ownerId") for r in rows if str(r.get("id")) in record.created]
    outside = [
        r.get("ownerId")
        for r in rows
        if first_ts and str(r.get("id")) not in record.created and str(r.get("dateCreated") or "") < first_ts
    ]
    return own_owner(created, outside)


def firm_digests(verdicts: Mapping[str, Any]) -> frozenset[str]:
    """The digests of files known to be the firm's own: each file judged not the Operator's. Never a held
    example's own digest: whether a held example is the Operator's is what its re-check asks."""
    return frozenset(str(v.get("sha256")) for v in verdicts.values() if v.get("ours") is False and v.get("sha256"))


def _slice(record: Any, fid: str) -> dict[str, Any]:
    """The write record's facts about one file, in the shape the seat rebuilds ``Written`` from."""
    digests = record.digests.get(fid)
    return {
        "read": bool(record.read),
        "created": [fid] if fid in record.created else [],
        "content": [fid] if fid in record.content else [],
        "digests": {fid: sorted(digests)} if digests else {},
    }


def library_copy(row: Mapping[str, Any], library: Mapping[str, str]) -> bool:
    mid, folder = str(library.get("matter_id") or ""), str(library.get("folder_id") or "")
    return bool(mid) and str(row.get("matter_id")) == mid and (not folder or str(row.get("folder_id") or "") == folder)


def _item(kind: str | None, row: Mapping[str, Any], ctx: Context, matter: str | None = None) -> dict[str, Any]:
    fid = str(row.get("id") or "")
    return {
        "kind": kind,
        "file_id": fid,
        "matter_id": str(matter or row.get("matter_id") or ""),
        "version": str(row.get("versionId") or ""),
        "saved": str(row.get("dateModified") or ""),
        "owner": str(row.get("ownerId") or "") or None,
        "library_copy": library_copy(row, ctx.library),
        "written": _slice(ctx.written, fid),
    }


def key(kind: str | None, row: Mapping[str, Any]) -> str:
    return f"{kind or ''}|{row.get('id')}|{row.get('versionId') or ''}"


def wanted(
    rows: Sequence[Mapping[str, Any]], ctx: Context, verdicts: Mapping[str, Any], counts: dict[str, int] | None = None
) -> list[dict[str, Any]]:
    """[{key, kind, item}] for each candidate not yet judged at its version, kinds in order, newest first."""
    from jobs.firmbase import own_papers

    out = []
    for kind in own_papers.kinds():
        for row in own_papers.candidates(kind, rows, counts):
            if key(kind, row) not in verdicts:
                out.append({"key": key(kind, row), "kind": kind, "item": _item(kind, row, ctx)})
    return out


def held_items(
    ledger: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], ctx: Context, verdicts: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """[{key, kind, item, cached}] for each held example from a firm's matter (its ``source_matter_id``, or its
    file in the listing). A file not in the listing has no version to cache by: it is judged every pass."""
    by_id = {str(r.get("id")): r for r in rows}
    out = []
    for e in ledger.get("examples") or []:
        fid = str(e.get("file_id") or "")
        row = by_id.get(fid)
        matter = str(e.get("source_matter_id") or "") or (str(row.get("matter_id")) if row else "")
        if not fid or not matter:
            continue
        k = key(None, row) if row else ""
        item = _item(None, row or {"id": fid}, ctx, matter)
        out.append({"key": k, "kind": str(e.get("kind") or ""), "item": item, "cached": bool(k) and k in verdicts})
    return out


def _slots(ledger: Mapping[str, Any], submitted: Mapping[str, Any]) -> tuple[set[str], set[str], dict, dict, set[str]]:
    """(held ids and digests, retired ids and digests, counts held per slot, bytes held per kind, refused ids)."""
    from operator_connector_sdk.library.caller import attorney_key

    held: set[str] = set()
    counts: dict[tuple[str, str | None, str], int] = {}
    size: dict[str, int] = {}
    for e in ledger.get("examples") or []:
        held |= {str(e.get("file_id") or ""), str(e.get("sha256") or "")}
        slot = (str(e.get("kind") or ""), e.get("set_type") or None, attorney_key(e.get("attorney")))
        counts[slot] = counts.get(slot, 0) + 1
        size[slot[0]] = size.get(slot[0], 0) + int(e.get("size") or 0)
    retired = {
        str(s.get(k) or "") for s in ledger.get("superseded") or [] if s.get("retired") for k in ("file_id", "sha256")
    }
    refused: set[str] = set()
    for fid, s in submitted.items():
        if s.get("status") not in HOLDING:
            refused.add(fid)
        elif fid not in held and s.get("sha256") not in held:
            held |= {fid, str(s.get("sha256") or "")}
            slot = (str(s.get("kind") or ""), s.get("set_type") or None, str(s.get("attorney_key") or ""))
            counts[slot] = counts.get(slot, 0) + 1
    return held - {""}, retired - {""}, counts, size, refused


def planned(
    rows: Sequence[Mapping[str, Any]],
    ledger: Mapping[str, Any],
    verdicts: Mapping[str, Any],
    submitted: Mapping[str, Any],
    counts: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """The picks to submit, as dicts of ``own_papers.Pick``'s fields, every kind's in turn."""
    from jobs.firmbase import own_papers

    held, retired, held_counts, held_bytes, refused = _slots(ledger, submitted)
    out: list[dict[str, Any]] = []
    for kind in own_papers.kinds():
        picks = []
        for row in own_papers.candidates(kind, rows):
            v = verdicts.get(key(kind, row)) or {}
            if v.get("code") == "pick" and v.get("ours") is False and str(row.get("id")) not in refused:
                picks.append(own_papers.Pick(**v["pick"]))
        cap = max(0, BYTE_CAP - held_bytes.get(kind, 0))
        chosen = own_papers.plan(picks, held, retired, held_counts, TARGET, cap, counts)
        out += [{f: getattr(p, f) for f in p.__dataclass_fields__} for p in chosen]
    return out


__all__ = [
    "BYTE_CAP",
    "TARGET",
    "Context",
    "firm_digests",
    "held_items",
    "key",
    "owner",
    "planned",
    "wanted",
    "written",
]
