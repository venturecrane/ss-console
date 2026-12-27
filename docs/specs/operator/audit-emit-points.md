# Per-tool audit emission

**Status:** current, checked against the code 2026-12-15.

**Related:** [refusal-handling.md](refusal-handling.md), [sticky-stop.md](sticky-stop.md), [audit-retention.md](audit-retention.md), [compliance-evidence-packet.md](compliance-evidence-packet.md), [What the audit record can and cannot prove](../../handbook/security-trust.md#what-the-audit-record-can-and-cannot-prove).

Every tool call the Operator makes on a seat writes one row to the seat's audit ledger. The row says what the call was, how it ended, and what authorized it. This page is the map; the code is the source of truth for every list it names.

## Where it runs

| Piece                                                      | File (under `operator/hermes-smd-overlay/`)                                                                          |
| ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Hooks (`post_tool_call`, `post_llm_call`, `subagent_stop`) | `plugins/hermes-smd-audit/__init__.py`, `plugin.yaml`                                                                |
| Row builder and writer                                     | `plugins/hermes-smd-audit/emit.py` (`emit_tool_event`, `build_per_tool_metadata`, `AuditLogWriter`, `ToolCallTimer`) |
| Accepted action types, scope keys                          | `plugins/hermes-smd-audit/schemas.py` (`ACCEPTED_ACTION_TYPES`, `SCOPE_KEYS`)                                        |
| Column set and INSERT                                      | `shared/audit_contract.py` (`COLUMNS`, `INSERT_SQL`)                                                                 |
| Tool name to action class                                  | `shared/action_classes.py` (`TOOL_ACTION_CLASS_MAP`, `BANNED_TOOLS`, `classify_tool`)                                |
| Gate decision handed to the row                            | `shared/trust_decision.py` (`TRUST_DECISIONS`)                                                                       |
| Transport to the ledger                                    | `shared/audit_client.py` (the broker socket when `SMD_AUDIT_BROKER_SOCKET` is set)                                   |
| The ledger itself                                          | `operator/workspace_broker/audit_ledger.py`, `chain.py`                                                              |

The hook names and their firing sites are pinned in `docs/hook-surface.md` and checked by `tests/test_hook_parity.py`.

## The rows

- `post_tool_call` writes `TOOL_CALL_COMPLETED` for every tool call, allowed, errored or refused.
- A banned tool name that still reaches `post_tool_call` writes `INVARIANT_VIOLATION` with `metadata.banned_tool=true`.
- `post_llm_call` writes `LLM_TURN_COMPLETED` per finished turn. An interrupted turn writes nothing.
- `subagent_stop` writes `SUBAGENT_STOPPED`.

An action type outside `ACCEPTED_ACTION_TYPES` raises before any SQL runs. Payload bytes are never stored: rows carry SHA-256 digests only.

## Classification

`classify_tool()` normalizes the name (trimmed, lowercased) and then:

- a name in `BANNED_TOOLS` raises `BannedToolError`. The ban covers sends from a human principal's own mailbox (`email_send`, `email_reply`, `sms_send` and the like), money movement, trust-account writes, destructive calendar, matter and connector verbs, and a few vendor verbs no engagement may author;
- a name in `TOOL_ACTION_CLASS_MAP` returns its class;
- any other name returns `REFUSED` with `unmapped=True`. This is fail-closed: an unknown tool never runs, and the row carries `metadata.unmapped_tool=true` so the gap shows.

The Operator's own sends (AgentMail and the broker send verbs) are mapped as `EXTERNAL_SEND` and governed by the authored permission (stored as `entitlements.exposure`), not banned. The live action classes, including the recipient-typed send classes, are the `ActionClass` enum in `shared/action_classes.py`.

## Metadata on a per-tool row

`build_per_tool_metadata()` documents every key in its docstring. The stable ones:

- `per_tool_audit: true`, `customer`, `skill`, `skill_version`, `tool`, `action_class` (from the tool name alone), `outcome` (`ok`, `error`, `blocked` or `shortfall`), `shortfall_code`, `error_type`, `duration_ms`, `tool_call_id` (with `trace_id` as a deprecated alias);
- `matter_id` and `customer_segment` when the arguments carry them;
- the object the call touched where the tool has one (`document_id`, `memo_id`, `draft_id`, `written_body_sha256` and so on);
- the trust trail, when the gate's decision for this call was found: `resolved_action_class`, `authored_ceiling`, `vertical_floor`, `trust_decision` (`allow`, `draft`, `refuse` or `await_approval`), `trust_allowed`, `trust_reason`, `trust_persona`, `session_resolution`. The effective permission lands in `ceiling_level` and in the `trust_ceiling` column. `trust_decision_match` is always stamped and says how the decision was matched (`tool_call_id`, `sequential` or `none`).

`outcome_semantics_version` marks how the outcome was read, so older rows can be told apart.

## When a row cannot be written

The hook wrapper catches `AuditWriteError` so a lost row never breaks the agent loop. The tool has already run by then. A lost row is counted in the seat's `audit_write_failures` (reported in the heartbeat with its reason class), and the admin portal warns on it.

Only the gateway process may write general rows: the broker refuses any other process, and the trust plugin refuses every tool in a process the broker does not recognize as the gateway (`shared/gateway_identity.py`).

## Tests

`operator/hermes-smd-overlay/tests/` holds the coverage (`test_audit_*.py`, `test_blocked_after_allow_row.py`, `test_hook_parity.py`).
