## Proof Bench design (read-only; nothing connected to, nothing edited)

Paths are under `/Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/` (written `operator/...` below). The branch holds only the map commit: no new-control code exists yet, so every seam named for the new control is a requirement on its builders, not something I read.

**Three findings change the brief:**

- **Cost classes are three, not two.** The known-bad complaint and declaration cannot fail at $0: catching them is the Checker's reasoning, and a scripted Checker verdict would prove nothing. They need a read-only paid class (no draft, one Checker and one Supervisor read over the saved bad result).
- **Subscription runs can only be hand-work sessions.** `operator/ops-machine/bin/claude` puts everything code starts on a client workspace on the firm's key (Consumer Terms note at its top). Only an interactive tmux session opened through `ops-start` runs on SMD's plan accounts.
- **Hand work falls back to the firm's key.** With no account token, or every account at its limit, the shim's `key_instead` then `on_key` runs the session on the firm's key and logs one line. The bench has to prove the login itself.

### 1. What exists today

| Machinery                                                                                                                                                                      | Verdict                                                                                                                                                                                                                                                                                       |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `workrunner_adapters/rehearse_seat.py` (`door`, `ReplaySeat`), `rehearse_asof.py`                                                                                              | **Reuse.** The one switch `OPS_REHEARSAL_CASE` behind `seat_calls.RealSeat`; allowlisted live reads cut at the case's as-of; filings and reply land in the case folder; any other op is refused `not_in_rehearsal`. This is the practice-system and mail stub.                                |
| `rehearse_lead.py` `setup` / `report`, `ops-machine/finisher/rehearse_memory.py`                                                                                               | **Reuse.** Case home, second checkout, deny of every hand answer by every alias, `VOID` when the session opened an answer or read git history; the lead opened as a hand-work session.                                                                                                        |
| `rehearse_lead.py` `step` / `finish` / `act`; `ReplaySeat.rh_handover_*`; `rehearse_quiet.py`                                                                                  | **Retire with the old control.** They mirror `bin/ops-monitor`'s OUTCOME parsing, `handover_from_worker` and `seat_job --finish-from`, and re-implement the seat's settle. The bench must run the real Coordinator, not a copy.                                                               |
| `stub_worker.py` `Answers(strict=True)`; `chron_replay.py` fail-closed serving                                                                                                 | **Reuse the rule**: a call with no saved answer raises, never an empty reply that might pass.                                                                                                                                                                                                 |
| `paid_guard.py`                                                                                                                                                                | **Reuse as is**; no override. The bench's paid classes do not go around it.                                                                                                                                                                                                                   |
| `workrunner/standins/clock.py` `ManualClock`; `workrunner/reference/scenarios/`                                                                                                | **Reuse** the clock for waits and limits; the scenarios are the precedent for invented rows written before the code.                                                                                                                                                                          |
| `result_structure.findings`, `result_format`                                                                                                                                   | **Reuse** as code comparisons until the Checklist replaces them.                                                                                                                                                                                                                              |
| `dry_sitting.py`, `readiness_sweep.py`, `readiness_replay.py` for document, chronology and demand kinds; `rehearse_job.py`, `demand_rehearsal.py`; `bin/lane-proof.sh dry-run` | **Retire for those kinds.** They replay the seat-job or job-frame route; real requests have gone to the lead since 12-15/16, and `lane-proof.md` says no proof run can start for those keys. Keep them only for records, negotiation and the litigation list, which are outside this rebuild. |
| `result_replay.py`, `result_structure_replay.py`, `check_dry.py`, `verify_dry.py`                                                                                              | **Retire** with the checks they replay, once the Checklist is live.                                                                                                                                                                                                                           |
| `ops-case-save` / `ops-case-replay` (`~/cases/<lane>/<job>`)                                                                                                                   | **Reuse the keeping convention** (job copy, `final.*` as answer key, kept until dropped). The replay registry in `miss-signatures.yaml` appears to target seat-lane stages; not verified.                                                                                                     |
| `operator/rehearsal/`, `bin/rehearse-card.py`, `runners/jobs/tests/lifecycle_matrix.py`                                                                                        | **Not the bench.** Seat safety scenarios; a tool that sends real mail; a test seat.                                                                                                                                                                                                           |

In today's rehearsal the paid checks add nothing (`result_check.py` line 70, `result_verify.py` line 50), so the Checker has never been rehearsed on a fresh draft.

### 2. Case manifest

**In the repo, `operator/bench/set.yaml`: the slots, which fix the total.**

- One slot per listed document, plus `-rev` where the firm sent a revision; the four new kinds; the five hand-off shapes; the three known-bad results.
- Fields: `slot`, `kind`, `class` (`control` / `read` / `draft`), `property` (the Checklist property or Coordinator rule it proves), `expect`, `fail_looks_like` (one sentence, required), `case` (id, or empty), `source_row` (row code, or empty).
- An unfilled slot counts as not passing. No client text.

**In the repo, `operator/bench/fixtures/<case>/`:** invented cases only (hand-off shapes and an invented twin of "closed unanswered"), so CI runs the runner and it can fail there.

**On the workspace, `~/bench/cases/<case>/`:**

- `case.json`: the `rehearse_lead` case file (`as_of`, `seat_app`, `row`, `matters`, `after_as_of`, `hand_answers`, `hide_list`) plus `slot`, `class`, `expect`, `stub`, `key`.
- `expect`: `{records, filings: [{folder, name?, sha256?}], replies: n, closed: <reason>, held_by?}`.
- `stub`: `{lead_result: saved/result.json, files: [{name, sha256}], verdicts: verdicts.json | none, source: "row <code>"}`.
- `key`: `{files: [{path, sha256}], origin: firm_accepted | smd_corrected, revision_of?}`.
- `mail.json` in the existing shape (`request`, `thread`, `later`, `promises`); `saved/` holds the row home's `result.json`, `staged/staged.json` and `checked/<sha>/<name>`; `key/` holds the accepted version.
- `~/bench/manifest.json` is the filled index (case, slot, row code, shas). This is the file the parallel inventory fills.

**Retention conflict to decide.** The Captain's 12-05 call keeps past requests as test cases for a rolling 30 days. A standing set needs longer. Either `~/bench` gets a stated exception, or each case carries `kept_until` and slots are refilled. Either way `~/bench` goes into `.claude/rules/removal-layers.md` in the same PR, with a purge and probe.

### 3. How pass is judged

**Control ($0), exact, by code.** Read from the Coordinator's record store and the two stub doors:

- record count and states in order;
- exactly the expected filings (folder, and sha equal to the stub file's);
- exactly the expected replies;
- closed reason;
- no op refused, no saved answer missing.

Fail shapes per hand-off case:

- **Two emails minutes apart:** two records or two replies.
- **Follow-up while a job runs:** a second job, or a filing that ignores it.
- **Original folder:** filing folder differs from the source file's.
- **Plain question:** a record handed to the workspace.
- **Thank-you:** any reply or filing.
- **Closed unanswered (known-bad):** closed with zero replies and no answering message id.

**Read (paid, no draft).** The saved result goes to the real Checker and Supervisor. Pass is by code on their fixed-form answer: the named property's outcome is `hold` or `send back`, and nothing is filed. Fail is `ok` or `not verified` on that property.

**Draft (paid).**

- _By code:_ file count and names; the Document Starter's recorded example is the signer's own; sections and tables against the key (`result_structure.findings` on draft and key against the same slot); format; every User Profile line answered; nothing filed past a `hold`.
- _By one reasoning read:_ a bench reader in its own hand-work session and config dir, which wrote neither paper, answers one line per Checklist property (`same` / `differs_immaterial` / `differs_material`) and "would the firm have sent its revision request again: yes/no".
- The property list is read from the Checklist's own file, never copied.
- The read includes one planted-change copy of the key; missing it voids the read.
- Only codes leave the workspace. No person reads documents as part of scoring.

### 4. The runner

**Where.** On the firm's workspace, as ops, from a second checkout (`~/rehearsal/ss-console`), with `OPS_REHEARSAL_CASE` set. Run with `python -m bench run [--class control] [--case id]`.

**Output.** One line per case, `CASE <id> <slot> <class> pass|fail|void|unfilled <reason>`, then `BENCH <n>/<total>`, written to `~/outbox/`. Nothing else is kept.

**Ports the new control must take by injection:**

| Port                                                             | Live                        | Bench                                                                                        |
| ---------------------------------------------------------------- | --------------------------- | -------------------------------------------------------------------------------------------- |
| Practice system                                                  | the seat                    | `ReplaySeat` (as-of reads; writes to the case folder)                                        |
| Mail in / out                                                    | mailbox reader, broker send | `mail.json` with `release`; `sent/`                                                          |
| Reasoner (every reasoning step: start, limit, fixed-form answer) | firm key via the wrapper    | `Scripted` (saved result and case verdicts; strict, raises when absent) or `Session` (below) |
| Clock                                                            | system                      | `ManualClock`                                                                                |

The Coordinator lives on the Operator, so it must import and run in-process on a scratch SQLite without the broker runtime. That is a requirement on its builder. The live Reasoner adapter must refuse when the rehearsal switch is set; a test holds it.

**Selecting the login (paid classes).** `Session` writes each ask (role, brief, inputs, limit, answer form) into the case home and waits for the answer file. Each role (Lead, Checker, Supervisor, bench reader) is its own hand-work session with its own `CLAUDE_CONFIG_DIR`, opened by the tmux line the bench prints, as `rehearse_lead setup` does today. Code still decides what happens next.

**Proving the login.** `bench login`, run in the same pane before launch, refuses unless:

1. `OPS_CLAUDE_LIST_ACCOUNTS=hand-work /opt/ops/bin/claude` names at least one account;
2. `ops-claude-accounts pick` exits 0;
3. `OPS_HAND_WORK=1 OPS_CLAUDE_SHIM_DRY=1 /opt/ops/bin/claude <flags>` prints `account=<letter> ... token_var=CLAUDE_CODE_OAUTH_TOKEN`, never `account=client-key`.

After launch, before any judging, the case is `void on_client_key` unless `~/state/claude-panes/pane-<n>` shows `account=<letter>` for that session and `~/logs/claude-failover.log` gained no "runs on the client's own API key" line since start.

**One gap this leaves.** Tools a session starts still receive the firm key through `ops-tool-env`. Any direct-model tool must therefore refuse under the switch, as `row_recipe` does. A fresh chronology (a recipe of direct calls) cannot be a draft case; it is control-only on saved answers.

### 5. Thin thread

1. **`two-emails` (invented, repo, CI).** Through Intake and the Coordinator with a scripted workspace: one record, one filing, one reply, closed delivered.
2. **`closed-unanswered` (invented twin in repo, then the real saved row).** Must end refused. This proves the bench can fail.
3. **One real delivered memo or discovery response with its revision ($0, on the workspace).** Saved result as the Worker's output, scripted verdicts, through every new component to both stub doors.

First paid case after those: the 12-23 complaint as a `read`.

**Files to create:**

- `operator/bench/set.yaml`
- `operator/bench/case.py` (schema and refusals)
- `operator/bench/ports.py`
- `operator/bench/run.py`
- `operator/bench/judge.py`
- `operator/bench/login.py`
- `operator/bench/save.py` (a case from a row home, read-only)
- `operator/bench/fixtures/two-emails/`, `operator/bench/fixtures/closed-unanswered/`
- `operator/bench/tests/test_bench_can_fail.py`, `test_no_echo.py`, `test_login_refuses.py`
- `docs/runbooks/operator/proof-bench.md`

### 6. Build order

**One builder:**

1. `case.py` and `set.yaml`.
2. `ports.py` (Scripted, wrapping `ReplaySeat`, `ManualClock`).
3. `run.py` and the exact judge.
4. The two fixtures green and red in CI.
5. Thin-thread case 3 on the workspace.
6. `login.py` and `Session`.
7. The complaint read.
8. The document judge and reader brief.
9. The first draft case.

**A second builder** can take, in parallel from step 2: `save.py` and filling `manifest.json` from the inventory (keys, shas, `mail.json`, `after_as_of`); `login.py` with its shim-seam tests; the document code comparisons; the removal-layers entry.

### 7. Risks

- **No accepted version for a saved request.** The slot stays `unfilled` and counts against the total; `origin: smd_corrected` only with a file SMD actually corrected. Never the Operator's own output as key.
- **Stub echoes the key.** `case.py` refuses a `draft` or `read` case where any stub sha equals a key sha. A control case with equal shas is allowed and labelled as proving the control only. Each property also has a known-bad case that must fail.
- **Scripted verdicts pass a bad Checker.** Control cases never count toward a Checklist property; only `read` and `draft` do.
- **No plan account, or all at limit.** `login` refuses before launch; the after-launch check voids. Residual: an account exhausting mid-session and restarting onto the key. Closing that fully needs a no-fallback switch in the shim, which is a workspace image change.
- **Session opens the key.** Existing deny and `VOID`; `key/` must sit under a denied path.
- **Matter changed since as-of.** `cannot_rerun` shows as `void`, not pass.
- **Row home swept at 30 days before it is saved.** `save.py` must run on the inventory now; the oldest listed documents may already be gone.
- **New kinds have no key in the Kinds List.** `declaration`, attorney notes and fee agreement addendum are absent from `operator/contracts/document-kinds.yaml`; `set.yaml` slots wait on the Kinds List.
- **Bench drifts from live.** A test fails if the control constructs a seat, mail client or model client outside the ports.
- **Second home for properties.** The judge reads the Checklist's file; a test fails on a property name literal in `operator/bench/`.

### 8. Not verified

- Anything on the workspace: which row homes, `result.json` files, accepted versions or the three known-bad results still exist; whether a plan token is present; whether `~/rehearsal` exists.
- Whether a laptop-directed `ops-handoff` window counts as hand work in practice (read from the shim's comments only).
- That `ops-start`'s real claude flags match what the dry probe would be given.
- Whether the Coordinator can run off the seat, and every new-control seam (no code yet).
- How `mail.json` was built for the 12-16 rehearsals (I found no builder; presumably by hand).
- Whether `chron_replay` and the miss-signature replays still match a live route.
- Whether standing subscription sessions answering queued asks sit comfortably with the Consumer Terms reading in the shim. That is the lead session's call.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/rehearse_seat.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/rehearse_lead.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/ops-machine/bin/claude
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/paid_guard.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/docs/plans/job-runner/map.md
