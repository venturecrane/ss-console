"""The one predicate for what a seat authors (ADR 0100): shared/capabilities.py."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from shared import capabilities as cap

OVERLAY = Path(__file__).resolve().parents[1]
OPERATOR = OVERLAY.parent
RUNNER = OPERATOR / "runners" / "tasks" / "tasks"


def _doc(*skills: str | dict, connectors: dict | None = None) -> dict:
    entries = [s if isinstance(s, dict) else {"name": s} for s in skills]
    return {"personas": [{"name": "operator", "skills": entries}], "connectors": connectors or {}}


def test_a_work_kind_is_authored_by_enabling_its_skill() -> None:
    assert cap.authored_work_kinds(_doc("litigation-status", "inbox-triage")) == ["litigation"]


def test_a_disabled_skill_authors_nothing() -> None:
    assert cap.authored_work_kinds(_doc({"name": "litigation-status", "enabled": False})) == []


def test_work_kinds_come_back_in_registry_order_whatever_the_persona_order() -> None:
    doc = _doc("smd-note", "medical-chronology-maintainer", "demand-letter-drafter")
    assert cap.authored_work_kinds(doc) == ["medchron", "demand", "note"]


def test_a_seat_with_no_work_kind_skill_runs_no_work_kind() -> None:
    assert cap.authored_work_kinds(_doc("couples-checkin", "partner-messages")) == []
    assert cap.authored_work_kinds(None) == []
    assert cap.authored_work_kinds({"personas": "not-a-list"}) == []


def test_a_connector_capability_is_authored_by_binding_its_backend() -> None:
    bound = _doc(connectors={"PracticeManagement": {"backend": "mcp:smokeball"}})
    assert cap.authors_connector(bound, "smokeball")
    off = _doc(connectors={"PracticeManagement": {"backend": "mcp:smokeball", "enabled": False}})
    assert not cap.authors_connector(off, "smokeball")
    other = _doc(connectors={"Email": {"backend": "build:msgraph-mail"}})
    assert not cap.authors_connector(other, "smokeball")


def test_an_unknown_connector_capability_is_an_error_not_a_quiet_no() -> None:
    with pytest.raises(KeyError):
        cap.authors_connector(_doc(), "smokebal")


def test_the_registry_agrees_with_the_runner_work_kind_skills() -> None:
    """Each runner kind module's own SKILL constant is the skill the registry keys on."""
    modules = {
        "demand": "demand_work_kind.py",
        "drafting": "drafting_work_kind.py",
        "litigation": "litigation_work_kind.py",
        "negotiation": "negotiation_work_kind.py",
    }
    for work_kind, name in modules.items():
        tree = ast.parse((RUNNER / name).read_text(encoding="utf-8"))
        skill = next(
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "SKILL" for t in node.targets)
            and isinstance(node.value, ast.Constant)
        )
        assert cap.WORK_KINDS[work_kind] == skill, work_kind
    # The note keeps its skill entry (who a new-message note may reach) and its task kind (note_send binds
    # note_job); its daemon kind of work is removed (2026-12-12), so no runner module carries its SKILL.
    # A records request is made in the firm's workspace, so it has a skill and no runner module either.
    assert set(cap.WORK_KINDS) == {"medchron", "note", "records", *modules}


def test_every_work_kind_skill_is_a_shipped_skill() -> None:
    for skill in cap.WORK_KINDS.values():
        assert (OPERATOR / "skills" / skill / "SKILL.md").is_file(), skill


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the module under test, with this test's own arguments
        [sys.executable, "-m", "shared.capabilities", *args],
        cwd=OVERLAY,
        capture_output=True,
        text=True,
    )


def test_the_cli_is_what_boot_reads(tmp_path: Path) -> None:
    import yaml

    path = tmp_path / "customer.yaml"
    path.write_text(
        yaml.safe_dump(_doc("smd-note", connectors={"P": {"backend": "mcp:smokeball"}}))
    )
    work_kinds = _cli("work-kinds", str(path))
    assert work_kinds.returncode == 0 and work_kinds.stdout.split() == ["note"]
    assert _cli("connector", "smokeball", str(path)).returncode == 0
    (tmp_path / "bare.yaml").write_text("personas: []\n")
    assert _cli("connector", "smokeball", str(tmp_path / "bare.yaml")).returncode == 1


def test_an_unreadable_config_is_cannot_evaluate_never_no_work_kinds(tmp_path: Path) -> None:
    """Exit 3, nothing on stdout: boot then starts every kind of work and the self-test runs every check."""
    out = _cli("work-kinds", str(tmp_path / "missing.yaml"))
    assert out.returncode == 3 and out.stdout == "" and "cannot read" in out.stderr


def test_the_real_seats_author_what_their_configs_say() -> None:
    """Pins today's fleet so a config edit that drops a client's kind of work is a visible diff here."""

    def seat(slug: str) -> dict:
        return cap.read(OPERATOR / "customers" / slug / "customer.yaml") or {}

    # Every kind of work, records requests included.
    every_work_kind = list(cap.WORK_KINDS)
    assert cap.authored_work_kinds(seat("ashton-price")) == every_work_kind
    assert cap.authors_connector(seat("ashton-price"), "smokeball")
    assert cap.authors_connector(seat("pilot-smokeball"), "smokeball")
    # ap-staging is ring 0, ashton-price's exact twin (ADR 0107): every kind of work A&P
    # runs, and the Smokeball connector, bound to SMD's staging tenant.
    assert cap.authored_work_kinds(seat("ap-staging")) == every_work_kind
    assert cap.authors_connector(seat("ap-staging"), "smokeball")
    for slug in ("captain-mark", "smd-office", "brokery", "ashton-price-marketing"):
        assert cap.authored_work_kinds(seat(slug)) == [], slug
        assert not cap.authors_connector(seat(slug), "smokeball"), slug
