"""The papers of a matter's file that the one reply to a handed request carries, made ready on the seat.

The firm's workspace names each paper by its file id, the pages asked for ("" for all of it) and the sha256 of the
copy its roles read. The seat fetches every one again by id and checks it (``records.send_files.cuts_of``: its own
record names the row's matter, its bytes are the ones read, a PDF or a saved email, within the limits), cuts the pages
and names the attachment. The checks have this one home, and :func:`prepare` runs them twice:

* to CHECK (``put`` None; ``tasks.handed_seat attach``), before the workspace keeps its reply: nothing is spooled or
  sent. What cannot go is answered as one plain sentence each, for the Worker to act on;
* to DELIVER (``tasks.handed_seat deliver``): the same checks on the file as it is now, then each paper put in the
  broker's spool for the reply to take.

One request has one reply, so a set that needs a second message is refused (``records_contract.batches.split``, a page
range counted as a paper). Which papers go is the workspace's roles' judgment: no list of words is read here.
"""

from __future__ import annotations

import base64
import hashlib
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

Request = Callable[[dict[str, Any]], dict[str, Any]]
#: What the row's ``supports`` holds when its reply may carry papers (``handover_settle.supports``).
ATTACH = "attach"
REFUSED = "attach_refused"
#: The client's system cannot be read now: asked again later, by the name the seat's other matter reads use.
LATER = "no_matter_read"
#: A paper the broker would not take into its spool now: asked again later too.
NOT_SPOOLED = "seat_error:spool"
#: One piece of a paper as the broker takes it (``attachment_intake.MAX_CHUNK_BYTES`` is over it).
CHUNK_BYTES = 3 * 1024 * 1024
_FILE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")
_SHA = re.compile(r"[0-9a-f]{64}")
_PAGES = re.compile(r"(?:[1-9]\d{0,5}(?:-(?:[1-9]\d{0,5}|end))?(?:,(?=\d)|$))*")


class _No(Exception):
    """This paper cannot go: the code, and the sentence the Worker acts on."""

    def __init__(self, code: str, say: str) -> None:
        super().__init__(say)
        self.code = code


class _NotSpooled(Exception):
    """The broker did not take this paper now; ``handle`` names the piece of it already there, if any."""

    def __init__(self, handle: str) -> None:
        super().__init__(handle)
        self.handle = handle


def seat_client() -> Any:
    from .handed_seat import connector_env
    from document_deliverables.seat.wire.seat import ClientSeat

    connector_env()
    return ClientSeat().client


def _refused(rows: list[dict[str, str]]) -> dict[str, Any]:
    return {"ok": False, "error": REFUSED, "refused": rows}


def _row(item: dict[str, Any], code: str, say: str) -> dict[str, str]:
    return {"file_id": str(item.get("file_id") or ""), "code": code, "say": say}


def matter_of(row: dict[str, Any], item: dict[str, Any]) -> str:
    """The matter a file or paper is on, from the seat's own row: the row's, or where the tasks its envelope keeps are
    on several, that of the task it names; "" when it names none of them."""
    tasks = {t["id"]: t["matter_id"] for t in row["tasks"]} if "tasks" in (row.get("envelope") or {}) else {}
    return str((tasks.get(item.get("task")) if len(set(tasks.values())) > 1 else row.get("matter_id")) or "")


def _asked(raw: Any) -> list[dict[str, str]]:
    """The set as the workspace names it, each entry ``{id, pages, sha256, task}``; ``_No`` on one that names no paper."""
    out = []
    for item in raw if raw and isinstance(raw, list) else [raw]:
        got = item if isinstance(item, dict) else {}
        fid, sha = str(got.get("file_id") or ""), str(got.get("sha256") or "")
        if not _FILE_ID.fullmatch(fid) or not _SHA.fullmatch(sha):
            raise _No("not_fetched", "each paper is named by the file id it was fetched under; fetch it first")
        out.append(
            {
                "id": fid,
                "pages": "".join(str(got.get("pages") or "").split()),
                "sha256": sha,
                "task": str(got.get("task") or ""),
            }
        )
    return out


def _cuts(client: Any, matter: str, f: dict[str, str], out: Path) -> list[dict[str, Any]]:
    """One paper's attachments, checked and cut, each with the name the seat's own record of the file gives it."""
    from .hand_delivery import Refused
    from .records import send_files
    from .workspace_write import Changed, Transient

    if not _PAGES.fullmatch(f["pages"]):
        raise _No("bad_pages", "its pages are written like 3-11, or 3-11,15, or 12-end")
    try:
        meta = client.get(f"/matters/{matter}/documents/files/{f['id']}")
    except Exception as exc:
        if getattr(exc, "status", None) == 404:
            raise _No("not_on_matter", "it is not on this matter now") from exc
        if not send_files.asked_again(getattr(exc, "status", None)):
            raise _No("cannot_go", "the firm's system refused to give it") from exc
        raise Transient("its record could not be read now") from exc
    try:
        cuts = send_files.cuts_of(client, matter, f, str((meta or {}).get("name") or ""), out)
    except Changed as exc:
        raise _No("changed", "it changed since it was fetched; fetch it again and read it again") from exc
    except Refused as exc:
        raise _No("cannot_go", str(exc)) from exc
    if not all(send_files.as_stored(c["blob"]) for c in cuts):  # the broker's own wall, met before the reply is kept
        raise _No("cannot_go", "it is locked, or holds a script or another file inside it, so it cannot be emailed")
    return cuts


def _over(parts: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The papers one reply does not have room for, in the order given."""
    from records_contract import batches

    say = (
        f"one reply carries at most {batches.MAX_FILES_PER_REPLY} papers, a page range counted as one, and "
        f"{batches.MAX_BYTES_PER_REPLY // 1048576} MB in all; this one does not fit"
    )
    left = [p["file_id"] for batch in batches.split(parts)[1:] for p in batch]
    return [_row({"file_id": fid}, "too_many", say) for fid in dict.fromkeys(left)]


def _named(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from smokeball_connector import matter_files as mf

    taken: set[str] = set()
    out = []
    for p in parts:
        base, span = re.sub(r"\.msg$", "", p["base"], flags=re.IGNORECASE), p["span"]
        pages = f"{span[0]}-{span[1]}" if span else ""
        out.append({"file_id": p["file_id"], "name": mf.attachment_name(base, span, taken), "pages": pages, "size": p["size"], "task": p["task"]})  # fmt: skip
    return out


def spool(request: Request) -> Callable[[bytes], dict[str, str]]:
    """The broker's own spool, a paper at a time: its ``handle`` and ``sha256``. Raises ``_NotSpooled``."""

    def put(data: bytes) -> dict[str, str]:
        sha, handle, offset = hashlib.sha256(data).hexdigest(), "", 0
        while offset < len(data):
            chunk = data[offset : offset + CHUNK_BYTES]
            final = offset + len(chunk) >= len(data)
            payload = {"offset": offset, "chunk_b64": base64.b64encode(chunk).decode("ascii"), "final": final,
                       **({"handle": handle} if handle else {}), **({"sha256": sha} if final else {})}  # fmt: skip
            got = request({"action": "attachment_put", "payload": payload})
            handle = str(got.get("handle") or "") or handle
            if not got.get("ok") or not handle:
                raise _NotSpooled(handle)
            offset += len(chunk)
        return {"handle": handle, "sha256": sha}

    return put


def _open_row(request: Request, args: dict[str, Any]) -> dict[str, Any]:
    """The row under ``row``, or the answer that ends this call: an error, or a set that cannot go at all."""
    row = request({"action": "handed_row", "owed_id": str(args.get("owed_id") or "")})
    if not row.get("ok"):
        return {"ok": False, "error": str(row.get("error") or "refused")}
    if ATTACH not in (row.get("supports") or []):
        return _refused(
            [_row({}, "asker_may_not_receive", "papers of the matter's file cannot be attached to this reply")]
        )
    return {"ok": True, "row": row["row"]}


def _looked(
    client: Any, row: dict[str, Any], asked: list[dict[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Every paper fetched, checked and cut: the attachments of those that can go, and a refusal for each that cannot.
    ``Transient`` when one could not be read now."""
    from .workspace_write import Transient

    parts: list[dict[str, Any]] = []
    refused: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="handed-attach-") as tmp:
        for n, f in enumerate(asked):
            try:
                matter = matter_of(row, f)
                if not matter:
                    raise _No("no_matter", "name the request's task it is for, and set that task's matter first")
                parts += [{**p, "task": f["task"]} for p in _cuts(client, matter, f, Path(tmp) / str(n))]
            except Transient:
                raise
            except _No as no:
                refused.append(_row({"file_id": f["id"]}, no.code, str(no)))
            except Exception:  # noqa: BLE001 - a file its reader breaks on breaks it every time: never asked again
                refused.append(_row({"file_id": f["id"]}, "cannot_go", "it could not be made ready to send"))
    return [{**p, "size": len(p["blob"])} for p in parts], refused


def prepare(
    request: Request,
    args: dict[str, Any],
    put: Callable[[bytes], dict[str, str]] | None = None,
    client_of: Callable[[], Any] = seat_client,
) -> dict[str, Any]:
    """``{"ok": True, "files": [{file_id, name, pages, size, task}]}``, each with its ``handle`` and ``sha256`` when ``put``
    spooled it; or ``{"ok": False, "error"}``: ``attach_refused`` with ``refused`` ``[{file_id, code, say}]``, a code
    that means ask again later (:data:`LATER`; :data:`NOT_SPOOLED`, with ``files`` as far as they were spooled), or the row's own (``already_delivered``)."""
    row = _open_row(request, args)
    if not row["ok"]:
        return row
    try:
        asked = _asked(args.get("attach"))
    except _No as no:
        return _refused([_row({}, no.code, str(no))])
    # The Worker gets one fix, so one answer names every refusal: the papers past the count, set aside unfetched; each
    # other paper that cannot go, for its own reason; and those left that are too large together.
    over = _over([{"file_id": f["id"], "size": 0} for f in asked for _ in f["pages"].split(",")])
    aside = {o["file_id"] for o in over}
    try:
        parts, refused = _looked(client_of(), row["row"], [f for f in asked if f["id"] not in aside])
    except Exception:  # noqa: BLE001 - the client's system could not be read now: never "it cannot go"
        return {"ok": False, "error": LATER}
    refused = [*over, *refused, *_over(parts)]
    if refused:
        return _refused(refused)
    files = _named(parts)
    if put is not None:
        for f, p in zip(files, parts, strict=True):
            try:
                f.update(put(p["blob"]))
            except _NotSpooled as no:
                f["handle"] = no.handle
                return {"ok": False, "error": NOT_SPOOLED, "files": files}
    return {"ok": True, "files": files}


__all__ = ["LATER", "NOT_SPOOLED", "REFUSED", "prepare", "seat_client", "spool"]
