# Sticky stop

**Status:** current, checked against the code 2026-12-30.

The seat's stop switch. One persisted state, `OK` or `HARD_STOP`, that both the system and a person can set, and that only a human clear takes back to `OK`. It survives context compaction, restart and reprovision because it lives on the seat's volume, outside the conversation (safety invariant #4, ADR 0062).

How to see, investigate and clear a stop: [sticky-stop-clear.md](../../runbooks/operator/sticky-stop-clear.md).

## Where it runs

| Piece                                    | File                                                                                                                               |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| State machine (the one copy)             | `operator/hermes-smd-overlay/shared/sticky_stop.py` (`StickyStopMachine`)                                                          |
| Seat glue: store, audit sink, thresholds | `operator/hermes-smd-overlay/shared/cost_breaker.py`                                                                               |
| State file                               | `/opt/data/smd/sticky_stop.db`, table `sticky_stop_state`, one row per `(customer, persona)` (override: `SMD_STICKY_STOP_DB_PATH`) |
| Control status and probes                | `operator/contracts/runtime-controls.yaml`, the `sticky_stop_*` and `operator_pause` rows                                          |

`operator/migrations/0004_sticky_stop_state.sql` is the older schema file; the table the seat uses is created by `cost_breaker.py`.

## What sets the stop

| Arm                       | Fed from                                                                                               | Stops at                                |
| ------------------------- | ------------------------------------------------------------------------------------------------------ | --------------------------------------- |
| Daily cost                | `shared/interactive_cost_meter.py` (`post_llm_call`) and the sealed reader (`shared/sealed_reader.py`) | 200% of the daily cap (default cap $50) |
| Consecutive tool failures | `post_tool_call` in `hermes-smd-audit` (`_meter_loop_arms`)                                            | 8 failures within 10 minutes            |
| Stalled checks            | the same hook, on a check that did not finish (`shared/check_stalled.py`), through the failure arm     | 8 in a row, lasting 5 minutes           |
| Refusal cascade           | the same hook, on a trust-plugin block                                                                 | 20 refusals within 30 minutes           |
| Operator pause            | the portal pause control, through the gate's `POST /sticky-stop/set`                                   | at once                                 |

The thresholds are `StickyStopThresholds` in `sticky_stop.py`. Only the daily cap is authored per seat, as `safety.sticky_stop.cost_cap_daily_cents` in `customer.yaml` (`thresholds_from_config` in `cost_breaker.py`; contract in `operator/contracts/customer-yaml-blocks.yaml`). The same block carries `inbound_daily_cap` and `web_search_daily_cap`, which are separate controls. A tool success resets the failure streak and that session's run of stalls, but never lowers the level. Stalled checks count per session: at 8 in a row (`tool_failure_hard_stop`) that have gone on for 5 minutes (half of `tool_failure_window_seconds`) with no call going through on the seat, the turn is told to end, one error is logged for the session, the hourly triage lists it whatever was delivered later, and the seat stops. One slow moment does none of that, however many calls it refuses: Hermes refuses every call for 60 seconds after one timeout, in the same words.

The cost arm stops at twice the cap, not at the cap. Lowering `cost_hard_stop_pct` would change that; it is not authorable today.

Until 2026-09-02 the ladder had two more rungs, `WARN` and `SOFT_STOP`. Neither restricted anything, so both were removed. A stored `WARN` or `SOFT_STOP` is read as `OK` (`LEGACY_LEVELS`).

## What a stop does

- The trust plugin's `pre_tool_call` refuses every tool call (`_paused_hard()` in `plugins/hermes-smd-trust/__init__.py`, re-read every 2 seconds).
- The webhook gate (`webhook_gate.py`) answers 503 "operator paused" and parks inbound wakes (`shared/gate_inbound_cap.py`).
- Queued tasks stop: the task daemon holds its tasks until the clear (`operator/runners/tasks/tasks/daemon.py`).
- The heartbeat reports `sticky_stop_level` and the cause, the fleet alert `hard_stop` fires, and the admin portal shows the level and the clear form.

## Clearing

`clear()` is the only way back to `OK`. It zeroes the failure and refusal counters and keeps `cost_cents_today`, so a cleared cost stop trips again on the next cent until the UTC day rolls over.

- Captain: admin portal clear form, `POST /api/admin/operator/<slug>/clear-stop`, which calls the gate's `POST /sticky-stop/clear` and records the row in D1 `operator_stop_clears`.
- Client admin: the portal resume control (`src/lib/portal/operator/pause-control.ts`), same gate call, recorded in D1 `operator_pause_events` with the pause.

The gate cannot write the seat's ledger, so a clear writes no `AGENT_RESUMED` row there. It is recorded on the control plane, where the person was authenticated.

## Audit rows on the seat

| Event                                  | `action_type`   |
| -------------------------------------- | --------------- |
| Entry to `HARD_STOP`                   | `AGENT_STOPPED` |
| `clear()` from an agent-process caller | `AGENT_RESUMED` |

Metadata carries `sticky_stop_transition`, `from_state`, `to_state`, `condition_triggered`, `reason` and the sampled counts.

## Tests

`operator/safety_substrate/tests/test_sticky_stop.py` and `test_invariant_4_sticky_stop_survives_compaction.py`; the boot probe `cost_breaker_boot_probe` trips the ladder in a throwaway file on every gateway start (`runtime-controls.yaml`, `sticky_stop_cost_cap`).
