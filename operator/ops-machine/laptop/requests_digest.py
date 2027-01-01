"""requests_digest.py [YYYY-MM-DD]: what a client asked its Operator on one day.

Runs ON THE SEAT (piped to `python3 -` by laptop/ops-requests through the
client's ops workspace), as the hermes user, read-only. Prints a digest a
person reads in a terminal: each request received that day in Phoenix time
(who, subject, what was asked, what the Operator replied), every task created
or updated that day with its state, and the instrument lines that tell an
empty day from a read that failed (total rows, newest row of any date, the
day before's count, when the index was last written).

Why it exists (2026-11-10): the daily "what did the firm ask today" check was a
free-text task handed to a workspace Claude session, which wrote this query
from scratch each time and took minutes, or 20 when the session never started.
The question is the same every day, so the answer is a script (Law 18).

Exit codes: 0 the read worked (zero requests is a real zero); 3 the index is
missing or unreadable, said in words, never reported as "none".
Standard library only; the seat image's python3 runs it.
"""

import datetime as dt
import json
import os
import re
import sqlite3
import sys

PHOENIX = dt.timezone(dt.timedelta(hours=-7))  # Arizona keeps no daylight time
#: Where the two databases are comes from the seat's own layout file (generated
#: from operator/contracts/seat-layout.yaml and baked into every seat image),
#: never restated here: a path moved in the contract moves here with it.
SEAT_LAYOUT = os.environ.get("SMD_SEAT_LAYOUT", "/app/seat-layout.generated.json")
REQUESTS_DB = AUDIT_DB = ""
TEXT_CHARS = 500
TASK_FIELDS = (
    "job_id",
    "task_id",
    "id",
    "kind",
    "state",
    "stage",
    # A running drafting task's pull count, n/N (workspace_broker/drafting_progress.py).
    "progress",
    "expected_finish",
    "matter_id",
    "matter",
    "attempt",
    "reason",
    "hold_reason",
    "cents",
    "spent_cents",
)
TASK_TIMES = ("created_at", "submitted_at", "updated_at")
#: One literal query per kind task table: a table name cannot be a bound
#: parameter, and a formatted one is a query built from data. A kind table the
#: seat has that is missing here is REPORTED as not read, never skipped, and
#: tests/ops-requests.test.ts fails when the Operator code creates one this
#: map lacks.
TASK_QUERIES = {
    # casefile_jobs: a kind of work since removed from the code whose table stays on the A&P seat (its last task
    # is from 2026-10-28). Read, so every digest stops printing it as NOT READ.
    "casefile_jobs": "select * from casefile_jobs",
    "demand_jobs": "select * from demand_jobs",
    "drafting_jobs": "select * from drafting_jobs",
    "library_setup_jobs": "select * from library_setup_jobs",
    "litigation_jobs": "select * from litigation_jobs",
    "medchron_jobs": "select * from medchron_jobs",
    "negotiation_jobs": "select * from negotiation_jobs",
    "note_jobs": "select * from note_jobs",
    "records_jobs": "select * from records_jobs",
}


def fail(why):
    print("READ FAILED: " + why)
    print("This is NOT zero requests. Nothing about today is known from this run.")
    sys.exit(3)


def load_layout():
    """Set the two database paths from the seat layout, or stop with the reason."""
    global REQUESTS_DB, AUDIT_DB
    try:
        with open(SEAT_LAYOUT) as fh:
            paths = json.load(fh)["paths"]
        REQUESTS_DB = paths["requests_db"]["path"]
        AUDIT_DB = paths["audit_volume_db"]["path"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        fail("could not read the seat layout %s (%s: %s)" % (SEAT_LAYOUT, type(exc).__name__, exc))


def stamp(epoch):
    if epoch is None:
        return "never"
    return dt.datetime.fromtimestamp(epoch, PHOENIX).strftime("%Y-%m-%d %I:%M %p MST")


def clock(epoch):
    return dt.datetime.fromtimestamp(epoch, PHOENIX).strftime("%I:%M %p").lstrip("0")


def parse_time(value):
    """A task timestamp as epoch seconds: the kinds of work store epoch or ISO text."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).timestamp()


def clip(text):
    flat = " ".join((text or "").split())
    return flat if len(flat) <= TEXT_CHARS else flat[:TEXT_CHARS] + " [...]"


def open_ro(path):
    if not os.path.exists(path):
        return None
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def columns(con, table):
    return [r[0] for r in con.execute("select name from pragma_table_info(?)", (table,))]


def day_window(arg):
    if arg:
        try:
            day = dt.datetime.strptime(arg, "%Y-%m-%d").date()
        except ValueError:
            fail("the date %r is not YYYY-MM-DD" % arg)
    else:
        day = dt.datetime.now(PHOENIX).date()
    start = dt.datetime(day.year, day.month, day.day, tzinfo=PHOENIX).timestamp()
    return day, start, start + 86400


def replies_for(con, row, cols):
    ids = [row[c] for c in ("vendor_message_id", "internet_message_id", "thread_ref") if c in cols and row[c]]
    found = {}
    for one in ids:
        for s in con.execute("select * from replies where in_reply_to=?", (one,)):
            found[s["sent_message_id"]] = s
    return sorted(found.values(), key=lambda s: s["sent_at"])


def notes_for(audit, row):
    """The SMD notes that answered this request (note_jobs.request_ref is the request's vendor_message_id).
    A request answered by hand goes out as an SMD note, which the replies table never records, so without
    this the digest printed NONE YET for requests that had been answered (2026-12-16: all 13 that day)."""
    if audit is None or not row["vendor_message_id"]:
        return []
    try:
        # A view too: a release that renames the table leaves one under the old name.
        held = audit.execute("select 1 from sqlite_master where type in ('table', 'view') and name = 'note_jobs'")
        if held.fetchone() is None:
            return []
        return audit.execute(
            "select * from note_jobs where request_ref=? order by created_at", (row["vendor_message_id"],)
        ).fetchall()
    except sqlite3.Error:
        return []


#: The handed request rows that hold an email, as its request or as one added to it (the envelope's ``also``). A
#: row names an email by its RFC id or by its mailbox id, by what opened it, so both of the request's are tried
#: (the seat matches the same way: shared/handed_cards.py ``holder_of``, workspace_broker/task_intake.py ``_holds``).
#: The table of what each handed request was delivered with, by the name a renamed seat gives it, then the older one.
#: Where a seat has both, one is a view of the other. operator/bin/lib/seat_names.py has the pair (this script runs
#: alone on a seat and cannot import it); a test holds this to it.
HANDED_TABLES = ("handed_deliveries", "handover_deliveries")
_HANDED_SQL = (
    "select o.created_at, o.taker, o.closed_at, o.closed_why, d.delivered_at, d.reply_sent_at, d.text "
    "from smd_owed o left join %s d on d.owed_id = o.id "
    "where o.reason != '' and (o.request_ref in (:rfc, :mailbox) or o.request_graph_id in (:rfc, :mailbox) "
    "or exists (select 1 from json_each(o.envelope_json, '$.also') a "
    "where json_extract(a.value, '$.request_ref') in (:rfc, :mailbox))) order by o.created_at"
)


#: One whole query for each name: a table's name cannot be a bound parameter.
HANDED_SQL = {name: _HANDED_SQL % name for name in HANDED_TABLES}


def handed_for(audit, row):
    """What became of a request handed to the workspace, one line each. Its reply is recorded with its
    delivery (handover_deliveries), never in the replies table, so without this every handed request read
    NONE YET however it ended (2026-12-28). A lookup that could not be made says so: it is not NONE YET."""
    if audit is None:
        return ["Reply:   could not look at the handed requests (no %s)" % AUDIT_DB]
    # An id the index does not hold matches nothing; an empty one would match every row still missing its own.
    ids = {"rfc": row["internet_message_id"] or None, "mailbox": row["vendor_message_id"] or None}
    try:
        if "smd_owed" not in [r[0] for r in audit.execute("select name from sqlite_master where type='table'")]:
            return []  # this Operator has never handed anything over
        held = [r[0] for r in audit.execute("select name from sqlite_master where type in ('table', 'view')")]
        # With neither, the older name is asked for all the same: the answer then says what is missing.
        table = next((t for t in HANDED_TABLES if t in held), HANDED_TABLES[-1])
        found = audit.execute(HANDED_SQL[table], ids).fetchall()
    except sqlite3.Error as exc:
        return ["Reply:   could not look at the handed requests (%s)" % exc]
    lines = []
    for h in found:
        if h["reply_sent_at"]:
            lines.append("Reply %s: %s" % (clock(parse_time(h["reply_sent_at"])), clip(h["text"]) or "(sent)"))
        elif h["delivered_at"]:
            lines.append("Delivered %s, reply NOT SENT YET" % clock(parse_time(h["delivered_at"])))
        elif h["closed_at"]:
            lines.append("Closed %s: %s" % (clock(parse_time(h["closed_at"])), clip(h["closed_why"])))
        elif h["taker"] == "smd":
            lines.append("The workspace could not finish it; back with SMD  <-- needs a look")
        else:
            lines.append("With the workspace since %s" % clock(parse_time(h["created_at"])))
    return lines


def print_requests(con, start, end, audit=None):
    cols = columns(con, "requests")
    rows = con.execute(
        "select * from requests where received_at>=? and received_at<? order by received_at",
        (start, end),
    ).fetchall()
    print("REQUESTS RECEIVED: %d" % len(rows))
    for n, r in enumerate(rows, 1):
        print()
        print("%d. %s  from %s" % (n, clock(r["received_at"]), r["sender"] or "(no sender)"))
        print("   Subject: %s" % (r["subject"] or "(none)"))
        asked = (r["request_text"] if "request_text" in cols else None) or (
            r["request_opening"] if "request_opening" in cols else None
        )
        print("   Asked:   %s" % (clip(asked) or "(text not kept)"))
        sent = replies_for(con, r, cols)
        first = (r["reply_text"] if "reply_text" in cols else None) or r["reply_opening"]
        notes = notes_for(audit, r)
        for n in notes:
            at = parse_time(n["reply_sent_at"]) if "reply_sent_at" in n.keys() else None
            when = clock(at) if at else "NOT SENT, state=%s" % n["state"]
            print("   SMD note %s: %s" % (when, clip(n["text"])))
        handed = handed_for(audit, r)
        for line in handed:
            print("   " + line)
        if not sent and not first and (notes or handed):
            continue
        if not sent and not first:
            print("   Reply:   NONE YET")
            continue
        if sent:
            for s in sent:
                print("   Reply %s: %s" % (clock(s["sent_at"]), clip(s["text"] or s["opening"])))
        else:
            print("   Reply:   %s" % clip(first))
    return len(rows)


def task_line(table, row, cols):
    parts = [table.replace("_jobs", "")]
    for k in TASK_FIELDS:
        if k in cols and row[k] not in (None, ""):
            parts.append("%s=%s" % (k, row[k]))
    for k in TASK_TIMES:
        t = parse_time(row[k]) if k in cols else None
        if t:
            parts.append("%s=%s" % (k.replace("_at", ""), clock(t)))
    return "  ".join(parts)


def print_tasks(audit, start, end):
    print()
    if audit is None:
        print("TASKS: could not look (no %s). This is not 'no tasks'." % AUDIT_DB)
        return
    tables = [
        r[0]
        # A view too: a release that renames these tables leaves one under each old name.
        for r in audit.execute(
            "select name from sqlite_master where type in ('table', 'view') and name like '%_jobs' order by 1"
        )
    ]
    lines, attention = [], 0
    unread = [t for t in tables if t not in TASK_QUERIES]
    for t in tables:
        if t not in TASK_QUERIES:
            continue
        cols = columns(audit, t)
        for row in audit.execute(TASK_QUERIES[t]):
            times = [parse_time(row[k]) for k in TASK_TIMES if k in cols]
            if not any(x is not None and start <= x < end for x in times):
                continue
            state = str(row["state"]).lower() if "state" in cols and row["state"] else ""
            flag = "  <-- needs a look" if state in ("held", "failed") else ""
            attention += 1 if flag else 0
            lines.append("  " + task_line(t, row, cols) + flag)
    print(
        "TASKS CREATED OR UPDATED THAT DAY: %d (%d held or failed), across %d kind table(s)"
        % (len(lines), attention, len(tables))
    )
    for line in lines:
        print(line)
    if unread:
        print(
            "NOT READ: kind table(s) this script does not know: %s. Their tasks are "
            "missing above; that is not 'no tasks'." % ", ".join(unread)
        )
    if "audit_log" in [r[0] for r in audit.execute("select name from sqlite_master where type='table'")]:
        print_held(audit, start, end)


def print_held(audit, start, end):
    """Each reply held that day, with its reason word and whether the request it
    answered was replied to afterwards (2026-12-12: a bare count could not say
    whether the one held reply of 12-10 ever went out). A hold's metadata names
    the request it answered (message_id); a sent reply names it as in_reply_to.
    Only the reason's leading word is printed, never free text."""
    held = audit.execute(
        "select ts, metadata from audit_log where action_type='REPLY_HELD' and ts>=? and ts<? order by ts",
        (iso(start), iso(end)),
    ).fetchall()
    print("REPLIES HELD THAT DAY: %d" % len(held))
    for row in held:
        md = meta(row["metadata"])
        request = md.get("message_id") if isinstance(md.get("message_id"), str) else ""
        reason = REASON_HEAD.match(str(md.get("reason") or "").strip().lower())
        when = parse_time(row["ts"])
        answered = None
        if request:
            answered = audit.execute(
                "select min(ts) from audit_log where action_type='REPLY_SENT' and ts>=? "
                "and json_extract(metadata, '$.in_reply_to')=?",
                (row["ts"], request),
            ).fetchone()[0]
        if not request:
            after = "the hold names no request, so a later reply cannot be matched"
        elif answered:
            after = "a reply to the same request was sent %s" % stamp(parse_time(answered))
        else:
            after = "NO reply to that request sent since  <-- needs a look"
        print(
            "  held %s  reason=%s%s: %s"
            % (
                clock(when) if when else row["ts"],
                reason.group(0)[:64] if reason else "(none)",
                "  held_for_release" if md.get("held_for_release") in (1, True) else "",
                after,
            )
        )


REASON_HEAD = re.compile(r"^[a-z0-9_.-]+")


def meta(raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def iso(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def main(argv):
    day, start, end = day_window(argv[1] if len(argv) > 1 else "")
    load_layout()
    try:
        con = open_ro(REQUESTS_DB)
        if con is None:
            fail("no request index at %s" % REQUESTS_DB)
        total = con.execute("select count(*) from requests").fetchone()[0]
        newest = con.execute("select max(received_at) from requests").fetchone()[0]
        before = con.execute(
            "select count(*) from requests where received_at>=? and received_at<?",
            (start - 86400, start),
        ).fetchone()[0]
        print(
            "Operator requests for %s (Phoenix time), read %s"
            % (day.isoformat(), stamp(dt.datetime.now(PHOENIX).timestamp()))
        )
        print()
        audit = open_ro(AUDIT_DB)
        print_requests(con, start, end, audit)
        print_tasks(audit, start, end)
        print()
        print(
            "READ CHECK: %d requests in the index in all; newest of any date %s; "
            "the day before had %d; index last written %s."
            % (total, stamp(newest), before, stamp(os.stat(REQUESTS_DB).st_mtime))
        )
    except sqlite3.Error as exc:
        fail("sqlite: %s" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
