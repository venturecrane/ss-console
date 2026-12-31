# The many-batch rows (f_rows.py)

Twelve made-up tasks for a step that makes many paid work runs, one per batch,
each under its own cost ceiling. They were written before the frame change and
are its answer key. Vocabulary and the decisions D37 to D43 are in
`schema_batch.py`. Every value is invented.

## Where they stand

The rows are data only today. `scenarios.ALL` does not include them, so the
suite stays green until the frame builder lands the change. They are well formed
against the table's vocabulary plus `schema_batch.py`'s (checked by patching
`scenarios.REFERENCE_KINDS`, `KIND_SKETCHES`, `ACTIONS` and `EVENTS` with the
`BATCH_TABLE_*` unions and running `scenarios.table_problems(f_rows.ROWS)`: no
problems). This follows how `e_rows` waited on `run_agent` (`FRAME_ADDITION_ROWS`).

To fold them in, the frame builder:

1. adds `f_rows.ROWS` to `ALL`, names them in a set as `FRAME_BATCH_ROWS` is,
   and checks rows against the `BATCH_TABLE_*` unions (`__init__.py` imports
   `KIND_SKETCHES`, `REFERENCE_KINDS`, `ACTIONS` from `schema_agent` and
   `EVENTS` from `schema`; point them at `schema_batch`);
2. writes the reference kind `reference/kinds/batches/` to the sketch in
   `schema_batch.BATCH_KIND_SKETCHES` and D37;
3. makes the stand-in worker do what D38 says, and record its runs (call key and
   the ceiling given) in the stand-ins' file, so a fresh runner after a kill
   and `observe` can count them;
4. teaches the harness `DrainInCall` (D42), and `observe`/`check_expect` the
   four `BatchExpect` fields (D43);
5. adds `test_f_scenarios.py` beside `test_e_scenarios.py`, and the COVERAGE
   entries in `tests/test_scenario_table.py` (the requirement lines below).

## What each row expects to exist, by behaviour

| Row                                      | Expects                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `f_batches_all_settle`                   | `Ctx.work` takes a per-run cost ceiling. Each run reserves exactly that ceiling (the call row's reservation and the worker's `limits.max_cost_micros` both equal it), never the task's whole remaining room. Total spend is the sum of the six runs.                                                                                                                                                                                                                                     |
| `f_batches_kill_during_batch_4`          | Nothing new beyond the ceiling: a settled batch replays free after a kill; the killed batch's reservation is presumed (one ceiling, not the room) and it runs again.                                                                                                                                                                                                                                                                                                                     |
| `f_batches_drain_after_batch_2`          | The step asks `should_pause()` before every batch; a pause is not an attempt and resumes at batch 3. Uses schema_agent's `after_turn:read:2` moment, read as "after batch 2".                                                                                                                                                                                                                                                                                                            |
| `f_batches_drain_during_batch_2`         | A drain while a run is in flight does not cut the run: it finishes and settles, and the step pauses before batch 3. Needs the harness moment `DrainInCall`.                                                                                                                                                                                                                                                                                                                              |
| `f_batches_usage_limit_waits`            | A work reply with error code `usage_limit` is not settled against its key, costs what it reports (0 here), releases its reservation, and ends the attempt uncounted with a new event `step_deferred`; the task is queued and not claimable until `DEFER_USAGE_LIMIT_S` has passed. The row ends `queued` to prove no early claim.                                                                                                                                                        |
| `f_batches_usage_limit_then_runs`        | After the clock passes, the same request runs again (the failure was not kept as the batch's answer) and succeeds; batches 1 and 2 replay free.                                                                                                                                                                                                                                                                                                                                          |
| `f_batches_no_time_left_then_runs`       | The same for `no_time_left`, claimable at once. The two codes are the ones `workrunner_adapters/worker_cli.py` already returns; `ports/worker.py` `ERROR_CODES` does not list them yet.                                                                                                                                                                                                                                                                                                  |
| `f_batches_bad_result_twice_help`        | Nothing new: an ordinary failed run (`bad_exit`) is settled and paid, the step returns Retry, the retry replays the settled failure free, help opens `attempts_exhausted` (as `e_lookup_max_turns`).                                                                                                                                                                                                                                                                                     |
| `f_batches_bad_result_cleared`           | After a clearance only the run whose result sent the step to help runs again; batches 1 and 2 replay free. Today the frame puts the task's help round into every work request (`core/work.py`, `ctx_work`), so a clearance re-pays every settled batch: this row fails on today's frame by design. The 2026-12-06 reason for the round (a check whose failing run replayed after each clearance) must still hold: that run is the one that sent the step to help, so it still runs anew. |
| `f_batches_cap_before_batch_5`           | Where the room left is below the run's ceiling the call is a cost limit before the run starts (never a smaller reservation); the existing cost wait opens; after a yes, batches 5 and 6 run and 1 to 4 replay free. With whole-room reservations the limit would come at batch 6, so this row tells the two apart.                                                                                                                                                                       |
| `f_batches_keeps_40_mib_exhibit`         | A code step can keep a file of up to 256 MiB (`MAX_CODE_KEPT_BYTES`, today's `MAX_WORK_FILE_BYTES`) without the bytes crossing the pipe whole as base64, for example by keeping a file the step wrote to a scratch folder by path. Today `Ctx.keep` refuses over 16 MiB.                                                                                                                                                                                                                 |
| `f_batches_exhibit_over_ceiling_refused` | A file one byte over is refused as a keep is refused today (`CtxRefused`, reaching the step as `StepCallRefused`, message naming the ceiling in bytes); the step does not catch it, so it fails twice and help opens. The reference plug-in should make the file sparse (`truncate`) so the test writes no 256 MiB of data; the size check must come before any read.                                                                                                                    |

## Coverage lines for `tests/test_scenario_table.py`

- "batches: six batches settle, each reserving its own ceiling": `f_batches_all_settle`
- "batches: kill mid-batch, settled batches replay free": `f_batches_kill_during_batch_4`
- "batches: drain at a batch boundary and during a run": `f_batches_drain_after_batch_2`, `f_batches_drain_during_batch_2`
- "batches: usage limit and no time left are not settled": `f_batches_usage_limit_waits`, `f_batches_usage_limit_then_runs`, `f_batches_no_time_left_then_runs`
- "batches: an ordinary bad run goes to help; a clearance re-runs only it": `f_batches_bad_result_twice_help`, `f_batches_bad_result_cleared`
- "batches: cap below one ceiling, yes, earlier batches replay free": `f_batches_cap_before_batch_5`
- "kept: a code step keeps a 40 MiB file; over 256 MiB is refused": `f_batches_keeps_40_mib_exhibit`, `f_batches_exhibit_over_ceiling_refused`

## What the row format could not say

- Worker runs per batch, the ceiling each run was given, a kept file's size and
  a refused keep's ceiling: added as `BatchExpect` (a subclass of `Expect`).
  `paid_calls` counts the stand-in model's calls only, so it says nothing about
  work runs.
- A moment inside a paid call: added as the action `DrainInCall`.
- "Not claimed before a time" is said only by a row that ends `queued`
  (`f_batches_usage_limit_waits`); the format has no mid-run assertion.
- D24's kill bound (spend_max plus one call per kill) holds only because the
  batch ceiling equals `STANDIN_CALL_MICROS` (D39). A kind whose ceiling is
  above that would need the bound stated per row.
