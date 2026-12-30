# A demand SMD finished and filed by hand: record it as the task's delivery

**When to use it.** A demand task (the missing-records list and a draft
policy-limits demand) did not finish, and SMD finished the demand letter and
filed it into the matter by hand. Until it is recorded, the task stays `failed`:
the seat's task store says the demand was never delivered, and no row proves
which files were filed. After it, the task is `delivered`, with the filed files
and a `DELIVERY_PROVEN` row for them.

**Before:**

- Every document is filed on the matter the task files on (the request's matter,
  or the library matter for a rehearsal), in one folder.
- The task has ended `failed`, or it was withdrawn. A `held` task is withdrawn
  first:
  `operator/bin/work-kind-proof.sh <seat> withdraw demand <task_id> --by <you> --why "finished by hand"`
  ([work-kind-proof](work-kind-proof.md), "Withdraw a held task"). The tool refuses a held
  task and says so.
- The task dir still keeps its envelope (a finished task's dir is wiped after 72
  hours; past that the tool refuses).

**Name the files by their ids.** No record file is written. Each `--filed`
names one file id from the matter, with its role after a colon when it is not
the demand letter: `gap_audit` (the missing-records list), `attorney_notes`,
`coverage_report`. One must be the demand (`demand`, the default). The tool
reads each file by its id from the matter in Smokeball: its name, its size, its
folder, and its sha256 from a download. A file id that is not on the matter, is
deleted, or sits in another folder than the rest is refused before anything is
written.

**Run it as root on the seat, dry run first.** The tool reads what it needs
(the broker socket, the seat slug, the run and queue dirs, the Smokeball
settings) from the running task daemon's environment, by name only.

```bash
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.demand.deliver_by_smd <task_id> --filed <demand file id> --filed <list file id>:gap_audit --by <you> --dry-run"
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.demand.deliver_by_smd <task_id> --filed <demand file id> --filed <list file id>:gap_audit --by <you> --confirm <digest>"
```

The dry run prints the proof row, the ledger records, the task's state entry,
the reply's wake text and a digest, and writes nothing. The live run must repeat
that digest with the same `--filed` list; anything changed since is refused, so
dry-run again. It writes the `DELIVERY_PROVEN` row first, then moves the ledger
row `failed` to `running` to `delivered` with the folder and files, then marks
the task `delivered` in its daemon state. A run that stops part way exits 3
(`FAILED PARTWAY`): dry-run and confirm again, and it finishes from where it
stopped. A second record of a delivered task is refused.

**What the requester receives.** By default, nothing: recording sends no email,
and the dry run says so in one line, `EMAIL: no email will be sent ...`. Tell
her yourself, as an SMD note in her request's thread ([smd-note](smd-note.md)).

With `--notify`, the Operator sends its own bound reply in her request thread,
naming the recorded files as filed, without saying how they were made or that
any check ran on them (the wake says `Delivered by: SMD, by hand.`). The dry run
prints `EMAIL: the Operator WILL email the requester: <subject>`. `--notify` is
refused unless every file was filed or updated today in the seat's timezone;
for a filing on an earlier day, add `--filed-at <ISO 8601 time>` within the
last 24 hours.

Source: `operator/runners/tasks/tasks/demand/deliver_by_smd.py`, on
`operator/runners/tasks/tasks/hand_delivery.py` (the half every kind of deliverable shares).
