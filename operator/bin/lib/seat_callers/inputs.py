"""The fixed inputs every site is run over.

customer.yaml: a synthetic, client-free "good" seat document, then the failure
shapes (missing, empty, not a mapping, YAML syntax error, unreadable), then the
three block mutations built from the keys the site was OBSERVED to read
(yamltrack.py), then every real operator/customers/*/customer.yaml, named by a
hash of its folder so no client name enters the table.

Broker socket: a fixed payload set (one ASCII, one non-ASCII) and the server
behaviours a client must survive.

CUSTOMER_SLUG: the five environment states, plus a padded value.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import yaml

# The boot harness's own throwaway seat: the one name its document builder takes that no client has.
GOOD_SLUG = "boot-harness"
ALT_SLUG = "beta-seat"
SLUG_VAR = "CUSTOMER_SLUG"
NEIGHBOUR_SLUG = "neighbour-seat"
GOOD_PERSONA = "operator"
GOOD_SKILL = "inbox-triage"
# The "both" state sets SLUG_VAR to GOOD_SLUG and every OTHER slug-named
# variable the site was seen to read (an alternate name) to ALT_SLUG.
ALTERNATES = "*"

# The shape of operator/templates/customer-no-pm-system.yaml, with synthetic
# values, held here so a template edit does not move the table. It authors every
# setting a site reads, with a value other than the default, two entries or more
# where a list is read and padding where it is trimmed: a site that answers here as
# it does with no settings shows nothing (capture.unproven). One
# setting is in the Product Definition's word (work_memory_mb).
GOOD: dict[str, Any] = {
    "schema_version": 1,
    "customer_id": GOOD_SLUG,
    "customer_name": "Alpha Seat (synthetic)",
    "vertical": "law-firm",
    "practice_areas": ["personal-injury-plaintiff"],
    "fly_region": "iad",
    "model": "synthetic-model",
    "machine": {"size": "shared-cpu-2x", "memory_mb": 2048, "work_memory_mb": {"medchron": 1024}},
    "seat": {"kind": "demo", "role": "marketing", "product": "operator", "timezone": "America/Phoenix"},
    "users": [{"email": "principal@example.com", "role": "principal", "full_name": "Pat Example"}],
    "personas": [
        {
            "slug": GOOD_PERSONA,
            "status": "active",
            "name": "Operator",
            "title": "AI Associate",
            "entitlements": {"exposure": {"internal_write": "draft_for_review", "external_send": "draft_for_review"}},
            "skills": [
                {
                    "name": GOOD_SKILL,
                    "version": "pending",
                    "initiation": {"manual": True, "scheduled": True, "webhook": True},
                    "enabled": True,
                },
                *(
                    {
                        "name": name,
                        "version": "pending",
                        "initiation": {"manual": True, "scheduled": False, "webhook": False},
                        "enabled": True,
                        "settings": {"chase_cadence_days": 9, "escalate_after_attempts": 4},
                    }
                    for name in ("client-verification-tracker", "lien-ledger-tracker", "medical-records-chaser")
                ),
                *(
                    {
                        "name": name,
                        "version": "pending",
                        "initiation": {"manual": True, "scheduled": True, "webhook": False},
                        "enabled": True,
                        "settings": settings,
                    }
                    for name, settings in (
                        ("demand-letter-drafter", {"per_job_cap_usd": 11}),
                        ("document-drafter", {"per_job_cap_usd": 12}),
                        ("document-library-establishment", {}),
                        (
                            "medical-chronology-maintainer",
                            {
                                "chronology_package_page_allowance_per_month": 130,
                                "chronology_package_cycle_anchor_day": 9,
                            },
                        ),
                        ("post-intake-daily-list", {"recipient": "principal@example.com"}),
                    )
                ),
            ],
            "cron": [
                {"skill": "post-intake-daily-list", "schedule": "0 16 * * 1-5"},
                {"skill": GOOD_SKILL, "schedule": "0 9 * * 1-5"},
            ],
        }
    ],
    "connectors": {
        "Email": {
            "adapter": "msgraph",
            "backend": "mcp:msgraph-mail",
            "enabled": True,
            "inbox": "seat@example.com",
            "inbox_address": "seat@example.com",
            "msgraph_auth": {
                "tenant_id": "00000000-0000-0000-0000-000000000002",
                "client_id": "00000000-0000-0000-0000-000000000003",
                "mailbox": "seat@example.com",
                "secret_ref": "fly-secret:MSGRAPH_CLIENT_SECRET",
            },
        },
        "Analytics": {"adapter": "ga4", "backend": "mcp:ga4", "enabled": True, "property_id": "100000001"},
        "PracticeManagement": {
            "adapter": "smokeball",
            "backend": "mcp:smokeball",
            "enabled": True,
            "environment": "production",
            "auth_mode": "authorization_code",
            "account_id": "00000000-0000-0000-0000-000000000001",
            "region": "au",
            "matter_resolution_mode": "enforce",
            "webhook_url": "https://seat.example.com/webhooks/smokeball",
        },
        "Website": {
            "adapter": "wordpress",
            "backend": "mcp:wordpress",
            "enabled": True,
            "site_url": "https://site.example.com",
            "username": "synthetic-user",
            "secret_ref": "fly-secret:WORDPRESS_APP_PASSWORD",
        },
        "Files": {
            "adapter": "msgraph",
            "backend": "mcp:msgraph-mail",
            "enabled": True,
            "msgraph_auth": {
                "tenant_id": "00000000-0000-0000-0000-000000000002",
                "client_id": "00000000-0000-0000-0000-000000000003",
                "mailbox": "seat@example.com",
                "secret_ref": "fly-secret:MSGRAPH_CLIENT_SECRET",
            },
        },
        "Documents": {"adapter": "clio", "backend": "mcp:clio-oktopeak", "enabled": True},
    },
    "scope": {
        "email_folders_visible": ["Inbox", "Sent"],
        "email_folders_blind": [],
        "email_keyword_blocks": [],
        "domain_blocks": [],
        "inbound_allow_from": ["principal@example.com"],
        "admins": [" Principal@Example.com ", "second@example.com"],
        "note_recipients": ["principal@example.com", "second@example.com"],
        "staff_send_as": [
            {"address": " principal@example.com ", "name": "Pat Example"},
            {"address": "second@example.com", "name": "Sam Example"},
        ],
    },
    "escalation": {
        "red_flag_recipients": ["principal@example.com"],
        "failure_recipients": ["principal@example.com"],
        "escalation_window_days": 21,
        "near_days": 8,
        "refire_days": 5,
        "matter_lookup_budget": 7,
    },
    "business_hours": {"timezone": "America/Denver", "start": "08:00", "end": "17:00"},
    "digest": {"home_matter_id": "matter-0001"},
    "limits": {"mode": "proceed"},
    "drafting_cost_limit": {
        "per_cycle_usd": 1000,
        "tell_at_usd": 800,
        "ask_step_usd": 200,
        "work_kinds": ["medchron", "demand", "drafting"],
        "copy_to": ["second@example.com"],
    },
    "matter_file_delivery": {"recipients": ["principal@example.com"]},
    "records_orders": {"authorization": "e_auth", "pre_approved_custodian_fee": 15},
    "routine_names": {"statute-watch": "Synthetic watch"},
    "memory": {
        "d1_namespace": GOOD_SLUG,
        "r2_vault_path": f"vaults/{GOOD_SLUG}/",
        "vectorize_index": f"hermes-{GOOD_SLUG}-vault",
    },
    "send_policy": {"reply": {"internal_exempt": True, "per_sender_max": 5}},
    "firm_identity": {"name": "Alpha Seat Law (synthetic)", "phone": "555-0100"},
    "people": [{"id": "p1", "name": "Pat Example", "email": "principal@example.com"}],
    "record_stores": [{"name": "synthetic", "path": "/opt/data/synthetic", "partition": "sender"}],
    "self_initiation": {
        "document_library": {
            "folder_name": "Synthetic Library",
            "operator_matter": {"number": " SYN-0001 "},
            "templates": {"memo": "memo.docx"},
        }
    },
    "combined_post_intake": {"medical_folder": [" Medical ", "Bills"]},
    "google_auth": {"subject": "seat@example.com", "scopes": ["synthetic-scope"]},
    "logic_in_code": {"fixed_wording": "enforce", "printed_source_check": "enforce"},
    "sender_enrollment": {"enabled": True},
    "staff_mailbox_reads": {"mailboxes": [" Principal@Example.com ", "second@example.com"]},
    "smokeball_layouts": {"settlement_negotiations_design": "00000000-0000-0000-0000-00000000000A"},
    "vendor_invoice_intake": {"cost_type": "hard", "is_billable": True, "folder_name": " Invoices "},
    "spaces": {"shared_telegram_chat": "-1000000000001"},
    "webhook_triggers": [
        {"source": "smokeball", "event_type": "matter.updated", "skill": GOOD_SKILL, "persona": GOOD_PERSONA}
    ],
}

# (id, kind): kind "file" writes text ("undecodable" ends it in a byte that is not
# UTF-8), "missing" leaves no file, "dir" puts a directory where the file should be.
FAILURE_INPUTS: list[tuple[str, str, str]] = [
    ("missing", "missing", ""),
    ("empty", "file", ""),
    ("not-mapping", "file", "- one\n- two\n"),
    ("yaml-syntax-error", "file", "customer_id: [unclosed\n  - : :\n"),
    ("unreadable", "dir", ""),
]
# Listed last in the table: the integrity job reads the base's list by place, so an
# input added since goes at the end.
ADDED_INPUTS: list[tuple[str, str, str]] = [("undecodable", "undecodable", "customer_id: alpha")]
BLOCK_INPUTS = ("block-missing", "block-malformed", "block-malformed-deep")
BAD_INPUTS = (
    "empty",
    "not-mapping",
    "yaml-syntax-error",
    "undecodable",
    "unreadable",
    "block-malformed",
    "block-malformed-deep",
)

PAYLOADS: list[tuple[str, dict[str, Any]]] = [
    ("ascii", {"verb": "ping", "n": 1}),
    ("non-ascii", {"verb": "note", "text": "café naïve 日本 ±"}),
]
# What the recording server does after it has read the request.
SOCKET_SCENARIOS = ("ok", "not-ok", "empty-reply", "non-json", "fault-after-send", "no-socket", "refused")

SLUG_STATES: list[tuple[str, dict[str, str]]] = [
    ("unset", {}),
    ("empty", {SLUG_VAR: ""}),
    ("valid", {SLUG_VAR: GOOD_SLUG}),
    ("whitespace", {SLUG_VAR: "   "}),
    ("padded", {SLUG_VAR: f" {GOOD_SLUG}\n"}),
    ("both", {SLUG_VAR: GOOD_SLUG, ALTERNATES: ALT_SLUG}),
]


def dump(doc: Any) -> str:
    return yaml.safe_dump(doc, sort_keys=True, allow_unicode=True)


def neighbour_text(text: str) -> str:
    """The same settings for the second seat of a customers folder, on the other mail service: a site that lists the
    seats of one service has one to find whichever it asks for."""
    return text.replace("adapter: msgraph\n", "adapter: agentmail\n")


def good_text() -> str:
    return dump(GOOD)


def real_inputs(repo: Path) -> list[tuple[str, Path]]:
    """Every real customer.yaml, id'd by a hash of its folder name (no client names)."""
    out = []
    for path in sorted((repo / "operator" / "customers").glob("*/customer.yaml")):
        tag = hashlib.sha256(path.parent.name.encode()).hexdigest()[:10]
        out.append((f"real-{tag}", path))
    return out


def _wrong(type_name: str) -> Any:
    if type_name == "dict":
        return ["malformed"]
    if type_name in ("list", "tuple"):
        return "malformed"
    if type_name == "str":
        return ["malformed"]
    if type_name in ("int", "float", "bool"):
        return "malformed"
    return ["malformed"]


def _set_leaf(node: Any, path: tuple, value: Any) -> None:
    head, rest = path[0], path[1:]
    if head == "[]":
        if isinstance(node, list):
            for item in node:
                if rest:
                    _set_leaf(item, rest, value)
        return
    if head == "*" or not isinstance(node, dict):
        return
    if not rest:
        node[head] = value
        return
    if head not in node or not isinstance(node[head], dict | list):
        if rest[0] == "[]":
            return
        node[head] = {}
    _set_leaf(node[head], rest, value)


def _deepest(paths: dict[tuple, str]) -> list[tuple]:
    usable = [p for p in paths if p and p[-1] not in ("*", "[]")]
    return sorted(p for p in usable if not any(len(q) > len(p) and q[: len(p)] == p for q in usable))


def block_inputs(accessed: dict[tuple, str]) -> dict[str, str | None]:
    """The three block mutations of GOOD, or None where nothing was observed read."""
    tops = {p[0]: accessed.get((p[0],), "NoneType") for p in accessed if p and p[0] not in ("*", "[]")}
    if not tops:
        return dict.fromkeys(BLOCK_INPUTS)
    missing = copy.deepcopy(GOOD)
    malformed = copy.deepcopy(GOOD)
    for key, type_name in sorted(tops.items()):
        missing.pop(key, None)
        malformed[key] = _wrong(type(GOOD[key]).__name__ if key in GOOD else type_name)
    deep = copy.deepcopy(GOOD)
    for path in _deepest(accessed):
        _set_leaf(deep, path, _wrong(accessed[path]))
    return {"block-missing": dump(missing), "block-malformed": dump(malformed), "block-malformed-deep": dump(deep)}
