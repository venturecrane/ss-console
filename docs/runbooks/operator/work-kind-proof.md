# Runbook: a firm asked for a kind of task its seat has never done

You are here because team@ got a `[SMD Ops] <slug> NEW KIND OF ASK` card, or
`work-kind-proof.sh <slug> status` lists a task waiting on a proof.

**What this file does now (read 2026-12-21).** The seat's own runs of the
chronology, demand, records and drafting kinds of work were removed on 2026-12-12 and of
the negotiation watch on 2026-12-14, so no proof run can start for those keys: a
kind of task whose seat run is gone never starts a child, a proof run's included, and
its queued tasks wait for the firm's ops workspace
(`operator/runners/tasks/tasks/work_kind_proof.py`, `runs_on_seat`). A chronology,
demand or drafting request is handed to the workspace at intake when `request`
is in `handover_reasons` (`operator/workspace_broker/task_intake.py`), and never
becomes a held task. On those seats `lane-proofs.yaml` is chiefly two things:
the revocations that keep the seat's older routes closed, so a request is never
taken twice, and the `handover_reasons` switch. The steps below are the
procedure as it was, for a kind of task that still runs on its seat.

## The rule

No new kind of task goes live on a real firm request until it has passed a full
dry run on a real matter of that client (the Captain, 2026-10-13). About 45 of
the 52 defects A&P met between 09-01 and 10-13 happened in a kind's first one to
three live uses; wherever a dry run ran first, nothing reached the firm.

So the seat does not run it. The task stays **queued** (never failed: a failed
task is terminal), the firm's acknowledgement stays true (the work is queued),
and SMD is paged within minutes. The target is a released task within hours.

## What a kind of task is

A task is stored as a job (`job_id`) and its kind as a lane, so a kind key names a kind of task: the skill that queues it, plus the document
class for drafting, whose classes are different tasks.

| Key                                     | Proof run stops before                                                                |
| --------------------------------------- | ------------------------------------------------------------------------------------- |
| `medical-chronology-maintainer`         | the upload stage (package staged under `out/`)                                        |
| `demand-letter-drafter`                 | filing (letter, gap audit, attorney notes under `out/`)                               |
| `document-drafter.<class>`              | filing; caption corrections are journaled, not written                                |
| `document-drafter.library_setup`        | the reply (it reads the firm's matters and counts; files nothing)                     |
| `document-drafter.library_setup_accept` | the library write (`library_setup_rehearse.py --accept-dry` is the same checks at $0) |
| `litigation-status`                     | filing the workbook; runs on a copy of the real state cursor                          |
| `negotiation-watch`                     | any Negotiation Details write or notice (its dry run, ss#3119)                        |

An in-turn skill (`file-work-requests`, the router) is never held: the turn is
the act. Its first live use pages once, so SMD reads that first answer.

The proven set per seat is `operator/customers/<slug>/lane-proofs.yaml` (seed,
reviewed in git) plus the runtime events `jobs lane-proof accept|revoke`
writes on the seat's volume. Both are root-owned on the seat: the agent cannot
prove its own kinds of work.

**How a merged change reaches the seat (2026-12-09).** No person, no root shell
and no release. On every push to main the deploy job's publisher
(`scripts/ci-publish-customer-configs.sh`) runs `python -m tasks.work_kind_proof` on
each seat's `lane-proofs.yaml` and, only if it passes, writes it to
`vaults/<slug>/lane-proofs.yaml` (`scripts/lib/lane-proofs-publish.sh`, the
same helper the provisioner stages a new seat with), before the signed seat
spec that names its sha256. A file the validator refuses publishes nothing for
that seat and turns the deploy red. On the seat, the root config applier's
poll loop (`config_applier/work_kind_proofs.py`, every 15 seconds) adopts a changed
object into `/opt/data/tasks/lane-proofs.yaml`, root-owned 0644, and the gate
reads it on its next claim. A missing object, an R2 fault or a body the gate
could not read keeps the copy the seat has, and `lane-proofs.runtime.json` is
never touched. The boot fetch is the same adopter. Before this, only the
provisioner wrote the vault copy, so PR #4475's six revocations sat in git
while the seat kept running those kinds on its own route.

## The path from page to release

1. **Read the card.** It names the seat, the requester, the subject, the kind key and
   the task id it is holding.
2. **Check nothing is running for that kind of task.** `work-kind-proof.sh <slug> status`.
   A proof run waits for its kind of work to be idle by itself; this tells you when.
3. **Run the proof.**
   `operator/bin/work-kind-proof.sh <slug> dry-run <task_id> --wait 3600`
   The seat runs the held task's twin: the real pipeline (pull, every paid stage,
   every gate, the pre-delivery review, the render) on the request's own matter.
   Nothing is filed and nothing is emailed: the runner stops at its write stage
   and the Smokeball connector refuses every write while the run is marked a
   proof, so a runner that forgets its stop fails its proof instead of writing.
   The firm's task row does not move. Spend is real and is in `proof.json`.
4. **Read what it made.**
   `operator/bin/work-kind-proof.sh <slug> pull <task_id>` copies the twin to
   `$TMPDIR/lane-proof/<slug>/<task_id>` (refused inside a git checkout: it is
   client material). Read every document as the attorney would. A passed proof
   run is necessary, not sufficient: the 2026-10-12 discovery set passed its own
   gates with a false declaration in it.
5. **Fix and re-run, or accept.** A defect is fixed in code, merged, deployed
   (a reprovision; never while a task is running), and the proof re-run. When it
   is right, record the read with `crane_verify` and accept:
   `operator/bin/work-kind-proof.sh <slug> accept <task_id> --evidence vfy_... --by <you>`
   `accept` refuses without a passed proof run of that task and a verify id.
6. **The task releases itself.** On the kind's next tick the daemon clears the
   hold note from the ledger row (before running: a stale reason on a delivered
   row once told a requester something false), claims the task and runs it live.
   The deliver turn replies to the requester as for any task.
7. **Write it down.** Add the kind of task to the seat's `lane-proofs.yaml` with the
   task id, the date and the verify id, in a PR, so a recreated volume keeps it.
   The merge reaches the seat by itself (above).

## Proving a kind of task before the firm asks

Do not wait for a client request to find out whether a kind of task passes. `dry-run`
also takes a FINISHED task of that kind whose task dir still keeps its envelope
(task dirs are wiped 72 h after they end): the twin runs that real request again,
nothing is filed or emailed, the finished task's row and dir are untouched, and
no allowance is used. Pick the most recent real request of that kind, read the
artifacts, and `accept` on a pass. The next request of that kind then runs
straight through.

**When the only request of a kind is about to be wiped.** A finished task's
dir goes 72 h after it ends. While that kind of task is still being fixed, keep its
envelope: `operator/bin/work-kind-proof.sh <slug> keep <task_id>` copies the request
(never the records: a proof run pulls the matter afresh) to
`/run/smd-tasks/proof-envelopes/<kind>/`, root-only, for 14 days, and
`dry-run` finds it there after the task dir is gone.

## Undoing a proof

`operator/bin/work-kind-proof.sh <slug> revoke <key> --why "..." --by <you>`: new
tasks of that kind wait again. A revocation in `lane-proofs.yaml` (the
`revoked:` list) wins over every runtime proof until the file changes, and
takes effect on the seat within a poll interval of the merge's deploy.

## A task nothing takes

Some kinds no longer have a run on the seat, and no workspace takes them off
the seat once they are queued there: every drafting and demand document since
2026-12-27. Such a request belongs to the workspace, which is handed the email
itself at intake. It becomes a queued seat task only when the request could not be
handed over at intake, most often because the seat's `lane-proofs.yaml` was missing or could
not be read, so the switch in it that hands requests over read as off.

That task never starts. Repairing the file sends the next request to the
workspace and does not release this one, and a proof run of it is refused. SMD
is told once by the seat ("needs a hand finish"), by the request card ("Task
needs a hand finish") and by the hourly reading. Finish the document by hand,
then withdraw the task (below), and repair the file.

Which kinds these are is never a list kept by hand: `work_kind_takers.py`, written by
`operator/bin/gen-work-kinds.py` from `workrunner.enabled_kinds` and the seat's
own commands. Switching a kind on for a workspace changes the words with it
(run the generator in the same PR; CI holds the copies in sync).

## Withdraw a held task

Use this when a task is waiting on a proof and should never run: its request
was answered by hand, or the task's scope is wrong and a corrected request will
replace it. Left alone, a held task runs live the moment its kind is accepted,
and the firm gets a second document for an ask already answered.

`operator/bin/work-kind-proof.sh <slug> withdraw <kind> <task_id> --by <you> --why "<reason>"`

It runs the runner's own stop as root on the seat
(`operator/runners/tasks/tasks/stop.py`); the same thing by hand is
`fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.stop <kind> <task_id> --by <you> --why '<reason>'"`.
`<kind>` is the queue, not the kind key: `medchron`, `demand`, `drafting`
(every `document-drafter.<class>`), `litigation` or `negotiation`.

The envelope leaves the queue at once, so nothing can claim it, and that kind's queue records
the task `failed` with reason `stopped_by_smd: by <you>: <reason>` and
sets its hold aside within a second or two. Nothing is filed, no Operator turn
runs, and the client hears nothing. Running it twice is safe.

Exit codes: `0` stopped (or already stopped or failed); `1` refused (not root,
unknown kind of work, no such task, or the task was already delivered); `3` the stop is
written but that kind's queue has not recorded it yet. On `3` the task still never
starts; run the same command again to read it back. On `0` the last line reads
`after: state=stopped_by_smd ... ledger_recorded=True`.

Read it back: `operator/bin/work-kind-proof.sh <slug> status` shows the task gone
from "Waiting on a proof".

## What this does not cover

- An in-turn ask is paged, not held.
- A misread ask filed under a proven kind (the agent chose it) runs: the
  pre-delivery review is the control for that, not this gate.
- A held task nobody proves waits indefinitely. `status` lists every hold with
  its age; the card fires once per held task. One that should never run is
  withdrawn (above).
