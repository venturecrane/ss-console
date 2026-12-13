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
10), `--timeout-s` one replay's wall (default 1800). The folders it reads default to the work runner's own:
`--home ~/workrunner`, `--cases ~/cases`, `--logs ~/logs`, `--repo ~/dev/ss-console`. Put `--out` outside
`~/workrunner`: it holds scratch copies of each replayed job and the report, and the workspace's daily
sweep does not delete it, so remove it when read.

Bring the checkout to main first if the gate below says it is behind: the sweep replays the code the
checkout holds.

## What it does

1. **Finds the saved requests.** Each job home the work runner kept under `--home` (a document job's
   runner state with its recorded answers; a chronology's or another lane's kept envelope; delivered work
   is kept 30 days, a held job until it is finished) and each miss case saved with its job copy under
   `--cases` (`ops-case-save`). A request that needed hand work goes first: a saved miss case, or a job
   whose last sitting in `--logs` (`WORKRUNNER_END`) ended any way but delivered or still going. So a kind
   with a hand-work request always replays at least one of them, and the sweep can fail.
2. **Replays each one** through the dry sitting (`seat_job --dry`, `dry_sitting.py`), the same code a real
   sitting runs: seat reads go to the seat, every seat write is logged and answered as done
   (`seat-writes.log`), nothing is filed or sent. The agent runs and model calls are served from the
   answers the job's own past run recorded, never from a model (the stub worker, `stub_worker.py`, held to
   saved answers only): a call today's code makes that the old run never made stops the replay
   (`replay_no_saved_answer`). Every path to a paid model is shut for the length of the replay (the walled
   agent, the subscription agent, the root wrapper, the chronology's direct calls and batch rounds), so a
   call that reaches one fails the replay instead of spending.
3. **Reads the gates** of each kind (below).

A **litigation** job is replayed the same way. Its child process runs on the dry seat backend and the stub
model client (`litigation_dry.py`), with the past run's saved reads from its job home. The lane's data
(`~/workrunner/litigation-data`) is copied once into the sweep's own scratch (`<out>/lane-data`) and only
read there; the workspace's copy is never written. `delivered` counts as reached filing, `could_not:<stage>`
as stopped at that stage.

## Read it

One line per kind on the screen, the whole report in `<out>/readiness.json`. Codes, counts and job ids
only: no name, matter text, file name or secret value.

```
discovery_response verdict=stopped saved=12 replayed=10 reached_filing=9 stopped=1 crashed=0 not_replayable=0 hand_work=2/2 stops=needs_firm:served_missing=1 crashes=-
```

- `saved`: the kind's saved requests on the workspace; `replayed`: those replayed (at most `--limit`).
- `reached_filing`: the dry sitting delivered: every filing and the delivery record were made (logged,
  not sent).
- `stopped`: ended on a code: a declared stop or question (`needs_firm:<code>`, `help_<code>`), a hold
  (`needs_smd:<code>`), or `replay_no_saved_answer`. Counted per code in `stops=`.
- `crashed`: an exception escaped, or a step failed with one: its class and where it was raised
  (`<file>:<line> <function>`, or `step:<id>` for a step), never its message. Counted in `crashes=`.
- `not_replayable`: the seat no longer keeps the job's envelope (`envelope_*`): an old request, not a
  defect.
- `hand_work=<included>/<known>`: hand-work requests replayed, of those found.

`verdict` per kind, worst first: `refused_at_load` (the runner refuses the kind's declaration, with its
code, e.g. `paid_step_without_model`), `kind_not_built`, `no_saved_requests` (0
replayed: nothing is known, never "ok"), `crashed`, `stopped`, `not_replayable`, `reached_filing`. The
command exits 0 only when every swept kind's verdict is `reached_filing`.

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
