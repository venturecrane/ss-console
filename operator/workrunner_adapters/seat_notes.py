"""The seat ops an SMD note takes, from a workspace: the broker's ``note_preview`` and ``note_send``
(workspace_broker/note_send.py), the seat's recent requests, and its matter numbers.

``note_preview`` and ``note_send`` are one stdlib program (``BROKER_SCRIPT``) run as root on the seat,
speaking one JSON line to the broker's socket. Root because both verbs are root only; stdlib because it
needs nothing the seat's system python lacks, so it runs on a seat of any release that has the verbs.
The request travels in a root-only file in the seat's /tmp, removed when the call ends, never in argv (a
note's filed documents may be long, and argv is readable by every process). The socket waits up to
``SOCKET_S``: a send reads the mailbox, posts and looks the message up in Sent Items, which takes far
longer than the broker client's 5 seconds.

A send is asked once (a write is never repeated here, seat_calls ``READS``). A dropped connection is
answered ``no_answer``, not raised: the caller asks ``note_send`` again, which answers what the first
call settled (``already_sent``, ``unknown``), so a lost answer converges and never sends twice.
``broker_unreachable`` is answered only when the socket would not connect, so nothing reached the broker;
any failure once the request is on its way (a timeout while the broker reads the mailbox, a reset, a
cut-off line) is ``no_answer``, because the note may have gone (review fix 1, 2026-12-09).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from workrunner_adapters.seat_errors import SeatUnreachable

#: The note ops that only read: asked again on a dropped connection (seat_calls ``READS``).
NOTE_READS = frozenset({"note_preview", "note_scan", "note_recent", "note_matters"})
SOCKET_S = 300

#: One request to the broker's socket, read from a root-only file; the reply as one line after the mark.
BROKER_SCRIPT = r"""
import json, socket, sys
sock_path, req_path, timeout = sys.argv[1], sys.argv[2], float(sys.argv[3])
req = json.load(open(req_path, encoding="utf-8"))
if req.get("action") not in ("note_preview", "note_send"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "not_a_note_verb"}))
    raise SystemExit
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(timeout)
try:
    s.connect(sock_path)
except OSError as exc:
    s.close()
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "broker_unreachable", "why": type(exc).__name__}))
    raise SystemExit
buf = b""
try:
    s.sendall(json.dumps(req, ensure_ascii=False).encode("utf-8") + b"\n")
    while not buf.endswith(b"\n"):
        chunk = s.recv(65536)
        if not chunk:
            break
        buf += chunk
except OSError as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_answer", "why": type(exc).__name__}))
    raise SystemExit
finally:
    s.close()
try:
    reply = json.loads(buf.decode("utf-8") or "{}")
except ValueError:
    reply = {}
if not isinstance(reply, dict) or not reply:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_answer"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "reply": reply}))
"""

#: The seat's received requests of the last 14 days, newest first, from its request index (read only).
RECENT_SCRIPT = r"""
import json, sqlite3, sys, time
db, match = sys.argv[1], sys.argv[2].lower()
since = time.time() - 14 * 86400.0
try:
    c = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=5.0)
    rows = c.execute(
        "SELECT vendor_message_id, received_at, sender, subject FROM requests "
        "WHERE received_at >= ? AND vendor_message_id IS NOT NULL ORDER BY received_at DESC", (since,)).fetchall()
except sqlite3.Error as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "index_unreadable", "why": type(exc).__name__}))
    raise SystemExit
out = []
for gid, at, sender, subject in rows:
    if match and match not in ((sender or "") + " " + (subject or "")).lower():
        continue
    out.append({"graph_message_id": gid, "received_at": float(at), "sender": sender, "subject": subject})
print("@@SEAT@@" + json.dumps({"ok": True, "requests": out}))
"""

#: Each number as a Smokeball matter (its title), through the connector on the seat. "Could not look" is
#: its own answer, never "not a matter".
MATTERS_SCRIPT = r"""
import json, sys
from smokeball_connector.client import build_client_from_env
from smokeball_connector.library import lookup_matter
c = build_client_from_env()
out = []
for number in sys.argv[1:]:
    try:
        found = lookup_matter(c, number=number)
    except Exception as exc:
        print("@@SEAT@@" + json.dumps({"ok": False, "error": "lookup_failed", "number": number, "why": type(exc).__name__}))
        raise SystemExit
    if found.failed:
        print("@@SEAT@@" + json.dumps({"ok": False, "error": "lookup_failed", "number": number, "why": str(found.reason)[:200]}))
        raise SystemExit
    if not found.found or not found.matter_id:
        out.append({"number": number, "found": False, "name": ""})
        continue
    try:
        m = c.get("/matters/" + str(found.matter_id)) or {}
    except Exception:
        m = {}
    if isinstance(m, dict) and isinstance(m.get("value"), list) and m["value"]:
        m = m["value"][0]
    name = str((m.get("title") or m.get("description") or "") if isinstance(m, dict) else "").strip()[:200]
    out.append({"number": number, "found": True, "name": name})
print("@@SEAT@@" + json.dumps({"ok": True, "matters": out}))
"""


class NoteOps:
    """The note's seat ops; mixed into RealSeat, which supplies ``_root``, ``_payload``, ``_placed``,
    ``_connector`` and ``layout``."""

    layout: dict[str, str]

    def _broker(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps({**request, "action": action}, ensure_ascii=False).encode("utf-8")
        path = f"/tmp/workrunner-note-{hashlib.sha256(body).hexdigest()[:16]}.json"
        with self._placed(path, body) as placed:  # type: ignore[attr-defined]
            if not placed:
                return {"ok": False, "error": "request_not_placed"}
            argv = ["python3", "-I", "-c", BROKER_SCRIPT, self.layout["BROKER_SOCKET"], path, str(SOCKET_S)]
            return self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]

    def op_note_preview(self, request: dict[str, Any]) -> dict[str, Any]:
        """``note_preview`` for ``note_send`` (``send: true``): the broker's reply under ``reply``."""
        got = self._broker("note_preview", {**request, "send": True})
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no preview from the seat")
        return got

    def op_note_scan(self, text: str, approved_by: str) -> dict[str, Any]:
        """The digit runs the broker's scan finds in a new-message note's words (``scan_numbers``)."""
        got = self._broker("note_preview", {"scan_numbers": True, "text": text, "approved_by": approved_by})
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no numbers from the seat")
        return got

    def op_note_send(self, request: dict[str, Any]) -> dict[str, Any]:
        """``note_send``, asked once. A lost answer is ``no_answer``: ask again, it converges."""
        got = self._broker("note_send", request)
        return {"ok": False, "error": "no_answer"} if got.get("error") == "no_payload" else got

    def op_note_recent(self, match: str = "") -> dict[str, Any]:
        got = self._payload(
            self._root(["python3", "-I", "-c", RECENT_SCRIPT, self.layout["REQUESTS_DB"], match]).stdout
        )  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no request list from the seat")
        return got

    def op_note_matters(self, numbers: list[str]) -> dict[str, Any]:
        got = self._connector(MATTERS_SCRIPT, *[str(n) for n in numbers])  # type: ignore[attr-defined]
        if got.get("error") == "no_payload":
            raise SeatUnreachable("no matter lookup from the seat")
        return got


__all__ = ["BROKER_SCRIPT", "MATTERS_SCRIPT", "NOTE_READS", "RECENT_SCRIPT", "SOCKET_S", "NoteOps"]
