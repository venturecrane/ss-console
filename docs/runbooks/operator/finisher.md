# The finisher: a stopped drafting job finished without SMD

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

| Part                                         | Where it runs                    | What it does                                                                                                                                                                                                                                                                                                                                                                                                                         |
| -------------------------------------------- | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `operator/ops-machine/bin/ops-finisher-tick` | smd-ops, cron every 10 minutes   | No model. Lists the candidates (`finisher/candidates.py`, the seat's ledger read through the runtime-read seam), wakes each workspace that has one, hands each job to `ops-finisher-claim start`, settles each claim a filing left pending (`ops-finisher-claim settle`), and mails each held claim once. Log: `~/logs/finisher-tick.log` on smd-ops.                                                                                |
| `finisher/candidates.py`                     | smd-ops                          | A job is a candidate when its newest state row is `DRAFTING_JOB_HELD` or `DRAFTING_JOB_FAILED` in the last 48 hours, its reason code's class in `operator/bin/lib/work_health_drafting.py` is `smd_resume`, `smd_fix`, `smd_hand`, `smd_check` or `smd_request` (never `firm_told`), and its kind is switched on.                                                                                                                    |
| `bin/ops-finisher-claim`                     | the workspace, as ops            | Claims: disk floor (4096 MB free on `/home/ops`), one claim per job, at most 2 attempts, a running claim older than the wall clock plus its grace is expired. A `pending` claim (a filing still on it) never expires: `settle` ends it from the seat's answer, done when delivered, `retry` (attempt 2 starts next tick) or held when nothing was filed. Starts the attempt under `ops-job`, so the idle stop leaves the Machine up. |
| `bin/ops-finisher-run`                       | the workspace, as ops            | One attempt: runs the session as the user `finisher` with the client's tool key, then records the ending from what root recorded (`/var/lib/smd-finisher/<job>.json`), never from the session's words.                                                                                                                                                                                                                               |
| `bin/finisher-session`                       | the workspace, as finisher       | Pulls the inputs, runs `claude -p` on `finisher/BRIEF.md` with `finisher/settings.json`, caps of 45 minutes, 60 turns and $8, and removes the job dir when it ends.                                                                                                                                                                                                                                                                  |
| `bin/finisher-seat`                          | the workspace, as root, via sudo | The finisher's only way out: `pull <job>` (broker verb `drafting_job_finish_inputs`) and `submit <job> <edits.json>` (broker verb `drafting_job_finish`, at most 2 per job, counted before the send). Both refuse a job whose claim is not running. `settle <job>`, the one subcommand ops may run, looks at a pending claim's job (`drafting_job_finish_inputs`, no model).                                                         |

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
kind is never a candidate (`finisher/candidates.py` `FINISHABLE`, pinned to
`lane.KINDS` by a test) and is refused at the pull (`no_lane_checks`)
whatever this list says, and SMD finishes it by hand.

The pull also holds, before any session is paid for, a job whose checks
cannot run (its filed document or the firm's rules do not read, or a rule
has no code) and a job whose asks code will not hand to the agent. Code, not
the agent, fixes the asks, and it reads the email exactly as the revision
job itself does (`revise/instructions.py`): the reading that job already
saved, else the same one call on the firm's audit model, with the same code
checks of every quote and response number (`finisher/asks.py`). What that
reading refuses (`ask_unread`), a change to no response's words
(`ask_outside_responses`) and a change naming no response
(`ask_names_no_response`) are held at the pull as `pull_failed:<code>`;
nothing is filed.

1. Rehearse it at $0 on saved wrong revisions of past jobs, each with a hand
   answer key of the email's changes (`asks.json`, in the revision job's
   reading shape: `{"items": [{"quote": "<his words>", "set_type": "...",
   "numbers": ["4"], "mode": "replace", "part": "answer", ...}]}`):
   `python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --wrong w.docx --request r.txt --asks asks.json`.
   The bar: exit 0 on every case. Exit 0 means the correct final passed the
   gate and the delivery checks, the wrong round was refused, and the correct
   final with any one named response put back as the prior had it was
   refused `ask_partly_done`. Exit 1 is a failed case (`"verdict"` names it:
   `control_failed`, `accepted`, `revert_not_refused`); a failed control is
   always exit 1. Exit 2 is "not rehearsable": the verdict needs the paid
   rules reader; it is never counted as a pass. The rehearsal uses the hand
   answer key and never calls the reading model: it proves code's checks on
   the changes a person read, not the model's reading of the email.
2. Run the canary on the workspace and read its `finisher:` lines (all PASS):
   `fly ssh console -a ops-<slug> -u ops -C /opt/ops/bin/ops-selftest`.
3. In a reviewed PR, add the kind to that workspace's entry in
   `operator/ops-machine/workspaces.json`:

   ```json
   "finisher": { "enabled_kinds": ["revise_discovery_response"] }
   ```

4. After it merges, smd-ops reads it from its checkout of main within the hour
   (ops-triage moves that checkout to main every hour). Off is the same edit
   with the kind removed.

## A held claim

The email reads `[SMD Ops] Finisher held: <workspace> drafting job <ref>` and
names the job id, its kind, the attempts used and why it held:

| Reason                                 | Meaning                                                                                                                                                                    |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `refused_twice:<codes>`                | The code refused both rounds of edits; the codes are the gate's or the delivery checks' reasons.                                                                           |
| `refused_then_stopped:<codes>`         | One round was refused and the session ended without a second.                                                                                                              |
| `wall_clock`, `turn_cap`, `budget_cap` | The session reached a cap.                                                                                                                                                 |
| `budget_exhausted`                     | Attempt 1 spent the job's dollars, or did not report its spend (counted as the whole $8); attempt 2 was not started.                                                       |
| `no_submit`                            | The session ended without submitting anything.                                                                                                                             |
| `pull_failed:<code>`                   | The pull held the job before any session: `ask_names_no_response`, `ask_outside_responses`, `ask_unread`, `rule_uncoded`, `lane_unread`, `no_lane_checks`, or the seat's other refusal. |
| `pull_failed`, `not_on_volume`         | The inputs could not be fetched (no code recorded), or the job dir is not on the volume.                                                                                   |
| `no_tool_key`                          | The workspace has no tool key in `~/.ops-secrets`.                                                                                                                         |
| `expired`                              | Two attempts were cut off (the Machine stopped or the runner died) without recording an end.                                                                               |
| `crash_rc<N>`                          | The session exited with code N.                                                                                                                                            |
| `pending_unfiled`                      | A filing still on it past the wrapper's bound, settled later: nothing was filed, and no attempt was left.                                                                  |
| `pending_<code>`                       | A pending claim the seat refused to look at, by its code.                                                                                                                  |
| `sent_unanswered`                      | DO NOT FINISH BY HAND. A submit was sent and no answer came back: the filing may be on the matter.                                                                         |
| `finisher_partial`                     | DO NOT FINISH BY HAND. A version is on the matter and the delivery is not recorded: run `drafting_job_finish_resume`.                                                      |
| `filing_in_flight`                     | DO NOT FINISH BY HAND. The Operator holds a filing of this job (a submit or a pull was refused for it).                                                                    |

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

| Line                                                                   | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<ws>: cannot list Machines for ops-<slug> (fly failed: rc=N <error>)` | `fly machine list` failed or printed no list, so the tick does not know whether the workspace is up. It is counted down for that tick: nothing is started and no held claim is read. The text after `rc=` is fly's own error with any token masked. "no access token available" means the tick ran without `OPS_FLY_TOKEN__<SUFFIX>`: check that `~/.fly-tokens` holds it; an expired or revoked token reads as a fly auth error. |
| `<ws>: ops-<slug> has no Machine`                                      | fly answered and the app has no Machine at all. The workspace was destroyed or never created: check `fly machine list -a ops-<slug>` and the workspace's entry in `workspaces.json`.                                                                                                                                                                                                                                              |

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
  ends `crash_rc<N>` and is mailed as held.
