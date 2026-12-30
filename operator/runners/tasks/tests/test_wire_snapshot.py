"""The runner-to-broker wire, frozen: every verb the jobs runner sends.

``goldens/wire.json`` (``wire_kit.py`` says its three parts) is built from
running code only:

* each job host matrix cell checks its own LIVE traffic against its
  ``by_cell`` row (``test_host_matrix_goldens.py``); this file checks that the
  rows are exactly the matrix's cells, so no row outlives its cell;
* the verbs no lane host sends (the CLIs: backfills, credits, library setup and
  edit hand-offs, notes, attachments) are called here on the real broker, with
  no payload and with a known job id, and compared BY VALUE (``direct``);
* ``verbs``, the per-verb union the wire census reads, must equal the union of
  the two.

``JOBS_WRITE_WIRE=1`` rewrites the direct part and the union (the cells' rows
are written by the matrix under the same switch; run it first).
``JOBS_GOLDENS_OUT=<dir>`` writes them to ``<dir>/wire.json`` instead (the
integrity job, ``operator/bin/goldens/golden-integrity.py``).
``operator/bin/goldens/wire-census.py`` (a CI step) checks that every
``"action": "<verb>"`` the runner's source names is in this file.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from host_matrix_cells import CELLS
from host_matrix_kit import CLOCK, OPERATOR, freeze_broker_clock, secret_names
from host_matrix_normal import Normal
from wire_kit import locked, read, target, union

#: Runner verbs no lane host sends; each is called directly on the broker.
DIRECT = (
    "attachment_put",
    "demand_allowance",
    "drafting_allowance",
    "demand_job_resume",
    "drafting_job_resume",
    "firm_answer_file",
    "firm_answer_thread",
    "handover_answered",
    "handover_correct",
    "handover_deliver",
    "handover_end",
    "handover_mail",
    "handover_matter",
    "handover_row",
    "handover_stage",
    "handover_stop_open",
    "handover_sweep",
    "job_measures_record",
    "job_note_send",
    "library_edit_status",
    "library_edit_submit",
    "library_setup_accept_status",
    "library_setup_accept_submit",
    "library_stock_status",
    "library_stock_submit",
    "medchron_allowance",
    "medchron_allowance_credit",
    "medchron_covered_recompute",
    "medchron_job_list",
    "medchron_job_resume",
    "medchron_job_submit",
    "medchron_units_backfill",
    "negotiation_job_submit",
    "note_preview",
    "note_send",
    "preference_record",
    "usage_report",
)


def direct(tmp_path: Path, monkeypatch: Any) -> dict[str, list[dict[str, Any]]]:
    """Each direct verb on the real broker, request and reply by value (normalised)."""
    from bin.lib.golden_broker import build_broker
    from workspace_broker.canon import canonical
    from workspace_broker.request_errors import error_response_for

    from tasks import work_kinds

    monkeypatch.setenv("SMD_MATTER_FILE_REVIEW_DIR", str(tmp_path / "review"))
    queues = {
        work_kind: tmp_path / "run" / work_kinds.LANE_QUEUE_DIR[work_kind] for work_kind in work_kinds.QUEUED_LANES
    }
    b = build_broker(tmp_path, tmp_path / "audit" / "audit.db", queues)
    # The matrix's own seat clock, so a verb that answers a month answers the same one every day
    # (demand_allowance and drafting_allowance, since the seat's demand and drafting runs left the matrix).
    freeze_broker_clock(monkeypatch, SimpleNamespace(clock=lambda: CLOCK))
    norm = Normal([tmp_path], secret_names())
    known = b.medchron._db.submit(
        {"matter": {"id": "m-1", "number": "2026-PI-102", "title": ""}, "units": [], "incident": {}, "cap_usd": 1.0},
        remaining=1,
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for verb in DIRECT:
        for payload in ({}, {"job_id": known}):
            request = {"action": verb, **payload}
            try:
                reply = b.handle(request, 1, 0)
            except Exception as exc:  # noqa: BLE001 - the server's own mapping of every exception
                reply = error_response_for(exc)
            out.setdefault(verb, []).append(
                norm({"request": request, "reply": json.loads(canonical(reply))}),
            )
    return out


def test_the_runner_broker_wire_is_frozen(tmp_path, monkeypatch):
    """MUTATION: rename a direct verb, change any value a direct verb answers,
    leave a row for a cell the matrix no longer has, or let the union drift
    from its parts, and this fails."""
    got = direct(tmp_path, monkeypatch)
    dest = target()
    if dest is not None:
        with locked(dest) as doc:
            doc["direct"] = got
            doc["verbs"] = union(doc.get("by_cell", {}), got)
        return
    want = read()
    assert sorted(want["by_cell"]) == sorted(CELLS), "wire.json's cell rows are not exactly the matrix's cells"
    changed = sorted(v for v in set(got) | set(want["direct"]) if got.get(v) != want["direct"].get(v))
    assert changed == [], f"a direct verb's request or reply changed: {changed}"
    assert want["verbs"] == union(want["by_cell"], want["direct"]), "the verb union does not match its parts"
    assert OPERATOR.is_dir()


def test_writers_at_once_lose_nothing(tmp_path):
    """MUTATION: lock a file that is deleted after use and a writer reads the document half written."""

    def add(n: int) -> None:
        for i in range(25):
            with locked(tmp_path / "wire.json") as doc:
                doc["by_cell"][f"{n}/{i}"] = i

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(add, range(8)))
    assert len(read(tmp_path / "wire.json")["by_cell"]) == 200
    assert [p.name for p in tmp_path.iterdir()] == ["wire.json"]
