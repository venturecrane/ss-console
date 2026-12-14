# The readiness sweep: every switched-on kind's past requests, replayed through today's code at $0

**What it answers.** Before the next real request of a kind arrives: does today's code carry that kind's
past real requests to filing, or would they stop, crash, or wait on a gate? One command, on the firm's ops
workspace, for every kind in the firm's `workrunner.enabled_kinds`
(`operator/ops-machine/workspaces.json`). Nothing is filed, sent or paid for, and the client's documents
never leave the workspace.

Code: `operator/workrunner_adapters/readiness_sweep.py` (the command and the report),
`readiness_replay.py` (one replay, on `stub_worker.py`), `readiness_gates.py` (the gates), `readiness_snapshot.py`
(each job's seat inputs kept once), `readiness_quick.py` (the quick pass). Tests at $0:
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
reached, else `before_runner:<op>`, the seat call it was in); the sweep goes on with the next. Every seat call
a replay makes is timed (`<out>/replays/<kind>/<n>/seat-ops.log`: op, seconds, code), and each replay's row
carries its calls by op (`seat_ops`: calls, seconds, the slowest, and any still open when it was cut), so where
a replay's time goes is read from the report, never guessed. `--total-wall-s` is the whole sweep's wall
(default 4 hours): replays not begun by then are recorded `not_run:sweep_wall`. No replay or snapshot build runs past that wall: each limit is held to the time the sweep has left, and one cut there ends `wall_reached:<what it was in>`. Each replay's row is written before it runs (`in_progress`, `snapshot_building` or `replaying`) and replaced when it ends, so a sweep stopped from outside mid-replay still names the job and what it was doing. The report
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

**Exact jobs** (`--jobs id1,id2,...`): replay exactly those job ids, from whatever source found them, with no
per-kind pick (to prove a fix on the very requests that ended one way in an earlier sweep). Ids only: anything
else on the line is refused. An id no source found is named in the report's `jobs_not_found`. `--worker stub` is
accepted and is the only worker there is.

**Exact requests** (`--requests hash1,hash2,...`): the first 64 characters of a request card's key (D1 `operator_request_cards.card_key`, sha256 of the request email's vendor message id). The seat's request index ties that id to the internet message id every ledger row names as its request (`request_ref`), read only (`request_jobs`); each hash's latest delivered job, any attempt, is replayed. A hash the records do not tie to a delivered job is named in `requests_not_found` with why (`not_in_request_index`, `no_job_serves_it`, `no_delivered_job`), and the sweep does not pass with one. Hashes only.

**Seat inputs are laid out once** (`readiness_snapshot.py`). Each replayed job's seat reads (its envelope or
record, the matter's pull, the library, the voice, the matter's attorney, ...) are made once, by a build of its
own, into a kept snapshot under `--snapshots-dir` (default `~/readiness/snapshots`, on the workspace, refused
under the repo); every replay then reads them from there through the same doorway reads the job makes, with
no seat read inside the replay (its `seat-ops.log` stays empty, and its row says `snapshot: kept|built` and how
many reads it served). A snapshot's key is a hash of the job, its kind, source and lane, its saved home and
runner state as they stand, and the seat's ledger row for it as the sweep already read it: it is rebuilt only
when that changes, when the code that answers its reads and lays out its pulls changes (the key carries its version), when it is older than `--snapshot-max-age-h` (default 24, from its `built_at`), or with `--refresh-snapshots`. A library a replay was served from a snapshot is labelled `library=snapshot` in its row, never `today`. A build's matter pull resumes in its own cache under `pulls/` in the snapshots root, kept per matter across builds: a build cut mid-pull leaves the files it fetched, and the next build fetches only the rest (each cached file checked by its sha256 and against the matter's listing first, so a partial or changed file is fetched again). A build that fails keeps its seat ops' seconds and how far its pull got in its row (`seat_ops`, `snapshot.pull`: files tried, fetched and failed, those whose links were never minted, and bytes, read from the matter's cache). Each ssh seat call of a pull (the listing, each link-mint) is noted beside the matter it lays out, codes only (`seat-calls.jsonl`: its seconds, how it ended, and each HTTP call it made to Smokeball), and a failed build carries the summary (`snapshot.seat_calls`). `--snapshot-timeout-s` is one build's wall (default 3600):
the slow seat reads go there, not into a replay's wall. A build is written to a temporary folder and moved into
place whole; one that fails (a read that could not reach the seat, a pull whose files did not all come down,
a read that raised, its wall) leaves nothing and the replay ends `snapshot_<code>`. A read today's code makes
that the snapshot lacks rebuilds it once; a second miss ends `snapshot_miss:<op>`. The litigation job's child
reads the seat through its own dry backend, not this doorway, so its reads are still made inside the replay.
Snapshots hold client documents: they stay on the workspace and are removed with it.

**The sweep cannot fill the workspace's disk** (`readiness_disk.py`, `readiness_run_disk.py`; on 2026-12-14
one quick run wrote about 11G and `~/readiness` reached 71G, filling the disk the firm's live jobs share).
Once a replay's row is had, everything it laid out (re-laid inputs, delivered and examples folders, runner
state) is removed, in a `finally`, so a crash or a cut does too; only its small result files stay
(`replay-result.json`, `seat-ops.log`, ...). A free-space floor, the larger of `--min-free-gib` (default 20)
and `--min-free-pct` (default 15) of the filesystem under `--out` and `--snapshots-dir`: below it the run is
refused at start (`READINESS disk_low`, exit 3, `ended: disk_low` in the report). It is read again before
every replay: one due below it ends `disk_low` (an input failure, never counted replayed or in a kind's
verdict), the rest `not_run:disk_low`, no further kind starts, and the run ends `disk_low` (exit 3). The
snapshots cache is held to `--snapshots-cap-gib` (default 15) at run start, least recently used first (a
snapshot's folder time is set each time a replay is served from it); only a folder that is provably a
snapshot (named by a key and holding the manifest the builder wrote for that key) is ever deleted, every
other entry is skipped and counted `skipped_not_snapshot`, and a snapshot of any request this run may replay
is never evicted. `--out` and `--snapshots-dir` are refused (exit 2, `READINESS refused <code>`) when either
is `/`, the home folder or above it, or is, holds or sits inside `~/workrunner`, `~/work`, `~/archive`, `~/cases`,
`~/inbox`, `~/outbox`, `~/.venvs` or the live jobs venv, or when one holds the other. One sweep at a time
holds the snapshots root (`.sweep.lock`); a second exits 4 with `READINESS busy`. Each run ends with `READINESS disk bytes_written=<n> free_bytes=<n> floor_bytes=<n>`
and the same in the report's `disk`; each replay row carries its own `bytes_written`.

**A saved answer covers a call only when the call is asked the same way today.** In a replay, a work run whose request changed (its reads, model or brief: the request hash) is refused, `saved_answer_stale:<step>`, the replay's input failure and never the job's: its old files would answer another to-do list. A model call whose request changed is still served, counted `served_changed` in the row's `served`, and such a replay reads `reached_filing_with_stale_answers`, never a pass. The one rule behind every such state (`not_exact`, in one place): a replay reads `reached_filing`, or a clean `reached_saved_cursor`, only when every model and work call in it was served unchanged from a saved answer (`served_exact`). Any other serve (a fallback, a changed request, the stub's minimal reply on a seat-only row) reads `reached_filing_with_fallbacks`, `..._with_stale_answers` or `..._with_unsaved_answers` (and the same suffixes on `reached_saved_cursor_`), never a pass. A runner-only state laid out by a rehearsal's folder route (path-hash ids, `doc-…`) is never relayed through the seat's lay-out: `relay_route_mismatch`. The quick pass's coverage ranking counts a step's saved answer only when it was made under today's version of the kind.

**Fallback answers** (on by default; `--no-fallback-answers` restores the old stop). A replay that reaches a
call with no saved answer (a step new since the request) is given the stub's generic well-formed reply (a
session that left no file, a model reply with no text: steps declare no other shape) and goes on, its own
checks judging it; a firm question it stops on is answered from its declared shape (`readiness_fallback.py`:
the first declared choice, the library's own answer, or a generic placeholder sentence, never a client value;
a question that declares no answer is not answered) and the sitting runs on. Every fallback is counted, per
replay and per kind (`fallback_steps`: how many, and which), and a replay that used any ends
`reached_filing_with_fallbacks`, never `reached_filing`, so the sweep never passes on it. A replay that stops on a step
that was itself fed a fallback before it stopped ends `reached_fallback_wall:<step>`: the plumbing is proven up
to that step, and it is neither the job's own failure nor a pass. A failure that cannot be dated (no open help
request: the recorder's own refusal, a crash in the sitting or finish code) or one on a step no fallback fed keeps
its own ending: it would fail live. A fallback is never built to pass a step's content checks: content is proven by
saved answers or the first real request. Fallbacks exist only
on the stub worker: the dry sitting refuses `--fallback-answers` with any other worker, and the stub refuses
to make one outside a stub sitting.

**The quick pass** (`--quick`, `readiness_quick.py`, `readiness_pick.py`): one TESTED result per kind. Its
candidates ranked by how much of TODAY's kind their saved answers cover (its model or agent steps and declared
questions answered in the candidate's own runner state, read from the state file alone: a seat ledger row re-laid
fresh covers none), the newest first among equals, each tried one's coverage recorded as n/m; each checked cheaply before any lay-out by the replay's own code (its envelope read
from the queue, the job dir's copy, or rebuilt from its ledger row and request words; a runner-only job's kept
folders or seat record) and skipped when it fails; a replay that still ends on its inputs (`not_replayable`,
`envelope_*`, `snapshot_*`, before the runner) is followed by the next candidate; the first replay that reaches
the runner is the kind's result. With none left the kind is `untested`. Each kind's `selection` names the job
picked, the candidates, those tried and each skip reason with its count. `--parallel N` kinds at once
(default 4), each kind in its own process, and
`readiness.json` rewritten whole as each kind ends, so what finished can be read while the rest run. A kind
whose process crashes is recorded `crashed` and the others go on. The wide run (every request up to
`--limit`) stays the default.

Bring the checkout to main first if the gate below says it is behind: the sweep replays the code the
checkout holds.

**Whose code the job children run** (`code_roots`, `code_from`, `readiness_code.py`). The workspace's jobs venv installs `jobs`, `records_contract` and `operator_connector_sdk` editable from the main checkout, and a job's step runs in a child Python that does not take the sweep's own path. So a sweep run from a clone of a PR branch would exercise main's job code. At the start the sweep asks that interpreter, as the runner's child and as an isolated (`-I`) child, and as the litigation lane's plain `-m jobs` child (the caller's own environment), where each package is imported from and records it in `code_roots`. Each location is placed by its own git top-level, never by being under a folder: a worktree nested in the checkout (`.claude/worktrees/X`) is another checkout. Any one of another checkout marks the report `code_from: other_checkout`, prints a `READINESS CODE_FROM=OTHER_CHECKOUT` line, and the sweep cannot pass (a failed probe, or a place git cannot say, is `unknown` and cannot pass either): run it with a venv installed from the branch's own checkout.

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
   - `seat_ledger`: every other job the seat ran, from its lanes' ledgers in the audit db (`ledger_jobs`:
     each lane's `<lane>_jobs` table as its broker ledger names it; job id, state, class and whether it
     revises, nothing else). The seat wipes a job's queue file and job dir once it is delivered; the ledger
     is its lasting record, so a kind the seat ran by its own route, with no home here, is found all the same.
     A `held` or `failed` row counts as hand work. The first line says whether the ledgers were read
     (`seat_ledger=read`) and how many jobs of each kind they hold (`ledger_jobs=`).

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
   - a seat job (`workspace_home`, `seat_envelope`, `seat_ledger`) through the dry sitting (`seat_job --dry`,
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
     A delivered home keeps none of these (`seat_home.keep_as_delivered` removes `inputs/`): a cleaned
     document, demand or records home is laid out again through its seat job (`relaid`, below). A home that
     kept no base is given the firm's library as it is today, read by the seat's own `library` read, as a
     real sitting lays it out (`library=today` in its row; `saved` when the home kept one). A home without
     what its kind's first step reads, and no seat job to lay it out again, ends `missing_input:<what>`; the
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
rebuilt in the broker's own queue shape (`readiness_rebuild.py`) from the job's ledger row on the seat
(`drafting_record`, `ledger_row`, read only) and the request's words: those its own saved runner job holds
(never another job's in the same state), else, for a document job, the seat's whole copy in its request index
(`request_text`, by the request's reference), else the broker's copy on its row (`request_words`). That copy
is cut at 4000 characters: cut, with no whole copy behind it, the job ends `request_words_truncated`, never
replayed shortened. The words stay in the replay's memory, never
in a log line or the report. A revision's block is rebuilt as the broker's route builds it for one filed draft
(`drafting_route.one_draft_block`): the job it revises (`revise_of` on its submitted audit row), that job's
folder, and its filed files paired with their read-back by id (`revise_parts`, `drafting_ledger.pair_proven`).
A revision the route would not build that way is named: `revise_prior_not_delivered`, `revise_files_unproven`,
`revise_not_one_draft`. A set revision (a discovery response or a propounded set, whose block spans every document
the thread's deliveries filed) is rebuilt by the broker's own `drafting_route.route`, run on the workspace over what
it read when the revision was submitted (`revise_snapshot`, read only: the matter's drafting rows and delivery
proofs written before the revision's submitted audit row, each request's conversation id from the seat's request
index, and the seat's lane files), laid into an in-memory ledger and read by the broker's own ledger reads, with the
job it revises. Its refusal is the rebuild's (`revise_refused:<code>`), and a request the index holds no thread for
is the route's own "could not tell". Each prior job is taken as it stood at the revision's submit (its last state audit row before it; a delivery the one that row recorded), so a job delivered only later is not delivered there. The lane files and the threads have no history: they are read as they stand now, and the row says so (`as_of`: `lanes_as_of: now`, `threads_as_of: now`). The
row says how its envelope was found (`envelope`: `from_record`, `kept_copy`, or the code). A runner-only
document, demand or records run whose folders were cleaned is laid out again the same way, through the seat job
of its request (`relaid`), on its own saved answers; a demand's dry inputs read takes the matter from the
ledger row when its envelope was wiped. A records or demand ledger row is rebuilt the same way, by its lane's own builder, its words read from the seat's request index by the row's request reference or message id. A chronology whose records were cleaned is laid out again by its own lay-out code (`relaid: through_seat_pull`): the matter's id from its own ledger row, the matter pulled into the replay's scratch on the workspace, the records laid out there; nothing new leaves the workspace, and an update stays `missing_input:records`. A chronology, litigation or negotiation ledger row is not rebuilt: its
ledger keeps neither the request's words nor what its first step reads (a chronology's clients), so it ends
`envelope_not_rebuilt:<lane>`, counted, never guessed. The seat-side dry reads take effect once the seat runs
a release that has them.

- `crashed`: an exception escaped, or a step failed with one: its class and where it was raised
  (`<file>:<line> <function>`, or `step:<id>` for a step), never its message. Counted in `crashes=`.
- `reached_saved_cursor`: a saved run that was not over got back to its cursor (above).
- `not_replayable`: the seat keeps no envelope of the job (`envelope_not_found`), its lane's ledger row
  cannot become its envelope (`envelope_not_rebuilt:<lane>`, a `revise_*` code), a runner job's home lacks what
  its first step reads (`missing_input:<what>`), or its kind has no runner entry (`no_runner_entry:<kind>`).
- A chronology stopped on its base (`help_base_not_short_form`) carries the facts that say which base failed,
  in `stops=` and its row: `saved:present=<yes|no>,docx=<n>,picks=<yes|no> today:...`, the saved home's base
  and today's library base, each whether it is there, its Word files, and whether the short-form check picks
  one. `saved:present=no` with `today:...picks=yes` was the replay's own gap (now laid from today's library);
  `today:...picks=no` is the firm's library itself failing the check, a defect a real request would hit.
- `hand_work=<included>/<known>`: hand-work requests replayed, of those found.

`verdict` per kind: `refused_at_load` (the runner refuses the kind's declaration, with its code, e.g.
`paid_step_without_model`) or `kind_not_built` first. Otherwise it comes from the replays with saved answers
(`workspace_home`, `runner_only`), else from the seat's envelopes and ledger rows, else from any other replay it made, worst first; a kind whose only replays are SMD's rehearsals reads `rehearsal_only:<worst>`, counted apart from the firm's requests, never `reached_filing` and never a pass: `crashed`, `stopped`,
`not_replayable`, `reached_filing`. With no replay but requests found by any source it is `untested`. With no request found by any source it is `never_requested` when the seat's
ledgers were read and hold no job of that kind, or `no_saved_requests` when they could not be read: the gap is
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
