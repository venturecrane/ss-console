# The workspace's task pickup (its tick and claims)

**What it does.** A task the firm's seat holds for its workspace (a drafting task,
a chronology, a demand, the negotiation watch's slot, a
handed row) is taken by the task program on that client's ops workspace
within about 2 minutes, and one that waited behind another on its matter
within about 2 minutes of that one ending. The runner does the task and the seat files it and
replies as the Operator. Until 2026-12-30 the scripts and the walled user were named
for the drafting program they once started (`ops-finisher-tick`, `ops-finisher-claim`,
`ops-workrunner-run`, `ops-monitor`, `ops-jobs-venv`, `workrunner-agent`,
`finisher-walls`, the user `finisher`). The image keeps each old script name as a link
to the new one, so a command typed either way works; folders, logs, claims and
reason codes keep their names.

On this page "the task program" is that one program, `bin/ops-coordinator-run`. It
is one part of the Document Deliverables System, whose components are in
`operator/document_deliverables/README.md`.

Nothing starts until a kind is switched on for a workspace
(`workrunner.enabled_kinds` in `operator/ops-machine/workspaces.json`, the
handbook's "Client Ops Workspaces" page). Every kind is off by default.

## The parts

| Part                                            | Where it runs                      | What it does                                                                                                                                                                                                                                                                                                                                                                          |
| ----------------------------------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `operator/ops-machine/bin/ops-coordinator-tick` | smd-ops, cron every 2 minutes      | No model. First brings smd-ops's checkout to main's newest (below, "How the tick keeps its checkout current"). Lists the candidates (`finisher/candidates.py`, the seat's ledger read through the runtime-read seam), wakes each workspace that has one, hands each task to `ops-coordinator-take start`, and mails each held claim once. Log: `~/logs/finisher-tick.log` on smd-ops. |
| `finisher/candidates.py`                        | smd-ops                            | A task is a candidate when the seat holds it for the workspace and its kind is in `workrunner.enabled_kinds` (each kind's rule is in the module's docstring), or it is an open handed row of a reason the workspace's `handover.reasons` lists.                                                                                                                                       |
| `bin/ops-coordinator-take`                      | the workspace, as ops              | Claims: disk floor (4096 MB free on `/home/ops`), one claim per task, at most 2 attempts, a running claim older than the wall clock plus its grace is expired. Starts `bin/ops-coordinator-run` under `ops-job`, so the idle stop leaves the Machine up.                                                                                                                              |
| `bin/walled-agent`                              | the workspace, as root, via sudo   | One run of the workspace's agent, walled as the unix user `walled` (below, "The workspace agent runs on the firm's own key").                                                                                                                                                                                                                                                         |
| `bin/walls`                                     | the workspace, as walled, via sudo | Proves that user's walls; `ops-selftest` runs it.                                                                                                                                                                                                                                                                                                                                     |

**The walls.** The agent runs as a separate unix user, `walled` (uid 1001). `/home/ops` is
0700, so it cannot read the Captain's Claude login, the seat token or anything
else there. `fly` and `gh` are 0750 root:ops, so it cannot run them. Its sudo
rule (`finisher/sudoers`) gives it nothing. Its task dir, `/home/walled/jobs`,
is a bind mount of `/home/ops/finisher-jobs`, so the matter text it reads stays
on the encrypted volume. `ops-selftest` proves each wall as that user (its
`finisher:` lines, from `bin/walls`). There is no `/home/finisher`, and the agent's
settings refuse a write to its config folders under both spellings.

## Switch a kind on (or off)

1. Rehearse the kind at $0 on saved inputs, then run the workspace's self-test
   and read its `finisher:` and `workrunner-agent:` lines (all PASS):
   `fly ssh console -a ops-<slug> -u ops -C /opt/ops/bin/ops-selftest`.
2. In a reviewed PR, add the kind to that workspace's `workrunner.enabled_kinds`
   in `operator/ops-machine/workspaces.json`, and revoke the seat's proof
   for it with `taken_by: workrunner`, so the seat holds the task for the workspace.
3. After it merges, the next tick reads it (within two minutes): each tick
   first brings smd-ops's checkout to main's newest. Off is the same edit with
   the kind removed.

### How the tick keeps its checkout current

The tick reads `workspaces.json` and runs `candidates.py` from smd-ops's
`~/dev/ss-console`. Before it reads either, it fetches origin's main (bounded:
2 minutes) and moves that checkout to it, with the same helper the task program
moves a workspace's checkout with (`bin/ops-checkout-lib.sh`). It moves the
checkout only when nothing in it can be lost: on main, or on a detached HEAD
that main already holds (the state `ops-triage` leaves it in every hour), with
no tracked file changed and no commit of its own. A checkout it moved is one
line in `~/logs/finisher-tick.log`, `checkout <old> -> <new>`.

The tick never stops for its checkout. A fetch that fails, a person's changes,
a branch, or a commit of its own leaves the checkout as it is, and the tick
runs on it, with one line naming why:

| Line                                                                   | What to do                                                                                                                                                                                                          |
| ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `fetch failed, running on <commit>`                                    | A fetch failed, and one worked within the last day. Nothing; the next tick tries again.                                                                                                                             |
| `checkout not moved (fetch failed, and no fetch has worked for a day)` | GitHub has not been reachable from smd-ops for a day, so a merged kind change has not arrived. As ops on smd-ops: `git -C ~/dev/ss-console fetch origin main` and fix what it prints (the network, the credential). |
| `checkout not moved (checkout has changes to tracked files)`           | Someone changed a file in that checkout. `git -C ~/dev/ss-console status`; put the change on a branch or discard it. The next tick moves it.                                                                        |
| `checkout not moved (checkout is on <branch>, not main)`               | The checkout was left on a branch. `git -C ~/dev/ss-console switch --detach origin/main` once the branch's work is safe elsewhere.                                                                                  |
| `checkout not moved (... has commits origin/main does not)`            | The checkout holds a commit main never had. Put it on a branch and push it if it is wanted, then `git -C ~/dev/ss-console switch --detach origin/main`.                                                             |

## The workspace's medical chronology

The same tick and claims also start the task program (`bin/ops-coordinator-run`)
on a request still waiting on the seat, for the kinds in a workspace's
`workrunner.enabled_kinds` (the handbook's "Client Ops Workspaces" page). Two
of those kinds are the medical chronology: `medical_chronology` (a new one) and
`revise_medical_chronology` (new records added to a delivered one). No
workspace lists either yet.

- **Which requests.** `candidates.py` reads the chronology's own seat rows
  (`MEDCHRON_JOB_*`). A chronology is offered when its newest row is the seat
  runner's same-state SUBMITTED note `lane_unproven: medical-chronology-maintainer`
  (new) or `lane_unproven: medical-chronology-maintainer.update_delivered`
  (update), written because that kind's proof is revoked on the seat, or a
  RUNNING row whose reason starts `workrunner` (the workspace already has it,
  an open take). Never a redo (`redo_of` on its first row), never a task the
  seat's own route is running, holding or has ended. A waiting request is read
  from the last 8 days; an open take is found at any age: the seat's chronology
  ledger (the `medchron_jobs` read) lists it, the audit read then starts at its
  submission, and its kind comes from the take row,
  `workrunner: taken by the firm's workspace (<kind key>)`.
- **One at a time.** A kind in one of the claim's one-at-a-time groups
  (`ONE_AT_A_TIME` in `ops-coordinator-take`, the one place a group is written;
  among them `chronology`, the two chronology kinds, and `negotiation`, the
  negotiation watch's slot, whose claim covers only its taking) runs one claim at a time per workspace: for a
  second, `ops-coordinator-take start` answers `WAIT <task> <group> <other task>`
  (for a chronology, `WAIT <task> chronology <other task>`) while another of its
  group has a live
  claim on that workspace: running, continuing or retrying. One asked
  of the firm or waiting on SMD does not count, since those waits can last
  days. A kind in no group (the document kinds) is not counted.
- **Continue.** A run that stops at a safe point (40 minutes before its wall, or
  on a usage limit) ends `WORKRUNNER_END <task> continue:<progress marker>`;
  the claim is released as `continue` with no attempt counted and nothing
  mailed, and the next tick starts the same attempt again. The same marker
  three times running, over at least 30 minutes since it was first reported,
  ends it held `workrunner_no_progress`; a shorter run of the same marker (a
  seat restart of a few minutes, with the tick every 2 minutes) goes on.
- **An abandoned claim.** A task-program claim between runs (`continue` or
  `retry`) whose task the seat no longer offers (stopped, delivered by hand,
  its take ended) ends held `workrunner_claim_stale`, mailed once, and frees
  the workspace's one chronology place, on a tick that has read the seat and
  does not offer it (`ops-coordinator-take orphans <offered tasks>`). That, and
  its kind being switched off for the workspace (next), are the
  only ways such a claim ends without being started: never for its age, and
  never on a `SKIP` (disk floor) or `WAIT` answer, so a seat the tick cannot
  read or a full disk only delays it. A running claim is never ended this way.
- **A claim of a kind no longer run.** Before the tick starts anything on a
  workspace it runs `ops-coordinator-take kinds <enabled kinds>` there, the kinds
  read from `workrunner.enabled_kinds`. A claim of any other kind that has not
  ended (continuing, retrying, waiting on SMD or a usage limit, asked of the
  firm, or running when a restart or its wall has ended its run) ends held
  `workrunner_kind_removed` and is mailed once. Nothing would ever start it
  again, and until 2026-12-27 one left running or waiting on a usage limit held
  back every new request of its group. A handed request is never ended this way, and
  a run still alive is left to end first.
- **A usage limit.** A run stopped by the Claude accounts' usage limit ends
  `WORKRUNNER_END <task> waiting_usage:<marker>`. The claim waits with no attempt
  counted and is offered again after 30 minutes. It never counts toward
  `workrunner_no_progress`, it is not emailed at first, and only when the same
  marker has waited 3 hours is one email sent,
  `[SMD Ops] Finisher waiting on SMD: <workspace> <kind> <ref> usage limit`.
- **A restart.** The claim records the Machine's boot id. A running chronology
  claim from an earlier boot whose task has no `filed.json` or `delivered.json`
  in `~/workrunner/<task>/` is started again at once, same attempt, and never
  ended `workrunner_claim_stale`. With a filing begun, it expires as before
  and is mailed "do not finish by hand".

## The workspace agent runs on the firm's own key

Since 2026-12-11 the workspace's agent runs on the firm's own metered Anthropic
key and never on SMD's Claude subscription (the Captain, 2026-12-11: "yes, move
the workspace to API billing", reversing 2026-12-07 for client workspaces;
Anthropic's consumer terms allow automated use of a subscription only through
an API key). A Machine is a client workspace when `/home/ops/.ops-secrets`
holds `ANTHROPIC_API_KEY` (the entrypoint writes it from the workspace's
`OPS_TOOL_ANTHROPIC_API_KEY`); the claude shim and the wrapper decide the same
way, from that file, never from a name.

- `sudo -n /opt/ops/bin/walled-agent --accounts` answers
  `CLIENT_KEY ... usage: workrunner-agent <inputs_dir> <out_dir> <budget_usd>
<timeout_s>` (exit 2). The runner reads that as the metered wrapper: it
  reserves from the task's cost cap, passes the run's own spending bound as a
  dollar budget (at most $50 a run, `WALLED_MAX_USD`), and counts the run's
  reported cost (`total_cost_usd` in the agent's JSON result) against the
  task's cap and the month's allowance; the seat is told those cents as for any
  metered run. One line in the run's log says so: "workrunner-agent: the
  metered wrapper: the agent runs on the firm's own key ...".
- The wrapper, as root, reads the key from `/home/ops/.ops-secrets` (ops's own
  regular file, opened without following a link) and gives it to the agent as
  `ANTHROPIC_API_KEY` in its environment only, with no
  `CLAUDE_CODE_OAUTH_TOKEN`, in a config dir of the run's own that holds no
  login, under `claude -p --max-budget-usd <budget>`. Print mode uses an
  environment key whenever one is set (Claude Code 2.1.301). An account letter
  is refused (`CLIENT_KEY_ONLY`, exit 2).
- Each run names its model (2026-12-11, the drafting cost build): the runner
  passes it as the wrapper's optional fifth argument, which becomes
  `claude --model <name>` (a name or alias only; anything else is refused). A
  wrapper says it takes the argument by answering `--takes-model` with
  `TAKES_MODEL`; the runner's code comes from main's checkout and the wrapper
  from the image, so a wrapper that does not answer is given no model and its
  run is on the program's own choice, as before. The model of each drafting
  run is one table: `operator/packs/law_ca/documents/models.py`.
- The scan below catches the key as it catches a token (`sk-ant-`).
- The canary's last line must run on the key (`apiKeySource`
  `ANTHROPIC_API_KEY`), under a $0.50 cap, and its pass mark is keyed to the
  credential too, so a pass on the subscription never counts for the key.
  `ops-selftest` shows `PASS workrunner-agent: the agent runs on the client's
key, no subscription token`.

A client workspace (`/etc/smd-ops-workspace` present) with no key in
`~/.ops-secrets` fails closed: the wrapper answers every call `NO_CLIENT_KEY`
(exit 5), its canary fails and no pass counts, and the task waits
`needs_smd:workrunner_no_client_key`. Neither the agent nor hand work ever runs on the subscription, whatever
tokens the Machine holds. Set `OPS_TOOL_ANTHROPIC_API_KEY` on the workspace app
and restart.

### On a Machine with no client key: the subscription

The rest of this section is how the wall runs where there is no client key
(and how client workspaces ran from 2026-12-07 to 2026-12-11). `bin/ops-coordinator-run` takes `ANTHROPIC_API_KEY` out of its own
environment before anything starts, and sudo hands `bin/walled-agent`
nothing from ops's environment. The wrapper, as root, reads one account's token
(`CLAUDE_OAUTH_TOKEN_<letter>`) from `/home/ops/.claude-oauth`, the file the
entrypoint writes for the claude shim, and gives the agent that token alone.
That walled user never reads the file or any other account's token. The
token goes in the agent's environment only, never on a command line (the
agent is started as `walled` directly), and only a token made of letters,
digits, `-` and `_` is taken.

The agent and the programs it starts can read their own environment, the token
included. So before anything leaves the task dir, the wrapper scans every file
the run left and the run's result for that token and for anything shaped like
an Anthropic key (`sk-ant-`). On a match nothing is copied back, the result is
not kept, and the task is held for SMD: the claim ends held
`workrunner_help_credential_in_output`, mailed to team@. Nothing of that run
reaches the firm. Look at the run's log; the files never left the task dir,
which was removed.

An account whose token is refused (expired, revoked, mistyped) is passed over
without being marked used up; with none working the task waits
`needs_smd:workrunner_no_subscription`.

Which account: the runner asks the wrapper which accounts it holds a token for
(`sudo -n /opt/ops/bin/walled-agent --accounts`, names only, in the
Machine's order), and picks and marks them with `ops-claude-accounts`, as the
shim and its watcher do. A run that meets its account's usage limit marks that
account used up and goes on the next one; with every one used up the task waits
`waiting_usage` (above). The stored `/login` is not used by the wall.

What bounds a run: its wall clock, its turn cap and the account's usage limit.
Not dollars: a run on the subscription settles at 0 against the task's cost cap
and the month allowance, and what it reports it would have cost is kept on the
run as `subscription_notional_micros`, information only, in the workspace's
own runner record; it is never sent to the seat. The seat is told metered cost
only (0 for these runs), so the firm's month budget is untouched, and a
delivered chronology's pages debit the cycle at any cents: the seat's delivery
program marks each new delivery `pages_debit` (ADR 0087, amended 2026-12-07; rows
recorded before count as they always did).

With no account to run on (no token in `/home/ops/.claude-oauth`), nothing is
started and the task waits `needs_smd:workrunner_no_subscription`. It never runs
on the firm's key instead.

A workspace whose image is older than its checkout (the image is released after
the change merges) still has the metered wrapper. The runner asks the installed
wrapper first: the old one answers `--accounts` with its usage line, and the task
runs exactly as before, on the firm's key and metered, with one line in the
run's log (`~/logs/workrunner-<task>-a<n>.log`): "workrunner-agent: this
workspace's image has the metered wrapper". So no request waits on the release.
Once the image is released, the subscription is the only path.

**The release gate.** No task-program task runs on an image until the walled
agent's canary has passed on it. `bin/ops-coordinator-run` asks
`walled-agent --canary-passed` before every task; not passed, it runs
`walled-agent --canary` once (its lines go to the run's log) and asks
again. Still not passed, the task waits `needs_smd:workrunner_canary_failed`,
mailed once, and the next offer tries again. The canary's last line is one
real run of the agent with a task's own command line and environment, on a
scratch task dir: it must run `/opt/ops/walled/offline python3` with
python-docx and answer `WR_OK`, on the subscription (`apiKeySource` none).
Every line passing writes a root-owned mark keyed to this image's agent,
wrapper, settings and runner (`/var/lib/smd-walled/workrunner-canary.json`),
so a new image starts unproven. A checkout whose worker is older than this
wrapper waits `needs_smd:workrunner_checkout_stuck`.

How to tell a client workspace is on the firm's key, as ops on it:
`sudo -n /opt/ops/bin/walled-agent --accounts` prints `CLIENT_KEY ...`
(exit 2); and `ops-selftest` shows `PASS workrunner-agent: the agent runs on the
client's key, no subscription token`.

**Release order: the seat before the workspaces.** The seat half (the image, for the chronology ledger's page debit in `operator/workspace_broker/medchron_ledger.py`, and the `jobs` bundle, for `deliver_by_smd`) is released to a firm's seat BEFORE that firm's workspace gets the image with the subscription wrapper (`bin/ops-workspace update <slug>`). A workspace on the subscription delivers a chronology at 0 cents; an older seat refuses that record after the chronology is filed on the matter, so the firm gets no reply and the delivery goes unrecorded. Check the seat first: it reports the release that carries the change (`fleet status`), and only then update the workspace. On the seat, the image (which adds the `pages_debit` column) lands no later than the `tasks` bundle: a delivery recorded by the new bundle on an older image loses its flag and counts by its cents only.

**Rollback.** Never revert the ledger and console half (`_DEBITS_SQL` in `medchron_ledger.py`, `monthTotals` in `src/lib/admin/medchron-tasks-read.ts`, and the delivery program's `pages_debit`) on its own: that drops the pages of every new 0-cent delivery from the firm's debit and lets later deliveries escape the overage check. To roll back, revert the workspace half (`workrunner-agent`, `worker_cli.py`, `accounts.py`), or put the workspaces back on an image with the metered wrapper; the seat half stays.

A run on the metered wrapper in the window keeps the old rule: the chronology's
delivery record says `metered: true`, and the seat refuses it if it read pages
at 0 cents (its cost went unreported). A run on the subscription says
`metered: false` and is recorded at 0 cents.

## The workspace's negotiation watch

One more kind, `negotiation_offers`, is the negotiation watch's weekday slot.
On for ashton-price since 2026-12-12 (the Captain's order to remove the old route), its seat route
revoked for the task program in `lane-proofs.yaml`.

- **Which slots.** `candidates.py` reads the kind's own seat rows
  (`NEGOTIATION_JOB_*`) the same way as the chronology's: a slot whose
  submission row was read and that carries the waiting-for-proof note
  `lane_unproven: negotiation-watch`, or that the workspace already holds.
- **A slot.** Two readers, each alone, get every matter that has a new
  document, one matter a call: the new documents, its other offer papers of the last 60 days, the emails
  saved within an hour of a new one (one may be what sent it)
  and its tabs as they stand. Before them, one call looks at the slot's other new emails (60 at most) and says
  which move money between the two sides; the seat keeps those (`moves.json`) and gives them to the readers in the
  next slot, as it does one asked about three times with no answer. The look is paid from what the readers leave. A
  workspace that cannot make direct model calls looks at none, and they wait. Each returns the finished list of the matter's
  offers, demands and acceptances, quoting the words; the kind stages the lists,
  and the seat's writer (`enter_by_workspace`) holds every entry to the papers,
  needs both readers to give the identical entry (`tasks/negotiation/votes.py`,
  where the number of readers and votes is set) and at least one new document
  among its papers, enters it and emails the firm.
  The firm's own figure also needs its sending shown: by its email, one quoted
  inside another email included, by a delivery line, or by the other side's
  message that answers it. A quoted copy or an answer enters it only when nothing
  else of the firm's for that plaintiff has its amount or its day; otherwise SMD
  hears. One only mentioned is never entered: SMD hears once per matter, side and
  amount.
  The seat's plan names the instructions the readers must answer (`asks`) and how
  many it wants (`readers`). A workspace on another release than the seat reads
  nothing and ends the slot failed; a seat given lists that answered other
  instructions enters and emails nothing, keeps the documents new, and SMD hears
  once per document. Either order of updating is safe; update both within one
  quiet stretch, the workspace first.
- **The slot's spend limit.** Before anything is paid the reads are estimated
  (`packs/law_ca/negotiation/batches.py`). Over the limit, earlier files are left
  out first, then whole matters wait for the next slot (`later`, SMD told once a
  document). Only when not one matter fits does the slot stop `over_cap`.
- **A matter whose reads failed.** Its documents are sent back failed
  (`read_failed`, or `read_unusable` when the answers were no lists), stay new
  and are tried in the next slots, three tries in all; then the firm and SMD are
  told. The other matters of the slot are entered. Only when the model answered
  for not one matter does the slot end `work_failed`, with no try counted.
- **An event it could not enter.** The run that finds one, or whose row the
  client's system refuses, carries `review_held` with the count and the matter
  numbers, and the hourly triage lists it ("with 1 event left off; matter ...",
  `bin/lib/work_health_proof.py`), once per event however often its document is
  read again. It stays listed until the task is closed in
  `work-health-closed.yaml` or ages out. The hold itself is in the kind's
  `held.json`. Documents about another matter count once per matter and run.
- **A paper it could not read in full.** A new paper with a page or attachment
  that has no readable text, or that no try could read, is counted apart in that
  same line ("; 1 paper could not be read in full"), unless a row was entered from
  it. The run's ending line (`not_read=`) counts every such paper of the slot's
  plan, each matter's earlier ones included.
- **Who runs it.** The slot is a Routine: the seat queues it, and the seat
  replies if anyone is owed a reply; none is sent from the workspace. The workspace's settings
  name the kind (`workspaces.json`, the entry of `eight.ready_made` with
  `routine`), so `ops-coordinator-run` starts nothing itself: it takes the slot
  for the Document Deliverables System (`document_deliverables.plumbing.take --routine`), leaves
  `~/inbox/monitor-<stamp>-<task_id>.md` and ends its claim `done to_monitor`.
  The next `bin/ops-supervisor` look (every 5 minutes) starts a Coordinator, which
  starts the watch's program (`document_deliverables.support.seat_job`), waits for it and
  asks the seat how the slot stands (`seat_negotiation state`). There is no
  Lead, Worker or Checker. A kind with no such entry runs under its claim, as
  the chronology and drafting kinds above do.
- **How it ends.** The slot is over when the seat says `delivered` or `failed`,
  and its record then says `closed:routine_done`. A failed slot is not made again: the
  next one reads the same documents. If the program stops with the seat's row
  still open, the Supervisor has it started again; after three starts SMD is
  told once (`routine_unfinished`) and the record is closed.
- **An offer entered on the wrong matter.** SMD takes it back, one row at a time, as root on the seat:
  `fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.negotiation.take_back row --matter <matter id> --plaintiff <N> --row <1-10> --by <you> --dry-run"`.
  It prints the values that would go, the note, and the summary now and after.
  Read them first: a person's words added to the note or the summary can look
  like the Operator's own, and no check tells them apart, so if any of it is
  a person's, do not confirm. A row that holds our figure and an offer under a
  note naming only ours may be the Operator's (it paired them until 2026-12-29)
  or have an offer a person typed: confirm only when the offer is in the letter
  the note names, or in one saved with it. The same command with `--confirm <digest>` in
  place of `--dry-run` clears the row, reads it back and corrects the summary.
  It refuses a row whose note does not have the Operator's form, anything that
  changed since the dry run, and any take-back while a run is still entering
  offers. No row moves up. What the row and the summary held is kept in the
  kind of work's `taken-back.json`. Neither the same paper nor a new one stating the same amount and
  date for that plaintiff enters it again; SMD hears once when a new one does.
- **A row added by hand.** The summary does not follow by itself: run the same
  command with `summary` in place of `row` and its `--row`. It writes over
  the Operator's own summary only, never one that does not open with the
  Operator's sentence, and asks the same question first.
- **When the next slot comes first.** SMD gets one item of kind
  `negotiation_run_stuck` per such run, paged once, and the firm is told
  nothing. It says one of two things. A run still queued or running was ended
  failed and the next one runs: only its cause is left to find, on the
  workspace. A run that had begun entering its offers never gives way: the next
  slot is refused, and within seconds the seat's own negotiation program finishes
  that run from its saved plan, its entries and its emails once, then submits
  the slot again (`tasks/negotiation_work_kind.py` `_finish`). If the client's system
  is still down, the run stays as it was, no later run starts, and the seat
  tries once more at each later slot. A person is needed only when it is still
  entering after the next slot: find why the seat cannot write to the client's
  system. Close the item in `operator/contracts/work-health-closed.yaml`.
- **When direct model calls are unavailable.** The watch's reads would then run
  as walled agents, so the program first asks whether the walled agent's canary
  has passed on this image. If not, it starts none and the slot ends failed,
  `workrunner_canary_not_passed`; the next slot tries again.
- **What the health check shows.** The seat lists a slot running past the
  kind's limit (`operator/contracts/work-health.yaml`), and the workspace lists
  a record that has not moved for two hours or was given to SMD. A slot both
  list is one line, the workspace's.
- **How a plan read fails.** The slot's seat row ends failed; it is never given
  back to wait, because a waiting slot refuses every later one ("already
  underway"). The program's log, `~/workrunner/<task_id>/ready/<run>.out`, holds
  its ending: `next_slot:plan_timeout_expired` for a read that only timed out,
  or `could_not_plan_refused:<code>` (the shared `bad_by`, `no_lane`, `no_job`,
  `not_waiting`, `no_envelope`; the read of that kind's own, such as `no_firm_domain`
  or `seed_unusable`; `error_broker`, `error_os` or `error_value` for an error
  no read raises on purpose; `unlabelled` for a refusal raised without a code
  or a code outside the one registry, `records_contract/plan_refusals.py`,
  which is ours to fix).
- **The hold-and-check.** Run
  `python -m document_deliverables.support.seat_job --dry --negotiation --held --seat-app hermes-<slug> --repo <checkout> --out <dir>`.
  It first reads the held set as ids alone (`plan_by_workspace --held
--ids-only`: each held file, its matter and its counters, nothing fetched
  from Smokeball), then runs the real slot's code over the held documents in
  slots of whole matters (at most the seat's twenty, a larger matter alone),
  each slot planning only its own documents, the seat's writer deciding in its
  own dry run, writing nothing. `<out>/outcomes.json` holds every slot's
  decided outcomes and `<out>/slots.json` each slot's files and ending, for the
  scorer to compare with the answer key and the other runs. The held set is
  never read whole: one call that fetched and read every held document ran past
  the workspace's 900-second seat call three times (2026-12-13). It needs a seat
  release that carries `--ids-only`; an older seat refuses it and the sitting
  says so.
- **The capped rehearsal.** Run
  `python -m document_deliverables.support.seat_job --dry --negotiation --files <id,id,...> --seat-app hermes-<slug> --repo <checkout> --out <dir>`
  (at most twenty file ids). It needs no held set and no task home: the seat
  plans exactly those documents, and the kind runs on them through the real
  slot, on the stub worker by default (no paid call), the seat's writer
  deciding in its dry run. Use it to exercise the kind's own steps at $0 on
  documents you name.
- **Saved answers through the seat's own code.** From `operator`, with the tasks
  runner importable (`PYTHONPATH=.:runners/tasks:connectors/_sdk:connectors/smokeball:connectors/_contract`),
  `python -m document_deliverables.support.negotiation_check <folder> --keys <keys.json> [--text]`
  holds saved readers' answers to the papers and tabs they were given and prints
  what the seat would enter, ask SMD and email, and the count right, missed and
  wrong against the keys. It calls no model and no seat and writes nothing. The
  file shapes, the keys file's with an example, are in the module's docstring.
- **Seat commands are bounded on the seat.** Every root command the workspace
  sends under a wait runs under the Machine's own `timeout`, stopped a tenth
  of the wait (at most 30 seconds) before the wait ends
  (`runners/tasks/tasks/seat_bound.py`, the one rule; `seat-probe.sh` applies
  the `SMD_SEAT_TIMEOUT` its caller names, and the shell callers use
  `bin/lib/fly-transport.sh seat_bound_words`), so a read the workspace gives
  up on is stopped on the seat too and never left running there. A probe run
  by hand, with no wait, is unbounded.

## The requests the seat hands to the workspace

A request the seat has no recipe for can be handed to the firm's workspace by itself.
The seat opens a handed row
(`workspace_broker/handover.py`) only for a stop on its allow-list whose reason the seat lists in
`handover_reasons` in its `lane-proofs.yaml`. The tick offers each open row whose reason the workspace lists
in `handover.reasons` in `operator/ops-machine/workspaces.json`, and none while the workspace runner is held
(`workrunner.enabled_kinds` empty); the two lists must agree
(`finisher/tests/test_workrunner_kinds_built.py`).

- A task the workspace ran that ends held on a content failure of its kind is handed to it by one rule
  (reason `job_stopped`, 2026-12-14, `document_deliverables/support/handover_stops.py`), which fails closed. The ending
  is parsed by its structure and its code read against the runner's own tables
  (`document_deliverables/runs/core/states.py`). Who finishes a stop is declared where the stop is defined: every
  `[stops.<code>]` in every `kind.toml` carries `owner = "workspace"` (a content or work failure of the kind)
  or `owner = "smd"` (a safeguard, an ask only SMD decides, a question for the firm, machinery), and one
  function reads it on both sides (`workspace_broker/stop_owners.py`, held to the kinds' files by
  `document_deliverables/support/tests/test_stop_owners.py`). Only a `help_<stop>` declared `workspace`, with nothing filed, is
  offered. A cost or allowance ending, an approval ending, a person's stop, a firm question, a row-state repair
  (`could_not_end:`, `could_not_release:`), machinery, any filing, upload or delivery stage (filing outcome
  unknown counts as filed), a seat reason no kind declares (`held_for_smd`, `held_for_smd_discarded`) and any
  code it cannot place stay SMD's. Adding a stop to a kind means choosing its owner and updating
  `stop_owners.py` (the test prints the tables). The seat judges the stop once more with the same function
  (`workspace_broker/handover.py` `hands_over`), finds the request by the task's id
  in its kind's ledger, and opens the row; the claim ends `done handed_over:<code>`, never mailed. Anything
  else, and a row that could not open, ends held and is mailed as before. A negotiation watch and a note are
  never handed to it. One request is handed once (a second held task finds its row open; one whose row
  already ended is SMD's). A seat-run drafting, chronology or demand task that ends held takes the seat's half
  of the rule.
- Nothing sits unseen: the hourly triage lists a row the workspace has not started an hour after it opened as
  a MISS (`handover_not_started`), and a hand-work task left in `~/inbox` two hours untaken, or taken and
  eight hours with no outbox file, as a MISS (`hand_work_waiting`, `bin/lib/work_health_workspace_tasks.py`).
- An email the Operator's turn hands over with `hand_over_email` is one row, `email_handed` (reason
  `could_not_reply`), whatever a task or SMD already has of it. Its note ends with a line `SMD answers: <item>` for
  each part SMD has; the lead leaves that part alone.
- A request with no reply at 30 minutes, and no task or SMD item its finished turn left it to (reason `no_reply`), is handed to the workspace by the gateway's
  request-card ticker (`shared/request_cards.py`) instead of sending SMD the NO REPLY alarm; the alarm goes
  out only when the row could not open. A reply the seat sends late, after the row opened, refuses the
  workspace's answer at send, so the firm never gets two.

- The row carries its request email's Graph id and its thread's conversation id (ids only), filled by the
  seat's sweep from the Operator's mailbox (`workspace_broker/handover_mail.py`). The workspace reads the
  request and the thread by those ids, up to its claim, into the task's home only. A later email in the
  same thread that has a row of its own, before the claim or after it, is never closed by this row's
  delivery: its row waits until the one ahead has ended, is then offered, and the Document Deliverables System reads the reply
  before it and ends it by its own delivery, or as already answered, naming the reply that answered it. A row
  whose thread is not resolved yet is not offered.
- The claim's kind is `as_asked`, the general kind (`operator/packs/general/kinds/as_asked`), carried by
  `document_deliverables/support/handover_job.py` under the kind's own wall (`[limits] wall_s`, one hour). It waits
  while another live handed request is on the same matter or thread (the candidate line's keys, hashes of the
  row's matter number and conversation id), while any recipe document task is live (its claim knows no
  matter, so both could file on one), and while any claim of the `documents` group of `ops-coordinator-take`
  waits on a usage limit. Handed requests on different matters run side by side; one whose matter is not settled
  yet waits on no other handed request by matter, and its finish files once, read back. A tick that passes no keys
  at all (one from before 2026-12-15) holds it on any live claim of the group, as before.
- The claim runs no model. Every row, whatever its reason, is taken for the Document Deliverables System
  (`operator/document_deliverables/plumbing/take.py` writes its matter, its cost limit, its conversation and the mark that it was
  taken here), ending `done to_monitor` (below, "A firm's request, done by the Document Deliverables System"). One
  already delivered ends `done already_delivered`.
- Delivered: the seat records it and the broker sends the Operator's one reply in code
  (`job_note_send`, kind `handover_job`). Nothing for SMD to do.
- Any other ending (a usage limit, the seat unreachable) waits for the next offer; the seat's own deadline
  (three hours from opening) ends the row and pages if it never finishes.

The $0 scorer of kept cases (`handover_score`) was removed on 2026-12-21 with the walled route it
scored. Cases are still kept by `ops-case-save` as `<kind>/<task>/miss.json`, each with its document class in
`miss.json`'s `kind` (`document_deliverables/support/case_class.py`); a case laid by hand is made with
`ops-case-save lay <kind> <case> --class <class>`.

### Finishing a request by hand: the staged result, and its finish

Since 2026-12-24 no request the Document Deliverables System makes comes through this section: it saves and replies
through its own code (below, "A firm's request, done by the Document Deliverables System"). What it gives back is
finished by a person at SMD. First read the task it left (`~/inbox/pending-<stamp>-<row>-person.md`): a document it
marks "already saved or sent" is looked for on the matter before anything is filed.

**A request of one task or several: `hand_finish`** (`document_deliverables/support/hand_finish.py`), the only way for one that
holds several tasks. It checks the person's files with code's check and then saves and replies through the system's own
finish (`operator/document_deliverables/finish.py`), so each document goes on its own task's matter and one reply is sent:

```
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.support.hand_finish read <row> --seat-app hermes-<slug>
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.support.hand_finish save <row> <result.json> --seat-app hermes-<slug>
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.support.hand_finish save <row> --seat-app hermes-<slug>
```

- `read` lays the conversation out and prints each task's id, kind of work and matter. Read the conversation then: an
  email or a task that comes after it stops the save (`new_email_from_the_client`) until `read` is run again.
- `save` takes the Worker's own `result.json` (`operator/document_deliverables/pages/worker.md`), each file with its `task` where there
  are several, its documents in `~/work/<slug>/handover-<row>/`. It prints what the check refused, noted, and had
  nothing to read (`NOT CHECKED`): look at those yourself. Nothing is saved unless it is the very file the check passed.
  It makes the same paid read of the facts as the older command below.
- Where the request asks for a chronology and the result brings none from the measured run, the result is refused
  (`chronology_not_measured`) unless `left` says what was not made. The same bytes twice for one matter are refused
  (`same_document_twice`).
- `save` with no result goes on with a save that was cut short (`save_begun_go_on_without_a_result`,
  `seat_error_...`, `reply_failed`): it sends nothing twice, checks nothing and makes no paid read. A save the system
  itself began was never checked here, and is said to be `NOT CHECKED`. Before anything was saved it refuses
  (`nothing_begun_give_a_result`): give the result again.
- A save that stops for good with part of it saved (`client_changed_a_file_after_part_was_saved`, or
  `seat_error_not_read_back` or `seat_error_folder_not_seen` each time it is run) is answered by the older two commands
  below, whatever the number of tasks: a result of `"form": "answer"` with no `files`, whose `message` says what is on
  the matter and what is not. Look on the matter first. It saves nothing, sends the one reply and closes the request.
- It refuses a request still open here (`still_open_here`), being worked on (`being_worked_on`) or not given back
  (`not_given_back`). The last line is `HAND <row> <code>`; `delivered` is the end, and the waiting task is set aside.
- A document for a task on another matter than the request's is saved only when that task's ready-made run made it, the
  system's own rule. For one made by hand, say in the reply and under `left` that it was not made.
- A file saved over one a request already delivered (a correction) is recorded on that request's delivery with
  `document_deliverables.support.note_by_hand --corrected` ([the note runbook](smd-note.md), "A corrected document"), so the
  matter's next request starts from it.
- More of the file is read with `document_deliverables.tool`, which refuses while an open hand task (`~/inbox/task-*.md`) names the
  request:

```
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.tool <list|fetch|read|library> <row> --seat-app hermes-<slug>
```

**A request of one task, by the older two commands.** The rest of this section. Files for a request that holds several
tasks are refused there before anything is held (`request_holds_tasks_use_hand_finish`). In what follows "the lead" is
that person's own session, and where the text says the lead is resumed or the Supervisor tries again, the person reads
what was printed and runs the command again: no program does it.

The result is staged before anything is filed (`document_deliverables/support/handover_staged.py`):
`handover_from_worker` runs code's check on the lead's result first (`result_check.py`, writing
`~/workrunner/<row id>/check.json`), then holds each filing as a dry sitting holds it and captures the row's
delivery, which sends the Operator's one reply, without calling it. Each held filing is kept on disk as it is
held (`staged/held.json`, under an id stable for that document), so a stage cut short and run again keeps every
filing it held. It leaves `~/workrunner/<row id>/staged/`: `staged.json` (each held file's name, sha256 and
target, the record the delivery would be given, the reply code would send, and the finish command), the held
files in `filed/`, and the finish's manifest. It marks the row staged on the seat (`handover_stage`): the row
stays open and the workspace's, and its deadline moves to 72 hours from the staging
(`handover.STAGED_DEADLINE`), so the 3-hour clock never ends a result that only waits on its finish.

The check's last step, only when nothing else refused and the workspace has `monitor.verify` in workspaces.json, is
the independent read (`document_deliverables/support/result_verify.py`): two readers that did not write the document read
each statement a passed claim or bill covers against the page that claim cites (a page whose only text is the
lead's own reading, or that has none, is shown to both readers as its picture rendered from the fetched file,
never as that reading, and a page whose own text layer does not account for it (a header over a scan) as its
picture beside that layer, `verify_pictures.py`; a finding on it carries `read_from: picture`, and a page no picture
can be made of is read as before with the note `picture_not_shown`; a statement no
claim covers is read nowhere; a bare figure in a table cell is read with its row label and column heading,
`verify_tables.py`). One document's page reads run four at a time (`verify_pool.py`), under the same wall, gate, spend reservation and cache, so a long document's read can finish inside the wait. Before any reading, a dollar amount in a document that no bill, claim or declared sum of the lead's carries, and that comes from no request, base, example or typed field, goes back to the lead to name its page or take it out (`amount_has_no_source`, `verify_carried.py`; never for a chronology). A paragraph that states a fact (a date, a number, a code or an amount) which only a claim that names a person or a provider covers goes back the same way (`fact_cited_by_name_only`). A statement no claim covers that holds an amount or a date is read on every page that prints its figure, and refused only when both readers say every one of them gives it another role; it is read only when the whole record is saved with text and the figure can come from nowhere else (`verify_found.py`). Its codes in `check.json`: `fact_differs_from_page` (both readers find the cited
page gives the fact with another value or in another role; the lead is resumed with it), `facts_not_verified` (`fixable: false`:
no reading could be had; when it is the only finding the stage ends `verify_unavailable`, nothing is held, the lead
is not resumed and the Supervisor tries again next tick). Only a statement two readers found wrong holds a filing. A
read that cannot be had is set aside and the document is filed as it was before the read existed, with a note and
`verify` in `skipped`: `verify_unreached` at once when waiting will not clear the cause (no key the reader can use,
a request the model refuses), otherwise 40 minutes after the first check that could not read (the marker
`~/workrunner/<row id>/verify-waiting`, `verify_wait.py`); `verify_over_cap` when the row's ceiling does not cover
the reading; `verify_control_missed` when a reader passed its planted control twice; `verify_crashed` for a fault
inside the reader itself. To see how often a document was filed unread, count those notes. Verdicts are cached by hash in
`~/workrunner/<row id>/verified.json` (codes and counts only); its spend is reserved as
`worker-runs/verify-<n>.given`, counted as a run beside the lead.

With `monitor.verify` set to `"agent"` in place of `true`, the same step is the checking agent
(`document_deliverables/support/check_agent.py`; the switch is read by `check_questions.py`, `verify_gate.py` dispatches; `true`
is the two readers, unchanged). A checker that did not write the document (`check:facts` in the law pack's
`models.toml`) reads each section of it, about 12,000 characters (a table row whole, each value under its column heading, and each sentence of a cell that holds prose as its own line beside its row, nothing cut, against the lines of its own bill's or claim's page near what the row says; every sentence of the file is asked, the firm's own example or base text included when it states an amount, date, number, code or a name that the letterhead and signature of every one of the firm's examples do not print (with one example, any name), and one that no line asks is noted `checker_unasked` with the counts; a long table is cut by rows so each call holds its pages once, `facts_sections.py`), against the pages the lead's claims and bills cite for it and, for a fact none of whose cited pages prints its value, the one page its own words single out most strongly, within 3% of the check's limit and what the sections and the second-round hold leave (`facts_words.py`, `facts_seeds.py`, named to the checker as found by search), the request thread, the matter's typed fields and the file index, and may ask to open a page or search the
whole matter (`facts_question.py`, `facts_asks.py`). A fact it finds wrong refuses (`fact_differs_from_page`) only
when a single-page read by the other model (`verify:a`) of the whole page agrees and no other page the sentence rests on states it;
the words the page prints are in
`~/workrunner/<row id>/facts-check.txt`, never in `check.json`. A page whose only text is the lead's own reading is
never handed to the checker. The same refusal (the same page, what it turns on and the disputed value, however the sentence is reworded) goes back at most twice, counted only when the staged file or the lead's
ending changed (`check-seen.json`, `check_bound.py`), then files as the note `fact_stands_after_review`, which tells the lead to name
the statement in its reply. A fact no handed page, thread or typed field states goes back once per file per row (`facts_unsupported`, one per paragraph: cite the page that states it or take it out, and check a statement that something did not happen against the thread and the file); on every later check of that file each one, old or new, is the note `facts_unsupported` with its paragraphs and a `say` (the round is spent only by a check that returns its findings). Planted dates and amounts are read after the real sections and their confirming reads, with what room is left
(`facts_plants.py`; a run with none to read records planted 0 and its reason), each with as many rounds as its real
section: the note `checker_catch_rate` (`at: [caught, planted, false_flags, sentences]`) and
`worker-runs/check-rate.jsonl`. A section whose planted error was missed is read once more with another seed; missed
again, the check is `facts_not_verified` when no real refusal stands (a refusal is said alone, and the check after
the lead's fix holds), then `verify_unreached` once the wait has passed, decided on cached answers too so a rerun on the same files gives the same verdict
(`check_tally.py`). A planted value is one the checker's own search finds nowhere. Nothing is held back
from the real reads for a plant; a copy with no room left is unread, never a miss or a hold, and counted as `unread`
in the note.
The checking agent also reads the lead's reply, first and whether or not a file is filed (`check:reply`,
`reply_question.py`): code cuts it into numbered sentences, leaving out only a line that is, word for word, one of
the seat's own act lines in the row's seat note, and a reader that did not write it names each sentence whose point
is that the person should take an action, however it is worded (a question, a request, an instruction, a suggestion
or a recommendation). Each refuses (`reply_asks`), never standing as a note, its words a line of
`facts-check.txt`. Every text read is recorded by its sha256 with the sentences named (`reply-read.json`); a text
recorded as asking is refused by every later check of it, read or not, and once any reply of a row was found
asking only a reply with a clean read of its exact text goes out: one that cannot be read is `reply_not_reread`
(`fixable: false`, SMD's). Each refusal for asking is a send-back of the row, whatever the text; after 2, the next
is `reply_asks_bound` (`fixable: false`): the
monitor takes the row to SMD (`to_smd`, the inbox task listing the asking sentences), nothing filed or sent; at
most 3 reads of the reply, about $0.37 at their most and $0.20 typical. On a row where no reply was found asking, a text never read refuses `reply_not_read`
(`fixable: false`): nothing is staged, the lead is not resumed, and the Supervisor tries again next tick
(`verify_unavailable`). That wait is the facts' own: once the check is set aside (`verify_unreached` after the
40-minute bound, or at once for a cause waiting cannot clear; `verify_crashed`), the row files and sends with the
reply unread, the note `reply_unread` (`was`: the cause) in check.json and the cause in `reply-read.json`. A purse
with no room for the reply is that note at once (`was: spend_cap`), never a wait: undelivered work is the worse
miss. The reply restaged after a new email is read the same way. Not read: an empty message, and an answer that
files nothing on a row with no case set and nothing filed whose last case search found no case (`cases.txt`
empty: asking which case). A
check spends at most the row's side ceiling and the workspace's `monitor.check_max_usd`; every call holds its own most
against that while it runs, and sections past it are the note `checker_partial`. A check that reads none of the
document (a person holds the row, the row closed, a rehearsal, or its sentences made no section to ask), by the
checking agent or by the two readers, is the same note at `[0, sentences]`, with `what` naming the reason and
`verify` skipped, never a silent pass. For a held row, a closed row and a rehearsal its `say` tells the lead that
the check was not run and to end as it otherwise would (READY TO FILE when the work is ready, never NOTHING ASKED for
want of a check): a held row files once the person lets go, its result staged and checked again then; otherwise it asks the lead to check the facts
itself. The one quiet way out is a document with no sentence to ask, counted: the sentences it prints less those
left out by design, unchanged from a revision's base or the firm's own text (`check_exits.py`). The read is asked
once nothing that will refuse is left: a repeated `format_differs` line passes as a note before that choice, never
after it, so the lead's later checks and the check before filing read the facts too. A check that ends ok on a
workspace with the read on, where the read was not asked, or answered nothing and read no section, carries the note
`verify_not_run` with `verify` skipped (`check_refuse.py`). A row worked from fetched files alone (no prepare, no
`read`): before the check, each page a claim or bill cites by file id or name is laid out from `case-files/files/`
(the page's own text layer, `pages/<file id>/<n>.txt`), as `row_tools read` lays a page when no prepare ran, and
marked as laid by the check (`<n>.laid` beside it, its digest, written before the page). The checking agent reads it,
a text layer over a scan as the page's picture, and a quote found on it counts as checked. A quote not found on it
stays `quote_unchecked`, a note, as it was before that page existed (a scan's layer, a word broken at a line and a
quote across two pages all miss there with the quote right). A page the lead's own `row_tools read` laid, or a
reading it saved (`row_tools save`), is unmarked: a quote missed there is refused as `quote_not_on_page`, as always.
A page saved over one the check laid is the lead's own again. The check lays nothing on a prepared row
(`fetched_pages.py`).
Answers are cached in
`checked.json`. Counts at no cost, with how many sections fit under the maximum:
`python -m document_deliverables.support.check_agent dry <row home> [--result <result.json>] [--key <key file>]` (without
`--result`, the row's `staged/staged.json`; a row whose sources are gone says which).

The person who holds the row runs the finish, one command:

```bash
~/dev/ss-console/operator/ops-machine/run task <row id> --finish-from ~/workrunner/<row id>/staged --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner
```

The finish (`document_deliverables/support/handover_finish.py`) goes through `finish_from.py`'s checked route: refused
unless code's check passed these very files (`check.json` names their sha256s), while the claim is open, when a
held file or the record
changed since the run, or when the row is no longer open and the workspace's. The reply may name only what the
finish files and reads back, or what is already on the matter at that sha256: a record that names anything
else ends the row back to SMD, paged, and nothing is filed or sent. Then each document is filed once, its
intent written before it is sent and read back by sha256 (receipts in `~/workrunner/<row id>/finish/`), and
the row's delivery is asked once, which sends the one reply. A reply that did not go leaves the row closed:
run the finish again and it asks the seat for that same reply once more (the seat sends a row's reply at most
once). Delivered, the row's task is set aside. The seat holds the same rule for every handed request delivery,
staged or live: before it records one or asks for its reply, root's `tasks.handover_seat deliver` reads back each
named file by id on the row's matter and confirms its sha256; a file not there at that sha ends the row back to
SMD, paged, and nothing is recorded or replied (a matter it cannot read refuses and ends nothing).

If a person holding the row finds the staged result wrong, file nothing: end the row back to SMD and set the task aside with
`document_deliverables.support.hand_closed <row id> --why check_failed --seat-app hermes-<slug> --end-row check_blocked`,
then finish it by hand. The hourly triage reads the seat's row by one rule: while it is open and the
workspace's it is listed as waiting on SMD's check, and a MISS (`handover_staged_waiting`) once it has waited
an hour; it is gone however the row ends (delivered, ended back to SMD, closed in `work-health-closed.yaml`).
While the client has the Operator paused it is listed as "paused, waiting on resume" instead: nobody finishes it.
The seat needs the release with the `handover_stage` verb: before it, the row keeps its 3-hour deadline.

### A firm's request, done by the Document Deliverables System

With `request` in a seat's `handover_reasons` (lane-proofs.yaml), a firm person's drafting, demand, chronology or records request runs every check its kind of task runs today, and at the point the task would be queued on the seat the broker opens a handed row instead, reason `request` (workspace_broker/task_intake.py). The Operator says nothing about it; the first thing the firm gets is the result. The task program claims the row like any other, runs no model, writes the request's cost limit (`~/workrunner/<row>/cap_usd`), and leaves `~/inbox/monitor-<stamp>-<row>.md` (ending `to_monitor`). The claim, and with it the wait on another handed request on the same matter or thread, covers only this step: the work, the save and the reply run later under `bin/ops-supervisor`, outside any claim.

`bin/ops-supervisor` (every 5 minutes, on where `monitor.eight` in workspaces.json is `standalone`) runs the Supervisor (`operator/document_deliverables/supervisor.py`), which starts one Coordinator per open request. The design is `operator/document_deliverables/README.md`; how the system reaches the seat is `operator/document_deliverables/plumbing/README.md`.

- **The steps.** Lead, Worker, Checker, each one `claude -p` run on the firm's key with `--max-budget-usd`, the model in `monitor.model`, one page (`operator/document_deliverables/pages/`) and the settings `operator/document_deliverables/settings.json`, which leave out the repository's own instruction pages and hooks and allow one tool, `python -m document_deliverables.tool`. Each step's words are on the record before the next starts (`~/state/monitor/eight/<row>/state.json`), so a run cut short goes on from the step it was at. What the Checker marks wrong goes back to the Worker once; still wrong, the request goes to SMD (`still_wrong`).
- **One conversation, one request at a time.** A second request of the same email conversation starts once the first has ended, and reads its reply.
- **Before anything is saved**, code looks for mail the Lead has not read. A new email, or a reply of ours sent since, sends the Lead back to the conversation, once. An email that comes after the first save is the next request's.
- **What stops a save.** Hidden data is taken out of each document (`strip.py`). A full Social Security number in a document or the reply, a new version not made from the client's own copy, a folder that cannot be told, and a chronology that is not a measured run's output within the bar (`document_deliverables/support/result_bar.py`, the `accept` command in workspaces.json) go back to the Worker once, then to SMD.
- **The save and the reply.** Each document is saved once on the matter, a receipt on the disk before every send (`~/workrunner/<row>/saves/`), and read back; then one reply (`save.py`, `reply.py`). A send that got no answer is looked for by its bytes and never made again. A new version goes only over the bytes the work was made from, so a client's own edit is never overwritten. Every document goes straight from the workspace to the client's document store, whatever its size (`plumbing/seat.py`).
- **No reply to send.** An email that asks for nothing, and one a sent message already answered, close the row on the seat with no reply and no page.
- **The seat out of reach.** The Coordinator asks again each minute for half an hour, then stops; the Supervisor starts a stopped step again, once.
- **What comes to SMD.** The runaway stop ($200 a request, $450 for a chronology, set in workspaces.json `eight`; every paid run is counted, one that left no cost at all it was given), a step that stopped twice, a matter the Lead cannot tell, work still wrong after its fix, and a save or reply that did not go through. SMD is paged once with the code, and a task is left in `~/inbox/pending-<stamp>-<row>-person.md` with the ending, the record, the work and the documents, each marked where it may already be saved. The row stays open on the seat, so SMD can still save and answer it through the Operator (above, "Finishing a request by hand").
- **A row a person holds** (an ops-handoff task naming it, or `~/work/<slug>/seat/<row>/`) is left alone: nothing is started, saved or sent.
- **Where every request stands**, from the checkout's `operator` folder: `PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.record --seat-app hermes-<slug>`. The hourly health check reads the same list (`docs/handbook/work-health.md`).

There is no older route to set a request back to. With the switch off, no new request is worked on, the tick says so in `~/logs/monitor.log`, and a request that waits pages SMD once (`monitor_switched_off`).

With no request running, each tick brings the checkout to main's newest and then the jobs venv to the checkout's pins (`ops-tasks-venv`, when `.jobs-pins.sha256` is another file's), under the lock the task program takes and never while a task or anything else runs from that venv. A failed install is in `~/logs/monitor.log`, pages SMD once (`jobs_venv_install_failed`) until one works, and is tried again hourly, or at once for newer pins.

### The older tools, for a request finished by hand

The Document Deliverables System uses none of these, except that it starts `recipe` and `prepare` as ready-made runs. On a request the system gave back, `row_tools` refuses every verb (`not_this_sessions_row`): use `hand_finish` and `document_deliverables.tool` (above, "Finishing a request by hand"). A person's session on a row still open here runs `python -m document_deliverables.support.row_tools <thread|new|matter|list|fetch|read|prepare|recipe|library|related|check> <row>`: `thread` lists each message's id, time, sender and whether this mailbox sent it; `matter` sets a row's matter when it names none (lead_seat `set_matter`); `read` gives saved pages, then a paid read that is saved once `prepare` (the half-price reading of the whole matter, started detached, never waited on) has laid the file out; `recipe <row> chronology [-- <client name words>]` runs the seat chronology's own route for one client of the row's matter, detached, filing and sending nothing and keeping the firm's page allowance, its output in the row's `recipe/recipe-<n>/filed/` (it runs to its own end); `prepare` and `recipe` hold a row one at a time (`document_deliverables/support/side_run.py`); one that raises or is killed is counted at its whole limit, and a recipe ends when its route stops moving or at one wall for all its sittings; `library` lays out the Document Library's forms and examples for a kind, by a kind's name, the kind's or one slot's, and prints the names the library does hold when it holds nothing under that one (`no_such_name`, `0 empty_slot` for a kind code knows, `library_unread` when the seat gave no names: ask again); `check` names what differs in format from one example (the signer's own, else the newest; `document_deliverables/support/result_format.py`), and each table with rows on none of the document's rendered pages, in one `format_differs` finding that refuses once and passes the second time; it also prints, and notes in check.json without refusing, one line for each other attorney whose full name, bar number, email, phone or initials a Word file has and where (phone and initials by the example it could have been copied from; what the firm's caption block prints is nobody's; `document_deliverables/support/attorney_marks.py`); it also draws pages 1 and 2 and the last two of each filed Word document, and of each PDF made from one, beside its example's as pictures in the row's `pairs/` folder (`document_deliverables/support/page_pairs.py`), with a line for every file saying where they are or why it has none, inside one time limit for them all; filing's own check does not. It never stages, files, sends or ends a row.

**What a tool says of its own lines.** A rule needed only once a tool has printed something is printed by that tool, beside the line or finding it explains: a queued message, a message of ours that answers an email, a file not fetched, a row with no case, and how to use the Operator's note beside `SEAT NOTE <path>` (`thread`; the note file holds the Operator's note alone, so the check never reads code's words as a source); no case matched (`cases`); carrying on while `prepare` or `recipe` runs (start and `status`); following the rules file (`library`); each kind of line `check` prints, and the render command for each Word file it checked; what to do with an exhibit's left-out and review lines (`exhibit`). In a person's session every rule is printed every time (the once-a-run record, `tool-said.txt`, was kept for the lead's runs). The words are in `document_deliverables/support/tool_says.py`, counted by the instruction ratchet; `operator/document_deliverables/support/tests/test_lead_brief_homes.py` (`CUT_TO_TOOL`) runs each tool and finds them in its output.

**Whose examples stay in a row.** A row laid out before 2026-12-24 holds every attorney's finished examples of its kind in `inputs/examples/`, named by whose they are. Once a `library` call gives the signer's own or the firm's examples of that kind, the other attorneys' copies, and their forms in `inputs/base/`, are taken out of the row there and then (the slot paired with the claim's folder by the names it may be asked by, `handover_job.same_slot`), and their count is kept beside the slot in `others_removed.json` and in its `choice.json` (`others_removed`, no names), surviving a later call that stops early; a second call removes nothing more. Once a slot has an answer, no check reads what the claim laid out of it. Nothing is taken out when the signer could not be read (the slot's record says `signer_unread`) or has neither their own nor the firm's (the other attorneys' stay, and `others/` holds them for content and structure). `check` refuses each new document of a drafting kind while another attorney's copy is still there (`other_attorney_examples_present`, an older row or a copy put back; running `library` again fixes it) and notes `whose_signer_unread` once when the signer was not read (`document_deliverables/support/library_lead.py`, `retire` and `whose_findings`).

The check and the finish, by hand, for a request of one task (one of several is finished with `hand_finish`, above,
"Finishing a request by hand"):

    python -m document_deliverables.support.handover_from_worker <row> <result.json> --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner
    ~/dev/ss-console/operator/ops-machine/run task <row> --finish-from ~/workrunner/<row>/staged --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner

### Sections and tables held to the firm's form

This is part of `row_tools check`, so since 2026-12-24 it runs only on work finished by hand; on a request the Document Deliverables System makes, the Checker compares the work with the paper it started from (`operator/document_deliverables/pages/checker.md`).

`check` also compares each drafted Word paper's headings and tables with the firm's own papers of its kind: the slot's base and its finished examples, the same folders the format check reads (`document_deliverables/support/result_structure.py`, comparing by `packs/law_ca/documents/structure.py`). It reads headings and tables' header rows and first columns only. A heading every one of those papers has is held, in the order they all share; a heading that varies between them is never held; when they all carry the same headings, a heading none has is refused too. A table every paper has under a held heading is held to the header words they share and to what its rows are listed by (a date, a name, a short mark such as a letter). Each difference two or more of the firm's papers agree on refuses every time, by its own code (`section_added`, `section_missing`, `section_reordered`, `section_renamed`, `table_missing`, `table_columns_differ`, `table_rows_keyed_differently`). One only a single paper shows, a slot with a base and no example included, is a `format_differs` line: refused once, then the lead's to judge. A revision answers only for what it changed: a difference the delivered paper already had is not raised again. Where the checking agent runs (`monitor.verify: "agent"`) this code check is skipped and the checking agent's structure question judges it instead (`document_deliverables/support/structure_question.py`): a reader handed the outlines of the draft and of the firm's base and examples, which names the paper's kind and each difference that matters; a refusal found again on two changed attempts stands as `structure_passed_over`. The code check is removed in the change that switches the checking agent on.

The lead gets past a hard one only by a departure the firm asked for, declared in result.json as `"departs": [{"file", "code", "section", "asked"}]`, `asked` the firm's own words, four words or more, found in a message the firm sent in the request's thread. A quote found nowhere the firm wrote refuses (`departure_not_in_request`).

To see what the check would have said on every row already delivered, at $0, on the workspace:

    python -m document_deliverables.support.result_structure replay ~/workrunner

It prints one `ROW` line per filed paper (row, kind, how many of the firm's papers the rule came from, whether it was soft) and a `TOTAL` per code; ids, codes and counts only. The hourly triage lists each open row whose last check refused it by one of these codes (`held`, `STRUCTURE <row> <code>` lines then `STRUCTURELISTED`; `operator/bin/lib/work_health_workspace_structure.py`) as an item once it has been held two hours; a listing with no `STRUCTURELISTED` is the gap "rows held on the firm's structure not checked", never clean.

### A signer's stated preference

On a request the Document Deliverables System makes, the Worker lists the signer's sentence under `preferences` in its `result.json`. Once the reply has gone, code gives the first five, each at most 300 characters, to the seat (`operator/document_deliverables/finish.py` `_preferences`), only when the person who asked is an attorney on the firm's roster, and the seat keeps one only if it is their own sentence. A sentence they already told the seat's Operator as a standing rule, or have since taken back, is never recorded again here: the seat's own route (`workspace_broker/rule_record_stated.py`) owns it. One about a kind the Library does not have is listed too, with the kind in their words; the seat cannot keep it, and it goes on SMD's hourly list as `not_kept`, as every one handed back and not kept does. The rest of this section is how the older check does it for work finished by hand, and how a kept rule is stored and removed, which is the same for both.

A message of the signing attorney's, in any request's thread (a new document, a revision or a question), that says how they want every document of a kind written is kept as their rule for that kind (any request since 2026-12-23; only a revision before), so their next one is written that way the first time. Whoever finishes gives its words in result.json, `"preferences": [{"quote", "kind", "about"}]`, chosen as "Which words a rule needs" below says; they decide whether it is a general preference, and whether it is about the wording (`voice`) or the layout (`format`), and code never judges either. The check (`document_deliverables/support/result_preferences.py`) keeps a quote whatever the result's form when the requester is the roster attorney the row's files were laid for (a row with no signer laid, such as a question, takes the requester as the signer when the roster names them an attorney: the row's kept roster at the check, else the seat's installed roster read after delivery by `attorney_of` (one try under 120 s; a missing or unusable roster is asked again at a later delivery, never read as nobody), the name `preference_record` accepts; a paralegal's is dropped and not listed; the lead is never told to lay another kind's library for a preference, which would hand that kind's papers to the row's own checks), and the quote is their own words in one message of this thread, one text or a list of pieces in the order they stand (what they wrote above a forwarded message counts; quoted history, a `>` line and the forwarded message itself never do), at most 300 characters joined, at most five (the seat's own limit per attorney and kind, pinned equal by a test), for any kind the root's wording store holds, whether or not this row laid it (the library's name mapped to the store's; a chronology's or a complaint's is not one yet); any other is a `preference_dropped` note and never refuses. None is dropped silently: each one the check dropped, a paralegal's aside, is written, as its place and code only, to the row's `preferences-dropped.json`, afresh at each check, so whoever finishes leaves a lasting rule that cannot be kept in `preferences` as it is: taken out, SMD never hears of it. It, and each one the seat refused or never answered in its four tries, is listed by `python -m document_deliverables.support.result_preferences listed ~/workrunner` (`PREFERENCE <epoch> <row> <code>` lines, `PREFERENCESLISTED` last), a record that cannot be read listed `unreadable` as of now and never read as clean (both records are replaced whole, temp file then rename), which the hourly triage runs in the workspace listing and raises as `signer_preference_not_kept` for two days (`operator/bin/lib/work_health_workspace_preferences.py`; no sentinel is the gap "signers' preferences not checked"). The seat still records one under the reason text "stated in a revision request", and its own check reads the thread only up to the claim, so a rule stated in a follow-up sent after the claim is kept here and refused by the seat until the seat side changes. After the reply has gone and the row is kept as delivered, the finish asks the seat once per kept quote (`handover_prefer`, two minutes a call, five in all) and writes what it said to the row's `finish/preferences.json`; one the seat never answered is marked `retry` and asked again at the next delivery of any row, four tries in all. A refusal changes nothing about the delivery. The seat checks it again, as root (`workspace_broker/preference_record.py`): the quote's pieces must stand in order in the requester's own words, in the request email or a later one of theirs in the thread up to the claim, the sender must be one roster attorney by email and that attorney the signer, the kind one the root's store holds, at most five such rules per attorney and kind (one whose install failed does not count, and the purge removes it), and none once the property holds 30. The rule installs on the same path as one SMD records from a client's email, with `applied_by` `operator:stated-in-revision`; its two audit rows carry the actor `stated-in-revision`, and the firm's feed shows one line for them (a run's result read while the audit log cannot be read writes no row and is read again, so no rule's line is guessed). A row or lead that names the library's kind (`discovery_responses`, `legal_memo`) is given the rules recorded under the store's (`firm_rules.kind_of`, the same map the check uses). rules.txt prints an attorney's own rule with `(stated <date>)`, so the lead can follow the later of two that disagree. To remove them (the firm asks, or the attorney leaves), as root on the seat:

    python -m workspace_broker.preference_purge --attorney "<name>" --kind <kind> [--id <rule id>]            # what would go
    python -m workspace_broker.preference_purge --attorney "<name>" --kind <kind> [--id <rule id>] --confirm  # spool it
    python -m workspace_broker.preference_purge --attorney "<name>" --kind <kind> --probe                     # nonzero while any remain
    # a rule kept for everybody at the firm: --everyone in place of --attorney, always with --id <rule id>

#### Which words a rule needs

Later, someone who never sees the email is given only the words in `quote` and follows them in every document of
that kind. No model checks this on work finished by hand: you have read the email, so you judge it. Read the whole
email first, then ask what that person would do with the words alone:

- **same**: they would do what the attorney asked, and nothing the attorney did not ask. List the rule.
- **missing**: the attorney did state a lasting rule, but the words alone do not say it, or could be read as the
  opposite, or as wider or narrower. Add the words that are missing, each as its own piece, copied exactly, in the
  order they stand: the heading over a list, a line after it ("None of these, please."), the exception, the sentence
  that "this" or "the same" points to. Never give one item from under "Never:" without the "Never:". Check that
  `kind` is the kind they said. If it still does not say the rule by itself, leave it out.
- **not_a_rule**: it is for this one document or this one time, a question, an idea not settled, something they took
  back, or someone else's words they passed on. List nothing.

Between same and missing, take missing. When you cannot tell whether they mean it to last, list nothing. Greetings,
thanks, reasons and other rules are not missing words.

An email that says

```text
Please bold the date in this one.

In discovery responses, never:
- use Latin
- number the headings
```

gives two rules, and nothing for the date:

```json
{
  "preferences": [
    {
      "quote": ["In discovery responses, never:", "use Latin"],
      "kind": "discovery_response",
      "about": "wording"
    },
    {
      "quote": ["In discovery responses, never:", "number the headings"],
      "kind": "discovery_response",
      "about": "layout"
    }
  ]
}
```

### Closing what a run left open when its request was delivered by hand

A could-not run leaves its runner's open help request in `~/workrunner/<id>/state/state.db` and its waiting
task in `~/inbox`. When the request was answered another way, close both on the workspace, as ops:

```bash
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python -m document_deliverables.support.hand_closed <id> --why delivered_by_hand
```

It prints `CLOSED <id> help=<n> tasks=<n> row=<what was done on the seat>`, sets the task aside as
`closed-<name>` and writes `~/workrunner/<id>/closed.json`. With `--seat-app` and `--end-row <code>` it also
ends a handed row still open and the workspace's back to SMD (paged); without them it changes nothing on the
seat. The seat's row, back with SMD, is closed for the triage by an entry in
`operator/contracts/work-health-closed.yaml` (`job: <row id>`), in a PR.

## Drafting and demand kinds: removed

The workspace's own document kinds (the drafting classes, their revisions and the demand with its gap audit)
were deleted on 2026-12-27. A drafting or demand request goes to the Document Deliverables System at intake, and nothing
else makes one. A task of these kinds that reaches the seat's queue instead (it could not be handed to the workspace) waits
there held, and SMD is told once: finish it by hand (above, "Finishing a request by hand"). The seat's kind keys
for them stay closed (`CLOSED_BEFORE_CLAIMED` in `test_workrunner_kinds_built.py`), and the names must not
return to `workrunner.enabled_kinds`: a run of one ends `kind_not_built:<class>`, and a demand, which has its own
queue and no class, ends `kind_not_built:demand_letter`. The driver looks in every queue the seat has
(`document_deliverables/support/lane_queues.py`), so a kind removed later ends the same way.

## A dry run, and filing one

- **A $0 practice run** of a chronology, a negotiation slot or a litigation list the seat still keeps:
  `python -m document_deliverables.support.seat_job <task_id> --dry --seat-app hermes-<slug> --repo <checkout> --out <dir>`.
  Every write is logged and answered as done; `<out>/filed/` holds what would be filed and
  `<out>/record.json` the file list its delivery is recorded with. It runs on the stub worker by default (`--worker stub`,
  `document_deliverables/support/stub_worker.py`): no paid call of any kind, each agent session, model call and batch
  round answered from the task's saved answers in `~/workrunner/<task_id>` (or `--answers-from <task home>`),
  else with an empty reply the step's own checks judge. `--worker subscription` and `--worker walled` are
  refused wherever a model run bills the firm's own key, as on every client workspace
  (`document_deliverables/support/paid_guard.py`); the $0 ways are the stub worker or hand work on the subscription.
- **Filing a document's dry run** (`finish_from.finish_document`) works only on a dry-run folder that already
  exists. No new one can be made: a dry run of a drafting or demand task ends `kind_not_built:<class>` and leaves
  nothing to file.
- **Filing a dry run for real** (`--finish-from <dry out>`) is only for a task that was waiting when its dry run
  read it. Every dry manifest records `waiting_at_dry`, which is false when the envelope came from a task dir's
  copy (a task the seat already claimed), and finish-from refuses such a manifest (`finish_not_waiting_at_dry`)
  and one marked a replay (`finish_replay_manifest`; none is made now). A real envelope read is the queue's alone; a task the
  workspace itself took goes on from its dir's copy only when the kind's take answers that the workspace holds
  it, and one the seat's daemon claimed ends `envelope_not_queued` with nothing filed.

## The library keeper

Every document the Operator drafts starts from the firm's Document Library, and the signer's own finished paper of that kind is the example it follows. The library keeper keeps those examples stocked without anyone at SMD choosing files: an hourly cron line on the firm's ops workspace (`bin/ops-library-keeper`, minute 23) runs `python -m document_deliverables.support.stock_keeper run ~/workrunner`. No model is called.

What one pass does, resuming where the last invocation stopped (at most 20 minutes an invocation):

1. Reads the roster, the library's ledger and the firm's matters (Open and Pending every pass; a Closed matter once, ever).
2. Lists each matter's Word files, 60 matters per seat call. A matter whose listing fails keeps its last rows and is counted `unlisted`; the pass is not complete until every matter is listed.
3. Judges each candidate on the seat (`own_papers`: named as the kind, finished, the signer a roster attorney, not the Operator's own paper by the seat's write record and the file's owner). File bytes and names never leave the seat in this step; codes and digests come back. (The find below does pull papers to the workspace.)
4. Plans per kind: three examples per attorney (and set type), at most 4 MB per kind held and planned together, never a file already submitted, held or retired. Submits one at a time through `tasks.library_stock_seat submit`; an answer of `accepted_pending_install` or no answer holds the slot and is never sent again.
5. Judges every held example again and keeps the ones the Operator wrote as STOCKBAD.

A pass completed in the last 20 hours, of every kind, under the rules file as it is now (`hunt_rules.py`'s digest, read with no import), exits in under a second with no seat call. Every slot of the document-kind registry (`operator/contracts/document-kinds.yaml`) has a rule in `runners/tasks/tasks/firmbase/hunt_rules.py` or a stated reason in its `UNRULED` (a test fails otherwise), so a kind added there is stocked: a pass under other rules (a rule added or changed since), a `--kind` pass, is not fresh, and the next hourly tick runs one. A pass whose only gap is a kind the seat's image did not know yet is retried for that kind alone, from the listings it has, with no matter listed again. Verdicts are kept per kind, file and version, so nothing is reset; only the new kind's files are judged. The first pass on a firm of about 880 matters takes about 22 minutes of listing, 13 minutes of judging and 35 seconds a submit, so it spreads over three or four hourly invocations; while it runs the workspace counts as busy and stays up (ops-idle-stop), and it stops an hour after. Later passes re-list only Open and Pending matters, usually within one invocation a day.

Code rules stock only the kinds a file's name and signature can tell. Every other slot (a complaint, an answer, a letter, a settlement statement, and any kind the firm's papers show that no list names) is a reader's judgment: `UNRULED` names it `judged_by_reader`. The reader is the keeper's reader pass ahead of time, or a person's session running the find below, and code makes every write either way (`document_deliverables/support/library_find.py`: the id came from this find, the attorney is on the roster, the write record does not show the file ours, the line the reader quoted as the one it relied on (`--signed-as` for the find, `signed_as` for the reader pass: a signature, or for an unsigned paper the letterhead, from line or footer) is in the paper's text and names that attorney's surname, folded for white space, quotes, hyphens and case, at most 200 characters, else `signed_as_not_in_paper`; `none` with `matter_attorney` as the reason only for the matter's responsible attorney (`library_find.signed_check`); nothing else decides whose a paper is, three per attorney per slot and the byte cap, then the seat's one stock verb; who chose and why go in `library-keeper/kept.json`). The find is `row_tools examples-find` and `examples-keep`. Until 2026-12-24 the lead ran it at request time; the Document Deliverables System that replaced it has no tool for it, so a kind found missing during a request is not stocked by that request. The papers a find pulls sit in `<row home>/library/<kind>/candidates/` and are deleted at the keep and when the row settles. A kind the reader names is a slot key (lowercase words and underscores) with its one-line description in `library-keeper/kinds.json`, at most 80; the seat's writer takes an example of any such key (`library_accept.OPEN_EXAMPLE_KIND`), and a seat on an older image refuses it as `seat_behind`.

### Whose papers stand as the firm's own

Where neither the person who signs nor the firm has a paper of a kind, a draft would start from another person's. A firm may instead name one person whose papers stand as its standard: `workrunner.firm_standard_attorney`, that person's name as the firm's roster has it, in the workspace's entry in `operator/ops-machine/workspaces.json` (`document_deliverables/support/firm_standard.py`). The signer's own finished papers and any paper accepted as the firm's stay ahead of it (a signer's blank form alone does not), the library itself is not changed, and `row_tools library` labels each such paper `firm standard` and says whose it is and that the caption, signature block and personal details are the signer's. To change or remove it, edit or delete the key and merge: the next `library` call follows it, and a document already drafted keeps the paper it started from. Absent is off. A value that is not one name, or a person the library holds nothing of, is said on that call's lines and holds no task.

### The reader pass

The FIRST FILL only, never a recurring run (Captain, 2026-12-22: an established firm rarely invents a kind of paper; upkeep was the lead's `examples-find` / `examples-keep` at request time, which no role has done since 2026-12-24). Off unless the workspace's entry names `workrunner.stock_reader: {"first_fill_max_usd": N}`, a finite positive number; it is named only for the client workspace (a lifetime cap of $25, Captain 2026-12-22) and absent for every other. `recent_months` (default 24) limits both stages to files saved (`dateModified`, else `dateCreated`, read as ISO 8601 in UTC) within that many months; an older file is counted `too_old`, one with no date `undated`; when no file is recent the line is `none no_recent`, never the end of the fill. `pass_files` (default 20, at most what fits the message: 25 papers at their longest beside the brief, the kinds at their cap and the roster, under 360,000 bytes; a setting above it is not taken, and a message over it is never sent, `none prompt_too_large`) is how many papers one pass reads. When on, the hourly line runs it after a fresh keeper pass, passes back to back while each ends `ran` and one more, at the last pass's recorded pull and apply seconds (10 minutes when none are recorded) and the model's 30-minute wall limit, still ends within 55 minutes of the invocation's start (`stock_reader.tick`; another reader invocation, the next hourly one or one by hand, is settled by the pass lock and never makes a running pass yield; any other ending stops the invocation, and its last line is the last pass's ending), each pass under its own lock, only when none of the firm's own work runs (a live lead, any `ops-job` task, a task-program run, or any claude in print mode, `-p`/`--print`, which is how every lead and task starts it; a hand-work or other interactive session, open or finished and left open, is not the firm's work and never makes it yield; told by how each process was started, never by a session's name: `stock_reader.others_running`, read before the launch and by its watch); it yields if one starts (SIGTERM, then SIGKILL 30 seconds later). It never reads everything: code picks by file name (`document_deliverables/support/stock_sample.py`). A pass pulls its papers through the seat two matters at a time (`stock_reader.PULL_AT_ONCE`, the workspace's own bound on reads of one live seat), a pass killed outright can leave a pull's download folder (`library-keeper/.pull-files-*`, whole papers), removed when the next pass takes its lock; a stop mid-pull starts no further pull, tells the seat's calls to make no further retry of their own (a download's own retries still run), and counts nothing as pulled; and `reader.json` keeps the last pass's seconds per step, `last_pass_s` (`pull`, `model`, `apply`, and `keeps`, how many of the answer's items were keeps; numbers only; `apply` and `keeps` are written when the acts end, however they end). A file's signature is the words of its name found in at least 5 matters, so a party's name drops out by rarity. Stage 1, count: per signature, never split by owner, the newest 3 not yet judged, and at most 300 one-off names in all; the reader names every paper's kind (keeping a good one there and then) and may say a kind is never worth an example (`no_example_kind` on a `not`, kept with its reason): the kind is left out of the fill only once two different papers were said so, and never for a kind the library holds by default. A `not` naming a kind the library does not hold needs a description and room under the cap on open kinds. A signature is the kind more than half its named files were said to be; one with none is mixed and gets 3 more, twice at most. Stage 2, fill, once stage 1 has nothing left: for each kind not marked never worth an example, per kind and file owner (mapped to a roster attorney where the papers kept so far name that one attorney alone; an owner whose kept papers name more than one is its own group), the newest 4 not yet judged, until that attorney holds 3 of the kind or 12 of the group were judged. At most $3 of the cap a pass, and no pass with less than $1 of it left (the fill is then done, capped). Code writes the prompt (the brief, the stage, the kinds the library holds, the roster, and each paper's first and last 30 paragraphs, each paper under an opaque id, never its file id, between boundary lines that carry a marker drawn at random for the pass and taken out of every paper's words, so no paper can close itself and open one of its own making) to `library-keeper/candidates/prompt.md`. The reader is ONE model call with no tools (`document_deliverables/support/stock_reader_launch.py`), the prompt on its standard input, in a fresh empty folder outside the checkout, on the ops claude shim and the client's metered key with no seat token (`OPS_LEAD=1`), the model `stock:reader`. Its flags, each named by the installed CLI's own `claude --help` and checked there before every launch (`none cli_flags_missing <flag>` otherwise): `--tools ""` (no tools), `--bare` (no hooks, plugins, memory or CLAUDE.md), `--setting-sources ""` (no settings file), `--strict-mcp-config` (no MCP server), `--disable-slash-commands`, `--no-session-persistence`, `--permission-mode dontAsk`, `--max-budget-usd` what one pass may spend, `--output-format json` (the result in `candidates/run.json`). It is not under ops-task, whose copy of a task's output in `~/logs` is never deleted: the launch holds the same busy mark itself (`~/locks/<pid>.lock`), its output goes to `run.json` only and its error output to `run.err` beside it, and the result is the last line that is a JSON object of `"type": "result"`. The CLI offers no turn limit; with no tools there is nothing to turn on. The model answers ONE JSON object, `{"verdicts": [{id, verdict: keep|not, kind, why_code, attorney?, set_type?, new_kind_description?, no_example_kind?}]}` (`document_deliverables/support/stock_reader_answer.py`): an item with an unknown or repeated id, a missing or extra field or a wrong value is dropped and counted (`ran ... dropped <n>`); anything else is `bad_answer`, charged, nothing applied. Code then acts on each item itself, keeps of different kinds two at a time and one kind's keeps, every `not` and every keep naming a new kind each in the answer's order (`stock_reader_answer.lanes`, `KEEP_AT_ONCE`), with the roster and each matter's responsible attorney read once for the answer: a keep is `library_find.keep`'s, with its checks (the keeper's own judgment of whether the Operator wrote, owned or styled the file, and the line it quoted being in the paper and naming that attorney: `library_find.signed_check`). Nothing the model writes is run, so a paper's words can change only the values it returns. Work that starts while the papers are pulled stops the launch. Spend is the run's `total_cost_usd`, or all it was given when that cannot be read; a run stopped for any reason (the wall, a yield, a kill, a crash) is charged all it was given or what it reported if more, and only a launch whose process could not be started and left no output at all is charged nothing (`stock_reader.owed`); and each charge is also a line in `~ops/state/library-reader-spend.jsonl` (amounts and times only), outside the keeper's folder, so a rebuilt keeper cache keeps it: the larger of the two totals rules, and a keeper that shows the reader ran with no spend record anywhere launches nothing (`spend_record_missing`); a charge the spend file could not take is kept in `reader.json` and written first by the next pass, which launches nothing until it is (`spend_record_unwritable`); a pass the workspace stopped under is charged its budget once at the next tick, which launches nothing. Once the lifetime total reaches the cap, or both stages have nothing left, `reader.json` is marked `first_fill_done` and it never launches again (`STOCKREADER first_fill_done <capped|nothing_left> <spent>`). A `reader.json` that cannot be read refuses the pass. Only the reader's own verdicts, refusals about the file itself and refusals that say its kind is full (recorded with the kind) are kept; a refusal about its answer or the seat's state is read again; a file the seat refuses or does not hold is tried 3 times, one the seat answers with an error of its own 6 times (`unread_seat_error`); a file a pass read and settled nothing about (an answer that was not the object, an item dropped or never given, a refusal that is not cached, a set type the kind does not take) is read at most twice, then left out for good (`unread_bad_answer`, counted on the line as `left_out <n>`); a run whose result is an error (`run_error`) counts against no paper when it cost $0 and against its papers like any other when it cost more, and two in a row of any cost stall the reader (`STOCKREADER stalled <code>`, nothing launched) until the reader's code, brief or models file changes (`document_deliverables/support/stock_reader_bounds.py`); the pass's folder is emptied as soon as a pass holds its lock and on every ending, a SIGTERM included (it is raised as an exit, so the pass unwinds), and by a run that finds the reader off; a `not` refused for the cap on open kinds is kept with its kind. After each pass the keeper writes the count to `library-keeper/kinds-report.json`; `stock_keeper kinds ~/workrunner` prints it (the stage, kind keys, descriptions, matters seen, examples per attorney, kinds never worth an example with their reasons, mixed signatures), and `health` adds `STOCKKINDS <kinds> <with examples> <signatures not judged>`, `STOCKREADER <ending>` and `STOCKKIND new <count>` (how many kinds were named that day; a kind key, which a reader coined, never reaches the line). `stock_keeper reader-dry ~/workrunner` counts each stage (files, the most extract bytes, passes at `pass_files` a pass) with no seat or model call; `--why` adds each exclusion's count before them and after them how many name signatures were first seen in the last 365 days, before, and per year.

### Switch it on (or off)

Set `workrunner.stock_keeper` to `true` in the workspace's entry in `operator/ops-machine/workspaces.json` and merge. Absent or `false` is off: `run` does nothing and makes no seat call. The seat must accept examples (`logic_in_code.library_examples` on): a seat that does not stops the keeper after one refusal, with the code `examples_not_enforced`, and nothing is marked submitted, so it starts once the seat accepts.

### Run it dry

On the workspace, from the checkout: `cd ~/dev/ss-console/operator && PYTHONPATH="$PWD:$PWD/runners/tasks" runners/tasks/.venv/bin/python -m document_deliverables.support.stock_keeper dry ~/workrunner`. It reads and judges like a pass but submits nothing, keeps its state in `~/workrunner/library-keeper-dry/` (never the real state), and prints counts and codes only. It runs whatever the switch says, so it is the reading to take before switching a workspace on. `--kind <kind>` (`dry` or `run`) takes one kind alone; a `run` for one kind covers that kind only, so the next hourly tick runs every kind. To run new keeper code before the workspace's own checkout has it, use a separate checkout (never the one running requests read) with `OPS_REPO` and `PYTHONPATH` pointed at it, and the workspace's jobs venv and `--seat-app "$OPS_SEAT_APP"` (from `~/.ops-secrets`).

### Read its lines

`... -m document_deliverables.support.stock_keeper health ~/workrunner` prints, with no seat call, what the hourly watch reads:

- `STOCKRUN <epoch of the last complete pass, or 0> <code>`: `ok`, `running` (a pass under way), `not_run`, `off`, or the code it stopped on (`roster_unreadable`, `ledger_unreadable`, `examples_not_enforced`, `seat_unreachable`, `owner_shared`).
- `STOCKUNRULED <slot> <reason>`: a library slot the keeper has no rule for, with the reason in the code (a demand's variant slots: which variant a finished demand was is not on its paper). Information, never an item.
- `STOCKSEATBEHIND <kind>`: a kind the seat's image did not know in the last complete pass (its rule came in a release the seat has not taken): nothing of it was downloaded or kept, and it is stocked once the seat takes the release. Information, never an item.
- `STOCKBAD <kind> <file id> <code>`: a held example judged the Operator's own paper. A field that is not a plain code prints as `unknown`.
- `STOCKLISTED`, last.

The hourly watch (`operator/bin/lib/work_health_workspace_stock.py`) makes each STOCKBAD an item, and a keeper switched on with no complete pass in 48 hours an item. A reading with no `STOCKLISTED` is the gap "library keeper not checked", and the last reading's STOCKBAD items stand until it reads again. The keeper's own log is `~/logs/library-keeper.log` (a code and counts per invocation, never a name).

### Retire a STOCKBAD example

Retire it by its ledger id with the intake's retire step, dry run first, as root on the seat: `python -m establish_intake.library_retire --kind KIND --id FILE_ID@VERSION --by NAME --why "the Operator's own paper"`, then the same with `--confirm DIGEST` (the step's docstring, `operator/hermes-smd-overlay/establish_intake/library_retire.py`). A retired file is never stocked again; the next pass stocks a firm final in its place.

### Remove a matter, or the whole store

The keeper's cache on the workspace volume (`~/workrunner/library-keeper/` and `-dry/`) holds the firm's file names and ids. `... -m document_deliverables.support.stock_keeper purge ~/workrunner --matter <id>` removes a matter from both; `probe --matter <id>` exits nonzero while anything still names it. On decommission, `rm -rf ~/workrunner/library-keeper ~/workrunner/library-keeper-dry`.

## Requests for papers from a matter's file

A colleague's emailed request for papers from a matter's file is handed to the Document Deliverables System at intake on a
seat with `request` in its `handover_reasons` (the paragraph on `request` above). The asker gets no "we have your
request" message: the first thing they get is the one reply, with the papers attached.

- **The Worker** finds the papers in the file, opens each to see it is the one asked for, and names it under
  `attach` in what it hands back, with the pages where only some were asked for (`operator/document_deliverables/pages/worker.md`).
- **Before the reply is kept**, the seat is asked whether each paper can go (`operator/document_deliverables/attach.py`, which runs
  `python -m tasks.handover_seat attach`). It fetches each one again by its id and refuses one that is not on the
  request's matter, changed since the Worker read it, is not a PDF or a saved email, is locked or carries active
  content, and a set over three papers (a page range counts as one) or 25 MB. Each refusal goes back to the Worker
  once, as one plain sentence; the reply then names each paper left out and its folder.
- **More papers than one reply can carry.** The Worker attaches the ones the request most plainly means, and the
  reply says how many matched, how many one reply can carry, and the name and folder of each one left out, so the
  person can ask for those by name.
- **At the send** the seat checks the papers again and the broker sends one message, to the person who asked alone,
  ending with a line written by code, "Attached: " and the names
  (`operator/runners/tasks/tasks/handover_attach.py`, `operator/workspace_broker/handover_settle.py`). The words never
  go without the papers. A set refused at this point comes to SMD.
- **Its limit** is the Document Deliverables System's own, $200 a request. There is no other cap and no monthly budget for this kind.
- **Not handed to the workspace** (the switch is off, or the handed row could not be written): SMD gets one item
  for it (kind `records_not_handed`, `operator/workspace_broker/records_owed.py`), the asker is told nothing, and SMD
  finishes it by hand. The same item, once, covers any kind of work an email asks for that its request on the
  workspace cannot hold (a memo asked beside an already-claimed litigation list, a list the seat's ledger
  refuses): the submit answers `with_smd` and nothing is queued on the seat (`operator/workspace_broker/task_intake.py`).

The older route, a records task queued on the seat and finished here as the kind `matter_documents`, was deleted on
2026-12-25 with its cost cap, its monthly budget and its review row.

## The workspace's litigation lists

One more kind, `litigation_status`, is the litigation status list and its reports (the deadlines report, a
staff reassignment, the discovery breakdown), run on the firm's workspace by the task programs' own
litigation program, unchanged (`operator/document_deliverables/support/litigation_sitting.py`, `tasks litigate`). Switching
it on is two changes kept in step by `test_workrunner_kinds_built.py`: `litigation_status` in the firm's `workrunner.enabled_kinds`,
and the seat's four litigation kind keys (`litigation-status` and its `.deadlines`, `.reassign` and
`.discovery12` reports) revoked with `taken_by: workrunner`. The weekday schedule still queues its run on the
seat, and the workspace takes it from there like a request.

- **Which tasks.** `candidates.py` reads the kind's own seat rows (`LITIGATION_TASK_*`): a task whose submission
  row was read and that carries a waiting-for-proof note of one of the four keys, or that the workspace already
  holds. A task whose old seat run has any row at work is never offered. One litigation task runs at a time per
  workspace (`ops-coordinator-take`, group `litigation`), as the seat's single slot ran them.
- **A task.** The take, then the seat's inputs (`tasks.litigation.workspace_task inputs`): the task file the
  seat's route would have written (the slug, the month's spend and the firm's two caps), the firm's
  litigation settings, and the first time on this workspace the kind's state (each matter's last delivered
  values) and its store of paid text (so the first lists do not pay again to read what the firm already
  paid for), both kept after that under `~/workrunner/litigation-data/`. A list past the cycle's allowance is held on
  the seat as before (SMD paged, the firm told nothing), and nothing runs. Otherwise the task runs in a child
  with the firm's Smokeball read through the seat (`tasks/workspace_seat.py`, its folder and file writes run
  on the seat, which names the writer) and its model through the workspace's wrapper; a run the wall stops
  goes on from its own staged state at the next tick (`continue:stages_<n>`).
- **The seed, before the first list.** Lay the seat's state and store of paid text on the workspace with no task
  and no model, through the same seat calls a list makes: as ops on the workspace, from the jobs venv in the
  checkout's `operator` folder, `python -m document_deliverables.support.litigation_sitting seed --seat-app
hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner`. It prints counts only (state files; the
  store's files and pages, or `already`) and exits 1 if either copy failed, with nothing marked. A list
  whose state did not come over whole (none, or part) is never run from empty state: it ends held
  (`state_not_seeded`), SMD is paged, and the reply wakes as held; run the seed, and the next list runs
  from the state.
- **Its ending.** The verdict goes to the kind's own report on the seat (`workspace_task deliver`): the ledger's
  ending, SMD paged on a hold or a failure, and the DELIVER wake that replies to the firm, as on the seat's
  route. A delivered list ends the claim done; a held or failed one ends it done as `could_not:<stage>`, the
  seat holding it.
- **A dry sitting of a list ($0).** `python -m document_deliverables.support.seat_job <task_id> --dry --seat-app
hermes-<slug> --repo ~/dev/ss-console --out <empty dir> [--answers-from <a past list's task home>]` runs the
  same sitting and the same child task with nothing written to the seat and no model called
  (`document_deliverables/support/litigation_dry.py`): the child gets the dry seat backend (`TASKS_SEAT=dry`,
  `tasks/dry_seat.py`: reads to the seat, every write logged in `<out>/seat-writes.log`, each workbook kept in
  `<out>/filed/` and read back from there) and the stub model client (`TASKS_MODEL_CLIENT=stub`). It runs in the
  out folder only: the kind's data is a copy of `~/workrunner/litigation-data` (never written), and a past list's
  saved reads (each matter's `read1`-`read3`) are laid in its task dir, so those matters are not read again.
  A matter with no saved read gets an empty answer and the list holds on its own gates. The seat's reads of a
  task the sitting never takes are `--dry` reads (`workspace_task inputs|state|textcache --dry`), which a seat
  answers once it runs a release with them. The verdict is `<out>/litigation-verdict.json`.

## The image, the checkout and the schedule

A Machine's image changes only when it is deployed; its checkout moves by itself.
So no script in the image names a module or a folder of the checkout's packages. It
asks the checkout's launcher, `operator/ops-machine/run <name>` (`supervisor`,
`take`, `task`, `library-keeper` and the rest; the file lists them), which moves
with the packages. A renamed package changes that one file and needs no deploy.
The programs run on the venv made from the checkout's pins, `runners/tasks/.venv`. While that one is
not made, or its install failed or was put off, they run on the venv the checkout had until
2026-12-30 (in `runners/jobs`), as long as that one holds the same pins, and each run says so in its
log (`jobs venv not at the checkout's pins`).
A checkout without a launcher runs nothing: the Supervisor's look pages SMD once
(`monitor_no_launcher`) and a claim waits `needs_smd:workrunner_checkout_stuck`.

**A change that moves folders is merged with no program due or running.** Most changes reach a workspace
between requests, and a request that is running keeps the checkout where it is, for up to a day. The
library keeper does not: it starts at minute 23 of each hour, runs for up to 20 minutes, and loads some
of its code late, so a pull that moves a folder under it ends that pass. A request older than a day is
moved under in the same way. So before the merge of such a change:

1. On the workspace, no request runs: the listing (above, "Where every request stands") has no `open` line.
2. No program is due before the pull: the merge lands between minutes 45 and 15 of the hour, and the
   workspace pulls at its next look, within five minutes.
3. After it, the next look in `~/logs/monitor.log` says neither `Traceback` nor `not at the checkout's pins`. The second
   means the new venv is not made yet: requests go on meanwhile, and the line above it says why.

The schedule is the image's own file (`crontab` on smd-ops, `crontab-workspace` on a
client workspace). Every boot writes it whole to `~/.crontab` (`bin/ops-schedule
install`), less the names in `~/schedules-off`, one a line. Do not edit the crontab by
hand: `ops-schedule off <script>` and `on <script>` change that list and take effect at
once. A line somebody commented out in `~/.crontab` all the same is read at the
next boot and put on the list. The file a Machine had before this is kept beside it as
`~/.crontab.old-<time>`.

**Deploying this image, once: the workspace first, then smd-ops.** smd-ops calls
the workspace's scripts by their new names, which a workspace on the older image does
not have; a new workspace answers to both. Before each, with no request running:
the Machine's checkout holds `operator/ops-machine/run`
(`ls -l ~/dev/ss-console/operator/ops-machine/run`), and `crontab -l | diff - ~/.crontab`
prints nothing. A line stopped with `crontab -e` is only in the running Machine, not in
`~/.crontab`, and no reboot or deploy keeps it: comment it out in `~/.crontab` too, and
the new image carries it over.

Then compare the live lines of the volume's schedule with the file the new image
installs, read from the checkout: `crontab-workspace` on a workspace, `crontab` on smd-ops.
As ops, before each of the two deploys:

```bash
live() { grep -E '^[[:space:]]*[^#[:space:]]' "$1" | sort; }
diff <(live ~/.crontab) <(live ~/dev/ss-console/operator/ops-machine/crontab-workspace)
```

The new image writes its own file over whatever is there, so settle every difference
before deploying. Expected: a script by its old name on one side and its new name on the
other, and (on the workspace) the library keeper pointed at the checkout's copy. A line only
on the volume is lost unless it goes into the image's file first; a line only in the image's
file starts running at the deploy, so one that was stopped by deleting it is stopped
again with `# ` and the line in `~/.crontab`. After each:

1. `ops-selftest`: every line PASS, among them the launcher, the schedule and, on
   the workspace, the walls (as `walled`) and the agent's canary.
2. `ops-schedule list`: every line `on`, less what was stopped before the deploy.
3. On the workspace, the next look in `~/logs/monitor.log` has no `no launcher`; on
   smd-ops, `ops-coordinator-tick --probe` passes for each workspace and
   `~/logs/finisher-tick.log` moves within two minutes.

Going back to the image before is safe in the same way, smd-ops first: it finds none of
its lines in the crontab by name and adds them, and one that is off is left off.

## The workspace's python

Every task-program task runs in the workspace's jobs venv,
`~/dev/ss-console/operator/runners/tasks/.venv`, made by `bin/ops-tasks-venv`
(which `bin/ops-bootstrap` runs): the pinned third-party set with its hashes,
then our own packages (the task programs, the Smokeball connector, the records
contract and the SDK) installed EDITABLE, so a `git pull` keeps them current.
It writes the sha256 of the pin file it installed beside the venv
(`.jobs-pins.sha256`) once the install has finished (it removes the old one
first, so an install stopped part way reads as stale). It changes nothing in a
venv that is already right: the pins the checkout's, our own packages read from
the checkout, and every module any kind of work imports importable, the pinned
third-party ones too (the lists are `lane_python.py`'s `NEEDED`, the one place
they are written), and no copy of a package of ours in its site-packages. A
plain (not editable) install of the operator project or a wheel leaves such
copies (`workrunner`, `packs` and the rest that `operator/pyproject.toml`
builds); they are stale from the next pull, and a child started without the
runner's PYTHONPATH would run them. A refresh removes each one, by its
distribution where that is one of our projects, else its folder
(`lane_python.py --copies` lists them). A copy another distribution owns (a
third party's folder that shares one of our names) is never removed, and neither
is one of ours whose listed files reach outside the venv's site-packages (a
folder of it replaced by a link into the checkout, say: uninstalling it would
delete through the link, the checkout's own code among what it reaches); its
`conflict` line ends `(its files reach outside site-packages)`, and the fix is
to remove the link, then run the refresh again. Anything
left, or a removal that failed, stops the refresh before it installs, naming
it, and the task waits `needs_smd:workrunner_stale_install`: as ops, read the
`installed copies remain` lines in the run's log and remove or uninstall what
they name by hand.

Before the driver starts, `bin/ops-coordinator-run`:

- brings the checkout to main (`bin/ops-checkout-lib.sh`, the helper the
  tick moves smd-ops's checkout with), and runs only on a commit main had: the
  checkout on main (any other branch waits, even one whose own pull would
  land), no tracked file changed (untracked files do not count), and no commit
  of its own (its HEAD an ancestor of `origin/main`). It then fetches origin's
  main, bounded (a stalled transfer after a minute, the whole fetch after 5
  minutes), and fast-forwards to it. While another firm request runs from the
  checkout it is not moved, and this one runs on the commit it has: the running
  request's agents read their pages and code from there until they end
  (`requests_running` in the helper, which `bin/ops-supervisor` and `bin/ops-start`
  ask too). The log says `not moved: a request runs from this checkout`, and the
  checkout moves the next time none runs, or once it has not moved for a day (a
  run that long is hung). When the fetch fails (the network,
  GitHub), the task runs on the commit it has and the log says
  `fetch failed, running on <commit>`, but only while a fetch worked within the
  last day (`.git/smd-workrunner-fetched`, touched after each good fetch; git
  rewrites `FETCH_HEAD` on a failed fetch too). Anything else, or a checkout
  without `operator/document_deliverables/support/lane_python.py`, is never run on: the
  task waits `needs_smd:workrunner_checkout_stuck`, and the run's log
  (`~/logs/workrunner-<task>-a<n>.log`) says which check stopped it;
- asks the jobs venv whether it can run the claimed task's own kind of work
  (`python -m document_deliverables.support.lane_python --check-kind <kind>`): every
  module the kind of work imports, our own packages read from the checkout (the runner
  itself too), no copy of ours installed in the venv even where the checkout
  shadows it, and the pins the checkout's. A chronology is never held for the
  records contract.
  If not, it runs `ops-tasks-venv`, all under one lock beside the venv
  (`.venv.lock`, ignored by git), so a second claim checks again there and
  never refreshes under another task's check. Still not right, the task waits
  `needs_smd:workrunner_no_jobs_venv` (no venv) or
  `needs_smd:workrunner_stale_install` (a refresh that failed: a package
  index unreachable, a full disk). A lock not had in 15 minutes is its own
  wait, `needs_smd:workrunner_lock_timeout`.

The lock covers the check and the refresh, not a running task. A refresh that a
changed pin set starts (another claim's check, after a merge that moved
`operator/requirements/jobs.txt`) can replace third-party packages under a task
whose driver is already running, as a pull changes our own source under it.
Both are the same exposure, kept small because a pin change is rare and a step
imports what it needs when it starts.

These are waits, not holds: no attempt is counted, team@ is mailed once, and
the task is offered again within the hour, each offer fetching and refreshing
again, so a passing failure clears on its own. The four are one family to the
claim (`workrunner_environment`): a cause that changes between offers is not
mailed again, and the mail and the run's log name the cause. There is no
fallback to any other python.

Bringing a workspace onto this, once, after the change merges. The order
matters: the refresh goes first, by hand from the checkout, while nothing runs.
The old installed `ops-coordinator-run` runs fine on an editable venv, so doing
it first leaves no window in which a task meets a half-moved setup.

1. As ops on the workspace (`fly ssh console -a ops-<slug> -u ops`), with no
   task-program claim running (`/opt/ops/bin/ops-coordinator-take list`; the update
   below restarts the Machine): check the venv is Python 3.13 and owned by ops
   (`~/dev/ss-console/operator/runners/tasks/.venv/bin/python -V`,
   `stat -c %U` on it), that the checkout is on main and clean
   (`git -C ~/dev/ss-console status -sb`), and that git answers
   (`git --version`; the runner uses `git -C` and
   `merge-base --is-ancestor`, which every git still shipped has).
2. `git -C ~/dev/ss-console pull --ff-only` (by hand, on main), and confirm the change is in it
   (`git -C ~/dev/ss-console merge-base --is-ancestor <merge commit> HEAD`).
3. Refresh from the checkout:
   `~/dev/ss-console/operator/ops-machine/bin/ops-tasks-venv`. It prints
   `jobs venv ready` (and `jobs venv current` on any rerun). Check, with no
   PYTHONPATH, that
   `.venv/bin/python -c 'import tasks, smokeball_connector, records_contract; print(tasks.__file__, smokeball_connector.__file__, records_contract.__file__)'`
   prints paths under `~/dev/ss-console/operator`, and that from
   `~/dev/ss-console/operator`,
   `PYTHONPATH="$PWD" runners/tasks/.venv/bin/python -m document_deliverables.support.lane_python --check-kind discovery_response`
   and the same with `--check-kind medical_chronology` both exit 0.
4. Make the first good-fetch mark the runner's way, so a network blip at the
   first claim after the update runs the task on main's commit instead of
   making it wait:
   `git -C ~/dev/ss-console fetch -q origin main && touch ~/dev/ss-console/.git/smd-workrunner-fetched`,
   then `ls -l ~/dev/ss-console/.git/smd-workrunner-fetched` shows it.
5. Then, from a laptop, with nothing running:
   `operator/ops-machine/bin/ops-workspace update <slug>`. Check that
   `/opt/ops/bin/ops-tasks-venv` exists, `grep lane_ok /opt/ops/bin/ops-coordinator-run`
   finds it, and `ops-selftest` passes.
6. On the next real claim, `~/logs/workrunner-<task>-a1.log` shows the checkout
   line and no `ops-tasks-venv failed`, and no claim waits
   `needs_smd:workrunner_stale_install` or `needs_smd:workrunner_no_jobs_venv`.

## A job waiting on SMD

A task-program run can end waiting on SMD, with nothing sent to the firm:

- `WORKRUNNER_END <task> waiting_allowance:<n>_pages,<n>_left,<n>_approved`:
  reading the task would go past the firm's page allowance. Never on a seat
  whose customer.yaml carries `limits.mode: proceed`:
  there the task goes on, and the pages past the allowance are approved by the
  setting (`workspace_task approve-standing`, by "standing setting ...").
- `WORKRUNNER_END <task> needs_smd:<code>`: it needs an answer only SMD can
  give for now.

The claim ends `waiting`. No attempt is counted. `team@` gets an email,
`[SMD Ops] Finisher waiting on SMD: <workspace> <kind> <ref>`, with the task id,
the code and the counts, when the wait begins, and the same email again every
3 days while it lasts, its subject ending `(waiting N days)`. The allowance
wait is one code whatever its counts, and each `needs_smd` code is its own. The
claim is offered again at most once an hour, however long the wait
(`start` answers `WAITING <task> <reason> <due>` until then), and those offers
send nothing. A wait does not hold a second chronology back, and repeating it
never ends in `workrunner_no_progress`. When a later run ends any other way,
the wait is cleared, so a new wait after that is emailed at once.
`ops-coordinator-take waiting` (and `ops-selftest`) prints how many chronologies
on the workspace wait on SMD and the oldest wait's age in days.

What clears it:

| Wait                                                                                                           | What to do                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| -------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `waiting_allowance`                                                                                            | Approve the pages on the seat, as root with the jobs venv: `python -m tasks.medchron.allowance approve <task> --by NAME` (`--dry-run` first; `decline` refuses them). The 2026-10-28 entry in the handbook's incident-response page says what the approval records. The workspace takes the task again within the hour.                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `needs_smd:<code>`                                                                                             | The code names what is missing (for example `example_needed`: the firm's Document Library has no chronology base or example; `no_new_records`: an update found no records newer than the delivered chronology; `named_file_not_read`: a file the request names could not be read). Settle it, and the workspace looks again within the hour.                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `needs_smd:workrunner_checkout_stuck`                                                                          | The workspace's `~/dev/ss-console` is not on a commit main had, or cannot fetch. The run's log (`~/logs/workrunner-<task>-a<n>.log`) names the check. As ops on the workspace: `git -C ~/dev/ss-console status`; put changes and any commit of its own on a branch, back on main; or, for a fetch that has failed for a day, `git -C ~/dev/ss-console fetch origin main` and fix what it prints (the network, the credential). The next offer runs the task. A stale git lock (the log says `cannot lock ref ... File exists` or `Unable to create ... index.lock`) does not show in `git status`: with no git process running (`pgrep -u ops git` prints nothing), remove the `.lock` file under `~/dev/ss-console/.git` that the log names, and the next offer runs. |
| `needs_smd:workrunner_no_subscription`                                                                         | No Claude subscription account that works for the agent, on a Machine with no client key: `sudo -n /opt/ops/bin/walled-agent --accounts` prints no letter, or every account's token was refused (the run's log). A client workspace never waits this way: its `--accounts` answers `CLIENT_KEY`; if it does not, its `~/.ops-secrets` has lost the key (check `OPS_TOOL_ANTHROPIC_API_KEY` is a Fly secret, then restart).                                                                                                                                                                                                                                                                                                                                             |
| `needs_smd:workrunner_no_client_key`                                                                           | A client workspace that has lost its key: `sudo -n /opt/ops/bin/walled-agent --accounts` answers `NO_CLIENT_KEY` (exit 5). Set the Fly secret `OPS_TOOL_ANTHROPIC_API_KEY` on the workspace app and restart it; the next offer runs the canary on the key and then the task. Never stage subscription tokens instead.                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `needs_smd:workrunner_canary_failed`                                                                           | The walled agent's canary has not passed on this image. As ops: `sudo -n /opt/ops/bin/walled-agent --canary` and read its FAIL line (no account, the agent not on the credential it should be: the client's key on a client workspace, the subscription elsewhere; or the no-network python without python-docx). Fix that; the next offer runs the canary again and then the task.                                                                                                                                                                                                                                                                                                                                                                                    |
| `needs_smd:workrunner_no_jobs_venv`, `needs_smd:workrunner_stale_install`, `needs_smd:workrunner_lock_timeout` | The jobs venv is absent, could not be refreshed, or its lock was held past 15 minutes. As ops on the workspace: `/opt/ops/bin/ops-coordinator-take list` for a claim still refreshing, then `/opt/ops/bin/ops-tasks-venv ~/dev/ss-console`, read what it prints (a package index or the disk) and fix that. For `installed copies remain`, remove what it names. For a `conflict ... (its files reach outside site-packages)` line, a link in the jobs venv leads into the checkout or outside the venv: remove that link by hand. A `conflict` line without that ending is another distribution's folder (see "The workspace's python"). Then run it again until it says `jobs venv ready` or `current`. The next offer runs the task.                                |

## A held claim

The email reads `[SMD Ops] Finisher held: <workspace> drafting job <ref>` (for
a chronology, `... medical chronology <ref>`) and
names the task id, its kind, the attempts used and why it held:

| Reason                      | Meaning                                                                                                                                                                                                                                                                                    |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `expired`                   | Two attempts were cut off (the Machine stopped or the runner died) without recording an end.                                                                                                                                                                                               |
| `crash_rc<N>`               | The session exited with code N. A task-program run killed this way (or stopped at its memory ceiling) with nothing filed and attempt 1 is not held: it ends `retry` and the next tick runs attempt 2 of the same task, unmailed. Held only after a filing began, or on attempt 2.          |
| `workrunner_kind_removed`   | The workspace no longer runs this kind of task, and this claim was left from before. It needs a hand finish; check the matter and the thread first, since it may be old. Ending `_filed`: a filing had begun, so check the matter before anything is made by hand.                         |
| `workrunner_no_progress`    | A medical chronology stopped at the same point three runs in a row, over at least 30 minutes. Check `~/workrunner/<task>/filed.json` first.                                                                                                                                                |
| `workrunner_memory_ceiling` | DO NOT FINISH BY HAND. A task passed its memory ceiling (40% of the workspace, or `OPS_WORKRUNNER_MEMORY_MB`) and was stopped before the kernel could kill the box's other tasks; a filing may be on the matter. Read its log, then check `~/workrunner/<task>/filed.json` and the matter. |

Read the claims and the attempt's log on the workspace (codes and ids only):

```bash
fly ssh console -a ops-<slug> -u ops -C "/opt/ops/bin/ops-coordinator-take list"
fly ssh console -a ops-<slug> -u ops -C "tail -20 /home/ops/logs/finisher-<task>-a<attempt>.log"
```

A held claim is final: it is never tried again. A held ending of the work that filed nothing reaches this
email only when it could not be handed to the workspace (an ask only SMD decides, or the row could not open; the
attempt's log says `hand-over not opened` and why); otherwise the workspace has it. Where the email says "Do not
finish by hand", check the ledger and the matter first: a hand delivery would
file beside the Operator's. Every other reason: finish the task by hand
([drafting-deliver-by-smd](drafting-deliver-by-smd.md)).

## Troubleshooting: the tick cannot reach a workspace

Read `~/logs/finisher-tick.log` on smd-ops. Two lines look alike and mean
different things:

| Line                                                                           | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<ws>: cannot list Machines for ops-<slug> (fly failed: rc=N <error>)`         | `fly machine list` failed or printed no list, so the tick does not know whether the workspace is up. It is counted down for that tick: nothing is started and no held claim is read. The text after `rc=` is fly's own error with any token masked. "no access token available" means the tick ran without `OPS_FLY_TOKEN__<SUFFIX>`: check that `~/.fly-tokens` holds it; an expired or revoked token reads as a fly auth error.                                                                                                                                                                                                                                             |
| `previous tick still running: lock held by pid <n> since <time> (<m> minutes)` | The tick before this one has not finished, so this one did nothing. Normal now and then: a tick that wakes a stopped workspace can take minutes. Ending in `past the 45-minute bound`, the tick is stuck, and the hourly triage (`bin/ops-triage`) emails `team@` once for it ("[SMD Ops] Waiting client requests are not being started"): on smd-ops, `ps -o pid,etime,args -p <n>` shows it; kill it and the next tick runs. `ops-coordinator-tick --stuck` answers the same question by hand. Only the tick itself holds the lock (`bin/ops-lock-run`), so nothing it starts (fly's background agent) can keep it, as one kept the triage's for two days in December 2026. |
| `<ws>: no answer in 120s; not asked again until the next tick`                 | A `fly` call to the workspace did not answer in its time and was stopped (`bin/ops-bounded`; until 2026-12-16 nothing stopped one, and a single call held the tick for hours). The tick goes on to the other workspaces and the next one asks again. A start stopped this way may have claimed its task; the next tick's answer is then `BUSY`, and the task is not started twice. Every tick for an hour: check the workspace with `fly machine list` and Fly's status page.                                                                                                                                                                                                 |
| `<ws>: ops-<slug> has no Machine`                                              | fly answered and the app has no Machine at all. The workspace was destroyed or never created: check `fly machine list -a ops-<slug>` and the workspace's entry in `workspaces.json`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |

`ops-selftest` on smd-ops runs the same lookup in the empty environment cron
gives the tick (`ops-coordinator-tick --probe`) and prints a `PASS` or `FAIL
finisher` line for each workspace with a kind switched on.

## Stop it

- **One workspace, one kind:** remove the kind from `enabled_kinds` (above).
- **Everything, now:** on smd-ops, as ops, `ops-schedule off ops-coordinator-tick`.
  It is off at once and stays off across reboots and deploys until
  `ops-schedule on ops-coordinator-tick`. On a client workspace,
  `ops-schedule off ops-supervisor` stops new Coordinators there the same way. `ops-schedule list`
  says what is on and off (and `ops-selftest` prints each one that is off).
- **A running run:** on the workspace,
  `fly ssh console -a ops-<slug> -C "pkill -u walled"` (root). The attempt
  ends `crash_rc<N>`; attempt 1 with nothing filed is run again, so to stop a
  task for good remove its kind from `enabled_kinds` too.
