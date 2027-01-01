"""The kind of work outputs are in sync with operator/contracts/work-kinds.yaml.

operator/bin/gen-work-kinds.py writes one Python module per install tree, the
console's TypeScript module and a shell file from the one declaration. This is
the CI guard that a kind of work added or changed in the yaml reaches every output, and
that nobody edits an output by hand.

Run::

    cd operator && python3 -m pytest bin/tests/test_task_work_kinds_generation.py -v
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from adapter.audit_log import ACCEPTED_ACTION_TYPES, DECLARED_ACTION_TYPES
from bin.lib import work_kinds, work_kind_takers, work_kind_takers_gen, work_kinds_gen as gen

ROOT = gen.repo_root()


def _cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_work_kinds_under_test", ROOT / gen.GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_outputs_are_in_sync() -> None:
    assert _cli().main(["gen-work-kinds.py", "--check"]) == 0


def test_every_python_output_is_the_same_module() -> None:
    texts = {(ROOT / rel).read_text(encoding="utf-8") for rel in gen.PYTHON_RELS}
    assert len(texts) == 1


def test_a_hand_edit_to_an_output_fails_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for rel in (
        gen.CONTRACT_REL,
        gen.SHELL_REL,
        gen.TS_REL,
        gen.VOCABULARY_REL,
        *gen.PYTHON_RELS,
        *work_kind_takers_gen.PYTHON_RELS,
        work_kind_takers_gen.TS_REL,
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    monkeypatch.setattr(gen, "repo_root", lambda: tmp_path)
    cli = _cli()
    assert cli.main(["gen-work-kinds.py", "--check"]) == 0
    broker = tmp_path / "operator/workspace_broker/work_kinds.py"
    broker.write_text(broker.read_text(encoding="utf-8").replace('"records",\n)', '"records",\n    "extra",\n)'))
    assert cli.main(["gen-work-kinds.py", "--check"]) == 1
    assert cli.main(["gen-work-kinds.py"]) == 0
    assert cli.main(["gen-work-kinds.py", "--check"]) == 0


def _enabled() -> set[str]:
    spaces = json.loads((work_kind_takers_gen.OPERATOR / "ops-machine/workspaces.json").read_text())["workspaces"]
    return {k for ws in spaces.values() for k in (ws.get("workrunner") or {}).get("enabled_kinds") or []}


def test_a_work_kind_is_taken_by_nothing_exactly_when_no_workspace_and_no_seat_run_takes_it() -> None:
    """The committed copy against the workspace's switched-on kinds, for every kind with a queue."""
    path = work_kind_takers_gen.OPERATOR / "document_deliverables/pickup/candidates.py"
    kinds = work_kind_takers_gen._module("_candidates_under_test", path).TASK_KINDS
    enabled, seat = _enabled(), work_kind_takers_gen.seat_run_keys()
    assert enabled and seat
    for key, kind in kinds.items():
        runs = any(key == k or key.startswith(f"{k}.") for k in seat)
        assert work_kind_takers.nothing_takes(key) is (kind not in enabled and not runs), key
    said = {work_kind_takers.nothing_takes(work_kinds.KIND_SKILL[work_kind]) for work_kind in work_kinds.QUEUED_KINDS}
    assert said == {True, False}  # both answers are held by today's kinds, so neither half is vacuous
    assert work_kind_takers.nothing_takes("document-drafter.a_class_added_later")


def test_switching_a_kind_on_gives_its_work_kind_a_taker() -> None:
    """A request kind of a kind of work's own and a drafting class, neither written anywhere in the generator."""
    work_kinds = {"some-skill": "some_kind", "some-skill.again": "some_kind", "other-skill": "other_kind"}
    assert work_kind_takers_gen.workspace_keys({"some_kind", "new_paper"}, work_kinds) == (
        "document-drafter.new_paper",
        "some-skill",
        "some-skill.again",
    )
    assert work_kind_takers_gen.workspace_keys(set(), work_kinds) == ()


def test_the_generated_python_reads_back_the_declaration() -> None:
    decl = gen.load(ROOT / gen.CONTRACT_REL)
    spec = importlib.util.spec_from_file_location("job_lanes_under_test", ROOT / gen.PYTHON_RELS[0])
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.WORK_KINDS == tuple(work_kind.name for work_kind in decl.work_kinds)
    for name, _comment, value in gen.constants(decl):
        assert getattr(mod, name) == value, name
    # Not vacuous: the declaration holds today's seven kinds of work and their columns.
    assert set(mod.WORK_KINDS) == {
        "medchron",
        "demand",
        "drafting",
        "litigation",
        "negotiation",
        "note",
        "records",
    }
    assert set(mod.QUEUED_KINDS) == set(mod.WORK_KINDS) - {"note", "records"}


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_the_shell_output_sources_and_answers() -> None:
    script = f'. "{ROOT / gen.SHELL_REL}"; smd_kind_skill records; echo "$SMD_FIRM_INPUT_DIR_KINDS"; smd_kind_skill nope || echo none'
    out = subprocess.run(  # noqa: S603 - a fixed bash argv sourcing the committed generated file
        ["bash", "-c", script], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert out == ["matter-records", "demand drafting litigation", "none"]


def _work_kinds_yaml(body: str) -> str:
    return f"work_kinds:\n  a:\n    skill: s-a\n  b:\n{body}firm_input_extras: []\n"


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("    skill: s-b\n    bogus: 1\n", "unknown fields"),
        ("    queued: true\n    skill: s-b\n", "queue_dir, tasks_dir and child_pid"),
        ("    skill: s-b\n    queue_dir: q\n", "queue_dir, tasks_dir and child_pid"),
        ("    skill: s-b\n    queued: false\n", "is a flag"),
        ("    skill: s-b\n    firm_inputs: dir\n", "come together"),
        ("    skill: s-b\n    firm_inputs: tree\n    firm_module: tasks.b.firm\n", "file or dir"),
        ("    skill: s-b\n    broker_firm_copy: true\n", "needs firm_inputs"),
        ("    skill: s-b\n    scheduled: true\n", "needs a wake_word"),
        ("    queued: true\n", "needs a skill"),
        ("    skill: s-b\n    waits_for: [a]\n", "only a queued kind of work waits"),
        (
            "    skill: s-b\n    queued: true\n    queue_dir: q\n    tasks_dir: j\n    child_pid: c\n    waits_for: [a]\n",
            "other queued kinds of work, once each",
        ),
        (
            "    skill: s-b\n    queued: true\n    queue_dir: q\n    tasks_dir: j\n    child_pid: c\n    waits_for: a\n",
            "list of kind names",
        ),
    ],
)
def test_a_bad_declaration_is_refused(tmp_path: Path, body: str, why: str) -> None:
    bad = tmp_path / "work-kinds.yaml"
    bad.write_text(_work_kinds_yaml(body), encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        gen.load(bad)


# ---- the Record's action names: one rule, two names -----------------------------

VOCABULARY = json.loads((ROOT / gen.VOCABULARY_REL).read_text(encoding="utf-8"))
DECLARED = sorted({*VOCABULARY["overlayTypes"], *VOCABULARY["consoleOnly"]} | DECLARED_ACTION_TYPES)

#: Names no list declares: written once and no more, or not written yet. The rule was not made from them.
UNDECLARED = {
    "CASEFILE_JOB_SUBMITTED": "CASEFILE_TASK_SUBMITTED",
    "DRAFTING_JOB_QUEUED": "DRAFTING_TASK_QUEUED",
    "RECORDS_JOB_REVIEW": "RECORDS_TASK_REVIEW",
    "LIBRARY_SETUP_JOB_ADDED": "LIBRARY_SETUP_TASK_ADDED",
    "INVOICES_JOB_LANE_HELD": "INVOICES_TASK_KIND_HELD",
    "ENTITLEMENT_REVOKED": "PERMISSION_REVOKED",
}


def test_the_renamed_table_is_the_rule_over_every_declared_name() -> None:
    renamed = VOCABULARY["renamed"]
    assert renamed == {pair[0]: pair[1] for pair in map(work_kinds.both_actions, DECLARED) if len(pair) == 2}
    assert set(renamed.values()) == {n for n in DECLARED if "_TASK_" in n}
    assert [n for n in DECLARED if work_kinds.current_action(n) != n] == []  # nothing writes an older name
    assert not [new for new in renamed.values() if "JOB" in new or "WORK_KIND" in new]


def test_a_renamed_name_is_one_to_one_and_no_other_action_has_it() -> None:
    renamed = VOCABULARY["renamed"]
    assert len(set(renamed.values())) == len(renamed)
    assert not set(renamed) & set(DECLARED)


@pytest.mark.parametrize("old, new", [*VOCABULARY["renamed"].items(), *UNDECLARED.items()])
def test_either_name_leads_to_both(old: str, new: str) -> None:
    assert work_kinds.current_action(old) == work_kinds.current_action(new) == new
    assert work_kinds.both_actions(old) == work_kinds.both_actions(new) == (old, new)


@pytest.mark.parametrize(
    "name", ["REPLY_SENT", "MEDCHRON_DELIVERY_ADDED", "_JOB_", "JOB_HELD", "A_JOB_HELD\n", "a_JOB_b", ""]
)
def test_a_name_the_rule_does_not_cover_comes_back_unchanged(name: str) -> None:
    assert work_kinds.current_action(name) == name
    assert work_kinds.both_actions(name) == (name,)


def test_the_record_accepts_an_action_under_either_name() -> None:
    assert ACCEPTED_ACTION_TYPES == {n for d in DECLARED_ACTION_TYPES for n in work_kinds.both_actions(d)}
    assert {"DRAFTING_JOB_LANE_HELD", "DRAFTING_TASK_KIND_HELD"} <= ACCEPTED_ACTION_TYPES
    assert "INVOICES_TASK_HELD" not in ACCEPTED_ACTION_TYPES  # by the rule, never a pattern that lets any kind in
