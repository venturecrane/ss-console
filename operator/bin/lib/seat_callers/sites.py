"""How to reach the sites whose parameters args.py cannot name by itself.

Keyed by the site's name (`SiteSpec.name`). Each entry is one of:

  kwargs:   (ctx, module) -> dict    extra keyword arguments (args.py fills the rest)
  init:     (ctx, module) -> dict    keyword arguments for the class, for a method site
  instance: (ctx, module) -> object  the instance a method site runs on
  argv:     (ctx, module) -> list    sys.argv[1:] for a script-entry site
  env:      (ctx) -> dict            environment the site needs and the harness cannot name
  answer:   (ctx, module, value) -> object   all that is recorded, for an answer whose bytes differ by machine
  skip:     str                      why the site cannot run without a side effect; the one way a row
                                     that shows nothing is let stand (capture.unproven)

An entry says how to CALL a site, never what it does. Where a site takes the
parsed document rather than the file, `parsed` hands it the input as the seat's
own loader would have parsed it, and an input that does not parse is not
applicable to that site.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from bin.lib import seat_config

from .args import Ctx, NoValue, file_bytes
from .inputs import GOOD_PERSONA, GOOD_SKILL, GOOD_SLUG


def parsed(ctx: Ctx) -> Any:
    if ctx.text is None:
        raise NoValue("cfg (this input has no text)", inapplicable=True)
    try:
        return seat_config.parse(ctx.text)
    except yaml.YAMLError:
        raise NoValue("cfg (this input does not parse)", inapplicable=True) from None


def _profile_config(ctx: Ctx) -> Any:
    path = ctx.tmp / "profile-config.yaml"
    path.write_text("{}\n", encoding="utf-8")
    return path


def _beside(ctx: Ctx, module: Any) -> None:
    """The files a seat's folder holds next to customer.yaml, and the module's customers directory pointed there."""
    module.CUSTOMERS = ctx.customers_dir
    seat = ctx.customers_dir / ctx.slug
    command = {"say": "synthetic", "rehearsal": "green", "backed_by": GOOD_SKILL}
    (seat / "initiation-card.yaml").write_text(yaml.safe_dump({"stages": [{"commands": [command]}]}), encoding="utf-8")
    row = {"id": "synthetic", "skills": [GOOD_SKILL]}
    (seat / "routine-grid.yaml").write_text(yaml.safe_dump({"rows": [row]}), encoding="utf-8")


def _with_folder(ctx: Ctx, module: Any, **kwargs: Any) -> dict[str, Any]:
    _beside(ctx, module)
    return kwargs


def _state_in_scratch(ctx: Ctx, module: Any) -> dict[str, Any]:
    """The reconciler keeps its state in one directory of the volume, named by constants."""
    for name in ("_HASH_FILE", "_STATUS_FILE"):
        setattr(module, name, str(ctx.tmp / "state" / Path(getattr(module, name)).name))
    module._STATE_DIR = str(ctx.tmp / "state")
    return {"customer_yaml": str(ctx.path), "trigger": "boot"}


def _skill_catalog(ctx: Ctx, home: str = "catalog") -> str:
    """A catalog of the skills this input names, each at the version it is pinned to: what the boot writes from
    customer.yaml is recorded, and an edit to a skill's own text is not."""
    catalog = ctx.tmp / home
    catalog.mkdir(parents=True)
    try:
        personas = parsed(ctx)["personas"]
        names = {s["name"] for p in personas for s in p["skills"]}
    except (NoValue, KeyError, TypeError):
        names = set()
    for name in names:
        (catalog / name).mkdir()
        (catalog / name / "SKILL.md").write_text(f"---\nname: {name}\n---\nSynthetic.\n", encoding="utf-8")
    return str(catalog)


def _booted_home(ctx: Ctx) -> dict[str, Any]:
    """A volume whose boot has already made the good seat's profile and laid out the skills."""
    _skill_catalog(ctx, "hermes/skills")
    (ctx.tmp / "hermes" / "profiles" / GOOD_PERSONA).mkdir(parents=True)
    return {"hermes_home": ctx.tmp / "hermes", "customer_yaml": ctx.path}


def _limit_changed(ctx: Ctx) -> dict[str, str]:
    """A client's own change to one limit, filed under the good seat's name."""
    db = ctx.tmp / "limits.db"
    db.unlink(missing_ok=True)  # the slug states share one scratch
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE exposure_override (customer, persona, action_class, ceiling)")
        conn.execute(
            "INSERT INTO exposure_override VALUES (?, ?, 'external_send', 'refused')", (GOOD_SLUG, GOOD_PERSONA)
        )
    conn.close()
    return {"SMD_EXPOSURE_OVERRIDE_DB_PATH": str(db)}


def _signing_env() -> dict[str, str]:
    """A key made from a fixed synthetic seed; it signs nothing outside this run."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(b"\x01" * 32)
    pem = key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())
    return {"EVIDENCE_PACKET_SIGNING_KEY_B64": base64.b64encode(pem).decode()}


def _packet_config(ctx: Ctx, module: Any, value: Any) -> Any:
    """The customer.yaml inside the packet a site wrote. The packet's size and hashes are the archive library's."""
    for packet in ctx.tmp.rglob("*.tar.gz"):
        with tarfile.open(packet) as tar:
            member = next(m for m in tar.getmembers() if "customer-yaml" in m.name)
            held = tar.extractfile(member)
            return yaml.safe_load(held.read()) if held else None
    return value


def _archiver(ctx: Ctx, module: Any) -> dict[str, Any]:
    return {
        "customers_root": ctx.customers_dir,
        "signing_env": _signing_env(),
        "audit_writer": _Trail(),
    }


class _Trail:
    """An audit trail that keeps nothing."""

    async def write(self, *_a: Any, **_k: Any) -> None:
        return None


def _snapshot(ctx: Ctx) -> Path:
    archive = ctx.tmp / "archive"
    archive.mkdir()
    sqlite3.connect(archive / "machine-snapshot-2026-01-15.sqlite").close()
    return archive


def _packet_args(ctx: Ctx, module: Any) -> Any:
    period = ["--from", "2026-01-01T00:00:00Z", "--to", "2026-01-15T00:00:00Z"]
    files = ["--output", str(ctx.tmp / "packet.tar.gz"), "--customer-yaml", str(ctx.path)]
    who = ["--customer", ctx.slug, "--matter", "all", "--actor", "synthetic"]
    return module.parse_args([*who, *period, *files, "--audit-db", str(ctx.tmp / "audit.db")])


def _connector_pull(ctx: Ctx, module: Any) -> dict[str, Any]:
    """The practice-management pull a routine's gate starts in the connector's own environment, answered with one
    open task that is overdue: the gate parses it and decides, and what it prints and writes is its answer."""
    task = {
        "id": "task-0001",
        "subject": "Verification; records request roster",
        "dueDate": "2026-01-10",
        "matterId": "matter-0001",
        "matterNumber": "0001",
    }
    pull = json.dumps({"tasks": {"value": [task]}, "events": {"value": []}})
    module.subprocess.run = lambda args, **_k: subprocess.CompletedProcess(args, 0, stdout=pull, stderr="")
    return {}


def _drafting_limit(doc: dict[str, Any]) -> None:
    doc["drafting_cost_limit"] = {
        "per_cycle_usd": 1000,
        "tell_at_usd": 800,
        "ask_step_usd": 200,
        "work_kinds": ["medchron", "demand", "drafting"],
        "copy_to": ["second@example.com"],
    }
    for persona in doc["personas"]:
        for skill in persona["skills"]:
            if "chronology_package_page_allowance_per_month" in skill.get("settings", {}):
                skill["settings"]["chronology_package_cycle_anchor_day"] = 9


def _document_readers(doc: dict[str, Any]) -> None:
    doc["document_readers"] = ["tenants", "vendor"]


OVERRIDES: dict[str, dict[str, Any]] = {
    "operator/hermes-smd-overlay/shared/task_starter.py::record": {
        "kwargs": lambda c, m: {"skill": "litigation-status", "status": "suppressed", "extra": {}},
    },
    # A builder is handed the loader its callers pass; the two callers below are rows of their own.
    "operator/adapter/evidence/packet.py::EvidencePacketBuilder._parse_yaml": {
        "init": lambda c, m: {"reader": None, "audit_writer": None, "yaml_loader": yaml.safe_load},
        "kwargs": lambda c, m: {"text": file_bytes(c)},
    },
    "operator/bin/lib/decommission_archiver.py::EvidencePacketArchiver.archive": {
        "init": _archiver,
        "kwargs": lambda c, m: {"customer_slug": c.slug, "archive_dir": _snapshot(c)},
        "answer": _packet_config,
    },
    "operator/bin/lib/evidence.py::_run": {
        "kwargs": lambda c, m: {"args": _packet_args(c, m)},
        "answer": _packet_config,
    },
    "operator/bin/lib/fleet/settings_names.py::in_new_words": {
        "kwargs": lambda c, m: {"raw": file_bytes(c), "where": "synthetic"},
    },
    "operator/bin/rehearse-card.py::load": {"kwargs": lambda c, m: _with_folder(c, m, slug=c.slug)},
    "operator/bin/seat-readiness.py::check_initiation_card": {
        "kwargs": lambda c, m: _with_folder(c, m, rep=m.Report(slug=c.slug), cfg=parsed(c)),
    },
    "operator/bin/seat-readiness.py::coverage_rows": {
        "kwargs": lambda c, m: _with_folder(c, m, cfg=parsed(c)),
    },
    "operator/bin/webhook_reconcile.py::reconcile_all": {"kwargs": _state_in_scratch},
    "operator/core/enforcer/permissions.py::_level": {
        "env": _limit_changed,
        "kwargs": lambda c, m: {"action_class": "external_send"},
    },
    # Where the same function was: the integrity job captures the tree before a change with this table.
    "operator/connectors/_sdk/operator_connector_sdk/seat_limit.py::_level": {
        "env": _limit_changed,
        "kwargs": lambda c, m: {"action_class": "external_send"},
    },
    "operator/hermes-smd-overlay/bootstrap/translate.py::translate_customer_yaml": {
        "env": lambda c: {"WEBHOOK_SECRET_SMOKEBALL": "synthetic"},
        "kwargs": lambda c, m: {
            "customer_yaml_path": str(c.path),
            "hermes_home": str(c.tmp / "hermes"),
            "skills_dir": _skill_catalog(c),
            "roles_dir": str(c.repo / "operator" / "roles"),
        },
    },
    "operator/workspace_broker/drafting_usage.py::settings_from_customer_yaml": {"adds": _drafting_limit},
    "operator/workspace_broker/drafting_usage_seat.py::names": {"adds": _drafting_limit},
    "operator/hermes-smd-overlay/shared/wording_rules.py::seat_readers": {"adds": _document_readers},
    "operator/core/knowledge_base/rule_reach_said.py::_settings": {
        "kwargs": lambda c, m: {"broker": SimpleNamespace(customer_path=c.path)},
    },
    # the same one where it stood before it moved, for a base older than the move
    "operator/workspace_broker/rule_reach_said.py::_settings": {
        "kwargs": lambda c, m: {"broker": SimpleNamespace(customer_path=c.path)},
    },
    "operator/workspace_broker/server.py::Broker.__init__": {
        "env": lambda c: {"SMD_GATEWAY_PID": "1"},
        "answer": lambda c, m, broker: broker.customer_slug,  # the broker also holds stores with random ids
    },
    "operator/hermes-smd-overlay/bootstrap/webhook_toolsets.py::reassert": {
        "env": lambda c: {"WEBHOOK_SECRET_SMOKEBALL": "synthetic"},  # a route is written only with its secret
        "kwargs": lambda c, m: {"customer_yaml": c.path, "profile_config": _profile_config(c)},
    },
    "operator/hermes-smd-overlay/shared/logic_in_code.py::load_switch": {
        "kwargs": lambda c, m: {"key": m.PRINTED_SOURCE_CHECK, "path": str(c.path)},
    },
    # Handed the parser its caller passes; ``CustomerConfig.from_volume`` is a row of its own.
    "operator/hermes-smd-overlay/shared/seat_file.py::read": {
        "kwargs": lambda c, m: {"path": c.path, "parse": seat_config.parse},
    },
    "operator/core/caretaker/bundle_boot.py::_decide": {
        "kwargs": lambda c, m: {"client": None, "spec": m.TASKS},
    },
    # It parses the work kinds' proofs file. The Caretaker reads that and customer.yaml through one
    # fetch, and what that fetch returns is followed to every caller of it.
    "operator/hermes-smd-overlay/shared/work_kind_proofs.py::_parse": {
        "skip": "it is handed kind-proofs.yaml, never customer.yaml: the two share only the function that fetches them"
    },
    "operator/core/caretaker/skills_volume.py::refresh_profiles": {
        "kwargs": lambda c, m: _booted_home(c),
    },
    # The same one where it stood before it moved: a tree from then is called with this table too.
    "operator/hermes-smd-overlay/skills_applier/sync.py::refresh_profiles": {
        "kwargs": lambda c, m: _booted_home(c),
    },
    "operator/runners/tasks/tasks/work_kind_memory.py::main": {"kwargs": lambda c, m: {"argv": [str(c.path)]}},
    "operator/skills/client-verification-tracker/pre_run.py::main": {"kwargs": _connector_pull},
    "operator/skills/deadline-miss-escalator/pre_run.py::main": {"kwargs": _connector_pull},
    "operator/skills/medical-records-chaser/pre_run.py::main": {"kwargs": _connector_pull},
    "operator/templates/pre_run_gate.py::routine_label": {"kwargs": lambda c, m: {"skill": "statute-watch"}},
    "operator/core/knowledge_base/knowledge_base.py::_broker": {"kwargs": lambda c, m: {"question": {"work": "memo"}}},
    "operator/workspace_broker/knowledge_for.py::_broker": {"kwargs": lambda c, m: {"question": {"work": "memo"}}},
    "operator/workspace_broker/medchron_ledger.py::skill_settings": {"kwargs": lambda c, m: {"name": m.SKILL_NAME}},
    "operator/core/gatekeeper/enrollment_cli.py::partition_roots": {"kwargs": lambda c, m: {"config": c.path}},
    "operator/core/gatekeeper/enrollment_cli.py::listed_addresses": {
        "kwargs": lambda c, m: {"config": c.path, "store": SimpleNamespace(enrolled_addresses=list)},
    },
    "operator/workspace_broker/establishment_acts.py::ActProposals._seat_config": {
        # The method reads one attribute of its store; a full broker is not needed to reach it.
        "instance": lambda c, m: _bare(m.ActProposals, _store=SimpleNamespace(customer_path=c.path)),
    },
    "operator/safety_substrate/invariants/invariant_7.py::_emit_boot_failure_audit": {
        "kwargs": lambda c, m: {"violation": m.Invariant7Violation(customer_slug=c.slug), "broker_socket": c.sock},
    },
    "operator/templates/skill_helpers.py::writer_factory": {
        "kwargs": lambda c, m: {"writer_cls": lambda sock, slug: {"socket": sock, "slug": slug}},
    },
    "operator/core/caretaker/loop.py::require_env": {
        "kwargs": lambda c, m: {"name": "CUSTOMER_SLUG", "who": "the caller table"},
    },
    "operator/core/caretaker/heartbeat.py::emitter_from_env": {
        "kwargs": lambda c, m: {"audit_db_path_fn": lambda: str(c.tmp / "audit.db")},
    },
    # The same one where it stood before it moved: a tree from then is called with this table too.
    "operator/hermes-smd-overlay/shared/heartbeat.py::emitter_from_env": {
        "kwargs": lambda c, m: {"audit_db_path_fn": lambda: str(c.tmp / "audit.db")},
    },
    "operator/hermes-smd-overlay/shared/cost_breaker.py::pin_hard_stops": {
        "kwargs": lambda c, m: {"path": str(c.tmp / "hard-stops.json")},
    },
}


def _bare(cls: type, **attrs: Any) -> Any:
    instance = object.__new__(cls)
    for name, value in attrs.items():
        setattr(instance, name, value)
    return instance
