# The finisher: a stopped drafting job finished without SMD

**Removed from the seat, 2026-12-12.** The firm's workspace finishes a stopped job (the workspace
hand-over); the finisher was off for every workspace and is not needed. Its seat half is gone: the
broker verbs `drafting_job_finish_inputs`, `drafting_job_finish` and `drafting_job_finish_resume`, and
the drafting lane's finisher code. The workspace scripts below that start a finisher session go in the
next removal; until then a finisher session cannot file anything. The claim and tick scripts named here
also carry the workspace's own job pickup, which stays.

**What it does.** When a drafting job on a client seat ends held or failed on a
stop that is SMD's to settle, a bounded Claude session (the finisher) starts on
that client's ops workspace within about 10 minutes. It reads the attorney's
request, the document as filed and the matter files it is given, and proposes
edit rows. It writes no document and sends nothing. The Operator's own code
checks the rows, applies them, files the result and replies to the attorney
(the broker verb `drafting_job_finish`). When the code refuses the rows, the
finisher gets one more round. When it cannot finish, SMD gets one email and
finishes the job by hand ([drafting-deliver-by-smd](drafting-deliver-by-smd.md)).

Nothing starts until a kind is switched on for a workspace. Every kind is off
by default.

## The parts

| Part                                         | Where it runs                    | What it does                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| -------------------------------------------- | -------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `operator/ops-machine/bin/ops-finisher-tick` | smd-ops, cron every 10 minutes   | No model. First brings smd-ops's checkout to main's newest (below, "How the tick keeps its checkout current"). Lists the candidates (`finisher/candidates.py`, the seat's ledger read through the runtime-read seam), wakes each workspace that has one, hands each job to `ops-finisher-claim start`, settles each claim a filing left pending (`ops-finisher-claim settle`), and mails each held claim once. Log: `~/logs/finisher-tick.log` on smd-ops. |
| `finisher/candidates.py`                     | smd-ops                          | A job is a candidate when its newest state row is `DRAFTING_JOB_HELD` or `DRAFTING_JOB_FAILED` in the last 48 hours, its reason code's class in `operator/bin/lib/work_health_drafting.py` is `smd_resume`, `smd_fix`, `smd_hand`, `smd_check` or `smd_request` (never `firm_told`), and its kind is switched on.                                                                                                                                          |
| `bin/ops-finisher-claim`                     | the workspace, as ops            | Claims: disk floor (4096 MB free on `/home/ops`), one claim per job, at most 2 attempts, a running claim older than the wall clock plus its grace is expired. A `pending` claim (a filing still on it) never expires: `settle` ends it from the seat's answer, done when delivered, `retry` (attempt 2 starts next tick) or held when nothing was filed. Starts the attempt under `ops-job`, so the idle stop leaves the Machine up.                       |
| `bin/ops-finisher-run`                       | the workspace, as ops            | One attempt: runs the session as the user `finisher` with the client's tool key, then records the ending from what root recorded (`/var/lib/smd-finisher/<job>.json`), never from the session's words.                                                                                                                                                                                                                                                     |
| `bin/finisher-session`                       | the workspace, as finisher       | Pulls the inputs, runs `claude -p` on `finisher/BRIEF.md` with `finisher/settings.json`, caps of 45 minutes, 60 turns and $8, and removes the job dir when it ends.                                                                                                                                                                                                                                                                                        |
| `bin/finisher-seat`                          | the workspace, as root, via sudo | The finisher's only way out: `pull <job>` (broker verb `drafting_job_finish_inputs`) and `submit <job> <edits.json>` (broker verb `drafting_job_finish`, at most 2 per job, counted before the send). Both refuse a job whose claim is not running. `settle <job>`, the one subcommand ops may run, looks at a pending claim's job (`drafting_job_finish_inputs`, no model).                                                                               |

**The walls.** The finisher is a separate unix user. `/home/ops` is 0700, so
it cannot read the Captain's Claude login, the seat token or anything else
there. `fly` and `gh` are 0750 root:ops, so it cannot run them. Its sudo rule
(`finisher/sudoers`) allows the wrapper's `pull` and `submit` and nothing else (ops alone may run `settle`),
and the wrapper checks every argument itself. It runs on the client's own tool
key (`OPS_TOOL_ANTHROPIC_API_KEY`), metered, never the Max login. Its job dir,
`/home/finisher/jobs`, is a bind mount of `/home/ops/finisher-jobs`, so the
matter text it reads stays on the encrypted volume. Claude's own config dir (its settings, state and transcript) is `/home/finisher/jobs/.config-<job>`, beside the job dir and removed with it, outside every path the session may write; Write and Edit on it and on any `.claude/` path are denied. Without the mount it
refuses to run. `ops-selftest` proves each wall as the finisher user (its
`finisher:` lines); run it before switching a kind on.

## Switch a kind on (or off)

A kind is the job's `document_class` for a new draft (`discovery_response`,
`discovery_set`, `mediation_brief`, `memo`, `depo_outline`), or
`revise_<document_class>` for a revision of a filed document.

Only `revise_discovery_response` can be switched on: it is the one kind whose
delivery checks the finisher runs (`finisher/lane.py`: the request match, the
change's proof, the format, the firm's objection words and rules). Every other
kind is refused at the pull (`no_lane_checks`, held `pull_failed`) before
the agent reads anything, whatever this list says, and SMD finishes it by
hand. A job whose checks cannot run (its filed document or the firm's rules
do not read, or a rule has no code) stops at the submit and holds as
`refused_*:<code>`; nothing is filed.

1. Rehearse it at $0 on saved wrong revisions of past jobs
   (`python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --wrong w.docx --request r.txt`):
   each must read `"verdict"` other than `"accepted"`; its `lane` key shows the
   delivery checks' refusal where the gate's mechanics alone would pass it.
2. Run the canary on the workspace and read its `finisher:` lines (all PASS):
   `fly ssh console -a ops-<slug> -u ops -C /opt/ops/bin/ops-selftest`.
3. In a reviewed PR, add the kind to that workspace's entry in
   `operator/ops-machine/workspaces.json`:

   ```json
   "finisher": { "enabled_kinds": ["revise_discovery_response"] }
   ```

4. After it merges, the next tick reads it (within ten minutes): each tick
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
  claim on that workspace: running, continuing, pending or retrying. One asked
  of the firm or waiting on SMD does not count, since those waits can last
  days. A kind in no group (the document kinds) is not counted.
- **Continue.** A run that stops at a safe point (40 minutes before its wall, or
  on a usage limit) ends `WORKRUNNER_END <job> continue:<progress marker>`;
  the claim is released as `continue` with no attempt counted and nothing
  mailed, and the next tick starts the same attempt again. The same marker
  three times running ends it held `workrunner_no_progress`.
- **An abandoned claim.** A work-runner claim between runs (`continue` or
  `retry`) whose job the seat no longer offers (stopped, delivered by hand,
  its take ended) ends held `workrunner_claim_stale`, mailed once, and frees
  the workspace's one chronology place, on a tick that has read the seat and
  does not offer it (`ops-finisher-claim orphans <offered jobs>`). That is the
  only way such a claim ends without being started: never for its age, and
  never on a `SKIP` (disk floor) or `WAIT` answer, so a seat the tick cannot
  read or a full disk only delays it. A running claim is never ended this way.
  A `pending` claim is left to `settle`, which asks the seat where its filing
  stands.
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
`needs_smd:workrunner_no_client_key`. It never runs on the subscription, whatever
tokens the Machine holds. Set `OPS_TOOL_ANTHROPIC_API_KEY` on the workspace app
and restart.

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

One more kind, `negotiation_offers`, is the negotiation watch's weekday slot
(`docs/plans/job-runner/remaining-kinds.md`, "Negotiation"). On for ashton-price
since 2026-12-12 (the Captain's order to remove the old route), its seat route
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
- **The hold-and-check.** Run
  `python -m workrunner_adapters.seat_job --dry --negotiation --held --seat-app hermes-<slug> --repo <checkout> --out <dir>`.
  It runs the real slot's code over the seat's held documents in slots of whole
  matters (at most twenty documents, a larger matter alone), the seat's writer
  deciding in its own dry run, writing nothing. `<out>/outcomes.json` holds
  every slot's decided outcomes and `<out>/slots.json` each slot's files and
  ending, for the scorer to compare with the answer key and the other runs.

## The work runner's hand-over rows

A request the seat has no recipe for can be handed to the firm's workspace by itself
(`docs/plans/job-runner/workspace-handoff.md`). The seat opens a hand-over row
(`workspace_broker/handover.py`) only for a stop on its allow-list whose reason the seat lists in
`handover_reasons` in its `lane-proofs.yaml`. The tick offers each open row whose reason the workspace lists
in `handover.reasons` in `operator/ops-machine/workspaces.json`, and none while the workspace runner is held
(`workrunner.enabled_kinds` empty); the two lists must agree
(`finisher/tests/test_workrunner_kinds_built.py`).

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
  while any recipe document job on the workspace is live, retrying or waiting on a usage limit (the
  `documents` group of `ops-finisher-claim`).
- Delivered: the seat records it and the broker sends the Operator's one reply in code (`job_note_send`,
  kind `handover_job`). Nothing for SMD to do.
- Could not: the row goes back to SMD on the seat and SMD is paged there (`proof:smd_owed`); the claim ends
  `done could_not:<code>` and is never taken again. What the agent saw is kept in
  `~/workrunner/<row id>/could_not.seen` on the workspace; finish the request by hand from there.
- Any other ending (a usage limit, the seat unreachable) waits for the next offer; the seat's own deadline
  (three hours from opening) ends the row and pages if it never finishes.

Piece 0, the $0 test that can kill it, runs on the workspace over the kept cases:
`cd ~/dev/ss-console/operator && PYTHONPATH=.:runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.handover_score ~/cases --read`.
It reads `~/cases` as ops-case-save keeps it (`<lane>/<job>/miss.json`, the document kind from `miss.json`);
each case scores from `request.txt`, `prior.docx`, `final.docx`, `wrong*.docx` and `label-<wrong>.json`
(read first) kept beside its `miss.json`. A case kept with its codes alone is counted `no_documents`. The
second read runs in folders under `~/workrunner/score` (`--work-dir`), the only root the walled wrapper
takes. A read that could not read an input is counted `cannot_read`, never a refusal. It must print
`HANDOVER_SCORE PASS`. The shared check is filing's own (the scrub, the marks and the law pack's format
check), and the line ends `shared_check=available`.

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
  `<out>/record.json` the recorder's file list.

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

| Reason                                 | Meaning                                                                                                                                                                                                                                                                                                 |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `refused_twice:<codes>`                | The code refused both rounds of edits; the codes are the gate's or the delivery checks' reasons.                                                                                                                                                                                                        |
| `refused_then_stopped:<codes>`         | One round was refused and the session ended without a second.                                                                                                                                                                                                                                           |
| `wall_clock`, `turn_cap`, `budget_cap` | The session reached a cap.                                                                                                                                                                                                                                                                              |
| `budget_exhausted`                     | Attempt 1 spent the job's dollars, or did not report its spend (counted as the whole $8); attempt 2 was not started.                                                                                                                                                                                    |
| `no_submit`                            | The session ended without submitting anything.                                                                                                                                                                                                                                                          |
| `pull_failed`, `not_on_volume`         | The inputs could not be fetched, or the job dir is not on the volume.                                                                                                                                                                                                                                   |
| `no_tool_key`                          | The workspace has no tool key in `~/.ops-secrets`.                                                                                                                                                                                                                                                      |
| `expired`                              | Two attempts were cut off (the Machine stopped or the runner died) without recording an end.                                                                                                                                                                                                            |
| `crash_rc<N>`                          | The session exited with code N. A work-runner run killed this way (or stopped at its memory ceiling) with nothing filed and attempt 1 is not held: it ends `retry` and the next tick runs attempt 2 of the same job, unmailed. Held only after a filing began, or on attempt 2.                         |
| `pending_unfiled`                      | A filing still on it past the wrapper's bound, settled later: nothing was filed, and no attempt was left.                                                                                                                                                                                               |
| `pending_<code>`                       | A pending claim the seat refused to look at, by its code.                                                                                                                                                                                                                                               |
| `sent_unanswered`                      | DO NOT FINISH BY HAND. A submit was sent and no answer came back: the filing may be on the matter.                                                                                                                                                                                                      |
| `finisher_partial`                     | DO NOT FINISH BY HAND. A version is on the matter and the delivery is not recorded: run `drafting_job_finish_resume`.                                                                                                                                                                                   |
| `filing_in_flight`                     | DO NOT FINISH BY HAND. The Operator holds a filing of this job (a submit or a pull was refused for it).                                                                                                                                                                                                 |
| `workrunner_no_progress`               | A medical chronology stopped at the same point three runs in a row. Check `~/workrunner/<job>/filed.json` first.                                                                                                                                                                                        |
| `workrunner_memory_ceiling`            | DO NOT FINISH BY HAND. The work runner's job passed its memory ceiling (40% of the workspace, or `OPS_WORKRUNNER_MEMORY_MB`) and was stopped before the kernel could kill the box's other jobs; a filing may be on the matter. Read its log, then check `~/workrunner/<job>/filed.json` and the matter. |

Read the claims and the attempt's log on the workspace (codes and ids only):

```bash
fly ssh console -a ops-<slug> -u ops -C "/opt/ops/bin/ops-finisher-claim list"
fly ssh console -a ops-<slug> -u ops -C "tail -20 /home/ops/logs/finisher-<job>-a<attempt>.log"
```

A held claim is final: it is never tried again. For `sent_unanswered`,
`finisher_partial` and `filing_in_flight` (the email says "Do not finish by
hand"), check the ledger and the matter first: a hand delivery would file
beside the Operator's; for a partial filing run `drafting_job_finish_resume`
("A filing in flight", below). Every other reason: finish the job by hand
([drafting-deliver-by-smd](drafting-deliver-by-smd.md)). The finisher's job
dir is removed when its session ends, so the inputs are not left on the
workspace. To see what the finisher saw, a root shell on the workspace can
fetch them again only while a claim is running; for a held job, read the job
on the seat instead.

## A filing in flight

Once the code accepts the rows and the reader passes them, the Operator writes
one record on the seat before it touches the ledger:
`<job dir>/finisher/flight.json` (the key, the planned files, the report and
the ledger state before). Everything else reads it: while it stands, the hand
delivery tool, `drafting_job_resume` and a second finisher round are all
refused for that job. Whether anything was sent is read from the filing's own
intent record, never from the flight.

- **The seat restarted mid-filing.** Nothing to do. Within a minute of the
  daemon's next tick it finishes the flight: one that sent nothing puts the job
  back exactly as it was, and one that sent files only what is missing (never
  a file twice), records the delivery and sends the one reply.
- **`filing_pending`** (the claim ends `pending`, no email). The wrapper stopped
  waiting while the Operator was still checking or filing. Each tick settles
  it: delivered ends it `done`; still on it leaves it; not filed (the reader
  or the base stopped it) starts attempt 2 if one is left, else holds it
  `pending_unfiled` and mails it.
- **`finisher_unfiled`** on the job. Nothing was filed. Run the finisher again
  or finish by hand.
- **`finisher_partial`** on the job. A new version IS on the matter; the
  delivery is not recorded. Do not run the finisher or the lane again (the
  lane's resume refuses it). Run, as root on the seat,
  `drafting_job_finish_resume {"job_id": "<id>"}`: it files what is missing,
  records the delivery and replies once. If it refuses, read the matter and
  record by hand ([drafting-deliver-by-smd](drafting-deliver-by-smd.md)).

## Troubleshooting: the tick cannot reach a workspace

Read `~/logs/finisher-tick.log` on smd-ops. Two lines look alike and mean
different things:

| Line                                                                           | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<ws>: cannot list Machines for ops-<slug> (fly failed: rc=N <error>)`         | `fly machine list` failed or printed no list, so the tick does not know whether the workspace is up. It is counted down for that tick: nothing is started and no held claim is read. The text after `rc=` is fly's own error with any token masked. "no access token available" means the tick ran without `OPS_FLY_TOKEN__<SUFFIX>`: check that `~/.fly-tokens` holds it; an expired or revoked token reads as a fly auth error.                                           |
| `previous tick still running: lock held by pid <n> since <time> (<m> minutes)` | The tick before this one has not finished, so this one did nothing. Normal now and then: a tick that wakes a stopped workspace can take minutes. Ending in `past the 180-minute bound`, the tick is stuck: on smd-ops, `ps -o pid,etime,args -p <n>` shows it; kill it and the next tick runs. Only the tick itself holds the lock (`bin/ops-lock-run`), so nothing it starts (fly's background agent) can keep it, as one kept the triage's for two days in December 2026. |
| `<ws>: ops-<slug> has no Machine`                                              | fly answered and the app has no Machine at all. The workspace was destroyed or never created: check `fly machine list -a ops-<slug>` and the workspace's entry in `workspaces.json`.                                                                                                                                                                                                                                                                                        |

`ops-selftest` on smd-ops runs the same lookup in the empty environment cron
gives the tick (`ops-finisher-tick --probe`) and prints a `PASS` or `FAIL
finisher` line for each workspace with a kind switched on.

## Stop it

- **One workspace, one kind:** remove the kind from `enabled_kinds` (above).
- **Everything, now:** on smd-ops, comment out the `ops-finisher-tick` line
  with `crontab -e` (the entrypoint adds the line back only when it is missing
  altogether, so a commented line stays off across reboots).
- **A running session:** on the workspace,
  `fly ssh console -a ops-<slug> -C "pkill -u finisher"` (root). The attempt
  ends `crash_rc<N>` and is mailed as held (a work-runner attempt 1 with nothing filed is run again
  instead; to stop a work-runner job for good, remove its kind from `enabled_kinds` too).
