"""An update carries the delivered rows' cited sources (2026-11-06).

A delivered task's dir is wiped 72 hours after delivery, and an update read the
cited sources it must not file again from that dir. The delivered row's
``delivery.cited_sources`` outlives it: the broker puts every delivered row's
record on the update's queued envelope. Synthetic names, ids and hashes."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker.medchron_ledger import work_digest

from test_medchron_identity import ROOT, call, run_envelope, update_envelope, verbs  # noqa: F401 - verbs is a pytest fixture, used by name

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def _deliver(v, task_id, cited):
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task_id, state="running", fields={})
    call(
        v,
        "medchron_task_record",
        peer_uid=ROOT,
        task_id=task_id,
        state="delivered",
        fields={
            "covered": {"covered": ["d-1"], "uncovered": [], "pulled": 1},
            "delivery": {"folder_id": "f-1", "cited_sources": cited},
        },
    )


def test_an_update_is_queued_with_every_delivered_rows_cited_sources(verbs):
    v, _db, queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope())
    _deliver(v, first["task_id"], {"sample": {"d-1": SHA_A, "d-2": SHA_B}})
    second = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))
    assert second["accepted"], second
    _deliver(v, second["task_id"], {"sample": {"d-3": SHA_C, "d-2": "not a hash"}})
    third = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-4",)))
    assert third["accepted"], third
    queued = json.loads((queue / f"{third['task_id']}.json").read_text())
    assert queued["delivered_cited"] == {"sample": {"d-1": SHA_A, "d-2": SHA_B, "d-3": SHA_C}}
    # Not part of the work: a resubmission is still the same task.
    assert work_digest(queued) == work_digest({k: v for k, v in queued.items() if k != "delivered_cited"})


def test_a_run_and_a_matter_with_no_record_carry_none(verbs):
    v, _db, queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope())
    assert "delivered_cited" not in json.loads((queue / f"{first['task_id']}.json").read_text())
    _deliver(v, first["task_id"], {})
    second = call(v, "medchron_task_submit", envelope=update_envelope())
    assert second["accepted"], second
    assert "delivered_cited" not in json.loads((queue / f"{second['task_id']}.json").read_text())


def test_an_update_is_queued_with_every_file_a_delivered_row_filed(verbs):
    """2026-11-17: the update retires a delivered worksheet or records review
    only while it is still the file SMD filed; the hashes outlive the task dir."""
    v, _db, queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope())
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=first["task_id"], state="running", fields={})
    files = [
        {"name": "Alpha - Medical Billing Worksheet 09-01-26.docx", "file_id": "w-1", "size": 10, "sha256": SHA_A},
        {"name": "Alpha - Records Review 09-01-26.docx", "file_id": "r-1", "size": 9, "sha256": "not a hash"},
    ]
    delivery = {"folder_id": "f-1", "files": files}
    covered = {"covered": [], "uncovered": [], "pulled": 0}
    rec = {"covered": covered, "delivery": delivery}
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=first["task_id"], state="delivered", fields=rec)
    second = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))
    assert second["accepted"], second
    queued = json.loads((queue / f"{second['task_id']}.json").read_text())
    assert queued["delivered_files"] == {"w-1": SHA_A}
    assert work_digest(queued) == work_digest({k: v for k, v in queued.items() if k != "delivered_files"})


def _deliver_form(v, task_id, forms):
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task_id, state="running", fields={})
    rec = {"covered": {"covered": [], "uncovered": [], "pulled": 0}, "delivery": {"folder_id": "f-1"}}
    if forms is not None:
        rec["delivery"]["admin_pages"] = forms
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task_id, state="delivered", fields=rec)


def test_an_update_is_queued_with_the_form_of_the_newest_delivered_row(verbs):
    """2026-12-02: an update writes its entries in the delivered chronology's
    administrative-pages form, read from the ledger row (never from a sentence
    in the document the firm can edit). The newest delivered row per unit wins;
    a value outside the two is dropped."""
    v, _db, queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope())
    _deliver_form(v, first["task_id"], {"sample": "include"})
    second = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))
    assert second["accepted"], second
    assert json.loads((queue / f"{second['task_id']}.json").read_text())["delivered_forms"] == {"sample": "include"}
    _deliver_form(v, second["task_id"], {"sample": "omit", "other": "short"})
    third = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-4",)))
    assert third["accepted"], third
    queued = json.loads((queue / f"{third['task_id']}.json").read_text())
    assert queued["delivered_forms"] == {"sample": "omit"}
    assert work_digest(queued) == work_digest({k: v for k, v in queued.items() if k != "delivered_forms"})


def test_a_matter_whose_rows_record_no_form_carries_none(verbs):
    v, _db, queue = verbs
    first = call(v, "medchron_task_submit", envelope=run_envelope())
    _deliver_form(v, first["task_id"], None)
    second = call(v, "medchron_task_submit", envelope=update_envelope(ids=("d-3",)))
    assert second["accepted"], second
    assert "delivered_forms" not in json.loads((queue / f"{second['task_id']}.json").read_text())
