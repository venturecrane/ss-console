"""The library keeper's choices from what it has read, as pure functions (stock_keeper.py, 2026-12-21).

What to judge, what the library already holds, and the picks to submit, built on the task runner's own rules
(``tasks.firmbase.own_papers``: ``kinds``, ``candidates``, ``plan``; ``tasks.firmbase.uploader``: ``Written``,
``own_owner``). No I/O and no seat call: the keeper reads, these decide, the keeper writes.

* :func:`wanted`: each kind's candidate files (named as the kind, not as unfinished, and not in the Document
  Library's matter: a copy there is the firm's file put there, never a new one) not yet judged at their version
  and roster, each with what the seat needs to judge it: its ids, version, creation time, owner, whether it is
  a copy in the Document Library's folder (``library_copy``) and the write record's facts for that file alone.
* :func:`settle`: a seat verdict made whole with what only the workspace holds, every sha256 the Operator
  wrote and when it first did: a file holding bytes the Operator wrote, created after it wrote them, is ours
  whoever owns it (a person's re-save of an Operator draft).
* :func:`held_items`: the examples the library holds that came from a firm's matter, to judge again, and the
  count it cannot check (no source matter and no listing row).
* :func:`age_pending`: a submission still waiting (``timeout``, ``sending``, ``accepted_pending_install``)
  that the ledger does not show after one further pass frees its slot.
* :func:`planned`: per kind, the judged picks newest first, less every file already submitted, refused or
  sent :data:`MAX_TRIES` times, planned against the ledger (held and retired ids and digests, of the source
  and of the made file, three per kind, set type and attorney counting what is held and what waits, and
  :data:`BYTE_CAP` per kind counting the bytes of both).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: Examples per (kind, set type, attorney).
TARGET = 3
#: The most bytes of examples per kind, held, waiting and planned together.
BYTE_CAP = 4 * 1024 * 1024
#: The submitted answers that hold a slot until the ledger shows the file.
HOLDING = ("installed", "accepted_pending_install", "timeout", "unknown_run", "sending")
#: The ones of those that may never install: freed after one further pass the ledger does not show them.
PENDING = ("accepted_pending_install", "timeout", "unknown_run", "sending")
#: The most times one file version is ever submitted.
MAX_TRIES = 2


def recent_years() -> int:
    from tasks.firmbase.hunt import RECENT_YEARS

    return int(RECENT_YEARS)


@dataclass(frozen=True)
class Context:
    """What judging a file needs besides the file: the roster's attorneys and their tag (:func:`roster_tag`),
    the write record, the id the Operator writes under (or None), the digests known to be the firm's own files,
    the Document Library's location, whether the owner id is the Operator's alone (``owner_known``) or shared
    (``owner_shared``), and the seat's first recorded action (``seat_since``, "" unknown)."""

    roster: list[str]
    written: Any
    owner: str | None
    firm: frozenset[str]
    library: Mapping[str, str]
    tag: str = ""
    exclusive: bool = True
    seat_since: str = ""


def roster_tag(names: Iterable[str], record: bool = True) -> str:
    """A short digest of the roster's names, and whether a write record existed: a verdict is kept per roster
    and record, so an attorney who joins or leaves, or a record that appears, has every file judged again."""
    digest = hashlib.sha256("\n".join(sorted(str(n) for n in names)).encode()).hexdigest()[:12]
    return digest + ("r" if record else "n")


def written(rows: Iterable[Mapping[str, Any]], read: bool, since: str = "") -> Any:
    from tasks.firmbase.uploader import Written

    return Written.from_rows(rows, since) if read else Written.unread()


def owner(rows: Sequence[Mapping[str, Any]], record: Any) -> tuple[str | None, str]:
    """The Operator's own owner id and its code (``uploader.own_owner``): the owners of the files it created,
    and of the files it did not, created after its write record began (where the record speaks: an older file
    may be one of its own, uploaded before the record, and is no evidence either way)."""
    from tasks.firmbase.uploader import own_owner

    created, outside = [], []
    for r in rows:
        made_at = str(r.get("dateCreated") or "") or None
        if record.made(str(r.get("id")), made_at):
            created.append(r.get("ownerId"))
        elif record.read and not record.before(made_at):
            outside.append(r.get("ownerId"))
    return own_owner(created, outside)


def firm_digests(verdicts: Mapping[str, Any], record: Any) -> frozenset[str]:
    """The digests of files known to be the firm's own: each file judged not the Operator's (never a file the
    keeper could not tell), whose bytes the Operator did not write first. A staff re-save of an Operator draft
    is never one: the draft's bytes came before it. Never a held example's own digest: whether a held example
    is the Operator's is what its re-check asks."""
    from tasks.firmbase.uploader import UNSURE

    out = set()
    for v in verdicts.values():
        sha = str(v.get("sha256") or "")
        if v.get("ours") is False and sha and v.get("ours_code") not in UNSURE:
            if not record.wrote_first(sha, v.get("created") or None):
                out.add(sha)
    return frozenset(out)


def firm_for(items: Sequence[Mapping[str, Any]], firm: frozenset[str]) -> list[str]:
    """The firm digests a judging call needs: those among the digests the record holds for its files. The seat
    weighs firm digests only against a file's recorded writes (``Written.by_record``: a copy of the firm's bytes);
    a file's own digest is weighed here, after (:func:`settle`). So the call carries what its batch can use, never
    every firm file: a firm's whole set in one argument is past what Linux takes (``seat_stock.ARG_WORD_MAX``)."""
    used = {d for it in items for ds in ((it.get("written") or {}).get("digests") or {}).values() for d in ds}
    return sorted(firm & used)


def settle(found: Mapping[str, Any], item: Mapping[str, Any], ctx: Context) -> dict[str, Any]:
    """The seat's verdict on one file, with the bytes rule the seat cannot apply (it does not hold every sha256
    the Operator wrote): ours, ``operator_bytes``, and no pick."""
    out = dict(found)
    sha = str(out.get("sha256") or "")
    if out.get("ours") is not False or item.get("library_copy") or not ctx.written.read or not sha:
        return out
    if sha in ctx.firm or not ctx.written.wrote_first(sha, item.get("created") or None):
        return out
    out.update(ours=True, ours_code="operator_bytes")
    if out.pop("pick", None) is not None or item.get("kind"):
        out["code"] = "operator_paper"
    return out


def _slice(record: Any, fid: str) -> dict[str, Any]:
    """The write record's facts about one file, in the shape the seat rebuilds ``Written`` from."""
    digests = record.digests.get(fid)
    at = record.delivered.get(fid) if record.read else None
    return {
        "read": bool(record.read),
        "since": str(record.since or ""),
        "created": [fid] if fid in record.created else [],
        "content": [fid] if fid in record.content else [],
        "digests": {fid: sorted(digests)} if digests else {},
        "delivered": {fid: at} if at else {},
    }


def library_copy(row: Mapping[str, Any], library: Mapping[str, str], matter: str | None = None) -> bool:
    """The file is a copy in the firm's Document Library: in its matter and, when the file was listed, in its
    folder. A held example with no listing row has no folder to compare: its library matter alone says so."""
    mid, folder = str(library.get("matter_id") or ""), str(library.get("folder_id") or "")
    if not mid or str(matter or row.get("matter_id") or "") != mid:
        return False
    if "folder_id" not in row:
        return True
    return bool(folder) and str(row.get("folder_id") or "") == folder


def _item(kind: str | None, row: Mapping[str, Any], ctx: Context, matter: str | None = None) -> dict[str, Any]:
    fid = str(row.get("id") or "")
    return {
        "kind": kind,
        "file_id": fid,
        "matter_id": str(matter or row.get("matter_id") or ""),
        "version": str(row.get("versionId") or ""),
        "saved": str(row.get("dateModified") or ""),
        "created": str(row.get("dateCreated") or ""),
        "owner": str(row.get("ownerId") or "") or None,
        "library_copy": library_copy(row, ctx.library, matter),
        "written": _slice(ctx.written, fid),
    }


#: The cached verdicts whose code an owner or the seat's start decided: settled again every pass from the cached
#: marks and bytes, so a rule or an input that changes (the owner id shared, the seat's start read) needs no download.
RESETTLE = ("operator_owner", "firm_by_owner", "firm_before_seat", "before_record_owner_unknown")


def resettle(
    rows: Sequence[Mapping[str, Any]], verdicts: Mapping[str, Any], ctx: Context
) -> tuple[dict[str, Any], list[str]]:
    """(the verdicts settled again, the keys to judge again). Only a verdict in :data:`RESETTLE` with its marks
    cached and its file listed at the same version. One that was ours and is now the firm's has no pick cached:
    it is judged again (downloaded); every other change is made here."""
    from tasks.firmbase.uploader import Marks, verdict

    by = {(str(r.get("id")), str(r.get("versionId") or "")): r for r in rows}
    out, again = {}, []
    for k, v in verdicts.items():
        marks, row = v.get("marks"), by.get((str(v.get("file_id")), str(v.get("version") or "")))
        if v.get("ours_code") not in RESETTLE or row is None or not isinstance(marks, list) or len(marks) != 3:
            continue
        it = _item(v.get("kind"), row, ctx)
        ours, code = verdict(str(v.get("file_id")), it["owner"], ctx.written, ctx.owner, Marks(*map(bool, marks)),
            it["library_copy"], ctx.firm, v.get("sha256") or None, it["created"] or None,
            exclusive=ctx.exclusive, seat_since=ctx.seat_since or None)  # fmt: skip
        if (ours, code) == (v.get("ours"), v.get("ours_code")):
            continue
        if v.get("ours") and not ours:
            again.append(k)
            continue
        new = settle({**v, "ours": ours, "ours_code": code}, it, ctx)
        if new.get("ours") and new.pop("pick", None) is not None:
            new["code"] = "operator_paper"
        out[k] = new
    return out, again


def key(kind: str | None, row: Mapping[str, Any], tag: str = "") -> str:
    return f"{kind or ''}|{row.get('id')}|{row.get('versionId') or ''}|{tag}"


def _firm_rows(rows: Sequence[Mapping[str, Any]], library: Mapping[str, str]) -> list[Mapping[str, Any]]:
    """The rows a pick may come from: every matter's but the Document Library's own."""
    lib = str(library.get("matter_id") or "")
    return [r for r in rows if not lib or str(r.get("matter_id")) != lib]


def wanted(
    rows: Sequence[Mapping[str, Any]],
    ctx: Context,
    verdicts: Mapping[str, Any],
    counts: dict[str, int] | None = None,
    kinds: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """[{key, kind, item}] for each candidate not yet judged at its version, kinds in order, newest first.
    ``kinds``: only these (a pass for one kind), else every kind with a rule (``own_papers.kinds``)."""
    from tasks.firmbase import own_papers

    out = []
    firm = _firm_rows(rows, ctx.library)
    for kind in kinds or own_papers.kinds():
        for row in own_papers.candidates(kind, firm, counts):
            k = key(kind, row, ctx.tag)
            if k not in verdicts:
                out.append({"key": k, "kind": kind, "item": _item(kind, row, ctx)})
    return out


def held_items(
    ledger: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    ctx: Context,
    verdicts: Mapping[str, Any],
    sources: Mapping[str, str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """([{key, kind, item, cached}] for each held example whose matter is known (the keeper's own record of
    what it submitted, ``sources``: file id to matter id; its file in the listing; a ``source_matter_id`` a
    ledger row may carry), the count of held examples with none: they cannot be checked). A file not in the
    listing has no version to cache by: it is judged every pass."""
    by_id = {str(r.get("id")): r for r in rows}
    out, unchecked = [], 0
    for e in ledger.get("examples") or []:
        fid = str(e.get("file_id") or "")
        row = by_id.get(fid)
        matter = (
            str((sources or {}).get(fid) or "")
            or (str(row.get("matter_id")) if row else "")
            or str(e.get("source_matter_id") or "")
        )
        if not fid or not matter:
            unchecked += 1
            continue
        k = key(None, row, ctx.tag) if row else ""
        item = _item(None, row or {"id": fid}, ctx, matter)
        out.append({"key": k, "kind": str(e.get("kind") or ""), "item": item, "cached": bool(k) and k in verdicts})
    return out, unchecked


def _ledger_holds(ledger: Mapping[str, Any], entry_id: str, entry: Mapping[str, Any]) -> bool:
    ids = {entry_id, str(entry.get("sha256") or ""), str(entry.get("made_sha") or "")} - {""}
    rows = [*(ledger.get("examples") or []), *(ledger.get("superseded") or [])]
    return any({str(e.get("file_id") or ""), str(e.get("sha256") or "")} & ids for e in rows)


def age_pending(submitted: Mapping[str, Any], ledger: Mapping[str, Any], pass_id: Any) -> dict[str, Any]:
    """``submitted`` with each waiting entry the ledger does not show aged once per pass: the pass after it was
    sent looks once more, the one after that frees its slot (the entry goes; its tries stay in ``tries.json``)."""
    out: dict[str, Any] = {}
    for fid, s in submitted.items():
        if s.get("status") not in PENDING or _ledger_holds(ledger, fid, s):
            out[fid] = s
            continue
        seen = list(s.get("passes") or [])
        if pass_id not in seen and pass_id != s.get("pass"):
            seen.append(pass_id)
        if len(seen) < 2:
            out[fid] = {**s, "passes": seen}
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
        shas = {str(s.get("sha256") or ""), str(s.get("made_sha") or "")} - {""}
        if s.get("status") not in HOLDING:
            refused.add(fid)
        elif fid not in held and not shas & held:
            held |= {fid, *shas}
            kind = str(s.get("kind") or "")
            slot = (kind, s.get("set_type") or None, str(s.get("attorney_key") or ""))
            counts[slot] = counts.get(slot, 0) + 1
            size[kind] = size.get(kind, 0) + int(s.get("size") or 0)
    return held - {""}, retired - {""}, counts, size, refused


def _max_copy() -> int:
    from tasks.library_stock_seat import MAX_COPY_BYTES

    return int(MAX_COPY_BYTES)


def _pickable(v: Mapping[str, Any]) -> bool:
    from tasks.firmbase.uploader import UNSURE

    return v.get("code") == "pick" and v.get("ours") is False and v.get("ours_code") not in UNSURE


def planned(
    rows: Sequence[Mapping[str, Any]],
    ledger: Mapping[str, Any],
    verdicts: Mapping[str, Any],
    submitted: Mapping[str, Any],
    counts: dict[str, int] | None = None,
    ctx: Context | None = None,
    tries: Mapping[str, int] | None = None,
    kinds: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """The picks to submit, as dicts of ``own_papers.Pick``'s fields, every kind's in turn (``kinds``: as
    :func:`wanted`)."""
    from tasks.firmbase import own_papers

    held, retired, held_counts, held_bytes, refused = _slots(ledger, submitted)
    tag, library = (ctx.tag, ctx.library) if ctx else ("", {})
    out: list[dict[str, Any]] = []
    for kind in kinds or own_papers.kinds():
        picks = []
        for row in own_papers.candidates(kind, _firm_rows(rows, library)):
            v = verdicts.get(key(kind, row, tag)) or {}
            if not _pickable(v) or str(row.get("id")) in refused:
                continue
            if (tries or {}).get(f"{row.get('id')}|{row.get('versionId') or ''}", 0) >= MAX_TRIES:
                if counts is not None:
                    counts["tries_spent"] = counts.get("tries_spent", 0) + 1
                continue
            if int(v.get("made_size") or v["pick"].get("size") or 0) > _max_copy():
                if counts is not None:
                    counts["too_large"] = counts.get("too_large", 0) + 1
                continue  # the library refuses it: it never takes a slot
            picks.append(own_papers.Pick(**v["pick"]))
        cap = max(0, BYTE_CAP - held_bytes.get(kind, 0))
        chosen = own_papers.plan(picks, held, retired, held_counts, TARGET, cap, counts)
        # A file planned under this kind is held for the kinds after it: one paper never fills two slots.
        held |= {x for p in chosen for x in (p.file_id, p.sha256) if x}
        out += [{f: getattr(p, f) for f in p.__dataclass_fields__} for p in chosen]
    return out


__all__ = [
    "BYTE_CAP",
    "HOLDING",
    "MAX_TRIES",
    "PENDING",
    "TARGET",
    "Context",
    "age_pending",
    "firm_digests",
    "held_items",
    "key",
    "library_copy",
    "owner",
    "planned",
    "RESETTLE",
    "resettle",
    "roster_tag",
    "settle",
    "wanted",
    "written",
]
