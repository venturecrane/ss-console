"""SMD has the Operator tell a firm colleague something, from a workspace, through the broker's ``note_send``.

    python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --recent [--match TEXT]
    python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> <graph_id> --text-file F
        --approved-by WHO [--filed PATH ...] --dry-run | --confirm DIGEST
    python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --to ADDR --subject S
        --text-file F --approved-by WHO [--plain-number N ...] --dry-run | --confirm DIGEST
    python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --corrected ROW_ID --file FILE_ID=PATH ...

WHY (2026-12-09). The seat's root command that recorded a note left a wake for a model turn to send it
(both removed 2026-12-12). This is the same hand note without the wake and without a model: the dry run is
the broker's ``note_preview`` and prints what today's dry run prints; the live run is ``note_send``, which
records the note and sends its recorded words itself (workspace_broker/note_send.py). Run it again with
the same words and digest and it answers what the first run settled: nothing is ever sent twice.

THE DOCUMENTS FILED WITH THE NOTE (``--filed``) are read here, in the workspace: each file is read once,
its sha256 is taken over those bytes, and its words are read from the same bytes, so the words the broker
checks the note against are the words of the file whose filing it checks (critique, 2026-12-09). The dry run
says when the live run would refuse one of them.

A DOCUMENT SMD CORRECTED (``--corrected``) after a handed-over request delivered it: saved over the delivered
file, then recorded here, on that request's delivery, by its row id, each file's id and its local copy. The seat
reads each file back from the matter first and records nothing unless it is there as the copy is. The note may
then cite it, and the matter's next request starts from it. It sends nothing; run again, it changes nothing.

A NEW EMAIL'S NUMBERS (``--to``): the broker scans the words for digit runs; each that is not declared
plain (``--plain-number``) is looked up as a Smokeball matter on the seat, through its connector. Not a
matter, or a lookup that could not be made, refuses.

Exit codes: 0 sent, already sent, or a dry run / list that succeeded; 1 unknown, failed or no answer
(printed; run it again); 2 refused (printed). A live send is refused only by an answer the broker itself
returned; a seat call that brought no answer back is "no answer", never "refused".
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]
#: The files whose words are read: a Word file, a PDF, or plain text.
TEXT_SUFFIXES = (".txt", ".md")
REPO = Path(__file__).resolve().parents[3]


class Refused(RuntimeError):
    """The note was refused; the message is the sentence SMD reads."""


def _words(raw: str, data: bytes) -> str:
    """The words of ``data``, the bytes just hashed (never a second read of the path)."""
    suffix = Path(raw).suffix.lower()
    if suffix == ".docx":
        from tasks.matter.word import cells_once_docx_text  # pyright: ignore[reportMissingImports] - the task runner, this checkout

        return cells_once_docx_text(data)
    if suffix in TEXT_SUFFIXES:
        return data.decode("utf-8", errors="replace")
    if suffix != ".pdf":
        raise Refused(f"--filed {raw}: only a Word (.docx), PDF or text file's words are read here")
    from tasks.matter.pdf import page_texts  # pyright: ignore[reportMissingImports] - the one PDF reader, this checkout

    try:
        text = "\n".join(page_texts(data, fields=True))
    except Exception as exc:
        raise Refused(f"--filed {raw}: this PDF cannot be opened ({type(exc).__name__})") from exc
    if not text.strip():
        raise Refused(f"--filed {raw}: this PDF has no words to read (a scan with no text layer)")
    return text


def filed_documents(paths: list[str]) -> list[dict[str, str]]:
    """Each document filed with the note as the broker takes it: its sha256 and its words, both of the
    same bytes. Raises ``Refused``."""
    out = []
    for raw in paths:
        path = Path(raw)
        if not path.is_file():
            raise Refused(f"--filed {raw}: no such file; name the local copy of each document filed")
        data = path.read_bytes()
        out.append({"sha256": hashlib.sha256(data).hexdigest(), "text": _words(raw, data)})
    return out


def _reply(got: dict[str, Any]) -> dict[str, Any]:
    """The broker's reply out of a seat op's answer, or ``Refused`` naming why there is none."""
    if not got.get("ok"):
        raise Refused(f"the seat did not answer the note call ({got.get('error') or 'no answer'})")
    reply = got.get("reply") or {}
    if reply.get("ok") is not True:
        raise Refused(f"the broker refused the call: {reply.get('error')}: {reply.get('message')}")
    return reply


#: Why a correction was refused, by the seat's code; any other code is printed as it is.
NOT_CORRECTED = {
    "no_such_row": "no handed-over request has that row id",
    "not_delivered": "that request has delivered nothing yet; a correction is recorded on a delivery",
    "not_in_delivery": "a file named is not one that request delivered (check each file id)",
    "unproven_on_matter": "a file is not on the matter as this copy is, or could not be read there just now; "
    "save the copy there if it is not, then run it again",
    "no_matter_read": "the matter could not be read; run it again",
}


def corrected(a: argparse.Namespace, call: SeatCall) -> int:
    """Each ``--file`` recorded on the delivery of the request ``--corrected`` names."""
    files = []
    for named in a.file:
        file_id, _, raw = named.partition("=")
        if not file_id or not Path(raw).is_file():
            raise Refused(f"--file {named}: name the file's id and its local copy, <file id>=<path>")
        data = Path(raw).read_bytes()
        files.append({"file_id": file_id, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    if not files:
        raise Refused("--corrected needs each corrected file, --file <file id>=<local copy>")
    got = call("handover_correct", {"owed_id": a.corrected, "files": files})
    if not got.get("ok"):
        code = str(got.get("error") or "no answer")
        raise Refused(f"nothing is known to be recorded: {NOT_CORRECTED.get(code, code)}")
    print(f"recorded: {got.get('recorded')} corrected, {len(files) - int(got.get('recorded') or 0)} already recorded")
    return 0


def matters(call: SeatCall, a: argparse.Namespace, text: str) -> tuple[list[dict[str, str]], list[str]]:
    """A new email's (matters, plain numbers): each digit run the broker's scan finds, looked up on the seat
    unless declared plain."""
    plain = sorted({str(n).strip() for n in a.plain_number or []})
    scan = _reply(call("note_scan", {"text": text, "approved_by": a.approved_by or ""}))
    if scan.get("accepted") is not True:
        raise Refused(str(scan.get("reason") or "the broker did not accept the words"))
    lookup = [str(n) for n in scan.get("numbers") or [] if str(n) not in plain]
    if not lookup:
        return [], plain
    got = call("note_matters", {"numbers": lookup})
    if not got.get("ok"):
        raise Refused(f"could not look up matter numbers {', '.join(lookup)} ({got.get('why') or got.get('error')})")
    found = []
    for m in got.get("matters") or []:
        if not m.get("found"):
            raise Refused(
                f"{m['number']} is not a matter number in Smokeball. If it is not meant as one (a count, a year, "
                f"an amount), pass --plain-number {m['number']}; otherwise correct it"
            )
        found.append({"number": str(m["number"]), "name": str(m.get("name") or "")})
    return found, plain


def request_of(call: SeatCall, a: argparse.Namespace) -> dict[str, Any]:
    """The note request both verbs take."""
    text = Path(a.text_file).read_text(encoding="utf-8") if a.text_file else (a.text or "")
    if not a.to:
        base: dict[str, Any] = {"graph_message_id": a.graph_id, "text": text, "approved_by": a.approved_by or ""}
        if a.filed:
            base["filed"] = filed_documents(a.filed)
        return base
    if a.filed:
        raise Refused("--filed is for a reply note; a new email declares its numbers with --plain-number")
    found, plain = matters(call, a, text)
    return {"to": a.to, "subject": a.subject or "", "text": text, "approved_by": a.approved_by or ""} | {
        "matters": found,
        "plain_numbers": plain,
    }


def print_preview(p: dict[str, Any]) -> None:
    """The dry run, and what the broker knows of these words already."""
    print(f"To: {p['sender']}")
    if p.get("mode") == "new_message":
        print("Cc: (nobody)")
        print(f"Subject: {p['subject']!r} (a new email; she has no thread to answer)")
        for m in p.get("matters") or []:
            print(f"Matter {m['number']}: {m['name'] or '(Smokeball gave no title)'}")
        if p.get("plain_numbers"):
            print(f"Plain numbers (not matters): {', '.join(p['plain_numbers'])}")
        for ident in p.get("identifiers") or []:
            print(f"Also states {ident} (nothing on the seat can check it: read it)")
    else:
        print(f"Cc: {', '.join(p['cc']) or '(nobody)'}")
        print(f"Answering: {p['subject']!r}, received {p['received_at']}")
    print("Words, sent exactly as below and then 'Thanks,':")
    print("-----")
    print(p["text"])
    print("-----")
    if p.get("filed"):
        print(f"Filed with it: {len(p['filed'])} document(s); the live run needs each recorded as filed first")
    if p.get("filed_wait"):
        print(f"THE LIVE RUN WOULD BE REFUSED NOW: {p['filed_wait']}")
    wait = p.get("hand_filing") or {}
    if wait:
        print(
            f"FILING NOT RECORDED YET: the live run is refused until it is. {wait.get('why') or wait.get('unreadable')}"
        )
    if p.get("task_id"):
        print(f"Already recorded as note job {p['task_id']}; its reply: {p.get('sent') or 'not sent yet'}")
    print(f"digest: {p['digest']}")
    print("Nothing was recorded. To send, rerun without --dry-run and with --confirm <digest>.")


#: Each ``note_send`` outcome: (exit code, the line SMD reads).
ENDINGS = {
    "sent": (0, "sent"),
    "already_sent": (0, "already sent by an earlier run; nothing was sent now"),
    "unknown": (1, "a send was attempted and its outcome is not known; it is never resent. Look in Sent Items"),
    "failed": (1, "nothing was sent; run it again"),
    "refused": (2, "refused"),
}


def run(a: argparse.Namespace, call: SeatCall) -> int:
    if a.corrected:
        return corrected(a, call)
    if a.recent:
        got = call("note_recent", {"match": a.match})
        if not got.get("ok"):
            raise Refused(f"the seat's request index could not be read ({got.get('error')})")
        for r in got.get("requests") or []:
            at = datetime.fromtimestamp(float(r["received_at"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            print(f"{at}  {r['graph_message_id']}  {r['sender']}  {r['subject']}")
        return 0
    req = request_of(call, a)
    if a.dry_run:
        p = _reply(call("note_preview", {"request": req}))
        if p.get("accepted") is not True:
            raise Refused(str(p.get("reason") or "the broker did not accept the note"))
        print_preview(p)
        return 0
    if not a.confirm:
        raise Refused("a live note needs --confirm <digest> from its dry run")
    got = call("note_send", {"request": {**req, "confirm": a.confirm, "recorded_by": a.recorded_by}})
    if not got.get("ok"):
        # No answer came back from the broker (a timeout, a reset, ssh cut off, the request not placed):
        # the note may have gone, so this is never "refused". note_send is idempotent; asking again with the
        # same words and digest answers what the first call settled (review fix 1, 2026-12-09).
        print(
            f"reply: no answer from the seat ({got.get('error') or 'no answer'}); run it again with the same "
            "words and digest (it never sends twice)"
        )
        return 1
    out = _reply(got)
    code, line = ENDINGS.get(
        str(out.get("outcome")), (1, f"an outcome this command does not know: {out.get('outcome')}")
    )
    found = out.get("located")
    located = (
        " (found in Sent Items)"
        if found is True
        else " (not found in Sent Items; SMD is paged)"
        if found is False
        else ""
    )
    print(
        f"note job {out.get('task_id') or '(none recorded)'}: {line}{located if out.get('outcome') == 'sent' else ''}"
    )
    if out.get("why"):
        print(f"why: {out['why']}")
    return code


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="document_deliverables.support.note_by_hand", description=(__doc__ or "").split("\n\n")[0]
    )
    ap.add_argument("graph_id", nargs="?", help="the colleague's request email (Graph id, from --recent)")
    ap.add_argument("--seat-app", required=True, help="the seat, hermes-<slug>")
    ap.add_argument("--repo", default=str(REPO), help="this workspace's checkout (default: the one holding this file)")
    ap.add_argument("--to", help="a new email instead of a reply: the authored administrator it goes to")
    ap.add_argument("--subject", help="with --to: the new email's subject")
    ap.add_argument("--plain-number", action="append", default=[], help="with --to: a number that is not a matter")
    ap.add_argument("--filed", action="append", default=[], help="a reply note: the local copy of a document filed")
    ap.add_argument("--corrected", metavar="ROW_ID", help="record corrected files on this request's delivery and exit")
    ap.add_argument("--file", action="append", default=[], help="with --corrected: <file id>=<its local copy>")
    ap.add_argument("--recent", action="store_true", help="list this seat's recent requests and exit")
    ap.add_argument("--match", default="", help="with --recent: only rows whose sender or subject contains this")
    ap.add_argument("--text", help="the note's exact words")
    ap.add_argument("--text-file", help="a file holding the note's exact words")
    ap.add_argument("--approved-by", help="who approved these exact words")
    ap.add_argument("--recorded-by", default="smd", help="who is running this (recorded on the note)")
    ap.add_argument("--dry-run", action="store_true", help="show what would be sent; record nothing")
    ap.add_argument("--confirm", help="the digest the dry run printed")
    return ap


def main(argv: list[str] | None = None, call: SeatCall | None = None) -> int:
    a = parser().parse_args(argv)
    if not (a.recent or a.corrected) and bool(a.to) == bool(a.graph_id):
        print("REFUSED: name the request email's Graph id (see --recent), or --to for a new email", file=sys.stderr)
        return 2
    if call is None:
        from document_deliverables.support.seat_calls import RealSeat

        call = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr))
    try:
        return run(a, call)
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
