# The workspace's job pickup (the finisher's tick and claims)

**What it does.** A job the firm's seat holds for its workspace (a drafting job,
a chronology, a demand, a records request, the negotiation watch's slot, a
hand-over row) is taken by the work runner on that client's ops workspace
within about 2 minutes, and one that waited behind another on its matter
within about 2 minutes of that one ending. The runner does the job and the seat files it and
replies as the Operator. The scripts are named for the drafting finisher, which
they once started: the finisher is removed (seat half 2026-12-12, #4576;
workspace half the same day), and its tick, claims and walled user now serve the
work runner only.

Nothing starts until a kind is switched on for a workspace
(`workrunner.enabled_kinds` in `operator/ops-machine/workspaces.json`, the
handbook's "Client Ops Workspaces" page). Every kind is off by default.

## The parts

| Part                                         | Where it runs                        | What it does                                                                                                                                                                                                                                                                                                                                                                       |
| -------------------------------------------- | ------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `operator/ops-machine/bin/ops-finisher-tick` | smd-ops, cron every 2 minutes        | No model. First brings smd-ops's checkout to main's newest (below, "How the tick keeps its checkout current"). Lists the candidates (`finisher/candidates.py`, the seat's ledger read through the runtime-read seam), wakes each workspace that has one, hands each job to `ops-finisher-claim start`, and mails each held claim once. Log: `~/logs/finisher-tick.log` on smd-ops. |
| `finisher/candidates.py`                     | smd-ops                              | A job is a candidate when the seat holds it for the workspace and its kind is in `workrunner.enabled_kinds` (each lane's rule is in the module's docstring), or it is an open hand-over row of a reason the workspace's `handover.reasons` lists.                                                                                                                                  |
| `bin/ops-finisher-claim`                     | the workspace, as ops                | Claims: disk floor (4096 MB free on `/home/ops`), one claim per job, at most 2 attempts, a running claim older than the wall clock plus its grace is expired. Starts `bin/ops-workrunner-run` under `ops-job`, so the idle stop leaves the Machine up.                                                                                                                             |
| `bin/workrunner-agent`                       | the workspace, as root, via sudo     | One run of the work runner's agent, walled as the unix user `finisher` (below, "The work runner's agent runs on the firm's own key").                                                                                                                                                                                                                                              |
| `bin/finisher-walls`                         | the workspace, as finisher, via sudo | Proves that user's walls; `ops-selftest` runs it.                                                                                                                                                                                                                                                                                                                                  |

**The walls.** The agent runs as a separate unix user, `finisher`. `/home/ops` is
0700, so it cannot read the Captain's Claude login, the seat token or anything
else there. `fly` and `gh` are 0750 root:ops, so it cannot run them. Its sudo
rule (`finisher/sudoers`) gives it nothing. Its job dir, `/home/finisher/jobs`,
is a bind mount of `/home/ops/finisher-jobs`, so the matter text it reads stays
on the encrypted volume. `ops-selftest` proves each wall as that user (its
`finisher:` lines, from `bin/finisher-walls`).

## Switch a kind on (or off)

1. Rehearse the kind at $0 on saved inputs, then run the workspace's self-test
   and read its `finisher:` and `workrunner-agent:` lines (all PASS):
   `fly ssh console -a ops-<slug> -u ops -C /opt/ops/bin/ops-selftest`.
2. In a reviewed PR, add the kind to that workspace's `workrunner.enabled_kinds`
   in `operator/ops-machine/workspaces.json`, and revoke the seat's lane proof
   for it with `taken_by: workrunner`, so the seat holds the job for the workspace.
3. After it merges, the next tick reads it (within ten minutes): each tick
   first brings smd-ops's checkout to main's newest. Off is the same edit with
   the kind removed.

### How the tick keeps its checkout current

The tick reads `workspaces.json` and runs `candidates.py` from smd-ops's
`~/dev/ss-console`. Before it reads either, it fetches origin's main (bounded:
2 minutes) and moves that checkout to it, with the same helper the work runner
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

## The work runner's medical chronology

The same tick and claims also start the work runner (`bin/ops-workrunner-run`)
on a request still waiting on the seat, for the kinds in a workspace's
`workrunner.enabled_kinds` (the handbook's "Client Ops Workspaces" page). Two
of those kinds are the medical chronology: `medical_chronology` (a new one) and
`revise_medical_chronology` (new records added to a delivered one). No
workspace lists either yet.

- **Which requests.** `candidates.py` reads the chronology's own seat rows
  (`MEDCHRON_JOB_*`). A chronology is offered when its newest row is the seat
  runner's same-state SUBMITTED note `lane_unproven: medical-chronology-maintainer`
  (new) or `lane_unproven: medical-chronology-maintainer.update_delivered`
  (update), written because that lane's proof is revoked on the seat, or a
  RUNNING row whose reason starts `workrunner` (the workspace already has it,
  an open take). Never a redo (`redo_of` on its first row), never a job the
  seat's own route is running, holding or has ended. A waiting request is read
  from the last 8 days; an open take is found at any age: the seat's chronology
  ledger (the `medchron_jobs` read) lists it, the audit read then starts at its
  submission, and its kind comes from the take row,
  `workrunner: taken by the firm's workspace (<lane key>)`.
- **One at a time.** A kind in one of the claim's one-at-a-time groups
  (`ONE_AT_A_TIME` in `ops-finisher-claim`, the one place a group is written;
  two groups: `chronology`, the two chronology kinds, and `negotiation`, the
  negotiation watch's slot) runs one claim at a time per workspace: for a
  second, `ops-finisher-claim start` answers `WAIT <job> <group> <other job>`
  (for a chronology, `WAIT <job> chronology <other job>`) while another of its
  group has a live
  claim on that workspace: running, continuing or retrying. One asked
  of the firm or waiting on SMD does not count, since those waits can last
  days. A kind in no group (the document kinds) is not counted.
- **Continue.** A run that stops at a safe point (40 minutes before its wall, or
  on a usage limit) ends `WORKRUNNER_END <job> continue:<progress marker>`;
  the claim is released as `continue` with no attempt counted and nothing
  mailed, and the next tick starts the same attempt again. The same marker
  three times running, over at least 30 minutes since it was first reported,
  ends it held `workrunner_no_progress`; a shorter run of the same marker (a
  seat restart of a few minutes, with the tick every 2 minutes) goes on.
- **An abandoned claim.** A work-runner claim between runs (`continue` or
  `retry`) whose job the seat no longer offers (stopped, delivered by hand,
  its take ended) ends held `workrunner_claim_stale`, mailed once, and frees
  the workspace's one chronology place, on a tick that has read the seat and
  does not offer it (`ops-finisher-claim orphans <offered jobs>`). That is the
  only way such a claim ends without being started: never for its age, and
  never on a `SKIP` (disk floor) or `WAIT` answer, so a seat the tick cannot
  read or a full disk only delays it. A running claim is never ended this way.
- **A usage limit.** A run stopped by the Claude accounts' usage limit ends
  `WORKRUNNER_END <job> waiting_usage:<marker>`. The claim waits with no attempt
  counted and is offered again after 30 minutes. It never counts toward
  `workrunner_no_progress`, it is not emailed at first, and only when the same
  marker has waited 3 hours is one email sent,
  `[SMD Ops] Finisher waiting on SMD: <workspace> <kind> <ref> usage limit`.
- **A restart.** The claim records the Machine's boot id. A running chronology
  claim from an earlier boot whose job has no `filed.json` or `delivered.json`
  in `~/workrunner/<job>/` is started again at once, same attempt, and never
  ended `workrunner_claim_stale`. With a filing begun, it expires as before
  and is mailed "do not finish by hand".

## The work runner's agent runs on the firm's own key

Since 2026-12-11 the workspace's agent runs on the firm's own metered Anthropic
key and never on SMD's Claude subscription (the Captain, 2026-12-11: "yes, move
the workspace to API billing", reversing 2026-12-07 for client workspaces;
Anthropic's consumer terms allow automated use of a subscription only through
an API key). A Machine is a client workspace when `/home/ops/.ops-secrets`
holds `ANTHROPIC_API_KEY` (the entrypoint writes it from the workspace's
`OPS_TOOL_ANTHROPIC_API_KEY`); the claude shim and the wrapper decide the same
way, from that file, never from a name.

- `sudo -n /opt/ops/bin/workrunner-agent --accounts` answers
  `CLIENT_KEY ... usage: workrunner-agent <inputs_dir> <out_dir> <budget_usd>
<timeout_s>` (exit 2). The runner reads that as the metered wrapper: it
  reserves from the job's cost cap, passes the run's own spending bound as a
  dollar budget (at most $50 a run, `WALLED_MAX_USD`), and counts the run's
  reported cost (`total_cost_usd` in the agent's JSON result) against the
  job's cap and the month's allowance; the seat is told those cents as for any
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
(exit 5), its canary fails and no pass counts, and the job waits
`needs_smd:workrunner_no_client_key`. The agent never runs on the subscription, whatever
tokens the Machine holds. Set `OPS_TOOL_ANTHROPIC_API_KEY` on the workspace app
and restart.

The workspace does hold the Captain's plan account tokens, for hand work only
(the Captain, 2026-12-13): a session `bin/ops-start` opens for `ops <client>` or
`ops-handoff` runs on them (docs/handbook/ops-machine.md, "The Claude
accounts"). None of that reaches a job. The wrapper looks for the client's key
first and never opens `/home/ops/.claude-oauth` when there is one, so
`--accounts` still answers `CLIENT_KEY`; the shim lists no account to
`OPS_CLAUDE_LIST_ACCOUNTS=1`, which is how the runner asks; and the `finisher`
user cannot read the file (`ops-selftest`: `PASS finisher: cannot read the Max
login`).

### On a Machine with no client key: the subscription

The rest of this section is how the wall runs where there is no client key
(and how client workspaces ran from 2026-12-07 to 2026-12-11). `bin/ops-workrunner-run` takes `ANTHROPIC_API_KEY` out of its own
environment before anything starts, and sudo hands `bin/workrunner-agent`
nothing from ops's environment. The wrapper, as root, reads one account's token
(`CLAUDE_OAUTH_TOKEN_<letter>`) from `/home/ops/.claude-oauth`, the file the
entrypoint writes for the claude shim, and gives the agent that token alone.
The finisher user never reads the file or any other account's token. The
token goes in the agent's environment only, never on a command line (the
agent is started as `finisher` directly), and only a token made of letters,
digits, `-` and `_` is taken.

The agent and the programs it starts can read their own environment, the token
included. So before anything leaves the job dir, the wrapper scans every file
the run left and the run's result for that token and for anything shaped like
an Anthropic key (`sk-ant-`). On a match nothing is copied back, the result is
not kept, and the job is held for SMD: the claim ends held
`workrunner_help_credential_in_output`, mailed to team@. Nothing of that run
reaches the firm. Look at the run's log; the files never left the job dir,
which was removed.

An account whose token is refused (expired, revoked, mistyped) is passed over
without being marked used up; with none working the job waits
`needs_smd:workrunner_no_subscription`.

Which account: the runner asks the wrapper which accounts it holds a token for
(`sudo -n /opt/ops/bin/workrunner-agent --accounts`, names only, in the
Machine's order), and picks and marks them with `ops-claude-accounts`, as the
shim and its watcher do. A run that meets its account's usage limit marks that
account used up and goes on the next one; with every one used up the job waits
`waiting_usage` (above). The stored `/login` is not used by the wall.

What bounds a run: its wall clock, its turn cap and the account's usage limit.
Not dollars: a run on the subscription settles at 0 against the job's cost cap
and the month allowance, and what it reports it would have cost is kept on the
run as `subscription_notional_micros`, information only, in the workspace's
own runner record; it is never sent to the seat. The seat is told metered cost
only (0 for these runs), so the firm's month budget is untouched, and a
delivered chronology's pages debit the cycle at any cents: the seat's recorder
marks each new delivery `pages_debit` (ADR 0087, amended 2026-12-07; rows
recorded before count as they always did).

With no account to run on (no token in `/home/ops/.claude-oauth`), nothing is
started and the job waits `needs_smd:workrunner_no_subscription`. It never runs
on the firm's key instead.

A workspace whose image is older than its checkout (the image is released after
the change merges) still has the metered wrapper. The runner asks the installed
wrapper first: the old one answers `--accounts` with its usage line, and the job
runs exactly as before, on the firm's key and metered, with one line in the
run's log (`~/logs/workrunner-<job>-a<n>.log`): "workrunner-agent: this
workspace's image has the metered wrapper". So no request waits on the release.
Once the image is released, the subscription is the only path.

**The release gate.** No work-runner job runs on an image until the walled
agent's canary has passed on it. `bin/ops-workrunner-run` asks
`workrunner-agent --canary-passed` before every job; not passed, it runs
`workrunner-agent --canary` once (its lines go to the run's log) and asks
again. Still not passed, the job waits `needs_smd:workrunner_canary_failed`,
mailed once, and the next offer tries again. The canary's last line is one
real run of the agent with a job's own command line and environment, on a
scratch job dir: it must run `/opt/ops/finisher/offline python3` with
python-docx and answer `WR_OK`, on the subscription (`apiKeySource` none).
Every line passing writes a root-owned mark keyed to this image's agent,
wrapper, settings and runner (`/var/lib/smd-finisher/workrunner-canary.json`),
so a new image starts unproven. A checkout whose worker is older than this
wrapper waits `needs_smd:workrunner_checkout_stuck`.

How to tell a client workspace is on the firm's key, as ops on it:
`sudo -n /opt/ops/bin/workrunner-agent --accounts` prints `CLIENT_KEY ...`
(exit 2); and `ops-selftest` shows `PASS workrunner-agent: the agent runs on the
client's key, no subscription token`.

**Release order: the seat before the workspaces.** The seat half (the image, for the chronology ledger's page debit in `operator/workspace_broker/medchron_ledger.py`, and the jobs bundle, for `deliver_by_smd`) is released to a firm's seat BEFORE that firm's workspace gets the image with the subscription wrapper (`bin/ops-workspace update <slug>`). A workspace on the subscription delivers a chronology at 0 cents; an older seat refuses that record after the chronology is filed on the matter, so the firm gets no reply and the delivery goes unrecorded. Check the seat first: it reports the release that carries the change (`fleet status`), and only then update the workspace. On the seat, the image (which adds the `pages_debit` column) lands no later than the jobs bundle: a delivery recorded by the new bundle on an older image loses its flag and counts by its cents only.

**Rollback.** Never revert the ledger and console half (`_DEBITS_SQL` in `medchron_ledger.py`, `monthTotals` in `src/lib/admin/medchron-jobs-read.ts`, and the recorder's `pages_debit`) on its own: that drops the pages of every new 0-cent delivery from the firm's debit and lets later deliveries escape the overage check. To roll back, revert the workspace half (`workrunner-agent`, `worker_cli.py`, `accounts.py`), or put the workspaces back on an image with the metered wrapper; the seat half stays.

A run on the metered wrapper in the window keeps the old rule: the chronology's
delivery record says `metered: true`, and the seat refuses it if it read pages
at 0 cents (its cost went unreported). A run on the subscription says
`metered: false` and is recorded at 0 cents.

## The work runner's negotiation watch

One more kind, `negotiation_offers`, is the negotiation watch's weekday slot.
On for ashton-price since 2026-12-12 (the Captain's order to remove the old route), its seat route
revoked for the work runner in `lane-proofs.yaml`.

- **Which slots.** `candidates.py` reads the lane's own seat rows
  (`NEGOTIATION_JOB_*`) the same way as the chronology's: a slot whose
  submission row was read and that carries the lane-hold note
  `lane_unproven: negotiation-watch`, or that the workspace already holds.
- **A slot.** Three independent reads only name the message that makes each
  offer, demand, counter or acceptance; the kind stages them, and the seat's
  writer (`enter_by_workspace`) decides on the seat what is entered
  (`jobs/negotiation/decide.py`), enters it and emails the firm. A declared
  stop (a read that did not finish) ends the slot failed on the seat and its
  claim held, mailed once; the next slot reads the same documents again.
  A slot whose plan read fails is never given back to wait (a waiting slot
  refuses every later one, "already underway"): its seat row ends failed.
  A plan read that only timed out ends `next_slot:plan_timeout_expired`,
  done and not mailed; the claim is held only when the lane's last three
  slots all ended that way (`ops-finisher-claim`, counted from the claim
  records). A refused plan read ends with its fixed reason,
  `could_not_plan_refused:<code>` (the shared `bad_by`, `no_lane`, `no_job`,
  `not_waiting`, `no_envelope`; the lane read's own, such as
  `no_firm_domain` or `seed_unusable`; `error_broker`, `error_os` or
  `error_value` for an error no read raises on purpose; `unlabelled` for a
  refusal raised without a code or a code outside the one registry,
  `records_contract/plan_refusals.py`, which is ours to fix), held and
  mailed. Any other job
  whose read of the seat timed out with nothing changed ends `continue:`
  and is offered again, held on the third time running.
- **The hold-and-check.** Run
  `python -m workrunner_adapters.seat_job --dry --negotiation --held --seat-app hermes-<slug> --repo <checkout> --out <dir>`.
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
  `python -m workrunner_adapters.seat_job --dry --negotiation --files <id,id,...> --seat-app hermes-<slug> --repo <checkout> --out <dir>`
  (at most twenty file ids). It needs no held set and no job home: the seat
  plans exactly those documents, and the kind runs on them through the real
  slot, on the stub worker by default (no paid call), the seat's writer
  deciding in its dry run. Use it to exercise the kind's own steps at $0 on
  documents you name.
- **Seat commands are bounded on the seat.** Every root command the workspace
  sends under a wait runs under the Machine's own `timeout`, stopped a tenth
  of the wait (at most 30 seconds) before the wait ends
  (`runners/jobs/jobs/seat_bound.py`, the one rule; `seat-probe.sh` applies
  the `SMD_SEAT_TIMEOUT` its caller names, and the shell callers use
  `bin/lib/fly-transport.sh seat_bound_words`), so a read the workspace gives
  up on is stopped on the seat too and never left running there. A probe run
  by hand, with no wait, is unbounded.

## The work runner's hand-over rows

A request the seat has no recipe for can be handed to the firm's workspace by itself.
The seat opens a hand-over row
(`workspace_broker/handover.py`) only for a stop on its allow-list whose reason the seat lists in
`handover_reasons` in its `lane-proofs.yaml`. The tick offers each open row whose reason the workspace lists
in `handover.reasons` in `operator/ops-machine/workspaces.json`, and none while the workspace runner is held
(`workrunner.enabled_kinds` empty); the two lists must agree
(`finisher/tests/test_workrunner_kinds_built.py`).

- A job the workspace ran that ends held on a content failure of its kind is handed over by one rule
  (reason `job_stopped`, 2026-12-14, `workrunner_adapters/handover_stops.py`), which fails closed. The ending
  is parsed by its structure and its code read against the runner's own tables
  (`workrunner/core/states.py`). Who finishes a stop is declared where the stop is defined: every
  `[stops.<code>]` in every `kind.toml` carries `owner = "workspace"` (a content or work failure of the kind)
  or `owner = "smd"` (a safeguard, an ask only SMD decides, a question for the firm, machinery), and one
  function reads it on both sides (`workspace_broker/stop_owners.py`, held to the kinds' files by
  `workrunner_adapters/tests/test_stop_owners.py`). Only a `help_<stop>` declared `workspace`, with nothing filed, is
  offered. A cost or allowance ending, an approval ending, a person's stop, a firm question, a row-state repair
  (`could_not_end:`, `could_not_release:`), machinery, any filing, upload or delivery stage (filing outcome
  unknown counts as filed), a seat reason no kind declares (`held_for_smd`, `held_for_smd_discarded`) and any
  code it cannot place stay SMD's. Adding a stop to a kind means choosing its owner and updating
  `stop_owners.py` (the test prints the tables). The seat judges the stop once more with the same function
  (`workspace_broker/handover.py` `hands_over`), finds the request by the job's id
  in its lane's ledger, and opens the row; the claim ends `done handed_over:<code>`, never mailed. Anything
  else, and a row that could not open, ends held and is mailed as before. A negotiation watch and a note are
  never handed over. One request is handed over once (a second held job finds its row open; one whose row
  already ended is SMD's). A seat-run drafting, chronology or demand job that ends held takes the seat's half
  of the rule.
- Nothing sits unseen: the hourly triage lists a row the workspace has not started an hour after it opened as
  a MISS (`handover_not_started`), and a hand-work task left in `~/inbox` two hours untaken, or taken and
  eight hours with no outbox file, as a MISS (`hand_work_waiting`, `bin/lib/work_health_workspace_tasks.py`).
- A request with no reply and no job at 30 minutes (reason `no_reply`) is handed over by the gateway's
  request-card ticker (`shared/request_cards.py`) instead of sending SMD the NO REPLY alarm; the alarm goes
  out only when the row could not open. A reply the seat sends late, after the row opened, refuses the
  workspace's answer at send, so the firm never gets two.

- The row carries its request email's Graph id and its thread's conversation id (ids only), filled by the
  seat's sweep from the Operator's mailbox (`workspace_broker/handover_mail.py`). The workspace reads the
  request and the thread by those ids, up to its claim, into the job's home only. A later email in the
  same thread before the claim is covered by the row's delivery; after the claim its own row waits until
  the one ahead has ended. A row whose thread is not resolved yet is not offered.
- The claim's kind is `as_asked`, the general kind (`operator/packs/general/kinds/as_asked`), carried by
  `workrunner_adapters/handover_job.py` under the kind's own wall (`[limits] wall_s`, one hour). It waits
  while another live hand-over is on the same matter or thread (the candidate line's keys, hashes of the
  row's matter number and conversation id), while any recipe document job is live (its claim knows no
  matter, so both could file on one), and while any claim of the `documents` group of `ops-finisher-claim`
  waits on a usage limit. Hand-overs on different matters run side by side; one whose matter is not settled
  yet waits on no other hand-over by matter, and its finish files once, read back. A tick that passes no keys
  at all (one from before 2026-12-15) holds it on any live claim of the group, as before.
- Delivered: the seat records it and the broker sends the Operator's one reply in code (`job_note_send`,
  kind `handover_job`). Nothing for SMD to do.
- Could not: the row goes back to SMD on the seat and SMD is paged there (`proof:smd_owed`); the claim ends
  `done could_not:<code>` and is never taken again. What the agent saw is kept in
  `~/workrunner/<row id>/could_not.seen` on the workspace; finish the request by hand from there.
  The run also leaves one waiting task for it, `~/inbox/pending-<stamp>-<row id>.md` (ids and the code, never
  the request's words), which opens as a hand-work session on the next `ops <client>`; nothing scheduled opens
  it, and `ops-sweep` never deletes it unopened. One task per row: `~/workrunner/<row id>/hand-work.task`
  marks it left.
  A recipe job whose stop is SMD's hand work ends the same way (`workrunner_adapters/seat_order.py`
  `ending`; today the discovery set's form alone with no served copy stocked, `could_not:form_not_stocked`):
  the firm is asked and told nothing, the seat job stays open, and the run leaves the same task, which also
  names `~/workrunner/<job id>/hand-work.order.json`, the job's matter and order (parties and sets) as codes.
  Fill the form and file and deliver it from there.
- Any other ending (a usage limit, the seat unreachable) waits for the next offer; the seat's own deadline
  (three hours from opening) ends the row and pages if it never finishes.

Piece 0, the $0 test that can kill it, runs on the workspace over the kept cases:
`cd ~/dev/ss-console/operator && PYTHONPATH=.:runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.handover_score ~/cases`.
The second reader's verdict on each candidate is done by hand on the subscription (a hand-work session) and
saved beside it as `check-<name>.json`. `--read` runs that read on the walled agent, which on the firm's
workspace bills the firm's own key, so there it is refused (`workrunner_adapters/paid_guard.py`).
It reads `~/cases` as ops-case-save keeps it (`<lane>/<job>/miss.json`, the document kind from `miss.json`,
the seat's class read as the pack's kind by `seat_job.KIND_OF`);
each case scores from `request.txt`, `prior.docx`, `final.docx`, `wrong*.docx` and `label-<wrong>.json`
(read first) kept beside its `miss.json`, with the matter's files in `matter/`, the firm's rules in
`rules.txt` and its base and examples in `base/` and `examples/`: the second read is given exactly what the
live one gets (the hand-over flow's `READS` under its `AS` names). A case keeps its document class in
one place, whatever made it: `miss.json`'s `kind` (`workrunner_adapters/case_class.py`). A failed job's
case gets it from ops-case-save `save` as ops-triage calls it; a case laid by hand is made with
`ops-case-save lay <lane> <case> --class <class>` (the class is required), and a folder already laid is
stamped with `ops-case-save class <lane> <case> <class>`. Both refuse a class no pack kind does (the seat
job's own table, `seat_job.KIND_OF`, and the pack's kind folders; a revision is `<class>.revise`). A case
whose kind does not read (no `miss.json`, or the lane's name in place of a class) is
`unreplayable:no_kind`: stamp it with its class, then run `handover_score ~/cases` with no `--read`
(on the firm's workspace `--read` is a paid run on the firm's key) for the code verdicts and which cases
are now replayable. The reader's verdict on the workspace is done by hand, on the subscription, and saved
beside the case as `check-<name>.json`. One without its matter
files or rules, or a revision without its delivered document, is `unreplayable` for the reader, and a
`HANDOVER_CASE <lane>/<job> unreplayable:<reasons>` line names each. Code's verdict and the reader's are
counted apart, and a wrong result is caught when either refuses it. A case kept with its codes alone is
counted `no_documents`. The
second read runs in folders under `~/workrunner/score` (`--work-dir`), the only root the walled wrapper
takes. A read that could not read an input is counted `cannot_read`, never a refusal. It must print
`HANDOVER_SCORE PASS`. The shared check is filing's own (the scrub, the marks and the law pack's format
check), and the line ends `shared_check=available`.

### A staged hand-over (filed only after a person's check)

Until the hand-over's own check is proven (a $0 proof on 2026-12-15 had its second reader pass 8 of 9 flawed
results), a workspace's `handover.file` in `operator/ops-machine/workspaces.json` is `staged`; a missing key
or an unreadable file counts as staged, and only `live` files and replies by itself
(`workrunner_adapters/handover_staged.py`). Staged, the run does every step but files nothing and sends no
reply: each filing is held as a dry sitting holds it, and the row's delivery, which sends the Operator's one
reply, is never called. Each held filing is kept on disk as it is held (`staged/held.json`, under an id stable
for that document), so a run cut short and resumed keeps every filing it held. The mode is the row's: it is
written in the row's home on its first run (`file-mode`), so a row started staged stays staged until its finish,
whatever the switch says later. The claim ends `done staged_for_check`. The run leaves `~/workrunner/<row id>/staged/`: `staged.json` (each held file's
name, sha256 and target, the record the delivery would be given, and the reply code would send), the held
files in `filed/`, and the finish's manifest. It marks the row staged on the seat (`handover_stage`): the row
stays open and the workspace's, and its deadline moves to 72 hours from the staging
(`handover.STAGED_DEADLINE`), so the 3-hour clock never ends a result that only waits on the check. It also
leaves one task, `~/inbox/pending-<stamp>-<row id>.md`, which opens as a hand-work session on the next
`ops <client>` and names the one finish command:

```bash
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.seat_job <row id> --finish-from ~/workrunner/<row id>/staged --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner
```

Read the request and every held file against it first. The finish (`workrunner_adapters/handover_finish.py`)
goes through `finish_from.py`'s checked route: refused while the claim is open, when a held file or the record
changed since the run, or when the row is no longer open and the workspace's. The reply may name only what the
finish files and reads back, or what is already on the matter at that sha256: a record that names anything
else ends the row back to SMD, paged, and nothing is filed or sent. Then each document is filed once, its
intent written before it is sent and read back by sha256 (receipts in `~/workrunner/<row id>/finish/`), and
the row's delivery is asked once, which sends the one reply. A reply that did not go leaves the row closed:
run the finish again and it asks the seat for that same reply once more (the seat sends a row's reply at most
once). Delivered, the row's task is set aside. The seat holds the same rule for every hand-over delivery,
staged or live: before it records one or asks for its reply, root's `jobs.handover_seat deliver` reads back each
named file by id on the row's matter and confirms its sha256; a file not there at that sha ends the row back to
SMD, paged, and nothing is recorded or replied (a matter it cannot read refuses and ends nothing).

If the check fails, file nothing: end the row back to SMD and set the task aside with
`workrunner_adapters.hand_closed <row id> --why check_failed --seat-app hermes-<slug> --end-row check_blocked`,
then finish it by hand. The hourly triage reads the seat's row by one rule: while it is open and the
workspace's it is listed as waiting on SMD's check, and a MISS (`handover_staged_waiting`) once it has waited
an hour; it is gone however the row ends (delivered, ended back to SMD, closed in `work-health-closed.yaml`).
The seat needs the release with the `handover_stage` verb: before it, the row keeps its 3-hour deadline.

### A firm's job request, finished by the workspace's monitor agent

With `request` in a seat's `handover_reasons` (lane-proofs.yaml), a firm person's drafting, demand or chronology request (records stay on the seat) runs every check the lane runs today, and at the point the lane would write its job the broker opens a hand-over row instead, reason `request` (workspace_broker/job_intake.py). The Operator says nothing about it; the first thing the firm gets is the result. The work runner claims the row like any other, runs no model, lays out the inputs and the kind's spend cap (`~/workrunner/<row>/cap_usd`, from the kind's `kind.toml`), and leaves `~/inbox/monitor-<stamp>-<row>.md` (ending `to_monitor`). The claim, and with it the wait on another hand-over on the same matter or thread, covers only this prepare step: the worker, the check and the finish below run later under `bin/ops-monitor`, outside any claim, so nothing holds two requests on one matter apart while they do.

`bin/ops-monitor` (every 5 minutes, on with `monitor.enabled` in workspaces.json) does the mechanical steps itself and starts the monitor agent, `claude -p` on the firm's key, only for what needs judgment: a worker's ending to judge, a code it handed back, or a new task code left because a person may already have it. A new request gets its first worker from code, with no agent run; one whose matter is not prepared (no `prepared/READY`, or a worker start refused `not_prepared`) is prepared again by code instead, twice at most and then `setup_fault`, and never goes to the agent. A worker start whose refresh says the row was answered another way or went back to SMD closes the row. Both models are named in workspaces.json, never defaulted: the agent runs on `monitor.model` and its workers on `monitor.worker_model` (`--model`). With either missing nothing starts and the workspace's check is failed once (`monitor_no_model`) until both are named. The agent never waits: each run it judges each ended worker's result, sends it back with what is wrong or marks it judged, writes its notes and exits. Its steps are `operator/ops-machine/finisher/monitor-brief.md`; the worker's are `finisher/hand-work-brief.md`. Nobody at SMD looks before filing (the Captain, 2026-12-15).

The worker reads the matter only as code prepared it, in `~/workrunner/<row>/prepared/` (`index.json` first, then each file's page text and summary, and every Word file on the matter copied unchanged into `prepared/word/`, where a revision's true starting version is found, an attorney's renamed copy included). Its settings (`finisher/worker-settings.json`, `--settings`) refuse any read of the row's raw files in `inputs/matter/` or prepare's raw records in `~/workrunner/.matter/`, and the workspace's auto-mode rules refuse a read of them by any command or script. Neither the agent (`finisher/monitor-settings.json`) nor a worker may stage, finish, file, send or run `fly`: code does those, and the auto-mode rule for tasks handed over by a person excludes the monitor's tasks. A page not yet read is read on demand:

    python -m workrunner_adapters.prepare_matter read <row> "<file name>" <pages, e.g. 3-5,9>

All the workers on one request, prepare's own reading (`worker-runs/prepare-<n>.json`) and the monitor agent's runs (each run's cost split across the rows it was given in proportion to their judging reserves, `worker-runs/monitor-<n>.json`) share the row's one cap (`~/workrunner/<row>/cap_usd`, from the kind's `kind.toml`). Each spend file is made at the next free number, never over another. Of what is left when a worker starts, two things are held back: a judging reserve, the smaller of $2 and what is left, so the agent can always judge what the worker leaves, and then a fifth of the rest (at least $1) for its on-demand page reads (`~/workrunner/<row>/read_allowance_usd`, which the read command keeps to). The worker gets what remains. The agent's limit is the sum of its rows' reserves (at most $10); a row whose reserve is gone ends `cap_used`. A worker's limit is kept as it starts (`worker-runs/worker-<n>.given`), and a run that left no result (killed, or the Machine stopped under it) counts as having spent all of it. So a request that keeps going round ends at its cap, as `cap_used`. When a worker ends, `bin/ops-monitor-worker` keeps a read-only copy of its Claude transcript (found by the `session_id` in its run JSON) as `worker-runs/transcript-<n>.jsonl`, which the code check reads for every page image the worker looked at; the worker's settings refuse any write or delete under `worker-runs/` and `~/.claude/projects/`.

The worker's `result.json` names every number, date, quote and name it took from the matter (`claims`, each with its file, page and exact quote). When a worker ends `READY TO FILE`, `bin/ops-monitor` stages the result, which checks it in code before it holds anything: the firm's format against its examples, and each claim's quote on its cited page and its value in its quote. A failure writes `~/workrunner/<row>/check.json` (codes, file names and indexes only), holds nothing and prints `STAGED <row> check_failed`, and `bin/ops-monitor` sends the worker back with that file's path, with no agent run. A finding marked `"fixable": false` is never sent back: `not_prepared` prepares the matter again and checks again; any other (`check_unavailable`, `no_library_example`) is SMD's. A clean stage goes to the agent to judge; once it marks the row judged (`~/state/monitor/judged-<row>`), `bin/ops-monitor` runs the one finish, which files each document once and has the Operator reply once (above). The two commands, which a person taking a request over by hand also runs:

    python -m workrunner_adapters.handover_from_worker <row> <result.json> --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner
    python -m workrunner_adapters.seat_job <row> --finish-from ~/workrunner/<row>/staged --seat-app hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner

Only these endings go to a person. By the agent's judgment: `person_stop` (a person stopped the row or took it over) and `firm_question` (the worker ended `COULD NOT needs_firm_input`). By code: `cap_used` (`WORKER <row> cap_spent`), `check_repeat` (check.json `"repeat": true`), `setup_fault` (a finding no worker can fix, or a chronology refusal other than the page allowance, such as `not_staged:chronology:chronology_unread`), `may_have_filed` (the finish ended `help_filing_cut_short` or `help_filing_unproven`), `waiting_allowance` (the seat's page allowance), and `finish_repeat` (a reply that will not go, or a finish code handed back, three times). Each leaves `~/inbox/pending-<stamp>-<row>-person.md` (not for `person_stop`, which a person already has) and pages once. Every other ending goes back to the worker or runs the finish again. A finish that finds a stage holding the row's lock (`finish_stage_running`) waits for the next tick, uncounted, and keeps its judgment. A clean stage's check notes (check.json `notes`: names and numbers that are not refusals) are added to the task under `Check notes:` for the agent's judgment, those marked `only_in_example` first; the agent checks those against the prepared matter before anything else and sends the worker back with any paragraph that carries another client's or matter's name or numbers. A seat out of reach while staging or finishing (`seat_unreachable` and the other codes of `seat_errors.UNREACHABLE`, or a timeout, `timeout_expired` / `timeout_error`) is never an ending: nothing is sent back, no finish try is used, it is tried again on the next tick under `ops-job`, and SMD is paged once (`seat_unreachable`) if it lasts past an hour. A worker that cannot start for a fault of our setup (`WORKER <row> no_cap`, `spend_unread` or `no_model`) pages SMD once. To take a request over by hand, rename its `monitor-*` task to `task-hand-<UTC stamp>-<row>.md` (the agent and code then leave it) and finish with the same two commands.

### Closing what a run left open when its request was delivered by hand

A could-not run leaves its runner's open help request in `~/workrunner/<id>/state/state.db` and its waiting
task in `~/inbox`. When the request was answered another way, close both on the workspace, as ops:

```bash
cd ~/dev/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.hand_closed <id> --why delivered_by_hand
```

It prints `CLOSED <id> help=<n> tasks=<n> row=<what was done on the seat>`, sets the task aside as
`closed-<name>` and writes `~/workrunner/<id>/closed.json`. With `--seat-app` and `--end-row <code>` it also
ends a hand-over row still open and the workspace's back to SMD (paged); without them it changes nothing on the
seat. The seat's row, back with SMD, is closed for the triage by an entry in
`operator/contracts/work-health-closed.yaml` (`job: <row id>`), in a PR.

## The work runner's demand

One more kind, `demand_letter`, is the demand and its gap audit, the law pack's kind run on the firm's
workspace (`operator/workrunner_adapters/demand_sitting.py`). No workspace lists it. Switching it on is
two changes kept in step by `test_workrunner_kinds_built.py`: `demand_letter` in the firm's
`workrunner.enabled_kinds`, and the seat's `demand-letter-drafter` lane proof revoked with
`taken_by: workrunner`. The revocation reaches the seat only by its R2 vault copy, read at the next
restart, never by a release.

- **Which demands.** `candidates.py` reads the lane's own seat rows (`DEMAND_JOB_*`): a demand whose
  submission row was read and that carries the lane-hold note `lane_unproven: demand-letter-drafter`, or
  that the workspace already holds. A demand with any row of the old lane at work (running with no
  `workrunner` reason, held, delivered or failed, a hand delivery included) is never offered, whatever
  follows.
- **Its cap** is the firm's own: `budget.per_job_cap_usd` in its `demand-firm.yaml` (plus what SMD
  approved past it for that job), read on the seat by `jobs.demand.workspace_job inputs`, within what
  `monthly_budget_usd` has left this month. Raising it is that one line of the firm's settings.
- **A demand.** The seat's inputs and the lane's own pull are read, the lane's own code lays the matter
  out (`jobs/demand/workspace_layout.py`), and the kind runs. The filings are recorded by the lane's own
  recorder, `jobs.demand.deliver_by_smd --by workrunner --notify`, which reads each one back by id and
  sha256 and has the Operator send its own reply in the request thread.
- **No example of its variant.** When the firm's library holds no base and no finished example of the
  demand's variant (`demand_letter.pre_suit` or `demand_letter.litigation`), the firm is asked once in
  its thread before anything is paid (`asked_firm:example_needed`); each later sitting reads the slot
  again and goes on once the example is there.
- **A $0 practice run** of a demand the seat still keeps:
  `python -m workrunner_adapters.seat_job <job_id> --dry --seat-app hermes-<slug> --repo <checkout> --out <dir>`.
  Every write is logged and answered as done; `<out>/filed/` holds what would be filed and
  `<out>/record.json` the recorder's file list. It runs on the stub worker by default (`--worker stub`,
  `workrunner_adapters/stub_worker.py`): no paid call of any kind, each agent session, model call and batch
  round answered from the job's saved answers in `~/workrunner/<job_id>` (or `--answers-from <job home>`),
  else with an empty reply the step's own checks judge. `--worker subscription` and `--worker walled` are
  refused wherever a model run bills the firm's own key, as on every client workspace
  (`workrunner_adapters/paid_guard.py`); the $0 ways are the stub worker or hand work on the subscription.
- **Filing a dry run for real** (`--finish-from <dry out>`) is only for a job that was waiting when its dry run
  read it. Every dry manifest records `waiting_at_dry`, which is false when the envelope came from a job dir's
  copy (a job the seat already claimed), and finish-from refuses such a manifest (`finish_not_waiting_at_dry`)
  and any readiness replay's (`finish_replay_manifest`). A real envelope read is the queue's alone; a job the
  workspace itself took goes on from its dir's copy only when the lane's take answers that the workspace holds
  it, and one the seat's daemon claimed ends `envelope_not_queued` with nothing filed.

## The firm's answer to a job's question

A drafting or demand job may ask the firm one question, written by code from its kind's fixed list, as an
SMD note in the requester's thread (`workrunner_adapters/seat_job.py` `ask_firm`). Each question declares
what its answer is (`answer` in the kind's `kind.toml`): the firm's Document Library holding it
(`example_needed`), the reply's own words (`question_needed`, `witness_needed`), one or more of a list of
sets (`which_set`, `set_unclear`), or the served papers attached or words saying where (`served_missing`).

Switched off (every firm today), only `example_needed` goes on by itself, when the library holds the
example; every other question ends the claim held with `asked_firm:<code>`, for SMD to carry the reply.

Switched on for a workspace (`"firm_answers": true` under its `workrunner` in
`operator/ops-machine/workspaces.json`), the claim waits `asked` (`awaiting_firm:<code>`) and each
offer reads the requester's thread from the seat (`jobs.handover_seat answers`, the broker's
`firm_answer_thread`): the first reply from the requester that is not a new request (one the seat took as
a job, or one that asks for new documents by the seat's own rule) is judged by the declared answer
(`workrunner_adapters/firm_answer.py`). Usable, it is recorded as the answer and the job goes on from the
step that asked, with any attached papers laid into the matter's files. Not usable, the job waits
`needs_smd:<code>`: read the reply in the thread and finish the request by hand. The firm is asked once
per job; a second question in the same job also waits `needs_smd:<code>`. An example the firm attaches
instead of adding it to its library is stocked by SMD (`jobs library-stock --example`); no workspace path
stocks it.

## The work runner's records requests

One more kind, `matter_documents`, is a colleague's request for documents from one matter's file, the law
pack's kind run on the firm's workspace (`operator/workrunner_adapters/records_sitting.py`). No workspace
lists it. Switching it on is the same two changes as the demand's: `matter_documents` in the firm's
`workrunner.enabled_kinds`, and the seat's `matter-records` lane proof revoked with `taken_by: workrunner`
(reaching the seat only by its R2 vault copy). The seat still writes one review row per reply: while the
firm's `matter_file_delivery.review_first` stands, the reply waits on SMD's read.

- **Which requests.** `candidates.py` reads the lane's own seat rows (`RECORDS_JOB_*`): a request whose
  submission row was read and that carries the lane-hold note `lane_unproven: matter-records`, or that the
  workspace already holds. A request with any row of the old lane at work (running with no `workrunner`
  reason, held, in SMD's review, delivered, failed or closed by SMD) is never offered, whatever follows.
- **Its cap** is the lower of the kind's and the firm's own `per_job_cap_usd` in its records settings,
  within what `monthly_budget_usd` has left this month, both read from the seat's plan
  (`jobs.records.plan_by_workspace`).
- **A request.** The seat's plan is read once and kept; the kind splits the request, two reads name each
  item's files, and code settles every item. The files a read opens are fetched by the seat's own pull. The
  seat's writer, `jobs.records.send_by_workspace`, reads the matter and every file again, reads the pages
  from the request's own words, writes the reply in code and sends it once, to the asker only. A request
  whose words name no open matter is answered whole with no run. A file that changed between the read and
  the send waits on SMD (`needs_smd:seat_changed`), nothing sent. The firm is asked nothing.
- **A $0 practice run** of a request the seat still keeps: the same `seat_job <job_id> --dry` line as the
  demand's; the writer's dry run reaches the seat (it writes nothing), its confirm never does, and
  `<out>/record.json` holds the record.

## The work runner's litigation lists

One more kind, `litigation_status`, is the litigation status list and its reports (the deadlines report, a
staff reassignment, the discovery breakdown), run on the firm's workspace by the jobs runner's own
litigation job, unchanged (`operator/workrunner_adapters/litigation_sitting.py`, `jobs litigate`). Switching
it on is the same two changes as the demand's: `litigation_status` in the firm's `workrunner.enabled_kinds`,
and the seat's four litigation lane keys (`litigation-status` and its `.deadlines`, `.reassign` and
`.discovery12` reports) revoked with `taken_by: workrunner`. The weekday schedule still queues its run on the
seat, and the workspace takes it from there like a request.

- **Which jobs.** `candidates.py` reads the lane's own seat rows (`LITIGATION_JOB_*`): a job whose submission
  row was read and that carries a lane-hold note of one of the four keys, or that the workspace already
  holds. A job with any row of the old lane at work is never offered. One litigation job runs at a time per
  workspace (`ops-finisher-claim`, group `litigation`), as the seat's single slot ran them.
- **A job.** The take, then the seat's inputs (`jobs.litigation.workspace_job inputs`): the job file the
  seat's route would have written (the slug, the month's spend and the firm's two caps), the firm's
  litigation settings, and the first time on this workspace the lane's state (each matter's last delivered
  values) and its store of paid text (so the first lists do not pay again to read what the firm already
  paid for), both kept after that under `~/workrunner/litigation-data/`. A list past the cycle's allowance is held on
  the seat as before (SMD paged, the firm told nothing), and nothing runs. Otherwise the job runs in a child
  with the firm's Smokeball read through the seat (`jobs/workspace_seat.py`, its folder and file writes run
  on the seat, which names the writer) and its model through the workspace's wrapper; a run the wall stops
  goes on from its own staged state at the next tick (`continue:stages_<n>`).
- **The seed, before the first list.** Lay the seat's state and store of paid text on the workspace with no job
  and no model, through the same seat calls a list makes: as ops on the workspace, from the jobs venv in the
  checkout's `operator` folder, `python -m workrunner_adapters.litigation_sitting seed --seat-app
hermes-<slug> --repo ~/dev/ss-console --home ~/workrunner`. It prints counts only (state files; the
  store's files and pages, or `already`) and exits 1 if either copy failed, with nothing marked. A list
  whose state did not come over whole (none, or part) is never run from empty state: it ends held
  (`state_not_seeded`), SMD is paged, and the reply wakes as held; run the seed, and the next list runs
  from the state.
- **Its ending.** The verdict goes to the lane's own report on the seat (`workspace_job deliver`): the ledger's
  ending, SMD paged on a hold or a failure, and the DELIVER wake that replies to the firm, as on the seat's
  route. A delivered list ends the claim done; a held or failed one ends it done as `could_not:<stage>`, the
  seat holding it.
- **A dry sitting of a list ($0).** `python -m workrunner_adapters.seat_job <job_id> --dry --seat-app
hermes-<slug> --repo ~/dev/ss-console --out <empty dir> [--answers-from <a past list's job home>]` runs the
  same sitting and the same child job with nothing written to the seat and no model called
  (`workrunner_adapters/litigation_dry.py`): the child gets the dry seat backend (`JOBS_SEAT=dry`,
  `jobs/dry_seat.py`: reads to the seat, every write logged in `<out>/seat-writes.log`, each workbook kept in
  `<out>/filed/` and read back from there) and the stub model client (`JOBS_MODEL_CLIENT=stub`). It runs in the
  out folder only: the lane's data is a copy of `~/workrunner/litigation-data` (never written), and a past list's
  saved reads (each matter's `read1`-`read3`) are laid in its job dir, so those matters are not read again.
  A matter with no saved read gets an empty answer and the list holds on its own gates. The seat's reads of a
  job the sitting never takes are `--dry` reads (`workspace_job inputs|state|textcache --dry`), which a seat
  answers once it runs a release with them. The verdict is `<out>/litigation-verdict.json`.

## The work runner's python

Every work-runner job runs in the workspace's jobs venv,
`~/dev/ss-console/operator/runners/jobs/.venv`, made by `bin/ops-jobs-venv`
(which `bin/ops-bootstrap` runs): the pinned third-party set with its hashes,
then our own packages (the jobs runner, the Smokeball connector, the records
contract and the SDK) installed EDITABLE, so a `git pull` keeps them current.
It writes the sha256 of the pin file it installed beside the venv
(`.jobs-pins.sha256`) once the install has finished (it removes the old one
first, so an install stopped part way reads as stale). It changes nothing in a
venv that is already right: the pins the checkout's, our own packages read from
the checkout, and every module any lane imports importable, the pinned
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
it, and the job waits `needs_smd:workrunner_stale_install`: as ops, read the
`installed copies remain` lines in the run's log and remove or uninstall what
they name by hand.

Before the driver starts, `bin/ops-workrunner-run`:

- brings the checkout to main (`bin/ops-checkout-lib.sh`, the helper the
  tick moves smd-ops's checkout with), and runs only on a commit main had: the
  checkout on main (any other branch waits, even one whose own pull would
  land), no tracked file changed (untracked files do not count), and no commit
  of its own (its HEAD an ancestor of `origin/main`). It then fetches origin's
  main, bounded (a stalled transfer after a minute, the whole fetch after 5
  minutes), and fast-forwards to it. When the fetch fails (the network,
  GitHub), the job runs on the commit it has and the log says
  `fetch failed, running on <commit>`, but only while a fetch worked within the
  last day (`.git/smd-workrunner-fetched`, touched after each good fetch; git
  rewrites `FETCH_HEAD` on a failed fetch too). Anything else, or a checkout
  without `operator/workrunner_adapters/lane_python.py`, is never run on: the
  job waits `needs_smd:workrunner_checkout_stuck`, and the run's log
  (`~/logs/workrunner-<job>-a<n>.log`) says which check stopped it;
- asks the jobs venv whether it can run the claimed job's own lane
  (`python -m workrunner_adapters.lane_python --check-kind <kind>`): every
  module the lane imports, our own packages read from the checkout (the runner
  itself too), no copy of ours installed in the venv even where the checkout
  shadows it, and the pins the checkout's. A chronology is never held for the
  records contract.
  If not, it runs `ops-jobs-venv`, all under one lock beside the venv
  (`.venv.lock`, ignored by git), so a second claim checks again there and
  never refreshes under another job's check. Still not right, the job waits
  `needs_smd:workrunner_no_jobs_venv` (no venv) or
  `needs_smd:workrunner_stale_install` (a refresh that failed: a package
  index unreachable, a full disk). A lock not had in 15 minutes is its own
  wait, `needs_smd:workrunner_lock_timeout`.

The lock covers the check and the refresh, not a running job. A refresh that a
changed pin set starts (another claim's check, after a merge that moved
`operator/requirements/jobs.txt`) can replace third-party packages under a job
whose driver is already running, as a pull changes our own source under it.
Both are the same exposure, kept small because a pin change is rare and a step
imports what it needs when it starts.

These are waits, not holds: no attempt is counted, team@ is mailed once, and
the job is offered again within the hour, each offer fetching and refreshing
again, so a passing failure clears on its own. The four are one family to the
claim (`workrunner_environment`): a cause that changes between offers is not
mailed again, and the mail and the run's log name the cause. There is no
fallback to any other python.

Bringing a workspace onto this, once, after the change merges. The order
matters: the refresh goes first, by hand from the checkout, while nothing runs.
The old installed `ops-workrunner-run` runs fine on an editable venv, so doing
it first leaves no window in which a job meets a half-moved setup.

1. As ops on the workspace (`fly ssh console -a ops-<slug> -u ops`), with no
   work-runner claim running (`/opt/ops/bin/ops-finisher-claim list`; the update
   below restarts the Machine): check the venv is Python 3.13 and owned by ops
   (`~/dev/ss-console/operator/runners/jobs/.venv/bin/python -V`,
   `stat -c %U` on it), that the checkout is on main and clean
   (`git -C ~/dev/ss-console status -sb`), and that git answers
   (`git --version`; the runner uses `git -C` and
   `merge-base --is-ancestor`, which every git still shipped has).
2. `git -C ~/dev/ss-console pull --ff-only` (by hand, on main), and confirm the change is in it
   (`git -C ~/dev/ss-console merge-base --is-ancestor <merge commit> HEAD`).
3. Refresh from the checkout:
   `~/dev/ss-console/operator/ops-machine/bin/ops-jobs-venv`. It prints
   `jobs venv ready` (and `jobs venv current` on any rerun). Check, with no
   PYTHONPATH, that
   `.venv/bin/python -c 'import jobs, smokeball_connector, records_contract; print(jobs.__file__, smokeball_connector.__file__, records_contract.__file__)'`
   prints paths under `~/dev/ss-console/operator`, and that from
   `~/dev/ss-console/operator`,
   `PYTHONPATH="$PWD" runners/jobs/.venv/bin/python -m workrunner_adapters.lane_python --check-kind discovery_response`
   and the same with `--check-kind medical_chronology` both exit 0.
4. Make the first good-fetch mark the runner's way, so a network blip at the
   first claim after the update runs the job on main's commit instead of
   making it wait:
   `git -C ~/dev/ss-console fetch -q origin main && touch ~/dev/ss-console/.git/smd-workrunner-fetched`,
   then `ls -l ~/dev/ss-console/.git/smd-workrunner-fetched` shows it.
5. Then, from a laptop, with nothing running:
   `operator/ops-machine/bin/ops-workspace update <slug>`. Check that
   `/opt/ops/bin/ops-jobs-venv` exists, `grep lane_ok /opt/ops/bin/ops-workrunner-run`
   finds it, and `ops-selftest` passes.
6. On the next real claim, `~/logs/workrunner-<job>-a1.log` shows the checkout
   line and no `ops-jobs-venv failed`, and no claim waits
   `needs_smd:workrunner_stale_install` or `needs_smd:workrunner_no_jobs_venv`.

## A job waiting on SMD

A work-runner run can end waiting on SMD, with nothing sent to the firm:

- `WORKRUNNER_END <job> waiting_allowance:<n>_pages,<n>_left,<n>_approved`:
  reading the job would go past the firm's page allowance. Never on a seat
  whose customer.yaml carries `limits.mode: proceed`:
  there the job goes on, and the pages past the allowance are approved by the
  setting (`workspace_job approve-standing`, by "standing setting ...").
- `WORKRUNNER_END <job> needs_smd:<code>`: it needs an answer only SMD can
  give for now.

The claim ends `waiting`. No attempt is counted. `team@` gets an email,
`[SMD Ops] Finisher waiting on SMD: <workspace> <kind> <ref>`, with the job id,
the code and the counts, when the wait begins, and the same email again every
3 days while it lasts, its subject ending `(waiting N days)`. The allowance
wait is one code whatever its counts, and each `needs_smd` code is its own. The
claim is offered again at most once an hour, however long the wait
(`start` answers `WAITING <job> <reason> <due>` until then), and those offers
send nothing. A wait does not hold a second chronology back, and repeating it
never ends in `workrunner_no_progress`. When a later run ends any other way,
the wait is cleared, so a new wait after that is emailed at once.
`ops-finisher-claim waiting` (and `ops-selftest`) prints how many chronologies
on the workspace wait on SMD and the oldest wait's age in days.

What clears it:

| Wait                                                                                                           | What to do                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| -------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `waiting_allowance`                                                                                            | Approve the pages on the seat, as root with the jobs venv: `python -m jobs.medchron.allowance approve <job> --by NAME` (`--dry-run` first; `decline` refuses them). The 2026-10-28 entry in the handbook's incident-response page says what the approval records. The workspace takes the job again within the hour.                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `needs_smd:<code>`                                                                                             | The code names what is missing (for example `example_needed`: the firm's Document Library has no chronology base or example; `no_new_records`: an update found no records newer than the delivered chronology; `named_file_not_read`: a file the request names could not be read). Settle it, and the workspace looks again within the hour.                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `needs_smd:workrunner_checkout_stuck`                                                                          | The workspace's `~/dev/ss-console` is not on a commit main had, or cannot fetch. The run's log (`~/logs/workrunner-<job>-a<n>.log`) names the check. As ops on the workspace: `git -C ~/dev/ss-console status`; put changes and any commit of its own on a branch, back on main; or, for a fetch that has failed for a day, `git -C ~/dev/ss-console fetch origin main` and fix what it prints (the network, the credential). The next offer runs the job. A stale git lock (the log says `cannot lock ref ... File exists` or `Unable to create ... index.lock`) does not show in `git status`: with no git process running (`pgrep -u ops git` prints nothing), remove the `.lock` file under `~/dev/ss-console/.git` that the log names, and the next offer runs. |
| `needs_smd:workrunner_no_subscription`                                                                         | No Claude subscription account that works for the agent, on a Machine with no client key: `sudo -n /opt/ops/bin/workrunner-agent --accounts` prints no letter, or every account's token was refused (the run's log). A client workspace never waits this way: its `--accounts` answers `CLIENT_KEY`; if it does not, its `~/.ops-secrets` has lost the key (check `OPS_TOOL_ANTHROPIC_API_KEY` is a Fly secret, then restart).                                                                                                                                                                                                                                                                                                                                       |
| `needs_smd:workrunner_no_client_key`                                                                           | A client workspace that has lost its key: `sudo -n /opt/ops/bin/workrunner-agent --accounts` answers `NO_CLIENT_KEY` (exit 5). Set the Fly secret `OPS_TOOL_ANTHROPIC_API_KEY` on the workspace app and restart it; the next offer runs the canary on the key and then the job. Never stage subscription tokens instead.                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `needs_smd:workrunner_canary_failed`                                                                           | The walled agent's canary has not passed on this image. As ops: `sudo -n /opt/ops/bin/workrunner-agent --canary` and read its FAIL line (no account, the agent not on the credential it should be: the client's key on a client workspace, the subscription elsewhere; or the no-network python without python-docx). Fix that; the next offer runs the canary again and then the job.                                                                                                                                                                                                                                                                                                                                                                               |
| `needs_smd:workrunner_no_jobs_venv`, `needs_smd:workrunner_stale_install`, `needs_smd:workrunner_lock_timeout` | The jobs venv is absent, could not be refreshed, or its lock was held past 15 minutes. As ops on the workspace: `/opt/ops/bin/ops-finisher-claim list` for a claim still refreshing, then `/opt/ops/bin/ops-jobs-venv ~/dev/ss-console`, read what it prints (a package index or the disk) and fix that. For `installed copies remain`, remove what it names. For a `conflict ... (its files reach outside site-packages)` line, a link in the jobs venv leads into the checkout or outside the venv: remove that link by hand. A `conflict` line without that ending is another distribution's folder (see "The work runner's python"). Then run it again until it says `jobs venv ready` or `current`. The next offer runs the job.                                |

## A held claim

The email reads `[SMD Ops] Finisher held: <workspace> drafting job <ref>` (for
a chronology, `... medical chronology <ref>`) and
names the job id, its kind, the attempts used and why it held:

| Reason                      | Meaning                                                                                                                                                                                                                                                                                                 |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `expired`                   | Two attempts were cut off (the Machine stopped or the runner died) without recording an end.                                                                                                                                                                                                            |
| `crash_rc<N>`               | The session exited with code N. A work-runner run killed this way (or stopped at its memory ceiling) with nothing filed and attempt 1 is not held: it ends `retry` and the next tick runs attempt 2 of the same job, unmailed. Held only after a filing began, or on attempt 2.                         |
| `workrunner_no_progress`    | A medical chronology stopped at the same point three runs in a row, over at least 30 minutes. Check `~/workrunner/<job>/filed.json` first.                                                                                                                                                              |
| `workrunner_memory_ceiling` | DO NOT FINISH BY HAND. The work runner's job passed its memory ceiling (40% of the workspace, or `OPS_WORKRUNNER_MEMORY_MB`) and was stopped before the kernel could kill the box's other jobs; a filing may be on the matter. Read its log, then check `~/workrunner/<job>/filed.json` and the matter. |

Read the claims and the attempt's log on the workspace (codes and ids only):

```bash
fly ssh console -a ops-<slug> -u ops -C "/opt/ops/bin/ops-finisher-claim list"
fly ssh console -a ops-<slug> -u ops -C "tail -20 /home/ops/logs/finisher-<job>-a<attempt>.log"
```

A held claim is final: it is never tried again. A held ending of the work that filed nothing reaches this
email only when it could not be handed over (an ask only SMD decides, or the row could not open; the
attempt's log says `hand-over not opened` and why); otherwise it went to the workspace's hand-over. Where the email says "Do not
finish by hand", check the ledger and the matter first: a hand delivery would
file beside the Operator's. Every other reason: finish the job by hand
([drafting-deliver-by-smd](drafting-deliver-by-smd.md)).

## Troubleshooting: the tick cannot reach a workspace

Read `~/logs/finisher-tick.log` on smd-ops. Two lines look alike and mean
different things:

| Line                                                                           | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<ws>: cannot list Machines for ops-<slug> (fly failed: rc=N <error>)`         | `fly machine list` failed or printed no list, so the tick does not know whether the workspace is up. It is counted down for that tick: nothing is started and no held claim is read. The text after `rc=` is fly's own error with any token masked. "no access token available" means the tick ran without `OPS_FLY_TOKEN__<SUFFIX>`: check that `~/.fly-tokens` holds it; an expired or revoked token reads as a fly auth error.                                                                                                                                                                                                                                          |
| `previous tick still running: lock held by pid <n> since <time> (<m> minutes)` | The tick before this one has not finished, so this one did nothing. Normal now and then: a tick that wakes a stopped workspace can take minutes. Ending in `past the 45-minute bound`, the tick is stuck, and the hourly triage (`bin/ops-triage`) emails `team@` once for it ("[SMD Ops] Waiting client requests are not being started"): on smd-ops, `ps -o pid,etime,args -p <n>` shows it; kill it and the next tick runs. `ops-finisher-tick --stuck` answers the same question by hand. Only the tick itself holds the lock (`bin/ops-lock-run`), so nothing it starts (fly's background agent) can keep it, as one kept the triage's for two days in December 2026. |
| `<ws>: no answer in 120s; not asked again until the next tick`                 | A `fly` call to the workspace did not answer in its time and was stopped (`bin/ops-bounded`; until 2026-12-16 nothing stopped one, and a single call held the tick for hours). The tick goes on to the other workspaces and the next one asks again. A start stopped this way may have claimed its job; the next tick's answer is then `BUSY`, and the job is not started twice. Every tick for an hour: check the workspace with `fly machine list` and Fly's status page.                                                                                                                                                                                                |
| `<ws>: ops-<slug> has no Machine`                                              | fly answered and the app has no Machine at all. The workspace was destroyed or never created: check `fly machine list -a ops-<slug>` and the workspace's entry in `workspaces.json`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

`ops-selftest` on smd-ops runs the same lookup in the empty environment cron
gives the tick (`ops-finisher-tick --probe`) and prints a `PASS` or `FAIL
finisher` line for each workspace with a kind switched on.

## Stop it

- **One workspace, one kind:** remove the kind from `enabled_kinds` (above).
- **Everything, now:** on smd-ops, comment out the `ops-finisher-tick` line
  with `crontab -e` (the entrypoint adds the line back only when it is missing
  altogether, so a commented line stays off across reboots).
- **A running run:** on the workspace,
  `fly ssh console -a ops-<slug> -C "pkill -u finisher"` (root). The attempt
  ends `crash_rc<N>`; attempt 1 with nothing filed is run again, so to stop a
  job for good remove its kind from `enabled_kinds` too.
