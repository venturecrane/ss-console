"""A revision the firm's workspace takes is queued for it, never handed to SMD (2026-12-07).

Two of the broker's routing rules that hand a revision request to SMD by hand give
way to the workspace: one on responses filed with exhibits (``prior_exhibits_by_smd``)
and one on a delivery of more sets than the old runner revises at once
(``prior_several_drafts``). Each is the old route's limit. When the firm's workspace
takes the revise kind (the seat closes ``document-drafter.revise_<class>`` with
``taken_by: workrunner``, ``work_kind_takers``), the workspace revises the documents itself,
exhibits and index included, so the request is queued as a revision that waits for it.
A third rule, on a failed task whose documents SMD filed by hand (``prior_filed_by_smd``),
does not give way: SMD records that delivery first. With the kind not taken every rule
is as before. Names, threads and ids are invented.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_drafting_filed_by_smd import _sets, _seat
from test_drafting_route_propounded import ASKED, NAMES, REPLIES, THREADS, _delivered, _many, _queued
from test_drafting_verbs import call

from workspace_broker import work_kind_takers, smd_owed
from workspace_broker.drafting_route import EXHIBITS_BY_SMD, SEVERAL_DRAFTS

KEY = "document-drafter.revise_discovery_set"


def _proofs(tmp_path: Path, monkeypatch, revoked: list[dict], events: list[dict] | None = None) -> None:
    base = tmp_path / "lane-proofs"
    base.mkdir(exist_ok=True)
    lines = ["schema: 1", "lanes: {}", "revoked:"] + [
        f"  - key: {r['key']}\n    why: closed" + (f"\n    taken_by: {r['taken_by']}" if "taken_by" in r else "")
        for r in revoked
    ]
    (base / work_kind_takers.AUTHORED_NAME).write_text(
        "\n".join(lines if revoked else lines[:2] + ["revoked: []"]) + "\n"
    )
    if events is not None:
        (base / work_kind_takers.RUNTIME_NAME).write_text(json.dumps({"events": events}))
    monkeypatch.setenv(work_kind_takers.DIR_ENV, str(base))


def _taken(tmp_path, monkeypatch, key: str = KEY) -> None:
    _proofs(tmp_path, monkeypatch, [{"key": key, "taken_by": "workrunner"}])


def _with_exhibits(broker, writer) -> str:
    """Propounded sets filed with an exhibit PDF and the old kind's index beside them."""
    jid = call(broker, "drafting_task_submit", envelope=_sets(ASKED))["task_id"]
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="running", fields={})
    files = [{"name": n, "size": 3000 + i, "role": "draft"} for i, n in enumerate(NAMES)]
    files += [{"name": "Exhibit A.pdf", "size": 9000, "role": "exhibit"},
              {"name": "Exhibit Index.pdf", "size": 900, "role": "exhibit_index"}]  # fmt: skip
    proof = [{"file_id": f"file-{i:04d}", "size": f["size"], "sha256": "e" * 64} for i, f in enumerate(files)]
    writer.append({"action_type": "DELIVERY_PROVEN", "actor": "workspace-broker", "actor_role": "broker",
                   "metadata": json.dumps({"work_kind": "drafting", "task_id": jid, "files": proof})})  # fmt: skip
    fields = {"cents": 300, "folder_id": "folder-sets-0001", "delivery": {"files": files, "cents": 300}}
    call(broker, "drafting_task_record", pid=1, uid=0, task_id=jid, state="delivered", fields=fields)
    return jid


# -- (a) responses filed with exhibits ---------------------------------------------------


def test_with_the_kind_taken_a_reply_on_filed_exhibits_is_queued_for_the_workspace(tmp_path, monkeypatch) -> None:
    """FALSIFIER: keep the exhibit rule for a kind the workspace takes and the request is
    held for SMD by hand, the old route's limit, though the workspace revises exhibits."""
    _taken(tmp_path, monkeypatch)
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    prior = _with_exhibits(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] and out["mode"] == "revise" and out["revise_of"] == prior
    revise = _queued(queue, out["task_id"])["revise"]
    assert [u["file_id"] for u in revise["units"]] == ["file-0000", "file-0001", "file-0002"]
    # The exhibits and the index ride with the sets, by file id and role, so the workspace lays them out.
    assert [(f["file_id"], f["role"], f["name"]) for f in revise["files"]] == [
        ("file-0003", "exhibit", "Exhibit A.pdf"),
        ("file-0004", "exhibit_index", "Exhibit Index.pdf"),
    ]
    assert all(f["prior_task_id"] == prior and f["folder_id"] == "folder-sets-0001" for f in revise["files"])
    assert smd_owed.open_items(db)["owed"] == []


@pytest.mark.parametrize(
    "revoked,events",
    [
        ([], None),  # no kind proofs at all: the seat's own route
        ([{"key": KEY}], None),  # closed, but nobody named to take it
        ([{"key": "document-drafter.discovery_set", "taken_by": "workrunner"}], None),  # the fresh kind only
        ([], [{"key": KEY, "event": "revoked", "taken_by": "workrunner"}, {"key": KEY, "event": "proven"}]),
    ],
)
def test_with_the_kind_not_taken_a_reply_on_filed_exhibits_stays_smds(tmp_path, monkeypatch, revoked, events) -> None:
    _proofs(tmp_path, monkeypatch, revoked, events)
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _with_exhibits(broker, writer)
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] is False and out["code"] == EXHIBITS_BY_SMD


def test_a_runtime_revoke_naming_the_workspace_is_the_switch_too(tmp_path, monkeypatch) -> None:
    _proofs(tmp_path, monkeypatch, [], [{"key": KEY, "event": "revoked", "taken_by": "workrunner"}])
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _with_exhibits(broker, writer)
    assert call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))["accepted"]


def test_a_reply_with_no_exhibit_is_queued_exactly_as_before_whoever_takes_it(tmp_path, monkeypatch) -> None:
    """Kind taken or not, a delivery with no exhibit gets the same block, with no ``files`` key."""
    blocks = []
    for taken in (False, True):
        sub = tmp_path / str(taken)
        sub.mkdir()
        _taken(sub, monkeypatch) if taken else _proofs(sub, monkeypatch, [])
        broker, _db, queue, writer = _seat(sub, THREADS.__getitem__)
        prior = _delivered(broker, writer)
        out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
        revise = _queued(queue, out["task_id"])["revise"]
        assert "files" not in revise
        blocks.append(json.dumps(revise, sort_keys=True).replace(prior, "<prior>"))
    assert blocks[0] == blocks[1]


def test_the_switch_is_never_read_when_no_rule_would_refuse(tmp_path, monkeypatch) -> None:
    """Byte for byte as before: an ordinary revision never reads the seat's lane-proofs."""
    from workspace_broker import drafting_route

    def boom(*_a, **_k):
        raise AssertionError("the switch was read")

    monkeypatch.setattr(drafting_route, "_workspace_takes", boom)
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer)
    assert call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))["accepted"]


# -- (b) more sets than the old runner revises at once ------------------------------------


def test_with_the_kind_taken_more_than_thirty_sets_are_queued_for_the_workspace(tmp_path, monkeypatch) -> None:
    """FALSIFIER: keep the 30-set ceiling for a kind the workspace takes and the request is
    held for SMD by hand, though the ceiling is the old runner's."""
    _taken(tmp_path, monkeypatch)
    broker, db, queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer, names=_many(31))
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] and out["mode"] == "revise"
    assert len(_queued(queue, out["task_id"])["revise"]["units"]) == 31
    assert smd_owed.open_items(db)["owed"] == []


def test_with_the_kind_not_taken_more_than_thirty_sets_stay_smds(tmp_path, monkeypatch) -> None:
    _proofs(tmp_path, monkeypatch, [{"key": KEY}])
    broker, _db, _queue, writer = _seat(tmp_path, THREADS.__getitem__)
    _delivered(broker, writer, names=_many(31))
    out = call(broker, "drafting_task_submit", envelope=_sets(*REPLIES[0]))
    assert out["accepted"] is False and out["code"] == SEVERAL_DRAFTS


# -- the reader ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "revoked,events,expect",
    [
        ([{"key": KEY, "taken_by": "workrunner"}], None, True),
        ([{"key": KEY, "taken_by": "workrunner"}], [{"key": KEY, "event": "proven"}], True),  # authored decides
        ([{"key": KEY}], [{"key": KEY, "event": "revoked", "taken_by": "workrunner"}], False),  # authored decides
        ([], [{"key": KEY, "event": "revoked", "taken_by": "workrunner"}], True),
        ([], [{"key": KEY, "event": "revoked"}], False),
        ([], [{"key": KEY, "event": "revoked", "taken_by": "workrunner"}, {"key": KEY, "event": "proven"}], False),
        ([], None, False),
    ],
)
def test_the_reader_follows_the_runners_rule(tmp_path, monkeypatch, revoked, events, expect) -> None:
    _proofs(tmp_path, monkeypatch, revoked, events)
    assert work_kind_takers.taken_by_workspace(KEY) is expect


def test_an_unreadable_file_takes_nothing(tmp_path, monkeypatch) -> None:
    (tmp_path / work_kind_takers.AUTHORED_NAME).write_text("revoked: [unclosed\n")
    (tmp_path / work_kind_takers.RUNTIME_NAME).write_text("{not json")
    monkeypatch.setenv(work_kind_takers.DIR_ENV, str(tmp_path))
    assert work_kind_takers.taken_by_workspace(KEY) is False
    monkeypatch.setenv(work_kind_takers.DIR_ENV, str(tmp_path / "absent"))
    assert work_kind_takers.taken_by_workspace(KEY) is False
