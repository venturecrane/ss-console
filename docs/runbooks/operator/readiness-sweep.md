# The readiness sweep: every switched-on kind's past requests, replayed through today's code at $0

**What it answers.** Before the next real request of a kind arrives: does today's code carry that kind's
past real requests to filing, or would they stop, crash, or wait on a gate? One command, on the firm's ops
workspace, for every kind in the firm's `workrunner.enabled_kinds`
(`operator/ops-machine/workspaces.json`). Nothing is filed, sent or paid for, and the client's documents
never leave the workspace.

Code: `operator/workrunner_adapters/readiness_sweep.py` (the command and the report),
`readiness_replay.py` (one replay, on `stub_worker.py`), `readiness_gates.py` (the gates). Tests at $0:
`operator/workrunner_adapters/tests/test_readiness_sweep.py`.

## Run it

On the firm's workspace, as `ops` (`fly ssh console -a ops-<slug> -u ops`), from the workspace's own
checkout, with the jobs venv the work runner uses:

```bash
set -a; . ~/.ops-secrets; set +a; unset ANTHROPIC_API_KEY   # the seat token for the seat's reads
cd ~/dev/ss-console/operator
PYTHONPATH="$PWD:$PWD/runners/jobs" runners/jobs/.venv/bin/python -m workrunner_adapters.readiness_sweep \
  --firm <slug> --out ~/readiness/$(date +%Y%m%d-%H%M)
```

Options: `--kinds k1,k2` (default: every switched-on kind), `--limit N` saved requests per kind (default
10). `--timeout-s` is one replay's wall (default 900). Each replay runs in its own child process, and one
past its wall is cut with everything it started and recorded `replay_timeout:<step>` (the step its runner job
reached, else `before_runner`); the sweep goes on with the next. `--total-wall-s` is the whole sweep's wall
(default 4 hours): replays not begun by then are recorded `not_run:sweep_wall`. The report
(`readiness.json`) is written whole after every replay and every kind, with `complete` false until the end,
so a sweep stopped from outside keeps every result it finished. Each replay prints a `REPLAY` line (kind,
source, job id) as it starts and a `REPLAYED` line as it ends, and each kind prints its line as it finishes.
`--home <folder>`, repeatable, is each folder searched
for saved runner state; by default the work runner's own (`~/workrunner`) and the firm's hand-driven runs
(`~/work/<firm>`). `--include-rehearsals` adds SMD's own rehearsals (`--rehearsal-root`, repeatable, default
`~/dry` and `~/fmt-proof-out`): labelled `rehearsal`, counted apart, never as the firm's requests. The other
folders: `--cases ~/cases`, `--logs ~/logs`, `--repo ~/dev/ss-console`. Every replay runs on the stub worker
(no paid call of any kind; there is no other worker for the sweep). Put `--out` outside every root searched:
it holds scratch copies of each replayed job and the report, and the workspace's daily sweep does not delete
it, so remove it when read.

Bring the checkout to main first if the gate below says it is behind: the sweep replays the code the
checkout holds.

## What it does

1. **Finds the requests itself, read only** (`readiness_finder.py`), each counted under its source:
   - `workspace_home`: a seat job the work runner sat on this workspace. Its home under `--home` holds the
     runner state with the answers its past run recorded (delivered work is kept 30 days, a held job until
     it is finished). Miss cases saved with their job copy under `--cases` (`ops-case-save`) count here too.
   - `runner_only`: a runner job with no seat job behind it (a hand-driven run on a real request), found
     by its runner state (`state.db`) at any depth under a root, never in an environment, a cache or a run's
     working copies; `rehearsal` when the root is one of SMD's rehearsal folders.
   - `seat_envelope`: a job the seat still keeps (a queued envelope) with no home on this workspace, listed
     by the seat's own read (`kept_jobs`, `seat_kept.py`: job ids and kind codes only);
     `kept_without_envelope` when the seat keeps only its job dir's copy.

   The report's first lines name every root searched (`ROOT`), with its state files and its runner jobs by
   kind; the JSON adds them by state (`found.roots`).

   A runner job's kind is mapped to the switched-on kind in one place (`seat_job.KIND_OF`):
   `discovery_responses` is `discovery_response`, a revision `revise_<class>`. Runner jobs of a kind no
   switched-on kind does (the planner, `work_order`) are counted in `found.runner_jobs_of_no_switched_on_kind`,
   not swept. A request that needed hand work goes first: a saved miss case, a job whose last sitting in
   `--logs` (`WORKRUNNER_END`) ended any way but delivered or still going, or a runner job left waiting on
   help. `--limit` applies per kind and source, so a kind with a hand-work request always replays at least
   one of them, and the sweep can fail.

2. **Replays each one** in its own scratch under `--out`, with every path to a paid model shut (the walled
   agent, the subscription agent, the root wrapper, the chronology's direct calls and batch rounds), so a
   call that reaches one fails the replay instead of spending:
   - a seat job (`workspace_home`, `seat_envelope`) through the dry sitting (`seat_job --dry`,
     `dry_sitting.py`): seat reads go to the seat, every seat write is logged and answered as done
     (`seat-writes.log`), nothing is filed or sent. With a workspace home the stub worker
     (`stub_worker.py`) serves that home's saved answers only, and a call the old run never made stops the
     replay (`replay_no_saved_answer`). A job only the seat keeps has nothing saved: every call gets the
     stub's empty reply, and each step's own checks judge it;
   - a `runner_only` job through the runner itself, on its own saved answers, filing into scratch. Every
     kind follows one rule (`readiness_entries.py`): the doorway reads only what the saved home laid out,
     where a seat home (`inputs/`) or a rehearsal (beside its state) keeps it. That is a document kind's
     matter files, a chronology's laid-out records (`records/manifest.json`) and library, a demand's
     lay-out (`layout/`), or a records request's served listing (`listing.json`) and the files it opened.
     A home without what its kind's first step reads ends `missing_input:<what>`, one code per home; the
     planner (`work_order`), which has no entry, ends `no_runner_entry:work_order`.

   A saved run that was not over (`waiting_help`, `running`, `queued`) holds answers only up to its cursor.
   A replay that reaches that step again and runs out of saved answers there counts `reached_saved_cursor`,
   tallied by the old state in `saved_cursor_by_state`. One that ends on its own declared stop or question
   still counts stopped.

3. **Reads the gates** of each kind (below).

A **litigation** job is replayed the same way. Its child process runs on the dry seat backend and the stub
model client (`litigation_dry.py`), with the past run's saved reads from its job home. The lane's data
(`~/workrunner/litigation-data`) is copied once into the sweep's own scratch (`<out>/lane-data`) and only
read there; the workspace's copy is never written. `delivered` counts as reached filing, `could_not:<stage>`
as stopped at that stage.

## Read it

One line per kind on the screen, the whole report in `<out>/readiness.json`. Codes, counts and job ids
only: no name, matter text, file name or secret value. The first line says whether the seat was listed
(`seat_listing=read`) and how many jobs it keeps.

```
discovery_response verdict=stopped found=runner_only=3,workspace_home=12 replayed=13 reached_filing=12 stopped=1 crashed=0 not_replayable=0 hand_work=2/2 stops=needs_firm:served_missing=1 crashes=-
```

- `found`: the kind's requests by source; `replayed`: those replayed (at most `--limit` per source);
  `by_source` in the JSON splits every count the same way.
- `reached_filing`: the dry sitting delivered, or the runner job finished: every filing and the delivery
  record were made (into scratch, logged, not sent).
- `stopped`: ended on a code: a declared stop or question (`needs_firm:<code>`, `help_<code>`), a hold
  (`needs_smd:<code>`), `could_not:<stage>`, or `replay_no_saved_answer`. Counted per code in `stops=`. A
  stop that came from a seat read that refused carries that read and its fixed code beside it, never the
  reader's words: every seat reader refuses one way (`no_job`, `not_waiting`, `no_envelope`, `bad_by`,
  `no_lane`, else `refused`; `jobs/workspace_plan.py` `CODES`), read by one helper (`seat_take.refusal_code`),
  for example `inputs_refused:not_waiting (demand_inputs inputs_refused:not_waiting)`. A seat on a release
  before its dry reads ends `dry_read_unknown`.

A past request is no waiting job, so the dry sitting makes the lanes' reads of it as dry reads (`--dry` on the
seat: a demand's inputs, a negotiation or records plan, a litigation job's reads), read only. A document
job whose queue file is gone is read, in the dry sitting only (`kept_envelope`), from its job dir's copy; a
real sitting's and a finish's envelope stay the queue's alone, so a job the seat already drafted is never
drafted or filed again, and a replay's manifest is marked so `--finish-from` refuses it. When that copy is
gone too, the envelope is
rebuilt from the job's request record on the seat (`drafting_record`, read only) and the request words its
saved state holds, then laid out again by the sitting's own read-only pulls. A revision cannot be rebuilt
this way (its delivered-documents block is not in the record), so it ends `envelope_no_revise_block`. A
runner-only document run whose folders were cleaned is laid out again the same way, through the seat job of
its request (`relaid`), on its own saved answers. The seat-side dry reads take effect once the seat runs a
release that has them.

- `crashed`: an exception escaped, or a step failed with one: its class and where it was raised
  (`<file>:<line> <function>`, or `step:<id>` for a step), never its message. Counted in `crashes=`.
- `reached_saved_cursor`: a saved run that was not over got back to its cursor (above).
- `not_replayable`: the seat keeps no envelope of the job (`envelope_not_found`), a runner job's home
  lacks what its first step reads (`missing_input:<what>`), or its kind has no runner entry
  (`no_runner_entry:<kind>`).
- `hand_work=<included>/<known>`: hand-work requests replayed, of those found.

`verdict` per kind: `refused_at_load` (the runner refuses the kind's declaration, with its code, e.g.
`paid_step_without_model`) or `kind_not_built` first. Otherwise it comes from the replays with saved answers
(`workspace_home`, `runner_only`), else from the seat's envelopes, worst first: `crashed`, `stopped`,
`not_replayable`, `reached_filing`. With nothing to replay at all it is `never_requested` when the seat was
listed and keeps none of that kind, or `no_saved_requests` when the seat could not be listed: the gap is
stated, never hidden, and neither is ever "ok". The command exits 0 only when every swept kind's verdict is
`reached_filing`. The sweep never builds a request from text outside the workspace and the seat.

**The gates** (`gates` in each kind of the JSON):

- `checkout_at_main`: the workspace checkout's commit against origin/main (`ls-remote`, else the local
  ref, named in `checkout.origin_main_source`). `null` is unknown, never at main.
- `lane_proof`: the kind's lane key in the firm's `lane-proofs.yaml` in this checkout: `proven`,
  `revoked` (and `taken_by`), or `absent`. A kind the work runner takes is one whose seat lane is not
  proven: `revoked` with `taken_by: workrunner`, or `absent`.
- `firm_files.library`: the firm's Document Library entries for a document class (base and examples),
  counted by the seat's own read of the library itself.
- `model_key_present`: a model key is set for the walled agent. Presence only.
- `lane`: switched on, the lane, and whether the jobs venv can run it (`missing` names modules).

## What to do with it

A `crashed` or `stopped` kind is a defect to fix before the next request of that kind: replay the job named
in `replays` with the dry sitting (`seat_job --dry <job>`) to see it whole, fix the cause, and sweep again.
A `replay_no_saved_answer` means today's code asks a step the old run never ran, so a $0 replay cannot carry
it past that step: the next real request is the paid run of that step. A `no_saved_requests` kind has
nothing to replay; its first real request is its test.
