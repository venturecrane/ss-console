"""A firm whose customer.yaml carries ``limits.mode: proceed`` never waits on the page
allowance (the Captain's standing rule for one firm, 2026-12-08): the workspace's ``approve-standing`` writes the
approval SMD's ``allowance approve`` writes, for the task's pages past the allowance, attributed to the setting,
once. Without the setting it is refused and the task waits as before.

On the lifecycle matrix's real seat: the real chronology kind of work, broker, ledger and audit log.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from lifecycle_matrix import Life
from test_medchron_workspace_task import BY, REC, _billed, _fill, _newest, _scene, _waiting

from tasks import workspace_take
from tasks.medchron import allowance, deliver_by_smd as dbs, workspace_task as wj
from workspace_broker.task_measures import KEY, MODE


def _set_overage(life: Life, value: str | None) -> None:
    path = life.run.seat.root / "customer.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc.pop(KEY, None)
    if value:
        doc[KEY] = {MODE: value}
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def test_with_the_setting_the_overage_is_approved_once_by_the_setting_and_billed(
    tmp_path, monkeypatch, real_work_kind_gate
) -> None:
    def body(life: Life) -> dict[str, Any]:
        _set_overage(life, "proceed")
        jid = _waiting(life)
        _fill(life, 2)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        first = allowance.approve_standing(life.work_kind, jid, need=3, pages=5, left=2)
        newest = _newest(life, jid)
        with pytest.raises(wj.Already):  # a replay (a sitting run again) writes nothing
            allowance.approve_standing(life.work_kind, jid, need=3, pages=5, left=2)
        after_replay = list(_billed(life, jid))
        allowance.approve_standing(life.work_kind, jid, need=5, pages=7, left=2)  # more pages: only the difference
        seven = {**REC, "read": [{"file_id": "d1", "pages": [1, 2, 3, 4, 5, 6, 7]}]}
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, seven, update=False, by=dbs.DOCUMENT_DELIVERABLES))
        return {
            "first": first,
            "newest": newest,
            "after_replay": after_replay,
            "billed": _billed(life, jid),
            "approved": wj.approved(life.work_kind, jid),
            "state": life.client().status(jid)["state"],
        }

    got = _scene(tmp_path, monkeypatch, body)
    standing = allowance.STANDING_BY
    assert got["first"] == {"ok": True, "task_id": got["first"]["task_id"], "approved_pages": 3}
    atype, meta = got["newest"]
    assert atype == "MEDCHRON_TASK_PROGRESS" and meta["reason"].startswith(
        "workrunner: allowance overage approved by the firm's standing setting"
    )
    assert meta["allowance_overage_approved"] == {"pages": 3, "by": standing}
    assert meta["run"]["by"] == "code"  # the setting's, never a person's
    assert got["after_replay"] == [{"pages": 3, "by": standing}]
    assert got["billed"] == [{"pages": 3, "by": standing}, {"pages": 2, "by": standing}] and got["approved"] == 5
    assert got["state"] == "delivered"  # the delivery record takes the pages the setting approved


@pytest.mark.parametrize("value", [None, "wait", "Proceed please"])
def test_without_the_setting_it_is_refused_and_nothing_is_written(
    tmp_path, monkeypatch, real_work_kind_gate, value
) -> None:
    def body(life: Life) -> dict[str, Any]:
        _set_overage(life, value)
        jid = _waiting(life)
        _fill(life, 2)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        with pytest.raises(allowance.Refused):
            allowance.approve_standing(life.work_kind, jid, need=3, pages=5, left=2)
        return {
            "billed": _billed(life, jid),
            "approved": wj.approved(life.work_kind, jid),
            "row": life.client().status(jid),
        }

    got = _scene(tmp_path, monkeypatch, body)
    assert got["billed"] == [] and got["approved"] == 0
    assert not str(got["row"].get("reason") or "").startswith(wj.WAITING)  # no wait recorded either
