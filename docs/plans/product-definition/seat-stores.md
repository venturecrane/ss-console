# Step 6: the seat's stored names

Read from the repository on 2026-12-27; no seat was read. Decided that day by the Product Definition session.

## The decision

Step 6 removes stores nothing uses. The task tables in the seat's `audit.db`, and the folders named for jobs and lanes, change name once, in step 7, when the broker's code changes "job" to "task".

Nobody at a client and no portal page sees these names. The tables hold a client's live queue and the broker's claim checks, and programs on their own versions read them. Renaming them alone would change the same broker files twice.

## Deletions

Code goes first. A table or folder left on a seat goes from SMD's own seats first, then from a client's with no task open.

| Store                                                                     | Proof needed first                                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `casefile_jobs`: no writer, one laptop reader                             | archive its rows                                                                                                                                                                                                                                                                                                 |
| `records_tasks` (was `records_jobs`): no writer since 2026-12-25          | its newest row is older than its readers look back                                                                                                                                                                                                                                                               |
| `jobs`, `idempotency_keys` (ADR 0051)                                     | code removed and live on the client Operator 2026-12-28 (#4965), after a read-only count found no row in either there. The empty tables stay on a seat until they are dropped there. The heartbeat's `jobs_running` and `jobs_queued` count the document runner's queues (`shared/fleet_facts.py`), so they stay |
| `/opt/data/tasks/page-index`                                              | nothing writes it; purged on each seat                                                                                                                                                                                                                                                                           |
| The chronology run folder under its old name, and the old-folder handling | no saved envelope names that path                                                                                                                                                                                                                                                                                |
| `JOBS_LITIGATION_TEXTCACHE_DIR`, `/opt/data/audit.db`                     | absent on each seat                                                                                                                                                                                                                                                                                              |
| `operator/migrations/0001` tables no seat code creates                    | nothing applies or reads that file                                                                                                                                                                                                                                                                               |

## The rule for step 7

Each image, once at boot and before the broker starts, renames the tables to the names it uses. The release before the rename already carries the list, so going back renames them back.

- One list of old and new names, generated into each tree as `contracts/seat-layout.yaml` is.
- One transaction: drop the list's views, rename the tables, create read-only views under the other names, for programs outside the image.
- It runs once, before the broker's supervisor starts, and never on a respawn. It runs as the broker's own user. A failure ends the boot.
- If both names are real tables, an empty one is dropped; one with rows stops the boot.
- The image declares that it knows the names. The release tool refuses the renaming image where the current one cannot undo it, and refuses an image that does not know the names on a seat already renamed.
- Every reader inside the image moves in the same commit. `shared/review_job.py:90` and `review_answered.py:95` look for real tables only; left on a view they find nothing, and a completion could be sent twice.
- `<kind>_jobs` becomes `<kind>_tasks`; `medchron_job_units` and `medchron_job_work` become `medchron_task_units` and `medchron_task_work`. `job_id` becomes `task_id` only on tables that change name: elsewhere no view can cover it, and `negotiation_ledger.py:378` sends the column name on. Index names stay.

The folders follow the same rule in the same release: `/opt/data/jobs` is `/opt/data/tasks`, `/run/smd-jobs` is `/run/smd-tasks`, `/run/smd-lanes` is `/run/smd-kinds`, `/opt/jobs` is `/opt/tasks`. A saved path may name the old run folder, so each image links the other name to its own. Nothing is linked under `/opt/data`.

- An image that can do this is never followed by one that cannot (`operator/bin/lib/fleet/stored_names.py` reads it from the image). The volume epoch is not raised: that would also refuse the way back to the release before.
- The per-kind folders inside the tree (`jobs`, `demand-jobs`, `drafting-jobs`, `litigation-jobs`, `negotiation-jobs`) keep their names: see [code-names.md](code-names.md), "What is not renamed".

Two tested facts shape this. An update through a view reports no rows changed, which is how the broker checks a claim, so views are never written through. A view has no `rowid`, which `workrunner_adapters/seat_kept.py` asks for, so each view selects it by name.

### Work under way while the two sides differ

The workspace and the seat are released on their own, so each passes through a time when the other is a version away. Tested, not read: `operator/runners/tasks/tests/test_workspace_cross_version.py` runs each version's own start-up, runner, broker and workspace calls, and the release check runs it against the version before.

| While the work is under way                     | The offer slot                                           | The emailed request                                 |
| ----------------------------------------------- | -------------------------------------------------------- | --------------------------------------------------- |
| New workspace, old seat                         | Found, finished, entered once, one notice                | Found, answered once                                |
| Old workspace, new seat                         | The same                                                 | The same                                            |
| Either side released first, then the other      | A write cut off in the middle is finished, never doubled | A reply whose answer was lost is never sent again   |
| Rolled back after the folders moved, either way | The start-up moves the folder and tables back; the same  | Its row is in a table that keeps its name; the same |

A chronology, a demand and a litigation list are each taken, given back, taken again and ended the same way in every mix. One limit: a table made since the seat's last start has no view under its other name until the next start, so until then a workspace on the other release does not list the first task of a kind that seat never had. Taking and ending it go through the broker and work.

"Old" is the release that knows both names (#4978). The one before it knows neither the links nor the other tables' names, so the release that moves them never merges until the firm's seat runs #4978.

## Who reads the task tables

The Document Deliverables System session's files: `workspace_broker/handover.py`, `handover_return.py`, `handover_chron.py` (which also inserts chronology rows), `workrunner_adapters/seat_kept.py`, `readiness_finder.py` (it strips the suffix `_jobs`), `readiness_revise_set.py` (a saved snapshot's keys).

Inside the image: `shared/request_cards.py`, `request_card_kind.py`, `review_answered.py`, `review_job.py`; in `workspace_broker/`, each kind's `*_ledger.py` and `*_verbs.py`, `medchron_*`, `drafting_*`, `litigation_handed.py`, `negotiation_owed.py`, `firm_answer.py`, `help_signals.py`, `thread_recent.py`, `job_measures.py`, `note_filed.py`, `note_hand_filing.py`, `ops_concern.py`, and `smd_owed.py` (the insert for a document finished by hand).

Outside it: `ops-machine/laptop/requests_digest.py` and `bin/participant-fence-replay.py`. The first looks for real tables named `%_jobs`, so it must learn both names and views before the rename or it reports a day with no work.

The console reads the seat by the wire name `medchron_jobs`, not by the table.

## Waits for its own piece

Renamed or replaced once, by the piece that rebuilds it: `smd_owed`, `handover_deliveries`, `help_requests`, `peer_preferences`, `persona_observations`, `pending_rules`, `readback_*`, `rule_retire_watch`, `own_rule_*`, `exposure_override`, and the ops workspace's own records and settings keys.

## Left alone

- `audit_log.trust_ceiling` is one of the hashed columns of the Record's chain.
- The `persona` columns: `personas` is still the settings key.
