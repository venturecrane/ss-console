# The finisher: a stopped drafting job finished without SMD

**What it does.** When a drafting job on a client seat ends held or failed on a
stop that is SMD's to settle, a bounded Claude session (the finisher) starts on
that client's ops workspace within about 10 minutes. It reads the attorney's
request, the document as filed and the matter files it is given, and proposes
edit rows. It writes no document and sends nothing. The Operator's own code
checks the rows (the broker verb `drafting_job_finish`) and, when it accepts
them, hands them back to the Operator's own revision run as that run's edit;
the run then renders the document, writes the attorney notes, files the new
versions and sends the one normal reply, exactly as for a revision it finished
alone. The finisher itself files nothing. When the code refuses the rows, the
finisher gets one more round. When it cannot finish, SMD gets one email and
finishes the job by hand ([drafting-deliver-by-smd](drafting-deliver-by-smd.md)).

Only a revision of a filed document can be handed back, and only once: a job
the Operator stops again after a hand-back is never taken a second time. A
revision whose own filing may have sent a version, a form set, and a job that
stopped before its checklist was made are refused before anything is read.

Nothing starts until a kind is switched on for a workspace. Every kind is off
by default.

## The parts

| Part                                         | Where it runs                    | What it does                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| -------------------------------------------- | -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `operator/ops-machine/bin/ops-finisher-tick` | smd-ops, cron every 10 minutes   | No model. Lists the candidates (`finisher/candidates.py`, the seat's ledger read through the runtime-read seam), wakes each workspace that has one, hands each job to `ops-finisher-claim start`, settles each claim left pending (`ops-finisher-claim settle`), and mails each held claim once. Log: `~/logs/finisher-tick.log` on smd-ops.                                                                                                                                              |
| `finisher/candidates.py`                     | smd-ops                          | A job is a candidate when its newest state row is `DRAFTING_JOB_HELD` or `DRAFTING_JOB_FAILED` in the last 48 hours, its reason code's class in `operator/bin/lib/work_health_drafting.py` is `smd_resume`, `smd_fix`, `smd_hand`, `smd_check` or `smd_request` (never `firm_told`), and its kind is switched on.                                                                                                                                                                         |
| `bin/ops-finisher-claim`                     | the workspace, as ops            | Claims: disk floor (4096 MB free on `/home/ops`), one claim per job, at most 2 attempts, a running claim older than the wall clock plus its grace is expired. A `pending` claim (the Operator still checking past the wrapper's bound) never expires: `settle` ends it from the seat's answer, done when handed back or delivered, `retry` (attempt 2 starts next tick) or held when nothing was handed back. Starts the attempt under `ops-job`, so the idle stop leaves the Machine up. |
| `bin/ops-finisher-run`                       | the workspace, as ops            | One attempt: runs the session as the user `finisher` with the client's tool key, then records the ending from what root recorded (`/var/lib/smd-finisher/<job>.json`), never from the session's words.                                                                                                                                                                                                                                                                                    |
| `bin/finisher-session`                       | the workspace, as finisher       | Pulls the inputs, runs `claude -p` on `finisher/BRIEF.md` with `finisher/settings.json`, caps of 45 minutes, 60 turns and $8, and removes the job dir when it ends.                                                                                                                                                                                                                                                                                                                       |
| `bin/finisher-seat`                          | the workspace, as root, via sudo | The finisher's only way out: `pull <job>` (broker verb `drafting_job_finish_inputs`) and `submit <job> <edits.json>` (broker verb `drafting_job_finish`, at most 2 per job, counted before the send). Both refuse a job whose claim is not running. `settle <job>`, the one subcommand ops may run, looks at a pending claim's job (`drafting_job_finish_inputs`, no model).                                                                                                              |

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

1. Run the canary on the workspace and read its `finisher:` lines (all PASS):
   `fly ssh console -a ops-<slug> -u ops -C /opt/ops/bin/ops-selftest`.
2. In a reviewed PR, add the kind to that workspace's entry in
   `operator/ops-machine/workspaces.json`:

   ```json
   "finisher": { "enabled_kinds": ["revise_discovery_response"] }
   ```

3. After it merges, smd-ops reads it from its checkout of main within the hour
   (ops-triage moves that checkout to main every hour). Off is the same edit
   with the kind removed.

## A held claim

The email reads `[SMD Ops] Finisher held: <workspace> drafting job <ref>` and
names the job id, its kind, the attempts used and why it held:

| Reason                                 | Meaning                                                                                                                            |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `refused_twice:<codes>`                | The code refused both rounds of edits; the codes are the gate's reasons.                                                           |
| `refused_then_stopped:<codes>`         | One round was refused and the session ended without a second.                                                                      |
| `wall_clock`, `turn_cap`, `budget_cap` | The session reached a cap.                                                                                                         |
| `budget_exhausted`                     | Attempt 1 spent the job's dollars, or did not report its spend (counted as the whole $8); attempt 2 was not started.               |
| `no_submit`                            | The session ended without submitting anything.                                                                                     |
| `pull_failed`, `not_on_volume`         | The inputs could not be fetched, or the job dir is not on the volume.                                                              |
| `no_tool_key`                          | The workspace has no tool key in `~/.ops-secrets`.                                                                                 |
| `expired`                              | Two attempts were cut off (the Machine stopped or the runner died) without recording an end.                                       |
| `crash_rc<N>`                          | The session exited with code N.                                                                                                    |
| `pending_unfiled`                      | Still checking past the wrapper's bound, settled later: nothing was handed back, and no attempt was left.                          |
| `pending_<code>`                       | A pending claim the seat refused to look at, by its code.                                                                          |
| `may_have_been_sent`                   | DO NOT RESEND. The Operator's own filing of this revision sent a version it never confirmed: read the thread and the matter first. |
| `sent_unanswered`                      | DO NOT FINISH BY HAND. A submit was sent and no answer came back: the edits may have been handed back.                             |
| `finisher_partial`, `filing_in_flight` | DO NOT FINISH BY HAND. Only from a seat on a release before the hand-back: a finisher filing may be on the matter.                 |

A claim the Operator accepted ends `done` and is never mailed: the edits were
handed back, and the Operator files and replies on its own run. Its delivery
proof is recorded with review `handoff_check` (checked by the finisher's code
and reader, not the Operator's own review), and work health lists the job as
finished by the Operator.

Read the claims and the attempt's log on the workspace (codes and ids only):

```bash
fly ssh console -a ops-<slug> -u ops -C "/opt/ops/bin/ops-finisher-claim list"
fly ssh console -a ops-<slug> -u ops -C "tail -20 /home/ops/logs/finisher-<job>-a<attempt>.log"
```

A held claim is final: it is never tried again. For `may_have_been_sent`
(the email says "Read the thread and the matter first; do not resend") and for
`sent_unanswered`, `finisher_partial` and `filing_in_flight` (the email says
"Do not finish by hand"), check the ledger, the thread and the matter first: a
hand delivery would file beside the Operator's. A double refusal
(`refused_twice`) wrote, filed and sent nothing. Every other reason: finish the job by hand
([drafting-deliver-by-smd](drafting-deliver-by-smd.md)). The finisher's job
dir is removed when its session ends, so the inputs are not left on the
workspace. To see what the finisher saw, a root shell on the workspace can
fetch them again only while a claim is running; for a held job, read the job
on the seat instead.

## A hand-back in progress

Once the code accepts the rows and the reader passes them, the Operator writes,
on the seat, the revision run's own edit (`data/revised.md`,
`data/revision.json`), pins the run's base to the filed versions the finisher
read (`data/base/`), marks the edit stage done by the finisher, writes the
record `<job dir>/finisher/handback.json` and the run's resume marker. Its next
tick runs the job from there. The record also keeps the cautions the code
worked out (each value changed and where else it appears, each word that may
be a name and is found nowhere in the file, each shortened quotation and the
words it leaves out); the run lists them in the attorney notes.

Once the record is written, every later ask about the job (a re-pull, a
re-submit, the tick's settle) gets the same answer, handed back, whatever the
job is doing since: running, delivered, or stopped again. The broker passes
every such ask to the seat's runner, which judges the job's state. The claim
ends `done` and nobody is mailed.

While a resume marker waits for a job (a hand-back's, or SMD's own resume),
recording that job's delivery by hand is refused, on every lane
([drafting-deliver-by-smd](drafting-deliver-by-smd.md) and the chronology
lane's): the lane is about to run it and would file beside the hand record.
This is deliberate (2026-12-01); before, the hand record went ahead. Let the
run finish, or stop it, then record.

The attorney notes say "Yes" only for an item the code checked as made. An
item the code cannot decide is listed to be read against the request, and an
ask the session declared needs no change (or left untouched) is "No", left as
filed, with the reason it gave.

**Release order.** smd-ops (the ops scripts, `ops-finisher-tick`,
`ops-finisher-claim`, `finisher-seat` on each workspace) takes this change
BEFORE any client seat does. An older settle reads the seat's new `handed_back`
answer as nothing filed and mails a held claim.

- **The seat restarted mid-hand-back.** Nothing to do: the next ask about the
  job writes the marker if it is missing and gives the same answer. The first
  write clears the run's edit stage, so a run anyone starts on a hand-back cut
  short edits afresh from the pinned base, and a run on stage marks with no
  record files nothing (`handoff_unchecked`). The same rows asked again reuse
  the reader's verdict kept in `<job dir>/finisher/<key>/reader.json`: one
  reading is paid once.
- **The filed draft does not read back** (`revise_base_unproven` at the pull).
  The Operator's own base proof ran on the file before it was handed out, and
  nothing was kept. The claim holds on the pull; finish it by hand.
- **The rendered brief is not what was checked** (`handoff_unchecked`, "the
  rendered brief is not the text the finisher's checks read"). The run renders
  the handed-back text and compares it with the text the code and the reader
  checked (its sha256 is in the record); a render that changed it (a
  settlement figure reserved for the attorney, say) files nothing. Do not
  resume it (a resume renders the same edit and fails the same way) and the
  finisher never takes it again: finish it by hand. Work health flags it with
  that line.
- **`handoff_mismatch`** (the resumed run reads the form-set decision otherwise
  than the finisher took it). Nothing was filed. Do not resume it: a resume
  walks the same handed-back edit and fails the same way. Finish it by hand.
- **`finisher_partial`, `finisher_unfiled`** on a job's ledger row are left by
  the finisher that filed (before 2026-12-01). `drafting_job_resume` refuses a
  job with either reason, and the triage gives each its own line: read the
  matter and finish or record it by hand.
- **`filing_pending`** (the claim ends `pending`, no email). The wrapper stopped
  waiting while the Operator was still checking. Each tick settles it: handed
  back or delivered ends it `done`; still on it leaves it; not handed back
  (the reader or the base stopped it) starts attempt 2 if one is left, else
  holds it `pending_unfiled` and mails it.
- **The run stops again after a hand-back** (the firm saved the document
  meanwhile, say). It ends held or failed on its own reason, the work-health
  triage lists it as for any job, and the finisher never takes it again: finish
  it by hand.

## Stop it

- **One workspace, one kind:** remove the kind from `enabled_kinds` (above).
- **Everything, now:** on smd-ops, comment out the `ops-finisher-tick` line
  with `crontab -e` (the entrypoint adds the line back only when it is missing
  altogether, so a commented line stays off across reboots).
- **A running session:** on the workspace,
  `fly ssh console -a ops-<slug> -C "pkill -u finisher"` (root). The attempt
  ends `crash_rc<N>` and is mailed as held.
