"""The seat reads and writes the library keeper needs (stock_keeper.py), each one bounded seat call (2026-12-21).

The keeper runs on the firm's ops workspace and keeps the firm's Document Library stocked with each roster
attorney's own finished papers. These are its calls, made through the workspace's own seat (``RealSeat``,
seat_calls.py, which this wraps and never extends):

* ``matters``: the ids and statuses of the firm's Open and Pending matters, and of its Closed ones closed
  within ``hunt.RECENT_YEARS``; and the Document Library's matter and folder ids (the connector's own
  ``load_library_config``, ``find_matter_id``, ``find_folder_id``). As the hermes user, the tasks python.
* ``listing``: the live Word files of at most :data:`CHUNK` matters, a row each (id, name, dates, version,
  owner, folder, size), and None for a matter whose listing failed. NAMES ARE CLIENT TEXT: the keeper keeps
  them in its own folder on the workspace volume and nowhere else.
* ``judge``: JUDGED ON THE SEAT. Each file is downloaded there, its marks read (``adopt.marks``), the
  Operator's-or-not verdict taken (``uploader.verdict``, from the write record and owner the workspace
  passes), and, for a candidate, the paper judged (``own_papers.judge``): only codes, ids and the pick's
  fields come back, never a file's bytes or name. This moves no document to the workspace (about 1,800
  candidates on the first firm); the bytes stay where the firm's files already are.
* ``record``: the seat's write record's rows that name a file the Operator filed, after a cursor, read only
  as root (ids, methods, digests and times only; which rows, seat_stock_scripts.py).
* ``ledger``: the library's examples and retired entries (``tasks.library_stock_seat ledger``), root.
* ``roster``: the firm's roster's attorneys, by name, or why it could not be read.
* ``submit``: one pick made into an example on the seat (``stock.example_made`` then ``stock.write`` into a
  folder of /tmp, as the hermes user), then stocked (``tasks.library_stock_seat submit --sha256 <made sha>``,
  root), the folder removed by the same root command. A folder a killed keeper left is removed by ``sweep``
  at the next run's start. The answer carries the made file's sha256, the one the library's ledger will hold.

Arguments travel as base64 JSON of ids, versions, digests and the roster's names; never a file's name or words.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
from typing import Any

from document_deliverables.support.seat_stock_scripts import (  # the scripts the calls below run on the seat
    JUDGE_SCRIPT,
    LISTING_SCRIPT,
    MAKE_SCRIPT,
    MATTERS_SCRIPT,
    RECORD_SCRIPT,
)

#: Matters per listing call.
CHUNK = 60
#: Files per judging call.
JUDGE_BATCH = 40
#: Write-record rows per call.
RECORD_PAGE = 5000
#: The made example's folder on the seat, and how old a left one is before the next submit removes it.
SPOOL_PREFIX = "/tmp/smd-stock-"
SPOOL_STALE_MIN = 60
#: How long the root submit waits for the intake (``library_stock_seat.WAIT_SECONDS``).
SUBMIT_WAIT_S = 240
_ID = re.compile(r"^[0-9A-Za-z_.:-]{1,80}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_SPOOL = re.compile(r"^/tmp/smd-stock-[0-9A-Za-z_]{1,40}$")
#: The longest the script's one argument word may be. Linux refuses any single word over 128 KiB
#: (MAX_ARG_STRLEN) with E2BIG, on the workspace and again on the seat, and the probe wraps the word in more
#: words: a call past this is refused here, by name (``payload_too_large``), before it runs.
ARG_WORD_MAX = 100_000


def _b64(value: Any) -> str:
    return base64.b64encode(json.dumps(value, sort_keys=True).encode()).decode()


def script_word(script: str, payload: Any) -> str:
    """The one word the tasks python runs: the script with its payload as base64 JSON in its argv."""
    return f"import sys;sys.argv=['seat',{json.dumps(_b64(payload))}];exec({script!r})"


def _last_json(stdout: bytes) -> dict[str, Any] | None:
    for line in reversed(stdout.decode("utf-8", "replace").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                got = json.loads(line)
            except ValueError:
                return None
            return got if isinstance(got, dict) else None
    return None


class StockSeat:
    """The keeper's seat: a workspace's ``RealSeat`` (``_root``, ``_read_file``, ``_payload``, ``layout``,
    ``probe``, ``slug``, ``mark``, ``broker_env``), and these calls on it."""

    def __init__(self, seat: Any) -> None:
        self.seat = seat

    # -- transport ---------------------------------------------------------------------------------

    def _hermes(self, script: str, payload: Any) -> dict[str, Any]:
        """One script in the seat's tasks python as the hermes user: its one word, refused here when past what
        the OS takes (``ARG_WORD_MAX``)."""
        word = script_word(script, payload)
        if len(word) > ARG_WORD_MAX:
            return {"ok": False, "error": "payload_too_large"}
        return self._run(word)

    def _run(self, code: str) -> dict[str, Any]:
        """The word run through seat-probe.sh, bounded on the seat."""
        from document_deliverables.support.seat_calls import BY, TIMEOUT_S
        from document_deliverables.support.seat_errors import probe_env, run_call

        s = self.seat
        done = run_call(
            [str(s.probe), s.slug, s.layout["TASKS_PYTHON"], "-c", code],
            TIMEOUT_S,
            run=subprocess.run,
            sleep=time.sleep,
            clock=time.monotonic,
            capture_output=True,
            env={**os.environ, "SMD_ACTOR": BY, **probe_env(TIMEOUT_S, s.mark)},
        )
        got: dict[str, Any] = s._payload(done.stdout)
        return got

    # -- the calls ---------------------------------------------------------------------------------

    def matters(self, closed_since: str) -> dict[str, Any]:
        return self._hermes(MATTERS_SCRIPT, {"closed_since": closed_since})

    def listing(self, matter_ids: list[str]) -> dict[str, Any]:
        return self._hermes(LISTING_SCRIPT, {"matters": list(matter_ids)[:CHUNK]})

    def judge(
        self,
        items: list[dict[str, Any]],
        roster: list[str],
        own_owner: str | None,
        firm: list[str],
        exclusive: bool = True,
        seat_since: str = "",
    ) -> dict[str, Any]:
        payload = {"items": items[:JUDGE_BATCH], "roster": roster, "own_owner": own_owner, "firm_digests": firm,
                   "exclusive": exclusive, "seat_since": seat_since}  # fmt: skip
        return self._hermes(JUDGE_SCRIPT, payload)

    def record(self, after_ts: str, after_id: str) -> dict[str, Any]:
        from document_deliverables.support.seat_calls import SENTINEL

        db = self.seat.layout.get("AUDIT_VOLUME_DB")
        if not db:  # never guessed: a record read from the wrong place would speak for no file
            return {"ok": False, "error": "no_layout"}
        argv = [self.seat.layout["TASKS_PYTHON"], "-I", "-c", RECORD_SCRIPT, db, after_ts, after_id, str(RECORD_PAGE)]
        out = self.seat._root(argv).stdout
        if SENTINEL.encode() not in out:
            return {"ok": False, "error": "no_payload"}
        return dict(self.seat._payload(out))

    def ledger(self) -> dict[str, Any]:
        done = self.seat._root([self.seat.layout["TASKS_PYTHON"], "-m", "tasks.library_stock_seat", "ledger"])
        got = _last_json(done.stdout)
        if got is None or got.get("state") not in ("ok", "empty"):
            return {"ok": False, "error": "ledger_unreadable"}
        return {"ok": True, **got}

    def responsible(self, matter_id: str) -> str | None:
        """The matter's responsible attorney, read the drafting kind's way (``matter_attorney``); None unread."""
        got = self.seat("matter_attorney", {"matter_id": matter_id, "request": ""}) if matter_id else {}
        whose = got.get("whose") if isinstance(got, dict) and got.get("ok") else None
        return str(whose.get("name")) if isinstance(whose, dict) and whose.get("name") else None

    def roster(self) -> dict[str, Any]:
        """The roster's attorneys by name, and ``lines``, what the firm's papers carry of it: each attorney block's
        lines and each mail domain, once; ``roster_unreadable`` when it is absent or cannot be read (never
        "nobody")."""
        from operator_connector_sdk.library import roster as roster_mod

        from document_deliverables.support import firm_rules

        data = self.seat._read_file(firm_rules.roster_path())
        found = roster_mod.parse(data.decode("utf-8", "replace")) if data and data.strip() else None
        if found is None or found.status != roster_mod.OK or not found.attorneys:
            return {"ok": False, "error": "roster_unreadable"}
        own = [" ".join(line.split()) for p in found.attorneys for line in p.caption_block]
        own += [f"@{e.rpartition('@')[2]}" for p in found.attorneys for e in p.emails]
        return {"ok": True, "names": [p.name for p in found.attorneys], "lines": list(dict.fromkeys(own))}

    def sweep(self) -> dict[str, Any]:
        """The made examples' folders a killed or failed run left in /tmp, older than :data:`SPOOL_STALE_MIN`
        minutes and the hermes user's, removed (root). Run at the start of every run."""
        line = (
            f"find /tmp -maxdepth 1 -type d -name 'smd-stock-*' -user hermes -mmin +{SPOOL_STALE_MIN} "
            "-exec rm -rf {} +"
        )
        self.seat._root(["sh", "-c", line])
        return {"ok": True}

    def submit(self, pick: dict[str, Any]) -> dict[str, Any]:
        """``{status, reasons}``: the library's answer (``library_stock_seat``), or ``made_<error>`` when the
        example could not be made on the seat (the file changed, or the stock refused it)."""
        if not (_ID.match(str(pick.get("matter_id") or "")) and _ID.match(str(pick.get("file_id") or ""))):
            return {"status": "unreadable", "reasons": ["bad_id"]}
        ask = {k: pick.get(k) for k in ("matter_id", "file_id", "sha256", "kind", "set_type", "version")}
        made = self._hermes(MAKE_SCRIPT, {**ask, "attorney": pick.get("attorney_key") or None})
        if not made.get("ok"):
            return {"status": f"made_{made.get('error') or 'failed'}", "reasons": [str(made.get("code") or "")]}
        spool, made_sha = str(made.get("dir") or ""), str(made.get("made_sha") or "")
        if not (_SPOOL.match(spool) and _SHA.match(made_sha)):
            return {"status": "made_failed", "reasons": ["bad_spool"]}
        s, tasks_py = self.seat, self.seat.layout["TASKS_PYTHON"]
        line = (
            f"env {s.broker_env()} {tasks_py} -m tasks.library_stock_seat submit --dir {spool} "
            f"--sha256 {made_sha} --source-matter-id {pick['matter_id']} --wait {SUBMIT_WAIT_S}; "
            f"rc=$?; rm -rf {spool}; exit $rc"
        )
        try:
            got = _last_json(s._root(["sh", "-c", line]).stdout)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            got = None  # the submit may have reached the broker: waited for in the ledger, never sent again
        if got is None:
            return {
                "status": "timeout",
                "reasons": ["no answer read; the run may still complete"],
                "made_sha": made_sha,
            }
        reasons = [str(r) for r in got.get("reasons") or []]
        return {"status": str(got.get("status") or "error"), "reasons": reasons, "made_sha": made_sha}


__all__ = [
    "CHUNK",
    "JUDGE_BATCH",
    "JUDGE_SCRIPT",
    "LISTING_SCRIPT",
    "MAKE_SCRIPT",
    "MATTERS_SCRIPT",
    "RECORD_SCRIPT",
    "StockSeat",
]
