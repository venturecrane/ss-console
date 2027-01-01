"""Every shared-module copy is its source's bytes, and the yaml lists it.

operator/contracts/skill-shared-modules.yaml names one source per shared module,
the skills that carry a copy and the other processes' trees that do (broker,
gateway, task runner, connectors); operator/bin/gen-skill-shared.py writes the
copies. This is the CI guard that a source edit cannot reach a seat without its
copies, that nobody edits a copy instead of the source, and that a copy pasted
into a new skill by hand is declared. It replaced nine hand-kept sync tests
(test_broker_writer_sync, test_case_alert_routing_sync, test_casework_ledger_sync,
test_casework_view_sync, test_digest_items_sync, test_done_since_sync,
test_escalation_ledger_sync, test_skill_helpers_sync and the stamp half of
test_pre_run_gate), each of which globbed for its own copies, and on 2026-11-12
the cross-process parity tests (staff_mailbox_rule and wording_rules_store on
both sides, the overlay's two ledger digest pins, the logic_in_code byte half,
and the byte halves of the layout_store and attorney roster checks) plus three
overlay-pairs.json pins (chain.py, escalation_ledger.py, casework_ledger.py).

Run::

    cd operator && python3 -m pytest bin/tests/test_skill_shared_generation.py -v
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from bin.lib import skill_shared_gen as gen
from bin.lib import skill_text_blocks as blocks_gen

ROOT = gen.repo_root()

_GATE = '''"""An empty-seat gate."""


def probe(x):
    return x + 1


def main():
    print(probe(1))
'''

_BESPOKE = '''"""A bespoke pre_run that shares nothing with the gate."""


def decide(matters):
    return bool(matters)
'''

_YAML = """modules:
  gate:
    source: operator/templates/gate.py
    copy_as: pre_run.py
    skills: [alpha, beta]
  helpers:
    source: operator/skills/alpha/helpers.py
    copy_as: helpers.py
    skills: [beta]
  rule:
    source: operator/overlay/shared/rule.py
    copies: [operator/connector/pkg/rule.py]
"""


_HEAD = "## Rules (shared)"
_BLOCK = f"{_HEAD}\n\nwrite it right the first time\n\n"
_BLOCKS = """blocks:
  rules:
    source: operator/contracts/rules.md
    skills: [alpha]
    own_text: [gamma]
"""


def _cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_skill_shared_under_test", ROOT / gen.GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A small repo: one gate stamped as pre_run.py, one helper whose source is in a skill folder."""
    files = {
        gen.CONTRACT_REL: _YAML,
        "operator/templates/gate.py": _GATE,
        "operator/skills/alpha/helpers.py": "def helper():\n    return 1\n",
        "operator/skills/gamma/pre_run.py": _BESPOKE,
        "operator/skills/gamma/SKILL.md": f"gamma\n\n{_HEAD}\n\nthe gamma lines\n",
        "operator/skills/alpha/SKILL.md": f"# alpha\n\n{_HEAD}\n\nold words\n\n## After\n\nkept\n",
        "operator/overlay/shared/rule.py": "RULE = 1\n",
        blocks_gen.CONTRACT_REL: _BLOCKS,
        "operator/contracts/rules.md": _BLOCK,
        "operator/connector/pkg/__init__.py": "",
    }
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    (tmp_path / "operator/skills/beta").mkdir()
    monkeypatch.setattr(gen, "repo_root", lambda: tmp_path)
    return tmp_path


def _check(cli: ModuleType) -> int:
    return cli.main(["gen-skill-shared.py", "--check"])


def test_the_committed_tree_is_in_sync() -> None:
    # The CI gate: --check on the real tree, exactly what a person runs.
    assert _check(_cli()) == 0


def test_the_real_yaml_declares_copies_that_exist() -> None:
    # Not vacuous: the yaml names real copies, and each is on disk now.
    modules = gen.load(ROOT / gen.CONTRACT_REL)
    declared = gen.copies(ROOT, modules)
    assert declared, "the yaml declares no copies"
    assert all(path.is_file() for path in declared)


def test_generate_writes_the_source_bytes_and_check_then_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    assert _check(cli) == 1, "four copies are missing and alpha's section differs, so --check must fail first"
    assert cli.main(["gen-skill-shared.py"]) == 0
    assert (root / "operator/connector/pkg/rule.py").read_bytes() == b"RULE = 1\n"
    assert (root / "operator/skills/alpha/pre_run.py").read_bytes() == _GATE.encode()
    assert (root / "operator/skills/beta/pre_run.py").read_bytes() == _GATE.encode()
    assert (root / "operator/skills/beta/helpers.py").read_bytes() == b"def helper():\n    return 1\n"
    # The source inside a skill folder is read, never written; the bespoke file is left alone.
    assert (root / "operator/skills/gamma/pre_run.py").read_text(encoding="utf-8") == _BESPOKE
    assert _check(cli) == 0


def test_editing_a_copy_fails_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    copy = root / "operator/skills/beta/pre_run.py"
    copy.write_text(_GATE.replace("x + 1", "x + 2"), encoding="utf-8")
    assert _check(cli) == 1
    assert any(p.startswith("differs: operator/skills/beta/pre_run.py") for p in gen.problems(root, _load(root)))
    # Regenerating restores the source's bytes over the hand edit.
    cli.main(["gen-skill-shared.py"])
    assert copy.read_bytes() == _GATE.encode()


def test_editing_the_source_without_regenerating_fails_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    (root / "operator/skills/alpha/helpers.py").write_text("def helper():\n    return 2\n", encoding="utf-8")
    assert _check(cli) == 1
    cli.main(["gen-skill-shared.py"])
    assert _check(cli) == 0


def test_a_copy_pasted_into_an_unlisted_skill_fails_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    delta = root / "operator/skills/delta"
    delta.mkdir()
    # An edited paste still shares probe()'s body with the gate, so it is a copy.
    (delta / "pre_run.py").write_text(_GATE.replace("print(probe(1))", "print(probe(9))"), encoding="utf-8")
    assert _check(cli) == 1
    assert gen.undeclared(root, _load(root)) == [delta / "pre_run.py"]
    # The bespoke pre_run.py in gamma shares no body, so it is never called a copy.
    (delta / "pre_run.py").unlink()
    assert gen.undeclared(root, _load(root)) == []
    assert _check(cli) == 0


def _load(root: Path) -> list[gen.Module]:
    return gen.load(root / gen.CONTRACT_REL)


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("modules: {}\n", "at least one module"),
        ("modules:\n  x:\n    source: a.py\n    bogus: 1\n    copies: [b.py]\n", "exactly the fields"),
        ("modules:\n  x:\n    source: a.py\n    copy_as: a.py\n", "at least one must be non-empty"),
        ("modules:\n  x:\n    source: a.py\n    copy_as: a.py\n    copies: [b.py]\n", "it needs skills"),
        ("modules:\n  x:\n    source: a.py\n    copies: [operator/skills/s/a.py]\n", "list the skill"),
        ("modules:\n  x:\n    source: a.py\n    copies: [../b.py]\n", "repo-relative .py path"),
        ("modules:\n  x:\n    source: a.py\n    copies: [a.py]\n", "copy of itself"),
        (
            "modules:\n  x:\n    source: a.py\n    copies: [b.py]\n  y:\n    source: b.py\n    copies: [c.py]\n",
            "a source is never a copy",
        ),
        ("modules:\n  x:\n    source: /abs.py\n    copy_as: a.py\n    skills: [s]\n", "repo-relative"),
        ("modules:\n  x:\n    source: a.py\n    copy_as: sub/a.py\n    skills: [s]\n", "plain .py file name"),
        ("modules:\n  x:\n    source: a.py\n    copy_as: a.py\n    skills: [_shared]\n", "valid skill folder"),
        ("modules:\n  x:\n    source: a.py\n    copy_as: a.py\n    skills: [s, s]\n", "more than one module"),
        (
            "modules:\n  x:\n    source: operator/skills/s/a.py\n    copy_as: a.py\n    skills: [s]\n",
            "copy of itself",
        ),
    ],
)
def test_a_bad_yaml_is_refused(tmp_path: Path, body: str, why: str) -> None:
    bad = tmp_path / "skill-shared-modules.yaml"
    bad.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        gen.load(bad)


def test_editing_a_cross_process_copy_fails_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A copy outside the skills tree (another process's venv) is held the same way.
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    copy = root / "operator/connector/pkg/rule.py"
    copy.write_text("RULE = 2\n", encoding="utf-8")
    assert _check(cli) == 1
    assert "differs: operator/connector/pkg/rule.py is not byte-identical to operator/overlay/shared/rule.py" in (
        gen.problems(root, _load(root))
    )
    copy.unlink()
    assert "missing: operator/connector/pkg/rule.py (copy of operator/overlay/shared/rule.py)" in (
        gen.problems(root, _load(root))
    )
    cli.main(["gen-skill-shared.py"])
    assert copy.read_bytes() == b"RULE = 1\n"
    assert _check(cli) == 0


def test_the_real_yaml_holds_the_cross_process_copies() -> None:
    # Each of these was a hand-kept pair with its own parity test or pin before
    # 2026-11-12; dropping one from the yaml would leave it held by nothing.
    declared = {path.relative_to(ROOT).as_posix() for path in gen.copies(ROOT, gen.load(ROOT / gen.CONTRACT_REL))}
    assert {
        "operator/hermes-smd-overlay/shared/escalation_ledger.py",
        "operator/hermes-smd-overlay/shared/casework_ledger.py",
        "operator/hermes-smd-overlay/shared/audit_chain.py",
        "operator/workspace_broker/logic_in_code.py",
        "operator/connectors/smokeball/smokeball_connector/logic_in_code.py",
        "operator/connectors/msgraph-mail/msgraph_mail_connector/staff_mailbox_rule.py",
        "operator/workspace_broker/mail_text.py",
        "operator/connectors/msgraph-mail/msgraph_mail_connector/mail_text.py",
        "operator/runners/tasks/tasks/wording_rules_store.py",
        "operator/runners/tasks/tasks/drafting/layout_store.py",
        "operator/runners/tasks/tasks/attorneys/roster.py",
    } <= declared


def test_a_block_is_stamped_and_own_text_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    assert cli.main(["gen-skill-shared.py"]) == 0
    alpha = (root / "operator/skills/alpha/SKILL.md").read_text(encoding="utf-8")
    # The section (heading to the next `## `) is the source's bytes; the rest stays.
    assert alpha == f"# alpha\n\n{_BLOCK}## After\n\nkept\n"
    assert (root / "operator/skills/gamma/SKILL.md").read_text(
        encoding="utf-8"
    ) == f"gamma\n\n{_HEAD}\n\nthe gamma lines\n"
    assert _check(cli) == 0
    # A hand edit of a stamped section fails, and regenerating restores it.
    md = root / "operator/skills/alpha/SKILL.md"
    md.write_text(alpha.replace("first time", "second time"), encoding="utf-8")
    assert _check(cli) == 1
    cli.main(["gen-skill-shared.py"])
    assert md.read_text(encoding="utf-8") == alpha


def test_a_section_the_yaml_does_not_list_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    (root / "operator/skills/beta/SKILL.md").write_text(f"beta\n\n{_BLOCK}", encoding="utf-8")
    assert _check(cli) == 1
    blocks = blocks_gen.load(root / blocks_gen.CONTRACT_REL)
    assert blocks_gen.problems(root, blocks) == [
        f"undeclared: operator/skills/beta/SKILL.md carries {_HEAD!r}; list it in {blocks_gen.CONTRACT_REL}"
    ]


def test_own_text_that_matches_the_source_must_move_to_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, monkeypatch)
    cli = _cli()
    cli.main(["gen-skill-shared.py"])
    (root / "operator/skills/gamma/SKILL.md").write_text(f"gamma\n\n{_BLOCK}", encoding="utf-8")
    assert _check(cli) == 1
    blocks = blocks_gen.load(root / blocks_gen.CONTRACT_REL)
    assert blocks_gen.problems(root, blocks) == [
        "rules: gamma now matches operator/contracts/rules.md; move it from own_text to skills"
    ]


def test_the_real_writing_rules_block_covers_every_law_seat_skill() -> None:
    blocks = blocks_gen.load(ROOT / blocks_gen.CONTRACT_REL)
    (rules,) = [b for b in blocks if b.id == "law_seat_writing_rules"]
    # Not vacuous: 31 skills carry the shared text, 10 keep their own until reconciled (the case file
    # manager kept its own until it was retired, 2026-12-09).
    assert len(rules.skills) == 31
    assert len(rules.own_text) == 10
    assert blocks_gen.problems(ROOT, blocks) == []


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("blocks: {}\n", "non-empty mapping"),
        ("blocks:\n  r:\n    skills: [a]\n", "needs `source`"),
        ("blocks:\n  r:\n    source: x.txt\n    skills: [a]\n", "repo-relative .md"),
        ("blocks:\n  r:\n    source: operator/skills/a/x.md\n    skills: [a]\n", "never shipped"),
        ("blocks:\n  r:\n    source: x.md\n    skills: []\n", "non-empty list"),
        ("blocks:\n  r:\n    source: x.md\n    skills: [a]\n    own_text: [a]\n", "listed twice"),
    ],
)
def test_a_bad_blocks_yaml_is_refused(tmp_path: Path, body: str, why: str) -> None:
    bad = tmp_path / "skill-text-blocks.yaml"
    bad.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        blocks_gen.load(bad)
