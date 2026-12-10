"""What the seat makes of the firm's workspace's record for one records request, read fresh: every check, then
every write it would make (``send_by_workspace``'s ``plan``). Writes nothing but the run's own scratch.

In this order, each refusal writing nothing:

1. THE RECIPIENT. The reply goes to the person who asked and to nobody else: the ledger row's requester
   (set at submit from the verified inbound email, never by the model), equal to the envelope's, and still
   the firm's staff now: on ``matter_file_delivery.recipients`` and ``scope.inbound_allow_from``, and typed
   as nothing but firm staff on ``scope.outbound_roster``. The record names no recipient and nobody copied
   on the request is copied, firm staff included (review item 3, 2026-12-09). The broker holds the rule
   again when the reply goes: it re-vets the sender it fetches itself (``msgraph_reply_files.people`` on
   the files path, ``scope.inbound_allow_from`` on the words-only path) and copies nobody on a records
   reply (``msgraph_ops.reply``'s ``asker_only``, set by ``records_reply`` and on every later part by the
   gateway's review sweeper).
2. THE MATTER. The one Open or Pending matter the request's own words name, read by code now
   (``seat_view.read``); the record's matter number must be it, and a whole-request answer must be the
   seat's own (no matter number, two of them, one not open).
3. THE ITEMS. Each item's words are a run of the request's own words; every file id an item or the
   attachments name is on THIS matter's listing; no internal paper is attached unless its item's own words
   name it (``records_contract.internal``); the attachments are exactly the items' files, each document once.
   THE PAGES are the seat's to read, never the record's (review item 2, 2026-12-09): each attached file's are
   what the item's own words state (``records_contract.pages.stated``), the whole file where they state
   none or where the words name the file whole (``records_contract.picks._whole_named``), and stated pages
   on more than one file are refused, as ``picks`` settles them ambiguous (``pages_of``).
4. THE FILES. Fetched again by id, each one's own record naming this matter, its bytes the workspace's
   (else ``Changed``), cut through the one preparation path, within the limits (``send_files``).
5. THE WORDS. Every word of the reply is code's (``records_contract.replies``), headed by the matter's number
   and its client by name.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from ..hand_delivery import Refused
from . import matter as matter_mod, seat_view, send_files

#: The stage a send records.
STAGE = "send"


def _listed(entry: Any, address: str) -> bool:
    text = str(entry or "").strip().lower()
    return text == address or (text.startswith("@") and address.rsplit("@", 1)[-1] == text[1:])


def _part(doc: Any, key: str) -> dict[str, Any]:
    got = doc.get(key) if isinstance(doc, dict) else None
    return got if isinstance(got, dict) else {}


def _list(part: dict[str, Any], key: str) -> list[Any]:
    got = part.get(key)
    return got if isinstance(got, list) else []


def staff(doc: Any, address: str) -> bool:
    """Is ``address`` the firm's staff a matter's files may go to, by the seat's customer.yaml now?"""
    if address.count("@") != 1:
        return False
    block, scope = _part(doc, "matter_file_delivery"), _part(doc, "scope")
    recipients, allowed, roster = (
        _list(block, "recipients"),
        _list(scope, "inbound_allow_from"),
        _list(scope, "outbound_roster"),
    )
    typed = {str(e.get("address") or "").strip().lower() for e in roster
             if isinstance(e, dict) and e.get("class") != "firm_staff"}  # fmt: skip
    on = any(_listed(e, address) for e in recipients) and any(_listed(e, address) for e in allowed)
    return on and address not in typed


def recipient(lane: Any, job_id: str, env: dict[str, Any]) -> str:
    """Step 1: the person who asked, and only them."""
    from .. import records_lane

    row = lane.broker.status(job_id) or {}
    to = str(row.get("requester") or "").strip().lower()
    if not to or to != str(env.get("requester") or "").strip().lower():
        raise Refused("the job's requester is not the request's; nothing is sent")
    if not staff(records_lane._seat_doc(), to):
        raise Refused("the person who asked is not the firm's staff on this seat now; nothing is sent")
    return to


def _whole(v: seat_view.View, fields: dict[str, Any]) -> str:
    """Step 2: the record's answer to the whole request, held to the seat's own reading of the email."""
    if v.named.code:
        if fields["whole"] != v.named.code or fields["items"] or fields["attach"]:
            raise Refused(f"the seat reads the request as {v.named.code}; the record does not")
        return v.named.code
    if matter_mod._key(fields["matter"]) != matter_mod._key(v.named.number):
        where = "request's thread is bound to" if v.named.source else "request's own words name"
        raise Refused(f"the record's matter is not {v.named.number}, the one the {where}")
    if fields["whole"] not in (None, "not_told"):
        raise Refused("the request names one open matter; the record answers it as if it did not")
    if fields["whole"] and (fields["items"] or fields["attach"]):
        raise Refused("a request answered as naming no documents carries no items")
    if not fields["whole"] and not fields["items"]:
        raise Refused("a request naming one open matter carries its items or its not_told answer")
    return fields["whole"] or ""


def _ids(item: dict[str, Any]) -> list[str]:
    files = [f["id"] for f in (*item["files"], *item["refused"])]
    return files + [*item["candidates"], *item["related"], *item["also"]]


def pages_of(item: dict[str, Any], row: dict[str, Any]) -> str:
    """The pages of ``row`` an item asks for, read from its own words by code: "" for the whole file (no pages
    stated, or the words name the file whole), else the stated ranges ("3-11,15", "12-end"). Words whose page
    phrase code cannot read to its end, or stated pages on more than one file, are refused: ``picks`` never
    attaches either."""
    from records_contract import pages, picks

    if not picks.plural(item["asked"]) and picks._whole_named(item["asked"], [row]):
        return ""
    stated = pages.stated(item["asked"])
    if stated is None:
        raise Refused(f"item {item['n']}'s page words cannot be read to their end; nothing is cut")
    if stated and len(item["files"]) > 1:
        raise Refused(f"item {item['n']} states pages but attaches more than one file")
    return stated


def _item_ok(item: dict[str, Any], v: seat_view.View, marks: Any) -> None:
    from records_contract import asked, internal

    if not asked.own_words(item["asked"], v.request):
        raise Refused(f"item {item['n']} is not the request's own words")
    for fid in _ids(item):
        if fid not in v.index:
            raise Refused(f"file {fid} is not on matter {v.named.number}; nothing is sent")
    # An over-limit item keeps its files so the reply can name them (``picks.settle``); it attaches none
    # (``wanted`` takes only an attached item's files). Review item 4, 2026-12-09.
    if item["files"] and item["outcome"] not in ("attached", "over_limit"):
        raise Refused(f"item {item['n']} names files but is answered neither attached nor over the limit")
    for f in item["files"]:
        row = v.index[f["id"]]
        if internal.internal(row["name"], {"asked": item["asked"]}, marks, row["folder"]):
            raise Refused(f"file {f['id']} is an internal paper item {item['n']}'s words do not name")
        if row["type"] not in send_files.SENDABLE:
            raise Refused(f"file {f['id']} is not a PDF or a saved email")


def _over_alone(fields: dict[str, Any]) -> None:
    """Past the request's limits nothing is attached (``picks.settle`` makes every item with files over the
    limit at once): an over-limit item beside an attached one, or beside any attachment, is refused, since
    the reply would then say only the over-limit sentence while a file went unmentioned (review of #4493,
    2026-12-09)."""
    outcomes = {i["outcome"] for i in fields["items"]}
    if "over_limit" in outcomes and ("attached" in outcomes or fields["attach"]):
        raise Refused("an item is over the limit while another attaches files; past the limits nothing is attached")


def wanted(fields: dict[str, Any], v: seat_view.View) -> list[dict[str, Any]]:
    """What the reply attaches, each document once in item order: the attached items' files with the pages the
    seat read for each (``pages_of``). The record's ``attach`` must be exactly these files, else refused."""
    want, seen = [], set()
    for item in (i for i in fields["items"] if i["outcome"] == "attached"):
        for f in item["files"]:
            key = (f["sha256"], pages_of(item, v.index[f["id"]]))
            if key not in seen:
                seen.add(key)
                want.append({"id": f["id"], "sha256": f["sha256"], "pages": key[1]})
    if [{"id": f["id"], "sha256": f["sha256"]} for f in want] != fields["attach"]:
        raise Refused("the attachments are not exactly the items' files, each document once")
    return want


def _named(fid: str, v: seat_view.View, **extra: Any) -> dict[str, Any]:
    return {"name": v.index[fid]["name"], "folder": v.index[fid]["folder"], **extra}


def _stated(item: dict[str, Any]) -> str:
    from records_contract import pages

    return pages.stated(item["asked"]) or ""


def _for_reply(item: dict[str, Any], v: seat_view.View, cuts: list[dict[str, Any]]) -> dict[str, Any]:
    """An item as ``records_contract.replies`` renders it: each id as the matter's own file name and folder,
    and each attached file's pages as the seat cut them."""
    out = {k: item[k] for k in ("n", "asked", "outcome", "count", "over") if k in item}
    out["files"] = []
    for f in item["files"]:
        mine = [c for c in cuts if c["file_id"] == f["id"]]
        cut = ",".join(c["pages"] for c in mine if c["pages"])
        out["files"].append(_named(f["id"], v, pages=cut, page_count=sum(int(c["page_count"]) for c in mine) or None))
    out["refused"] = [_named(f["id"], v, why=f["why"], pages=_stated(item)) for f in item["refused"]]
    for key in ("candidates", "related", "also"):
        out[key] = [_named(fid, v) for fid in item[key]]
    return out


def text_of(fields: dict[str, Any], v: seat_view.View, cuts: list[dict[str, Any]], whole: str) -> str:
    """Step 5: every word of the reply, code's."""
    from records_contract import replies

    if whole:
        return replies.whole_request_text(whole, matter=v.named.number, client=v.client)
    items = [_for_reply(i, v, cuts) for i in fields["items"]]
    attach = [{"name": c["name"], "pages": c["pages"], "page_count": c["page_count"]} for c in cuts]
    return replies.reply_text(items, attach, matter=v.named.number, client=v.client)


def html_of(text: str) -> str:
    """The same words as HTML, a paragraph a line."""
    return "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())


def plan(lane: Any, job_id: str, env: dict[str, Any], fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """Every check, then what the seat would send (JSON, no bytes)."""
    from records_contract.internal import Marks

    from . import plan_by_workspace

    to = recipient(lane, job_id, env)
    seat = plan_by_workspace.open_seat(lane)
    v = seat_view.read(lane, env, seat)
    whole = _whole(v, fields)
    cuts: list[dict[str, Any]] = []
    if not whole:
        marks = Marks(words=v.words, folders=v.folders)
        for item in fields["items"]:
            _item_ok(item, v, marks)
        _over_alone(fields)
        cuts = send_files.prepare(seat, v.named.id, wanted(fields, v), v.index, marks, scratch)
    text = text_of(fields, v, cuts, whole)
    told = bool(whole)  # every whole-request answer tells the asker why nothing was looked for
    return {
        "to": to,
        "message_ref": str(env.get("message_ref") or ""),
        "matter": (
            {
                "id": v.named.id,
                "number": v.named.number,
                "client": v.client,
                **({"from": v.named.source} if v.named.source else {}),
            }
            if v.named.id
            else None
        ),
        "verdict": "held" if told else "delivered",
        "reason": f"{whole}: the reply told the person who asked" if told else "",
        "text": text,
        "html": html_of(text),
        "items": [{"n": i["n"], "outcome": i["outcome"], "files": len(i["files"])} for i in fields["items"]],
        "cuts": cuts,
        # No spend here (review item 6, 2026-12-09): a confirm after more spend is the same plan, and the
        # take's progress (``workspace_job.progress --cents``) records what the job spent.
    }


__all__ = ["STAGE", "html_of", "pages_of", "plan", "recipient", "staff", "text_of", "wanted"]
