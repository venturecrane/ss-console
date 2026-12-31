"""gen-image-capabilities.py: what the image tells `fleet release --skills` it provides.

A capability list that says too much lets a skill land on a seat that cannot
run it; one that says too little refuses good releases. These pin the three
sources: the broker's verb table (parsed exactly as the broker builds it), the
overlay's tool map minus banned tools, and a walk of the real tree minus the
volume mount, the skills tree and package internals.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from enum import Enum
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "gen-image-capabilities.py"
OPERATOR = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("gen_image_capabilities", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_verbs_parse_equals_the_broker_table() -> None:
    mod = _module()
    parsed = mod.verbs_from_table((OPERATOR / "workspace_broker/verbs.py").read_text())
    from workspace_broker.verbs import TABLE

    assert parsed == sorted(TABLE)


def test_a_skill_of_the_release_before_finds_the_names_it_says() -> None:
    """Every verb the broker takes by its older name is one the image says it provides, and nothing else is added."""
    mod = _module()
    from workspace_broker.verbs import OLDER, TABLE

    assert mod.also_heard(sorted(TABLE)) == sorted({*TABLE, *OLDER})
    assert mod.also_heard(["drafting_task_submit", "email_search"]) == [
        "drafting_job_submit",  # the old name
        "drafting_task_submit",
        "email_search",
    ]


def test_empty_verb_table_refuses() -> None:
    with pytest.raises(SystemExit):
        _module().verbs_from_table("nothing here")


def test_tools_exclude_banned_and_classes_are_the_enum(monkeypatch: pytest.MonkeyPatch) -> None:
    class ActionClass(str, Enum):
        READ = "read"
        DESTRUCTIVE = "destructive"

    fake = types.ModuleType("shared.action_classes")
    fake.TOOL_ACTION_CLASS_MAP = {"email_search": ActionClass.READ, "terminal": ActionClass.DESTRUCTIVE}  # type: ignore[attr-defined]
    fake.BANNED_TOOLS = frozenset({"terminal"})  # type: ignore[attr-defined]
    fake.ActionClass = ActionClass  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "shared", types.ModuleType("shared"))
    monkeypatch.setitem(sys.modules, "shared.action_classes", fake)
    tools, classes = _module().tools_and_classes()
    assert tools == ["email_search"]
    assert classes == ["destructive", "read"]


def test_walk_skips_volume_skills_and_internals_but_keeps_venv_bins(tmp_path: Path) -> None:
    mod = _module()
    app, opt = tmp_path / "app", tmp_path / "opt"
    for rel in (
        "app/operator/templates/drafting/drafting_gate_check.py",
        "app/skills/smd-note/SKILL.md",
        "app/adapter/__pycache__/x.pyc",
        "opt/data/customer.yaml",
        "opt/connectors/smokeball/.venv/bin/python",
        "opt/connectors/smokeball/.venv/lib/python3.13/site-packages/pkg/mod.py",
        "opt/hermes/run_agent.py",
        "opt/hermes/.venv/bin/hermes",
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    skip = (str(opt / "data"), str(app / "skills"), str(opt / "hermes"))
    paths = mod.walk_paths([str(app), str(opt)], skip, (str(opt / "hermes/.venv/bin"),))
    rels = sorted(p.replace(str(tmp_path), "") for p in paths)
    assert rels == [
        "/app/operator/templates/drafting/drafting_gate_check.py",
        "/opt/connectors/smokeball/.venv/bin/python",
        "/opt/hermes/.venv/bin/hermes",
    ]


def test_document_shape(tmp_path: Path) -> None:
    doc = _module().build(["/app/a"], ["t"], ["v"], ["read"])
    assert json.loads(json.dumps(doc)) == {
        "schema_version": 1,
        "settings_names": 2,
        "stored_names": {"writes": 1, "undoes": 2},
        "paths": ["/app/a"],
        "bundle_paths": [],
        "tools": ["t"],
        "verbs": ["v"],
        "action_classes": ["read"],
        "selftest": False,
    }


def test_the_image_declares_the_settings_words_its_own_reader_knows() -> None:
    """The release controller keeps a customer.yaml in the new words off an image without this. FALSIFIER: type the
    number here and an image whose reader is older still claims it."""
    from shared import seat_config

    assert _module().build([], [], [], [])["settings_names"] == seat_config.SETTINGS_NAMES


def test_bundle_paths_are_recorded_only_under_a_mount_root_the_image_leaves(tmp_path: Path) -> None:
    # ADR 0100 W5: the image carries no runner; a skill citing the bundle's
    # python must still pass the skills release. FALSIFIER: an image with no
    # mount root (a pre-W3 tree, or a mistyped list line) claims nothing.
    listing = OPERATOR / "templates" / "tasks-bundle-paths.txt"
    mod = _module()
    assert mod.bundle_paths(listing, str(tmp_path)) == []
    (tmp_path / "tasks").mkdir()
    (tmp_path / "connectors" / "smokeball").mkdir(parents=True)
    got = mod.bundle_paths(listing, str(tmp_path))
    assert "/opt/connectors/smokeball/.venv/bin/python" in got
    assert "/opt/tasks/.venv/bin/tasks" in got
    assert mod.bundle_paths(tmp_path / "absent.txt", str(tmp_path)) == []


def test_every_bundle_path_a_skill_cites_is_guaranteed() -> None:
    # A skill citing a new /opt/tasks or /opt/connectors/smokeball path the
    # bundle does not guarantee would be refused on every seat at its release.
    sys.path.insert(0, str(OPERATOR / "bin" / "lib"))
    import skill_needs

    listed = {
        "/opt/" + ln.strip()
        for ln in (OPERATOR / "templates" / "tasks-bundle-paths.txt").read_text().splitlines()
        if ln.strip() and not ln.startswith("#")
    }
    cited = {
        p
        for d in sorted((OPERATOR / "skills").iterdir())
        if d.is_dir()
        for p in skill_needs.paths_needed(d)
        if p.startswith(("/opt/tasks", "/opt/connectors/smokeball"))
    }
    assert cited, "no skill cites a bundle path any more; this test's premise changed"
    assert cited <= listed, f"cited but not guaranteed by the bundle: {sorted(cited - listed)}"


def test_selftest_capability_is_read_from_the_tree() -> None:
    # FALSIFIER: an image missing either file must not claim the self-test, or
    # `fleet release --verify selftest` would wait on a heartbeat field it never sends.
    mod = _module()
    assert mod.build(["/app/selftest.sh", "/app/seat-checks.sh"], ["t"], ["v"], ["read"])["selftest"] is True
    assert mod.build(["/app/selftest.sh"], ["t"], ["v"], ["read"])["selftest"] is False
