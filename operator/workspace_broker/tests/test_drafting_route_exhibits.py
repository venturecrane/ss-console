"""A reply about a delivery that filed exhibits is SMD's until the revision kind applies it (review 2026-12-02).

The exhibit build files exhibit PDFs and their index beside a production
response. Until the revision kind calls ``tasks.drafting.exhibit_change``, a reply
to such a delivery must not revise the responses alone and leave the filed
exhibits as they were: it is held for SMD by name (``prior_exhibits_by_smd``),
recorded as owed. A delivery with no exhibit (every firm with the build off)
is routed exactly as before. Names, threads and ids are invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_filed_by_smd import _sets, _seat
from test_drafting_route_propounded import ASKED, NAMES, REPLIES, THREADS
from test_drafting_verbs import call

from workspace_broker import smd_owed
from workspace_broker.drafting_route import EXHIBITS_BY_SMD
from workspace_broker.drafting_verbs import REFUSAL_HAND_CODES, REFUSAL_OUR_CODES


def _delivered(broker, writer, exhibits: bool) -> str:
    jid = call(broker, "drafting_task_submit", envelope=_sets(ASKED))["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [{"name": n, "size": 3000 + i, "role": "draft"} for i, n in enumerate(NAMES)]
    if exhibits:
        files.append({"name": "Exhibit A.pdf", "size": 9000, "role": "exhibit"})
    proof = [{"file_id": f"file-{i:04d}", "size": f["size"], "sha256": "e" * 64} for i, f in enumerate(files)]
    writer.append({"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker",
                   "metadata": json.dumps({"work_kind": "drafting", "task_id": jid, "files": proof})})  # fmt: skip
    fields = {"cents": 300, "folder_id": "folder-sets-0001", "delivery": {"files": files, "cents": 300}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    return jid


def test_a_reply_to_a_delivery_with_exhibits_is_held_for_smd_by_name(tmp_path) -> None:
    """FALSIFIER: without the check the reply is queued as a revision of the
    responses only, and the filed exhibits and their index stay as they were."""
    broker, db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, exhibits=True)
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] is False and out["code"] == EXHIBITS_BY_SMD and out["smd_told"] is True
    assert prior in out["reason"]
    owed = smd_owed.open_items(db)["owed"]
    assert [o["refusal_code"] for o in owed] == [EXHIBITS_BY_SMD]
    assert EXHIBITS_BY_SMD in REFUSAL_OUR_CODES and EXHIBITS_BY_SMD in REFUSAL_HAND_CODES


def test_a_delivery_with_no_exhibit_is_revised_as_before(tmp_path) -> None:
    broker, _db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _delivered(broker, writer, exhibits=False)
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    revise = json.loads((queue / f"{out['task_id']}.json").read_text())["revise"]
    assert [u["file_id"] for u in revise["units"]] == ["file-0000", "file-0001", "file-0002"]
