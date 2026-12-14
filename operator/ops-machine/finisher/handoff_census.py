"""The hand-over census: every SMD-owed ending on a seat by stop code, marked allow-listed or not.

    python3 operator/ops-machine/finisher/handoff_census.py --slug <seat slug> [--since 2026-11-06]
    python3 operator/ops-machine/finisher/handoff_census.py --rows <rows.json> [--since ...] [--cases ~/cases]
    python3 operator/ops-machine/finisher/handoff_census.py --cases ~/cases

Piece 0 of the hand-over design (docs/plans/job-runner/workspace-handoff.md, section 7) starts with a
count: how much of what SMD finishes by hand today the design's allow-list would hand to the firm's
workspace. This prints that count. Read only: it writes nothing, files nothing and sends nothing.

WHERE IT RUNS. The endings are read from the seat's audit ledger through the runtime-read seam, the read
candidates.py makes every tick (``--slug``; the credential is on smd-ops only, under ss-env), or from a
saved export of the same rows (``--rows``: a JSON list of audit rows as the seam serves them). The kept
cases are counted where they are, in the firm's ops workspace (``--cases``, ops-case-save's folder).

WHAT IT COUNTS, since ``--since`` (default 2026-11-06, the start of the job runner review's window):

* ``owed``: every row the broker wrote as work SMD owes (``DELIVERY_PROOF_FAILED`` with code
  ``smd_owed``, workspace_broker/smd_owed.py ``alert_row``), by its kind; a refused drafting request by
  its refusal code too (the one code its detail carries, never the detail).
* ``reply``: every sent reply stamped could-not (``REPLY_SENT`` with ``could_not``,
  hermes-smd-overlay shared/reply_could_not.py), by that code.
* ``job``: every job of any lane that was held or failed at least once (``<LANE>_JOB_HELD`` or
  ``_FAILED``), by lane and the leading code of its last stop that was not SMD's own stop
  (``stopped_by_smd`` only when it has no other). Beside the count: how many SMD stopped by hand, how
  many were delivered after the stop, how many are still stopped.

An owed row and a could-not reply can be the same email (a "let me look into that" reply writes both),
and a held job can also have an owed row: the table counts endings as recorded, not distinct requests.

``admitted`` is the broker's own judgement, read, never copied (:func:`admitted`): a job's stop by the
one rule (``workspace_broker/handover.py`` ``hands_over``), any other ending by its allow-list
(``ADMITS``), shut by default.

THE 22 WRONG REVISIONS (``--cases``). The finisher's check accepted 7 to 15 of 22 revisions known to be
wrong (#4305). Whether they are still kept was never measured. Per lane this counts the cases kept, how
many hold a job copy, a hand-filed final and a replay key, and the files whose name starts with
``wrong`` (``--wrong-glob`` changes the pattern), against the 22 expected. A count of 0 means none was
found under that name in that folder, not that none is kept elsewhere.

Prints codes and counts only: never a name, a matter number, a file name, a path or any text of a
request, a reason or a detail. A value that is not a plain code is counted as ``unreadable``.
Exit 0; 2 when the rows cannot be read (never an empty table in place of an unread seat).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import candidates  # noqa: E402 - the seam read and the row readers this shares with the tick

DEFAULT_SINCE = "2026-11-06"
EXPECTED_WRONG = 22
SMD_STOP = "stopped_by_smd"
UNREADABLE = "unreadable"


def _admits() -> frozenset[tuple[str, str]]:
    """The broker's allow-list for the stops that are not a job's (``workspace_broker/handover.py``
    ``ADMITS``) in this census's spelling: ``owed`` codes are ``<kind>`` or ``drafting_refused:<refusal
    code>``, ``reply`` codes the could-not code. An owed ``reply_not_fulfilled`` row carries no code here,
    so it counts as admitted whole (a ``cannot_find`` among them is counted with it). A job's stop is
    judged by the broker's one rule instead (:func:`admitted`)."""
    from workspace_broker import handover  # the operator tree is on the path (candidates.py)

    out: set[tuple[str, str]] = set()
    for source, code in handover.ADMITS:
        if source == "reply_not_fulfilled":
            out |= {("reply", code), ("owed", source)}
        elif source == code:
            out.add(("owed", code))
        else:
            out.add(("owed", f"{source}:{code}"))
    return frozenset(out)


#: What the census marks admitted among the stops that are not a job's: the broker's own table, read.
ADMITS: frozenset[tuple[str, str]] = _admits()


def admitted(source: str, code: str) -> bool:
    """Whether the broker hands ``(source, code)`` over: a job's stop (``<lane>:<code>``, any lane) by its one
    rule (``handover.hands_over``, 12-14), never a copy; anything else by :data:`ADMITS`."""
    from workspace_broker import handover

    if source == "job":
        stop = code.split(":", 1)[-1]
        return stop != UNREADABLE and handover.hands_over(stop)
    return (source, code) in ADMITS


_CODE = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
#: A reason's leading code: a plain token that is the whole reason or is followed by a colon.
_REASON_CODE = re.compile(r"^([a-z][a-z0-9_]{1,59})(?::|$)")
#: The one code a refused drafting request's detail carries (smd_owed.owe_drafting).
_REFUSAL = re.compile(r"refused on our side: ([a-z][a-z0-9_]{1,59})\b")
_JOB_ROW = re.compile(r"^([A-Z]{2,24})_JOB_(SUBMITTED|QUEUED|RUNNING|DELIVERED|HELD|FAILED)$")
_STOPS = ("HELD", "FAILED")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _code(value: Any) -> str:
    return value if isinstance(value, str) and _CODE.fullmatch(value) else UNREADABLE


def _reason_code(value: Any) -> str:
    found = _REASON_CODE.match(value) if isinstance(value, str) else None
    return found.group(1) if found else UNREADABLE


def _owed_code(meta: dict[str, Any]) -> str:
    kind = _code(meta.get("kind"))
    if kind != "drafting_refused":
        return kind
    found = _REFUSAL.search(str(meta.get("detail") or ""))
    return f"{kind}:{found.group(1) if found else UNREADABLE}"


def census(rows: Iterable[dict[str, Any]], since: datetime) -> dict[tuple[str, str], Counter[str]]:
    """``{(source, code): Counter(n, by_hand, delivered_after, still_stopped)}`` for the rows since ``since``."""
    out: dict[tuple[str, str], Counter[str]] = {}
    jobs: dict[tuple[str, str], list[tuple[datetime, str, str]]] = {}

    def add(source: str, code: str, **more: int) -> None:
        out.setdefault((source, code), Counter()).update({"n": 1, **more})

    for row in rows:
        if not isinstance(row, dict):
            continue
        action, meta = str(row.get("action_type") or ""), candidates._meta(row)
        at = candidates._ts(row.get("ts")) or _EPOCH
        job_row = _JOB_ROW.match(action)
        if job_row:
            key = (job_row.group(1).lower(), str(meta.get("job_id") or ""))
            jobs.setdefault(key, []).append((at, job_row.group(2), _reason_code(meta.get("reason"))))
        elif at < since:
            continue
        elif action == "DELIVERY_PROOF_FAILED" and meta.get("code") == "smd_owed":
            add("owed", _owed_code(meta))
        elif action == "REPLY_SENT" and meta.get("could_not"):
            add("reply", _code(meta.get("could_not")))
    for (lane, _job_id), states in jobs.items():
        states.sort(key=lambda s: s[0])
        stops = [s for s in states if s[1] in _STOPS]
        if not stops or stops[-1][0] < since:
            continue
        own = [s[2] for s in stops if s[2] != SMD_STOP]
        last = states[-1][1]
        add(
            "job",
            f"{lane}:{own[-1] if own else SMD_STOP}",
            by_hand=int(any(s[2] == SMD_STOP for s in stops)),
            delivered_after=int(last == "DELIVERED"),
            still_stopped=int(last in _STOPS),
        )
    return out


def kept(cases: Path, wrong_glob: str) -> list[tuple[str, dict[str, int]]]:
    """Per lane under ops-case-save's folder: cases kept and what each holds, as counts."""
    found: list[tuple[str, dict[str, int]]] = []
    for lane in sorted(p for p in cases.iterdir() if p.is_dir() and _CODE.fullmatch(p.name)):
        dirs = [c for c in lane.iterdir() if c.is_dir()]
        found.append(
            (
                lane.name,
                {
                    "cases": len(dirs),
                    "with_job": sum(1 for c in dirs if (c / "job").is_dir()),
                    "with_final": sum(1 for c in dirs if any(c.glob("final.*"))),
                    "with_key": sum(1 for c in dirs if (c / "key.json").is_file()),
                    "wrong_revisions": sum(1 for c in dirs for f in c.rglob(wrong_glob) if f.is_file()),
                },
            )
        )
    return found


def _since(text: str) -> datetime:
    at = candidates._ts(text if "T" in text else f"{text}T00:00:00Z")
    if at is None:
        raise ValueError("--since is a date (2026-11-06) or an ISO 8601 instant")
    return at


def _print_table(table: dict[tuple[str, str], Counter[str]]) -> None:
    print("# source\tcode\tadmitted\tn\tby_hand\tdelivered_after\tstill_stopped")
    total = handed = 0
    for (source, code), c in sorted(table.items(), key=lambda kv: (kv[0][0], -kv[1]["n"], kv[0][1])):
        yes = admitted(source, code)
        total, handed = total + c["n"], handed + (c["n"] if yes else 0)
        more = [str(c[k]) for k in ("by_hand", "delivered_after", "still_stopped")] if source == "job" else ["-"] * 3
        print("\t".join([source, code, "yes" if yes else "no", str(c["n"]), *more]))
    print(f"total\t{total}\tallow_listed\t{handed}\tnot\t{total - handed}")


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--slug", help="the seat to read through the runtime-read seam (smd-ops, under ss-env)")
    ap.add_argument("--rows", help="a JSON list of audit rows, as the seam serves them, in place of the seam")
    ap.add_argument("--since", default=DEFAULT_SINCE)
    ap.add_argument("--cases", help="ops-case-save's folder on the firm's workspace (~/cases)")
    ap.add_argument("--wrong-glob", default="wrong*", help="the file name pattern of a kept wrong revision")
    a = ap.parse_args(argv)
    if not (a.slug or a.rows or a.cases):
        ap.error("give --slug or --rows for the endings, --cases for the kept cases, or both")
    try:
        since = _since(a.since)
        if a.rows:
            rows = json.loads(Path(a.rows).read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                raise ValueError("not a list of rows")
        elif a.slug:
            rows = candidates._seam_rows(a.slug, since)
        else:
            rows = None
        lanes = kept(Path(a.cases).expanduser(), a.wrong_glob) if a.cases else None
    except Exception as exc:  # noqa: BLE001 - an unread seat or folder is an error line, never an empty table
        print(f"UNREAD\t{type(exc).__name__}", file=sys.stderr)
        return 2
    if rows is not None:
        _print_table(census(rows, since))
    if lanes is not None:
        for lane, counts in lanes:
            print("\t".join(["kept", lane, *(part for k, v in counts.items() for part in (k, str(v)))]))
        print(f"wrong_revisions_kept\t{sum(c['wrong_revisions'] for _, c in lanes)}\tof\t{EXPECTED_WRONG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
