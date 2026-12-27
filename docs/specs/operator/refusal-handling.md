# Refusal handling

**Status:** current, checked against the code 2026-12-15.

What happens on a seat when the trust gate will not let a tool call run. The gate is `evaluate_tool_call()` in `operator/hermes-smd-overlay/plugins/hermes-smd-trust/enforce.py`, called from that plugin's `pre_tool_call` hook (`__init__.py`). The order of the checks in that hook is described in `shared/tool_gate.py`.

## The decision

For each tool call the gate resolves the action class (`shared/action_classes.py`, then the recipient type for a send), reads the persona's authored permission from the trusted `customer.yaml` (ADR 0056), narrows it by any vertical floor, and returns one of four decisions:

- `allow`: the tool runs.
- `draft`: the class is authored at `draft_for_review`; the call is routed to a draft instead of going out.
- `await_approval`: the class is authored at `confirm`, or is a staff send-as (ADR 0089); it is held for an explicit approval.
- `refuse`: nothing runs. This is the result for an unauthored class (fail-closed), a banned tool, an unmapped tool (`REFUSED`), a commitment or destructive call without current-turn approval, a sensitive call on a turn that took in untrusted content, and the other walls in the hook (operator pause, non-gateway process, the outbound content gates).

A refused or held call returns `{"action": "block", "message": "Refused: <reason>"}` to Hermes. The tool never executes, and the model reads the reason as the tool's result.

## What gets recorded

- Hermes still fires `post_tool_call` for a plugin block. The audit plugin writes the `TOOL_CALL_COMPLETED` row with `outcome: blocked` and the trust trail (`trust_decision`, `trust_reason`, `authored_ceiling`, and the rest; see [audit-emit-points.md](audit-emit-points.md)). There is no second refusal row.
- The outbound content gates write their own rows when they block: `FABRICATION_FILTER_TRIGGERED` and `IDENTIFIER_UNVERIFIED` (`plugins/hermes-smd-trust/outbound.py`; see [fabrication-filter.md](fabrication-filter.md)).

## Refusal cascade

Each refusal also feeds the sticky stop's refusal arm (`_meter_loop_arms` in `plugins/hermes-smd-audit/__init__.py`). Twenty refusals within thirty minutes pin the seat at `HARD_STOP` ([sticky-stop.md](sticky-stop.md)). A gate that timed out under load is counted as a tool failure, not as a refusal, because a slow seat is not a misbehaving one.

## What is not built

- No separate client notice is written for a refusal. What the client hears is the Operator's own reply, under the reply rules.
- `operator/safety_substrate/refusal.py` (`RefusalHandler`, its closed customer-message list and its five-in-an-hour Captain alert) and `trust_ceiling_log.py` are tested but have no caller on a seat. They are not part of what runs.

## Tests

`operator/hermes-smd-overlay/tests/test_trust_enforce.py`, `test_enforce_injected_send.py` and `test_blocked_after_allow_row.py`, and the boot-time invariant fixtures in `operator/safety_substrate/tests/test_invariant_*.py`.
