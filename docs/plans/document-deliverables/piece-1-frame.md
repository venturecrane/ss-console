# Piece 1 of the job-runner rebuild: the frame

## For the Captain

- They will be able to: we run made-up jobs of every shape through the new runner and watch each reach its proper ending, including after the runner is killed mid-step and restarted, and add a new made-up kind of work without touching the runner.
- Why now: on the client seat since Nov 6, 84 jobs ran and 5 were delivered first time; every later piece stands on this one.
- Steps: five changes. The first is the smallest whole thing: one made-up quick request goes in, is recorded, answered once, and survives a kill.
- Not covered: no real kind of work runs yet and no client work changes (pieces 2 to 5). The first change causes one routine release to the seats with nothing new running in it. The restart proof inside the seat's own image is run by hand after merge.
- Your call: none.

## Context

The Captain ordered the job runner rebuilt from the ground up (2026-12-05). The approved map is `docs/plans/document-deliverables/map.md`; this is its piece 1. Contract from `/wired`: an SMD agent runs the made-up jobs and sees each reach its declared ending, including across a killed process and a restart inside the seat image, with no client work touched; a second made-up kind is added by one declaration and one plug-in with no edit to the runner. Terminal seam: the suite green on main in CI, and the same suite passing inside the seat image across a kill and a restart.

Two corrections to the contract as first written. There is no local container of the seat image (`boot-harness` boots a Fly Machine; `tests_e2e` runs in a CI venv), so the in-image proof is a script run against the fleet image. And the first PR must edit three files the seat image carries (`operator/pytest.ini`, `operator/pyproject.toml`, `operator/bin/tests/test_ci_coverage_conformance.py`), so it builds one image whose seat content is unchanged and the release tick rolls it, twin first.

What today's runner does with "a job killed mid-step" (the requirement's grounding): claim is two unjoined writes (`operator/runners/jobs/jobs/daemon.py:318-319`), state is a bare `write_text` (`daemon.py:246-251`), a finished stage is skipped on `status == "done"` alone with its input hash never compared (`medchron/state.py:157-159`, `medchron/driver.py:367-371`), there is no memo inside a stage (`ledger.py:59-95`), and nothing stops two daemons. None of the old runner's code is reused or imported.

## Design

**Package.** `operator/workrunner/`, a flat package beside `workspace_broker/`, standard library only (SQLite, `tomllib`), with its own `pyproject.toml` section for pytest. It is NOT under `operator/runners/`: the seat image copies that whole directory (`operator/templates/Dockerfile:748`).

```
workrunner/
  api.py            the only import surface for plug-ins: Ctx, outcomes, port Protocols
  core/             schema, store (one transition()), states (table as data), events,
                    registry, declaration, hashing, steps (memo + invalidation),
                    spend (the one cost choke point), effects (outbox + read back + level),
                    waits (question texts come from declarations), help, signals,
                    responses, executor (child per step attempt), runner (tick,
                    run_forever, drain, stop), crashpoint, cli
  ports/            one Protocol per file
  standins/         file-backed stand-ins for every port, $0
  reference/        kinds/<name>/kind.toml + plugin.py; scenarios/ (the case table as data,
                    one file per builder); harness.py (crash matrix); selfcheck.py (same
                    table, no pytest); in_image.sh (the seat-image run)
  tests/
```

Dependency rule, enforced by test: `core` and `ports` import only stdlib and each other; plug-ins import only `workrunner.api`; nothing imports `jobs`, `workspace_broker` or a connector.

**Data model.** One SQLite file written only by the runner. Pragmas `journal_mode=DELETE`, `synchronous=FULL`, `foreign_keys=ON`, `busy_timeout=5000` (DELETE for the reason `workspace_broker/job_ledger.py:194-201` gives). Tables:

- `jobs`: id, kind, kind_version, routine_id, reply_to (nullable: null means no responses, a scheduled job), generation, inputs_json and hash, state, reason_code, cursor_step, run_after, attempt, max_attempts, help_round, step_in (flag), stop_requested, pending_rerun_json, lease_epoch.
- `runs`: one per generation, carrying that generation's `cost_cap`, `cost_granted`, `spent`, `reserved`, `presumed`. A re-run starts a fresh cap.
- `attempts`; `step_results` (key: job, step, input_hash); `calls` (key: job, step, step input hash, call_key, request hash; reserved, settled, presumed); `checkpoints` (intra-step memo for agent passes).
- `effects` (the outbox): idem_key unique, verb, target, act (tell, prepare, act, ask_helper, ask_approver), level_at_stage, needs (the effect a tell reports on), state held, pending, sent, confirmed, unknown, failed.
- `waits` (client_answer, cost_consent, approval, each with a deadline); `help_requests` (mode clear or step_in, deadline; a view `obstacles` over the closed ones); `signals` (idempotent inbox); `allowance` (one row); `control` (the drain flag); `events` (append-only, triggers refuse update and delete).

Payloads hold ids and codes, never document text; a document result is a path plus sha256. Money is integer micro-dollars. Not in piece 1 because no gate uses them: priority, unique and concurrency keys, a voice port, a corrections port, a second independent read.

**States (eight, closed).** `queued`, `running`, `waiting_client`, `waiting_approval`, `waiting_help`; terminal `finished`, `could_not`, `stopped`. `reason_code` is required on `could_not` and `stopped`. The table is data in `states.py`; `store.transition()` is the only writer and refuses anything absent. Rows the first draft left out, each with a scenario: re-run while `queued` (merge inputs, same generation); re-run of a `stopped` job (allowed, clears `stop_requested`); stop during any wait (cancels the wait); a re-run held during `waiting_help` is applied when help ends, whatever the ending; an `act` staged at the "surfaces" level is a kind defect and opens help.

- **`finished` is conditional.** The last step's commit does not end the job. The job ends `finished` only when every effect of the generation is `confirmed`, including "Here it is.", which carries `needs` pointing at the act it reports and is not sent before that act's read-back. A read-back mismatch or an `unknown` effect moves the job to `waiting_help`.
- **Approval holds the act.** An `act` staged where the level only allows preparing is written `held`; only the approval releases it to `pending`.
- **A step cannot end the job or summon a person.** Plug-in outcomes are `Done`, `Retry`, `Ask(question_code)` and `NeedHelp(stop_code, tried)` only. "Could not" is reached only through a wait that is refused or expires, or help and the step-in both failing. When a person checks is decided by the level, never by the step.
- **A step-in is not an ending.** Past the round-trip cap or the time limit the job's `step_in` flag is set; the helper hands back the blocked step's RESULT (and that of any later step that blocks in this generation); the runner saves it, files, replies and ends `finished`. The help row records the step-in. A step-in not answered by its deadline ends `could_not`.

**Atomicity.** Every transition is one `BEGIN IMMEDIATE` transaction holding the state change, its event and whatever rides with it. Every write on a claimed job carries `WHERE id=? AND lease_epoch=?`. One runner process per database, held by `flock`; at startup, under the lock, every `running` job is returned to `queued` with its epoch bumped, so recovery never waits on a timer. No lease expiry and no heartbeat. There is no state file to tear.

**Crash points** (named hooks, killed with `os._exit(137)`): after submit (which stages "Got it." in the same transaction), after claim, call reserved, call returned not settled, call settled, step committed with effects pending, effect performed not marked, marked sent, confirmed, help or approval request staged not sent. Resume: a reserved-not-settled call is `presumed` (counted) and made again; a settled call replays only when the request hash matches, otherwise it is a new paid call; a pending effect is looked up by idem key before being performed again; where the receiver has no lookup it goes `unknown`, is never resent, and the job asks for help.

**Kind of work = declaration + plug-in.** `kind.toml` with a closed key set (unknown key, undeclared effect verb or question code, a cycle, or an agent step with no `check` refuses the kind): `kind`, `version`, `resumes_from`, `plugin`, `max_attempts`, `[inputs]` schema, `[cost] cap_micros`, `[help] max_round_trips, time_limit_s, step_in_limit_s`, `[questions.<code>]` and `[reasons.<code>]` with their fixed text (the plug-in passes a code, never words), and `[[step]]` rows (`id`, `rev`, `mode` code or agent, `paid`, `fresh`, `reads`, `after`, `timeout_s`, `check`, `effects`). Plug-in protocol: `run_step(step_id, ctx)`, `check_step(step_id, ctx, result)`. `Ctx` gives the step only its declared `reads` and `after` results, plus `answer()`, `clearance()`, `saved()/save()`, `model(call_key, request)`, `effect(key, target, payload)`, `should_pause()`, `library`, `now()`. The Model port prices the reservation from the request; the plug-in names no estimate. `CostLimitReached`, `StopRequested`, `LeaseLost` derive from `BaseException`.

**Memo and invalidation.** `input_hash = sha256(canonical(step.rev, values of step.reads, result_hash of each step in after, answers and clearance consumed, the fingerprint of each library document read))`. A step marked `fresh` (unpaid, a survey of what the client's system holds now) runs once every generation and its fingerprints feed the hashes downstream, so "updated sources" redo exactly what they touch. Create and revise are one job.

**Level.** Read through a `LevelPort(routine_id)` at the moment each effect is staged and recorded on the effect row; not copied onto the job, so a routine lowered while a job waits is honoured.

**Cost.** `Ctx.model` is the only path to the Model port and reserves first, in one transaction, against this generation's cap plus grants and against the allowance. At a limit the job moves to `waiting_client` and the fixed question goes out with no figure; yes records a grant against whichever limit was hit (one more cap, or an allowance override for this job) and resumes at the same step with paid calls intact; no ends `could_not / cost_declined`. A cap reached while `presumed` spend is above zero opens help, never the client question: the client is not asked to pay for our own crash.

**Help.** `NeedHelp`, a failed check (one retry first), exhausted attempts, a kind defect, an unknown effect and a version mismatch open a help request. The request to the helper, like the request to an approver, is an outbox effect, so a kill cannot lose it. `help_cleared` requeues at the same step with the clearance. Nothing goes to the client while `waiting_help`.

**Process model.** The runner loop never runs step code. Each step attempt is a child process speaking JSON lines to the runner for every `Ctx` call, so the later privilege drop and memory cap need no interface change and are proven possible now. `timeout_s` is enforced by killing the child. The loop holds a small number of slots (default 2), so a quick request is answered while a long step runs. Deferred to the piece that first ships to a seat: the uid drop and cgroup on the spawn, `O_NOFOLLOW` file handling (pattern: `operator/runners/supervisor/root_ledger.py:31-58`), the signal socket and mirroring events to the broker's audit ledger.

**On new code.** A job continues when its old version is in `resumes_from` and every step with a saved result still exists; otherwise it opens help with `kind_version_incompatible` or `kind_missing`.

**Why not DBOS.** The parts that are ours regardless (closed state machine, event ledger, level check, cost choke point with client consent, outbox with read-back, help loop) are most of the work; DBOS would add step memoisation, here three tables and one hash, while its recovery model fits neither days-long waits on one vCPU nor resuming on new code nor the root and unprivileged split. Recorded in ADR 0108.

**Agnosticism test.** Scans identifiers and string literals (by `ast`) of every core, ports, standins and api file for distinctive terms built from data: seat slugs and lane skills that contain a hyphen, connector directory names, plus one short hand list of model vendors and trade words. It asserts each source yields at least one term. Imports are checked statically by `ast.walk`, which reaches function-level imports; a non-literal dynamic import fails except in the registry. Each check has a falsifier that plants a violation in a temp copy and asserts it is named.

### Named risks the build must handle

1. A client answer arriving while the job is `waiting_help`: stored, applied only to an open wait, used when the job next asks that code.
2. An approval arriving after the wait expired: ignored and recorded; the job stays `could_not`.
3. A cost yes arriving twice: same idem key is a no-op; one grant per wait row.
4. A helper handing back to a step whose inputs changed (a re-run was pending): the re-run applies first; the clearance is offered only if the step still exists.
5. A re-run requested while running: held, applied at the step boundary, later values win per key.
6. A kind declaration removed while its jobs wait: they keep waiting; at claim they open help.
7. Two signals with one idem key and different payloads: first wins, second recorded as a conflict.
8. `SQLITE_BUSY` past five seconds or disk full at commit: rollback, no state change, tick retried.
9. A receiver with no lookup (email): the kill matrix runs against a no-lookup variant and an applied-then-raised variant of each stand-in; the outcome is `unknown` and help, never a second send.
10. An agent step that makes different calls on its second attempt: the request hash is in the call key; a reference kind's stand-in model varies its calls across attempts.
11. A check that always passes: one reference kind's check must fail on a planted wrong result, and that row asserts help was asked.
12. A child that never returns: killed at `timeout_s`, counted as an attempt.
13. `pytest -n 4`: every test uses its own `tmp_path` for both databases and the lock.
14. Old SQLite on a CI Python: no `STRICT`, no `RETURNING`; one test asserts the minimum version.
15. The first PR's image: its seat content is unchanged; before queuing it, the lead checks no client job is mid-flight on the twin or the client seat and tells the session watching that seat.

## Examples

Invented values. Each is a scenario row asserted with its exact ordered event list.

1. A quick request about opening hours arrives: the reader receives "Got it." then "Here it is." once each; finished, cost 0. It is answered while another job's long step is still running.
2. A report is asked for and the library has no example: "Got it.", then "I need something from you: an example of a report." (the words are the declaration's); they send one; "Here it is." once, after one filed note is read back.
3. The same, never answered past the deadline: "I could not finish this: I asked for an example and did not get one."; nothing filed.
4. A posting where the level only allows preparing: the act is held; the approver refuses; "I could not, and why: the posting was not approved."; zero outside acts.
5. A job reaches its cost limit: "I need something from you: finishing this will cost more than the limit set for it. Shall I continue?" with no figure. Yes: resumes at the same step, then "Here it is." No: "I could not: you chose not to go over the limit."
6. A job blocked three times at one step (cap two): the reader hears nothing during help; the helper hands back that step's result; the runner files and sends "Here it is." once; three obstacles and the step-in are on the record.
7. A finished report re-run with "make it shorter": a second "Got it." and "Here it is."; the gathering step makes zero new paid calls; a second note is filed once under a new key (whether it replaces the first belongs to the kind of work, not the runner). Re-run after the client's system gained a record: the survey step sees it and the gathering step runs again. What works today still works: `git diff --stat origin/main -- operator/runners operator/templates operator/customers operator/hermes-smd-overlay operator/workspace_broker` is empty on every PR.

Also in the table: approver approves and the held act goes out once; help cleared once and handed back; step-in never answered; stop mid-step and during a wait; drain mid-step then restart on a compatible and an incompatible version; the allowance (not the cap) is the limit hit; the cap reached with presumed spend; a filing whose read-back does not match; a scheduled job with no one to reply to; and every row re-run with a kill at each crash point, asserting the same ending, each response at most once and each outside act applied exactly once (or `unknown` and help on a no-lookup receiver).

## The bill

Five PRs. Each waits one run of the operator checks, 22 to 35 minutes on the last five main runs (`gh run list --workflow operator-substrate.yml`). Releases: one, from the first PR, with unchanged seat content; none after. Cost of a run: $0, every outside part is a stand-in.

## Premises

| Premise                                                                                                                                                                           | Evidence                                                                                                 |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| The need is real: 84 jobs, 5 delivered first time on the client seat since 2026-11-06                                                                                             | `.claude/bin/kinds`, measured 2026-12-05                                                                 |
| Off-seat rehearsal: none (no new code runs on a seat in piece 1; the made-up suite is the rehearsal, and the release twin `ap-staging` takes the unchanged-content release first) | `docs/plans/document-deliverables/map.md` piece table                                                               |
| `operator/runners/` ships in the seat image, so the new package lives elsewhere                                                                                                   | `operator/templates/Dockerfile:748`                                                                      |
| A substrate path builds an image unless it is on the artifact list; `operator/pytest.ini`, `operator/pyproject.toml` and `operator/bin/**` are image paths                        | `operator/bin/substrate-paths-changed.py:78`; probe: `grep -v '^#' .github/operator-substrate-paths.txt` |
| A new top-level operator test directory must be in the pytest step and the ini file, or in the exempt set                                                                         | `operator/bin/tests/test_ci_coverage_conformance.py:76`                                                  |
| CI Python is 3.11 or later, with `tomllib`                                                                                                                                        | `.github/workflows/operator-substrate.yml:86`; `operator/bin/runner-half.py:24`                          |
| Seat image Python is 3.14 with stdlib sqlite3                                                                                                                                     | `operator/templates/Dockerfile:117`                                                                      |
| Local SQLite supports everything used                                                                                                                                             | probe: `python3 -c "import sqlite3; print(sqlite3.sqlite_version)"` returned 3.54.1                      |
| No local container of the seat image exists; the in-image run needs the registry token                                                                                            | `operator/bin/lib/boot_harness/__init__.py:1`; `scripts/ci-publish-bundle.sh:106`                        |
| Epoch fencing shape to borrow                                                                                                                                                     | `operator/workspace_broker/job_ledger.py:294`                                                            |
| Size ratchets apply to new files with no baseline entry                                                                                                                           | `tests/operator-module-size.test.ts:1`; `operator/bin/tests/test_function_size_ratchet.py:1`             |
| No runner skeleton or reference job suite exists already                                                                                                                          | probe: `find operator -type d -name "*reference*"` shows only the connector one                          |
| No competing open PR                                                                                                                                                              | probe: `gh pr list --search "runner in:title" --state open` shows only #4396 (the map)                   |
| The jobs uid 10002 exists in the image                                                                                                                                            | `docs/adr/0103-the-jobs-runner.md:27`; read again by the first in-image run                              |

Builders: the lead builds the skeleton alone, then three Opus builders in parallel, then the lead closes.

Files each owns. Skeleton (lead), landing everything the others share so they never edit it: the full `schema.py`, the full transition table in `states.py`, every signature in `api.py` and `ports/`, `store.py`, `events.py`, `registry.py`, `executor.py`, `runner.py` (its tick calling one named function per builder module, stubbed), `crashpoint.py`, `responses.py` and the tell path of `effects.py`, the Responder stand-in, `cli.py`, the `quick_answer` kind with example 1 and its kills, and every list edit (`.github/operator-substrate-paths.txt`, `.github/operator-artifact-paths.txt`, `operator/pytest.ini`, `.github/workflows/operator-substrate.yml`, `operator/pyproject.toml`, `operator/bin/tests/test_ci_coverage_conformance.py`). Builder A: `steps.py`, `hashing.py`, `spend.py`, the act path of `effects.py`, the model and doorway stand-ins and their no-lookup variants, `scenarios/a_*.py`, the crash matrix. Builder B: `waits.py`, `signals.py`, `help.py`, the people stand-ins, `scenarios/b_*.py`. Builder C: `declaration.py`, version and re-run rules, drain, the agnosticism tests, the temp-dir kind test, `selfcheck.py`, `reference/in_image.sh`, `scenarios/c_*.py`, `docs/adr/0108-the-work-runner.md`, `docs/adr/index.md`, `operator/README.md`. The lead owns the rows that cross builders (examples 4 and 5) and the last PR: one recorded in-image run, a dispatch-only workflow for it, and the map's piece 1 state.

The bill: 5 PRs, 1 release with unchanged seat content, $0 per run.

## Verification

- `cd operator && python3 -m pytest workrunner/tests -q --numprocesses=4`: every scenario row and the crash matrix pass.
- `python3 -m workrunner.reference.selfcheck matrix`: the same table without pytest.
- `operator/workrunner/reference/in_image.sh --image <fleet image>`: runs the suite in the seat image as uid 10002, kills the container mid-step, starts it again, verifies; recorded with `crane_verify`.
- The protected-path diff in example 7 is empty on every PR.
- After the first PR: the twin and then the client seat report the new release and their self-tests pass, read from the fleet status, not from the deploy log.

## Critic findings not adopted

| Critic           | Verdict (the critic's own line) | Top issues                                                                                                                                                                                                                                                          | Not adopted, and why                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Devil's Advocate | Proceed with fixes              | 1. A job can be `finished` with nothing filed, and an approval-gated act can be performed before approval. 2. The plug-in, and so an agent step, decides things the owner gave to code. 3. A cost "yes" can loop, and every revision can trigger the cost question. | Issue 5, in part: its fix (every image-path edit in one PR, said plainly) is adopted, but the image is not avoided; a proper home beside the broker costs one release with unchanged content, which is routine here. Issue 10, in part: lease expiry and heartbeat are cut as it asks, but instead of stating that timeouts are unenforced, steps run in a child process now, so the timeout is real. Issue 12, in part: priority, unique and concurrency keys, the voice and corrections ports, `[needs]`, the document flag and the second read are cut; the allowance row and the control table stay because the cost and drain scenarios use them. Everything else in all twelve issues is adopted. |
