# Safety invariants

**Status:** current, checked against the code 2026-12-15.

The safety invariants are the rules a seat must keep however the model behaves. Each one has a check under `operator/safety_substrate/tests/test_invariant_*.py`. On every seat boot, `operator/templates/bootstrap.sh` (Step 8, after the overlay refresh) runs those checks through `operator/safety_substrate/run_invariants.py --strict`, and a failure stops the boot.

A boot check proves the code still has the rule. For most invariants the rule itself is enforced at run time by the overlay, named below. Two (#6 field citations, #7 storage bindings) run only as fixtures today.

| #   | Rule                                                | Enforced at run time by                                                                                    | Boot check                                     |
| --- | --------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| 1   | No destructive action without current-turn approval | `plugins/hermes-smd-trust/enforce.py`                                                                      | `test_invariant_1_*`                           |
| 2   | No outside send without its authored posture        | `enforce.py`                                                                                               | `test_invariant_2_*`                           |
| 3   | No commitment the Operator makes on its own         | `enforce.py`                                                                                               | `test_invariant_3_*`                           |
| 4   | The stop survives compaction and restart            | `shared/sticky_stop.py` ([sticky-stop.md](sticky-stop.md))                                                 | `test_invariant_4_*`                           |
| 5   | Ceilings are enforced in code, not in the prompt    | `enforce.py`                                                                                               | `test_invariant_5_*`                           |
| 6   | No fabricated legal citations                       | `shared/outbound_gate.py` and `shared/citation_filter.py` ([fabrication-filter.md](fabrication-filter.md)) | `test_invariant_6_no_citations.py`             |
| 7   | No seat reads another customer's storage            | see below                                                                                                  | `test_invariant_7_storage_bindings.py`         |
| 8   | The overlay's plugins and hooks are active          | the same check, at boot                                                                                    | `test_invariant_8_overlay_activation.py`       |
| 9   | The seat's environment matches its contract         | the same check, at boot                                                                                    | `test_invariant_9_env_consumption_contract.py` |

Paths in the middle column are under `operator/hermes-smd-overlay/`.

## Invariant 6: field-level citations

`operator/safety_substrate/invariants/invariant_6.py` defines `enforce_citations()`: every field a skill tags `fact_bearing` must carry a `Citation` (`SourceKind` is a closed enum of matter document, memory rule, system of record and verbatim quote). It is tested in `test_invariant_6.py`.

Nothing calls it on a real draft. Skills do not declare field tags, and no dispatch path passes output through it. What does run on real drafts is the prose-level gate in [fabrication-filter.md](fabrication-filter.md), which refuses fabricated citations and unverified identifiers.

## Invariant 7: storage bindings

`operator/safety_substrate/invariants/invariant_7.py` defines `verify_storage_bindings()`, which checks four binding names against `hermes-{slug}-d1`, `-r2`, `-vault` and `-corrections` and fails on a wrong prefix, a wrong suffix, an empty name or a bad slug. It is tested in `test_invariant_7.py`.

At boot only its own fixtures run. The seat does not build a snapshot of its real bindings, and the per-customer D1, R2 and Vectorize resources those names describe are not what a seat uses: its audit ledger and state are local files on its own volume. Isolation today comes from one Machine and one volume per customer (ADR 0007), and from `shared/d1_client.py`, which refuses a SQL statement that names another customer's vault or R2 path.

## Tests

```bash
cd operator && python3 -m pytest safety_substrate/tests -q
```
