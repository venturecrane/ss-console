"""Seat-side busy probe. Runs ON THE MACHINE as root, under the image's python3.

Shipped by ``fleet`` over ``fly ssh console --pty=false -C 'python3 -I -'`` on
stdin, so it must stand alone: stdlib only, no package imports, and it must
work on images built before any fleet tooling existed (the first fleet release
is a bootstrap: old seats emit no jobs_running in their heartbeat). Everything
it reads has existed on every seat since the runner kinds of work shipped:

  /run/smd-tasks/*heartbeat.json   each kind daemon's liveness + counts
  /run/smd-tasks/*child.pid        a kind's running task child
  /run/smd-tasks/*tasks/*/daemon.json a finished task's DELIVER wake + reply watch
                                  (*tasks on a seat with the newer names)
  /opt/data/profiles/*/gateway_state.json  the gateway's own in-flight turn count
  /opt/data/profiles/*/cron/jobs.json Hermes' per-profile cron store
  /opt/data/cron/jobs.json            the root cron store
  /run/smd-tasks/quiesce           the fleet's no-new-work marker
  /opt/data/msgraph/forwarding.json  the mail poller handing an email to the gateway
  /proc/*/cmdline                 each `hermes ... gateway run` process and its age,
                                  and each client workspace's seat call in flight

On a seat of an earlier release the run dir has an earlier name, and that is
the one read when /run/smd-tasks is absent.

It DECIDES NOTHING: it prints one JSON line of facts and the operator side
(busy.decide) judges them, so the judgement is unit-tested on the laptop.
Reads only; never writes.
"""

import glob
import json
import os
import time
from datetime import datetime, timezone

RUN = "/run/smd-tasks"
# This ships from the newest tooling to EVERY seat, one on an earlier release included. That seat has the
# same tree under an earlier name only, and reading this name alone there would find no kind at work.
for EARLIER in ("/run/smd-jobs", "/run/smd-medchron"):
    if not os.path.isdir(RUN) and os.path.isdir(EARLIER):
        RUN = EARLIER
CRON_STORES = ("/opt/data/profiles/*/cron/jobs.json", "/opt/data/cron/jobs.json")
MANAGED_PREFIX = "op-managed:"
TURN_SCAN_S = 1800
GATEWAY_STATES = ("/opt/data/gateway_state.json", "/opt/data/profiles/*/gateway_state.json")
FORWARDING = ("/opt/data/msgraph/forwarding.json", "/opt/data/profiles/*/msgraph/forwarding.json")
PROC = "/proc"
PROC_STAT = "/proc/stat"


def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def started_at(pid):
    """When process ``pid`` started (epoch seconds), from /proc; None if unknown."""
    try:
        with open(PROC + "/%d/stat" % int(pid)) as fh:
            ticks = int(fh.read().rsplit(")", 1)[1].split()[19])
        with open(PROC + "/stat") as fh:
            btime = next(int(line.split()[1]) for line in fh if line.startswith("btime "))
        return btime + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, TypeError, IndexError, StopIteration):
        return None


def epoch(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def work_kinds(now, errors):
    out = []
    for path in sorted(glob.glob(RUN + "/*heartbeat.json")):
        try:
            with open(path) as fh:
                hb = json.load(fh)
        except (OSError, ValueError) as exc:
            errors.append("%s unreadable: %s" % (path, exc))
            continue
        polled = epoch(hb.get("last_poll_at"))
        alive = pid_alive(hb.get("pid"))
        began = started_at(hb.get("pid")) if alive else None
        out.append(
            {
                "file": os.path.basename(path),
                "age_s": None if polled is None else round(now - polled, 1),
                "running": hb.get("running"),
                "queued": hb.get("queued"),
                "wakes_pending": hb.get("wakes_pending"),
                "daemon_alive": alive,
                # A beat last written before this daemon started was written by
                # its predecessor: a kind of work the running daemon does not run.
                "written_before_daemon": None if polled is None or began is None else polled < began - 5,
                "quiesced": hb.get("quiesced"),
                # Tasks this kind of work paused for a release: [{"job_id", "lane", "fingerprint"}].
                "paused_for_release": hb.get("paused_for_release") or [],
            }
        )
    return out


def boot_time():
    """This boot's start (``btime`` in /proc/stat), or None when it cannot be read."""
    try:
        with open(PROC_STAT) as fh:
            for line in fh:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def children(errors):
    """Each kind's task-child pidfile. Believed only when its pid is alive AND it
    was written this boot, the same test as seat-checks.sh kind_idle_cmd: a
    daemon SIGKILLed mid-task leaves one behind, and a reused pid is not our
    child. Such a file is reported stale, and stale is not busy."""
    out = []
    booted = boot_time()
    for path in sorted(glob.glob(RUN + "/*child.pid")):
        try:
            with open(path) as fh:
                raw = fh.read().strip()
            written = os.stat(path).st_mtime
        except OSError as exc:
            errors.append("%s unreadable: %s" % (path, exc))
            continue
        alive = pid_alive(raw)
        before_boot = booted is not None and written < booted
        out.append(
            {"file": os.path.basename(path), "pid": raw, "alive": alive and not before_boot,
             "stale": not alive or before_boot, "before_boot": before_boot}
        )  # fmt: skip
    return out


def crons(now, errors):
    out = []
    for pattern in CRON_STORES:
        for path in sorted(glob.glob(pattern)):
            try:
                with open(path) as fh:
                    store = json.load(fh)
            except (OSError, ValueError) as exc:
                errors.append("%s unreadable: %s" % (path, exc))
                continue
            for job in store.get("jobs") or [] if isinstance(store, dict) else []:
                if not isinstance(job, dict) or job.get("enabled") is False:
                    continue
                name = str(job.get("name") or "")
                if not name.startswith(MANAGED_PREFIX):
                    continue
                nxt = epoch(job.get("next_run_at"))
                last = epoch(job.get("last_run_at"))
                out.append(
                    {
                        "store": path,
                        "name": name,
                        "next_in_s": None if nxt is None else round(nxt - now, 1),
                        "last_ago_s": None if last is None else round(now - last, 1),
                    }
                )
    return out


def turns(now, errors):
    """DELIVER turns the daemons started recently whose reply is not yet seen.

    A consumed wake is a gateway turn, not a task: the child is gone and
    the heartbeat says idle while the turn is still sending (2026-11-02 A&P:
    seven offer emails dispatched at 09:48:38, the release restarted the
    Machine at 09:48:48, and four never went). Only task dirs touched in the
    last TURN_SCAN_S are read, so the scan stays small on a seat holding
    72 h of finished tasks."""
    out = []
    # A folder that was renamed stays reachable by its old name, through a link: each file once.
    found = [p for name in ("tasks", "jobs") for p in glob.glob(RUN + "/*" + name + "/*/daemon.json")]
    for path in sorted({os.path.realpath(p) for p in found}):
        try:
            if now - os.path.getmtime(path) > TURN_SCAN_S:
                continue
            with open(path) as fh:
                st = json.load(fh)
        except (OSError, ValueError) as exc:
            errors.append("%s unreadable: %s" % (path, exc))
            continue
        wake = st.get("wake") if isinstance(st, dict) else None
        if not isinstance(wake, dict) or wake.get("pending"):
            continue  # a pending wake is already counted by its kind's heartbeat
        sent = epoch(wake.get("sent_at"))
        if sent is None:
            continue
        watch = st.get("reply_watch") if isinstance(st.get("reply_watch"), dict) else {}
        out.append(
            {
                "file": "/".join(path.split("/")[-3:-1]),
                "sent_ago_s": round(now - sent, 1),
                "reply_open": bool(watch) and not watch.get("done") and not watch.get("proven_at"),
            }
        )
    return out


def gateways(errors):
    """Each gateway's in-flight turn count, as the gateway itself publishes it.

    Hermes rewrites ``active_agents`` in its launch home's gateway_state.json at
    every turn boundary. A turn answering an inbound email is no task and no
    cron: before this read, a restart killed it with "drain timed out after 0.0s
    with N active agent(s)" and nothing in the gate could have seen it."""
    out = []
    for pattern in GATEWAY_STATES:
        for path in sorted(glob.glob(pattern)):
            try:
                with open(path) as fh:
                    st = json.load(fh)
            except (OSError, ValueError) as exc:
                errors.append("%s unreadable: %s" % (path, exc))
                continue
            if not isinstance(st, dict):
                continue
            alive = pid_alive(st.get("pid"))
            began = started_at(st.get("pid")) if alive else None
            out.append(
                {
                    "file": path,
                    "pid": st.get("pid"),
                    "age_s": round(time.time() - began, 1) if began is not None else None,
                    "alive": alive,
                    "state": st.get("gateway_state"),
                    "active_agents": st.get("active_agents"),
                    "quiet_s": conversation_quiet_s(os.path.dirname(path), time.time()),
                    "live": live_work(os.path.dirname(path), gateway_python(st)) if alive else None,
                }
            )
    return out


def gateway_processes(now):
    """Every top-level ``hermes ... gateway run`` process, with its age in seconds.

    WHY (captain-mark, 2026-11-09). A starting gateway runs state.db maintenance
    under a progress lease Hermes keeps in its own memory (the startup watchdog);
    it took more than 16 minutes there, and a release replaced the Machine
    mid-startup because nothing the gate read showed it: gateway_state.json says
    "starting" only once that write is reached, and before it the file is the
    previous process's. The process itself is the fact: busy.decide counts a
    gateway process that no record names as running or degraded as starting.
    A child forked from a gateway shares its argv and is left out by its parent."""
    found = {}
    for path in glob.glob(PROC + "/[0-9]*/cmdline"):
        try:
            with open(path, "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0") if a]
            pid = int(path.split("/")[-2])
            with open(PROC + "/%d/stat" % pid) as fh:
                ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        runs = any(argv[i] == "gateway" and argv[i + 1] == "run" for i in range(len(argv) - 1))
        if runs and any(os.path.basename(a) == "hermes" for a in argv):
            found[pid] = ppid
    out = []
    for pid in sorted(found):
        if found[pid] in found:
            continue
        began = started_at(pid)
        out.append({"pid": pid, "age_s": round(now - began, 1) if began is not None else None})
    return out


WORKSPACE_CALL_TAG = "smd-workspace-call:"


def workspace_calls(now):
    """Each client workspace's seat call in flight: the release guard's shell (seat/wire/seat_bound.py GUARD) keeps
    ``smd-workspace-call:<mark>:<most seconds>`` as one argument for as long as its call runs. The pid, the mark,
    the most the call can run and its age; never anything else of the command line (it carries the call's own
    words), and never a process's environment. One call is one shell: a wrapper whose argv carries the same word
    (runuser, before it execs) is left out by its parent."""
    found = {}
    for path in glob.glob(PROC + "/[0-9]*/cmdline"):
        try:
            with open(path, "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0") if a]
            pid = int(path.split("/")[-2])
            with open(PROC + "/%d/stat" % pid) as fh:
                ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        tag = next((a for a in argv if a.startswith(WORKSPACE_CALL_TAG)), None)
        if tag is None:
            continue
        parts = tag[len(WORKSPACE_CALL_TAG) :].split(":")
        try:
            most = int(parts[1]) if len(parts) == 2 else None
        except ValueError:
            most = None
        found[pid] = (ppid, parts[0][:40], most)
    out = []
    for pid in sorted(found):
        ppid, mark, most = found[pid]
        if ppid in found:
            continue
        began = started_at(pid)
        out.append({"pid": pid, "mark": mark, "most_s": most,
                    "age_s": round(now - began, 1) if began is not None else None})  # fmt: skip
    return out


#: Extra import paths for that interpreter (none on a seat; tests point it at a stand-in).
HERMES_PATH = []
LIVE_TIMEOUT_S = 10.0
LIVE_ASK = (
    "import json,sys;from pathlib import Path;sys.path[:0]=sys.argv[2:];"
    "from gateway.control_socket import query_gateway_control as q;"
    "print('SMD_LIVE '+json.dumps(q(Path(sys.argv[1]),'active-work')))"
)


def gateway_socket(home):
    """The gateway's control socket for ``home``, as Hermes resolves it: ``gateway.sock``
    in the home, or the path ``gateway.sock.path`` points at. None when neither exists."""
    direct = os.path.join(home, "gateway.sock")
    if os.path.exists(direct):
        return direct
    try:
        with open(os.path.join(home, "gateway.sock.path"), encoding="utf-8-sig") as fh:
            target = fh.read().strip()
    except OSError:
        return None
    return target if target and os.path.exists(target) else None


def gateway_python(state):
    """The gateway's own interpreter, from the launch argv it records in
    gateway_state.json (``<venv>/bin/hermes gateway run``): the python beside that
    entry point. Hermes' control-socket client is asked from it, so the wire
    protocol has one home (upstream's), not a copy here. None when unrecorded."""
    argv = state.get("argv") if isinstance(state, dict) else None
    if not isinstance(argv, list) or not argv or not isinstance(argv[0], str):
        return None
    bindir = os.path.dirname(argv[0])
    for name in ("python", "python3"):
        cand = os.path.join(bindir, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def live_work(home, python):
    """What the gateway serving ``home`` is running NOW, from its own ``active-work``
    control verb: ``{"active_agents": n, "active_work": [kinds]}``, or None when it does
    not answer (no socket, an image before the verb, a timeout, a refusal).

    WHY (ap-staging, 2026-11-11). ``active_agents`` in gateway_state.json is a snapshot
    Hermes writes only at a chat turn's boundaries (claim, release, resume, shutdown),
    yet the number it writes also counts cron runs, API runs and deferred workers,
    whose own start and end write nothing. A snapshot taken while such work ran stays
    in the file until the next chat turn, and a seat nobody emails has no next chat
    turn: the file said 1 for hours while the gateway's live answer was 0 and its
    shutdown drain counted 0. Hermes' own stop/restart guard asks this verb first
    and reads the file only for gateways that predate it; the gate does the same.

    Asked through Hermes' own client (``gateway.control_socket``) in the gateway's
    interpreter. The socket accepts only its own uid and this probe runs as root, so
    the child drops to the socket owner's uid first. Reads only."""
    sock = gateway_socket(home)
    if sock is None or python is None:
        return None
    import subprocess

    try:
        owner = os.stat(sock)
    except OSError:
        return None

    def drop():
        if os.getuid() == 0 and owner.st_uid != 0:
            os.setgroups([])
            os.setgid(owner.st_gid)
            os.setuid(owner.st_uid)

    try:
        proc = subprocess.run(  # noqa: S603 - argv is the live gateway's own recorded interpreter and a fixed program; no shell
            [python, "-I", "-c", LIVE_ASK, home] + list(HERMES_PATH),
            preexec_fn=drop, cwd="/", env={"PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, timeout=LIVE_TIMEOUT_S, check=False,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    line = next((row for row in proc.stdout.splitlines() if row.startswith("SMD_LIVE ")), None)
    try:
        result = json.loads(line[len("SMD_LIVE ") :]) if line else None
    except ValueError:
        return None
    if not isinstance(result, dict) or not isinstance(result.get("active_work"), list):
        return None
    try:
        count = int(result.get("active_agents") or 0)
    except (TypeError, ValueError):
        return None
    kinds = [str(u.get("kind")) for u in result["active_work"] if isinstance(u, dict)]
    return {"active_agents": count, "active_work": kinds}


def conversation_quiet_s(home, now):
    """Seconds since this gateway last wrote a conversation message; None if unknown.

    A turn writes its user message when it starts and every tool call and reply
    as it goes, so a turn count with no message written in a long time is a
    count the gateway failed to release, not work (captain-mark 2026-11-02: an
    interrupted reply left ``active_agents`` at 2 with the seat idle, and the
    gate held every release). This runs as root, so the database is opened
    read-only (``mode=ro``): SQLite then creates no journal or WAL file, and no
    root-owned file is left for the hermes user to trip on (the 2026-07-16 cron
    lesson). A database it cannot open that way reads as unknown.
    """
    db = os.path.join(home, "state.db")
    if not os.path.exists(db):
        return None
    try:
        import sqlite3

        con = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=2)
        try:
            row = con.execute("SELECT MAX(timestamp) FROM messages").fetchone()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 - unknown is reported as None, which the gate reads as busy
        return None
    last = row[0] if row else None
    if last is None:
        # The table read back EMPTY: this gateway has never written a conversation
        # message (ap-staging, 2026-11-10: a release twin nobody emails kept a stale
        # active_agents=1 and every release waited on it all night). That is known,
        # not unknown: quiet since the store last changed, from either the database
        # or its WAL, so a write a moment ago still reads as recent.
        stamps = [os.path.getmtime(p) for p in (db, db + "-wal") if os.path.exists(p)]
        return round(now - max(stamps), 1) if stamps else None
    if not isinstance(last, (int, float)):
        return None
    return round(now - float(last), 1)


def quiesce():
    try:
        with open(RUN + "/quiesce") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def forwarding(now):
    """Seconds an email the poller is handing the gateway may still take to show
    as a turn, or 0. The overlay's shared/release_hold.py writes the file before
    it looks for the quiesce flag, so a forward this misses saw the flag."""
    left = 0.0
    for pattern in FORWARDING:
        for path in glob.glob(pattern):
            try:
                with open(path) as fh:
                    left = max(left, float(json.load(fh)["until"]) - now)
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return round(left, 1)


def main():
    now = time.time()
    errors = []
    facts = {
        "now": now,
        "run_dir_present": os.path.isdir(RUN),
        "lanes": work_kinds(now, errors),
        "children": children(errors),
        "crons": crons(now, errors),
        "turns": turns(now, errors),
        "gateways": gateways(errors),
        "gateway_processes": gateway_processes(now),
        "workspace_calls": workspace_calls(now),
        "forwarding_s": forwarding(now),
        "quiesce": quiesce(),
        "errors": errors,
    }
    print("SMD_BUSY_PROBE " + json.dumps(facts, sort_keys=True))


main()
