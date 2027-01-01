"""Every kind's ordinary endings are KNOWN causes (2026-12-02): the registry
listed only drafting's codes, so every chronology ending read as a NEW CAUSE.
Each kind's codes are recomputed from the kind's own sources (the chronology
DAG's stages and exit maps, each kind's outcome REASON_CODES, proof/holds.py's
tables) in runners/tasks/tests/test_miss_work_kind_codes.py, which runs where the
runner's own packages are installed; a new ending added without a registry
line fails there.

Every value is invented."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

from bin.lib import miss_derive as md
from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

OPERATOR = Path(__file__).resolve().parents[2]
J1 = "01KTJ0BX0000000000000000A1"
WORK_KINDS = ("medchron", "demand", "negotiation", "litigation", "records")


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _tasks_import() -> None:
    for p in (OPERATOR / "runners" / "tasks", OPERATOR):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def _row(action: str, minute: int, **meta) -> dict:
    return {"id": f"{action}-{minute}", "ts": f"2026-12-02T15:{minute:02d}:00.000Z", "action_type": action,
            "metadata": json.dumps(meta)}  # fmt: skip


def test_a_work_kind_code_is_known_only_on_its_own_work_kind(reg):
    assert reg.known("medchron", "vision") and not reg.known("records", "vision")
    assert reg.known("litigation", "leak_found") and not reg.known("medchron", "leak_found")


def test_a_chronology_refusal_keeps_its_own_code_not_the_refused_prefix(reg):
    rows = [_row("MEDCHRON_TASK_SUBMITTED", 0, task_id=J1),
            _row("MEDCHRON_TASK_FAILED", 1, task_id=J1,
                 reason="refused: list_matter: the matter already holds a delivered chronology")]  # fmt: skip
    (m,) = md.misses_from_rows(rows, reg)
    assert (m.work_kind, m.code, reg.known(m.work_kind, m.code)) == ("medchron", "list_matter", True)


def test_update_held_takes_a_sub_for_every_needle_proof_holds_classifies(reg):
    _tasks_import()
    from tasks.proof import holds

    for needle, _cls, _page in holds._UPDATE_HELD:
        assert mx.words_sub(reg, "update_held", f"update_held: the new records {needle} x"), needle
    rows = [_row("MEDCHRON_TASK_SUBMITTED", 0, task_id=J1),
            _row("MEDCHRON_TASK_HELD", 1, task_id=J1,
                 reason="update_held: two files carry the newest date; last output: name a different person")]  # fmt: skip
    (m,) = md.misses_from_rows(rows, reg)
    assert (m.event, m.code, m.sub) == ("held", "update_held", "which_chronology")  # the last output is never read


def test_a_words_entry_for_a_sub_the_code_does_not_have_is_refused(tmp_path):
    doc = yaml.safe_load(ms.REGISTRY.read_text(encoding="utf-8"))
    doc["sub_codes"]["update_held"]["words"]["not_a_sub"] = "x"
    (tmp_path / "r.yaml").write_text(yaml.safe_dump(doc))
    with pytest.raises(ms.RegistryError):
        ms.load(tmp_path / "r.yaml")


# -- the request endings the second history run read as NEW (2026-12-02) ---------------------

#: The reply relay's hold codes, read from the overlay plugin's own hint table.
REPLY_HINTS = OPERATOR / "hermes-smd-overlay" / "plugins" / "hermes-smd-reply" / "notice.py"


def _reply_holds() -> set[str]:
    import ast

    tree = ast.parse(REPLY_HINTS.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "_REASON_HINTS":
            assert isinstance(n.value, ast.Dict)
            return {k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return set()


def _request_ending_codes() -> dict[str, set[str]]:
    _tasks_import()
    from bin.lib import miss_history as mh
    from bin.lib import work_health as wh
    from tasks.proof import gate

    return {
        ms.ANY_WORK_KIND: ({"task_stopped"} & set(gate.CODES)) | ({"duplicate_reply"} & _reply_holds())
        | ({"superseded"} & set(wh._CLOSED_REASONS)),
        "drafting": set(mh.CENSUS_STOP_CODES),
    }  # fmt: skip


def test_the_request_endings_the_second_run_read_as_new_are_known(reg):
    codes = _request_ending_codes()
    assert codes[ms.ANY_WORK_KIND] == {"task_stopped", "duplicate_reply", "superseded"}  # each still in its source
    assert codes["drafting"] == {"no_task_created", "no_job_created", "none", "asked_back"}  # old name too
    from bin.lib import miss_history as mh

    history = mh.with_census(reg)
    assert sorted(c for cs in codes.values() for c in cs if not history.known("drafting", c)) == []
    assert all(reg.known(work_kind, c) for work_kind in WORK_KINDS for c in codes[ms.ANY_WORK_KIND])
    # The census's codes are known to a history run only: live, no kind writes them (r38 P3).
    assert not any(reg.known("drafting", c) for c in codes["drafting"])


# -- chronology codes from PRs not yet on main ----------------------------------------------

#: Sent by the chronology session 2026-12-02. A code missing from the registry
#: FAILS (never skips); once its PR merges, ``_medchron_codes``
#: (runners/tasks/tests/test_miss_work_kind_codes.py) recomputes what the DAG emits. #4316's merge exits 3 to 5 join this list when final.
PENDING_MEDCHRON = {"render_unmeasured": "#4315", "redo_no_collapse": "#4315", "redo_unseeded": "#4315",
                    "redo_refused": "#4315", "merge": "#4316", "merge_lost_citation": "#4316",
                    "merge_lost_paragraph": "#4316", "merge_lost_entry": "#4316", "merge_lost_fact": "#4316"}  # fmt: skip
#: The reasons as the chronology heads write them (#4316 1aa2b8c53: medchron/dag.py merge exit 1,
#: stages/merge.py FALSIFIED 3-6; #4315 83da73cad: stages/render.py, medchron_redo.py): each must
#: read as its own code, never as "merge".
PENDING_REASONS = {
    "merge: the model could not merge a routed cluster": "merge",
    "merge_lost_citation: the merge falsifier found a citation lost": "merge_lost_citation",
    "merge_lost_paragraph: the merge falsifier found a paragraph lost": "merge_lost_paragraph",
    "merge_lost_entry: the merge falsifier found an entry lost": "merge_lost_entry",
    "merge_lost_fact: the merge falsifier found a fact of a sentence stated once lost": "merge_lost_fact",
    "render_unmeasured: render: the redo's new document pages could not be measured": "render_unmeasured",
    "redo_no_collapse: render: the redo's record does not show each visit written once": "redo_no_collapse",
    "redo_refused:not_root: a redo of a delivered chronology is SMD's act on the seat": "redo_refused",
}
REDO_SUBS = ("not_root", "not_delivered", "superseded", "update_row", "not_newest", "other_client", "bad_request")


def test_every_pending_chronology_code_is_registered(reg):
    assert sorted(c for c in PENDING_MEDCHRON if not reg.known("medchron", c)) == []
    assert reg.sub_codes["redo_refused"] == frozenset(REDO_SUBS)


def test_each_chronology_reason_reads_as_its_registered_code(reg):
    got = {r: mx.reason_code(r) for r in PENDING_REASONS}
    assert got == PENDING_REASONS
    assert all(reg.known("medchron", c) for c in got.values())


def test_a_redo_refusal_takes_its_sub_from_its_own_head(reg):
    for sub in REDO_SUBS:
        assert mx.words_sub(reg, "redo_refused", f"redo_refused:{sub}: the job named is x") == sub
    assert mx.reason_code("redo_refused:not_root: x") == "redo_refused"
    assert mx.words_sub(reg, "redo_refused", "redo_refused: no sub named") == ""


# -- visit first (plan chron-visit-first, 2026-12-03) ---------------------------------------

#: The visit-first exits as medchron/dag.py writes them: visit_cut refused (3, 4)
#: and incomplete (75); map held (2); visit_check held (2, 3) and incomplete (75).
VISIT_FIRST_REASONS = {
    "visit_cut refused: the redo began in a form this release no longer runs": "visit_cut",
    "visit_cut refused: the partition invariant failed (a page line in no kept section)": "visit_cut",
    "visit_cut incomplete: an index request was refused or cut off after its retries": "visit_cut",
    "map held: a visit packet's answer holds zero or several entries": "map",
    "visit_check held: a number, drug or negation is not on a page its entry cites": "visit_check",
    "visit_check held: a visit has more than one entry after the re-cut": "visit_check",
    "visit_check incomplete: a repair request was refused or cut off after its retries": "visit_check",
}


@pytest.mark.parametrize(("reason", "code"), sorted(VISIT_FIRST_REASONS.items()))
def test_each_visit_first_ending_reads_as_a_known_chronology_code(reg, reason, code):
    assert mx.reason_code(reason) == code
    assert reg.known("medchron", code) and not reg.known("records", code)


def test_the_retired_visit_once_ending_stays_known_for_rows_written_before_the_release(reg):
    assert reg.known("medchron", "visit_once")


# -- a chronology the firm's workspace runs (2026-12-07) ----------------------------------------

KEY = "medical-chronology-maintainer"
TAKEN = f"workrunner: taken by the firm's workspace ({KEY})"
NOTE = f"lane_unproven: {KEY}"
#: The kind keys the seat's kind-proofs revoke FOR the firm's workspace (``taken_by: workrunner``).
WORKSPACE = frozenset({KEY})


def _whole(note: str) -> list[dict]:
    """A chronology the workspace took, handed back, took again and delivered, as the seat wrote it:
    ``note`` is the kind gate's row type, MEDCHRON_TASK_KIND_HELD now, MEDCHRON_TASK_SUBMITTED (with a state)
    before 2026-12-07, which a task already waiting on the seat still carries."""
    return [_row("MEDCHRON_TASK_SUBMITTED", 1, task_id=J1, request_ref="<chron@firm>", units=3),
            _row(note, 2, task_id=J1, state="submitted", reason=NOTE),
            _row("MEDCHRON_TASK_RUNNING", 3, task_id=J1, state="running", reason=TAKEN),
            _row("MEDCHRON_TASK_PROGRESS", 4, task_id=J1, state="running", cents=40),
            _row("MEDCHRON_TASK_RELEASED", 5, task_id=J1, state="submitted", prev_state="running", reason=NOTE),
            _row("MEDCHRON_TASK_PROGRESS", 6, task_id=J1, state="running", reason=TAKEN),
            _row("MEDCHRON_TASK_DELIVERED", 7, task_id=J1, state="delivered", pages=9, cents=300)]  # fmt: skip


@pytest.mark.parametrize("note", ["MEDCHRON_TASK_KIND_HELD", "MEDCHRON_TASK_SUBMITTED"])
def test_a_chronology_the_workspace_delivered_is_no_miss(reg, note):
    """FALSIFIER: count the kind gate's note or the release on a kind the seat closed FOR the workspace, and
    every chronology it delivers opens a fix report as held at the kind gate."""
    d = md.Deriver(reg, workspace_keys=WORKSPACE).feed(_whole(note))
    assert d.misses() == []
    assert [(p.work_kind, p.task) for p in d.passes()] == [("medchron", J1)]


def test_a_later_row_never_blanks_the_tasks_request_or_kind(reg):
    """FALSIFIER: let every SUBMITTED row set the request and a miss loses the request it came from, so the
    hourly collector misattributes it."""
    rows = _whole("MEDCHRON_TASK_SUBMITTED")[:-1] + [
        _row("MEDCHRON_TASK_FAILED", 8, task_id=J1, state="failed", reason="vision: x")
    ]
    (miss,) = md.Deriver(reg, workspace_keys=WORKSPACE).feed(rows).misses()
    assert (miss.request, miss.kind, miss.code) == ("<chron@firm>", "medchron", "vision")


def test_a_hold_on_a_work_kind_not_closed_for_the_workspace_is_a_miss_as_drafting_s_is(reg):
    rows = [_row("MEDCHRON_TASK_SUBMITTED", 1, task_id=J1, request_ref="<chron@firm>", units=3),
            _row("MEDCHRON_TASK_KIND_HELD", 2, task_id=J1, state="submitted", reason=NOTE)]  # fmt: skip
    (miss,) = md.Deriver(reg).feed(rows).misses()
    assert (miss.request, miss.event, miss.stage, miss.code) == (
        "<chron@firm>",
        "held",
        "work_kind_gate",
        "lane_unproven",
    )


def test_the_old_shape_note_is_never_a_miss_as_on_main(reg):
    """A SUBMITTED note (before 2026-12-07) was never counted, whatever the kind: unchanged."""
    rows = [_row("MEDCHRON_TASK_SUBMITTED", 1, task_id=J1, request_ref="<chron@firm>", units=3),
            _row("MEDCHRON_TASK_SUBMITTED", 2, task_id=J1, state="submitted", reason=NOTE)]  # fmt: skip
    assert md.Deriver(reg).feed(rows).misses() == []


def _collector():
    import importlib.util

    spec = importlib.util.spec_from_file_location("miss_collect_script", OPERATOR / "bin" / "miss-collect.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _seat_file(tmp_path, monkeypatch, revoked: str | None) -> None:
    from bin.lib import work_health_revoked as rv

    seat = tmp_path / "seat-a"
    seat.mkdir()
    if revoked is not None:
        (seat / "kind-proofs.yaml").write_text(
            f"schema: 1\nlanes: {{}}\nrevoked:\n  - key: {revoked}\n    why: closed\n    taken_by: workrunner\n"
        )
    monkeypatch.setattr(rv, "CUSTOMERS", tmp_path)


def test_the_hourly_collector_reads_the_seats_workspace_work_kinds(tmp_path, monkeypatch, reg):
    """FALSIFIER: build the hourly Deriver without the seat's keys and a delivered workspace chronology is a
    held-at-the-lane-gate miss."""
    _seat_file(tmp_path, monkeypatch, KEY)
    assert _collector()._seat_misses("seat-a", _whole("MEDCHRON_TASK_KIND_HELD"), reg, {}).misses == []


def test_without_the_seats_work_kind_proofs_the_wait_is_a_miss(tmp_path, monkeypatch, reg):
    _seat_file(tmp_path, monkeypatch, None)
    (miss,) = _collector()._seat_misses("seat-a", _whole("MEDCHRON_TASK_KIND_HELD"), reg, {}).misses
    assert (miss.event, miss.stage, miss.code) == ("held", "work_kind_gate", "lane_unproven")


def test_the_history_proof_reads_the_named_seats_workspace_work_kinds(tmp_path, monkeypatch):
    _seat_file(tmp_path, monkeypatch, KEY)
    assert _collector().workspace_keys(["seat-a"]) == frozenset({KEY})
    assert _collector().workspace_keys([]) == frozenset()


def test_the_attribution_proof_reads_the_workspace_work_kinds_too(reg):
    from bin.lib import miss_attribute as ma

    v = next(x for x in ma.VARIANTS if x.name == "now")
    req = [mh_request("r1", [J1])]
    without = ma.run(v, reg, _whole("MEDCHRON_TASK_KIND_HELD"), req, lambda d, m: [])
    with_keys = ma.run(v, reg, _whole("MEDCHRON_TASK_KIND_HELD"), req, lambda d, m: [], WORKSPACE)
    assert any(s.code == "lane_unproven" for sigs in without.sigs.values() for s in sigs.values())
    assert not any(s.code == "lane_unproven" for sigs in with_keys.sigs.values() for s in sigs.values())


def mh_request(rid: str, tasks: list[str]):
    from bin.lib import miss_history as mh

    return mh.Request(rid, tasks, hand={"c01"})


@pytest.mark.parametrize(
    "key,sub",
    [(KEY, "fresh"), (f"{KEY}.update_delivered", "revise")],
)
def test_a_chronology_work_kind_key_has_its_sub(reg, key, sub):
    """The chronology's keys carry no class: the bare skill is a first chronology, .update_delivered an update."""
    assert mx.derive(reg, "lane_unproven", f"lane_unproven: {key}") == sub
