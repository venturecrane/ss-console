# Step 7: code names, folders and stored names

The Captain approved this plan on 2026-12-28 ("yes, approved, start on the consoles and our own tools"). Each restart of the firm's Operator needs his yes when it comes.

## The finish (2026-12-30)

The Captain, 2026-12-30: "I'd rather just put the effort in now to get it done and get it cleaned up and get it over with". This replaces "What is not renamed" and the 2026-12-29 decision on piece 4 below. Every old name goes; nothing waits for a change that happens to open its file.

| Slice | What                                                                                                                                                                                                                                                                                                                                       | What it reaches                                 |
| ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------- |
| A     | Everything outside `operator/`: the console, tests, scripts, our own tools, current docs                                                                                                                                                                                                                                                   | the console                                     |
| A2    | The stored product name `hosted-agent` becomes `operator-online`. Not `operator`: the stored name also decides who opens which page, and one shared name let a client's administrator open an online buyer's card page (found in review, 2026-12-30, never merged). First the code reads both, then a migration moves the rows             | the console and its database                    |
| B0    | Everything that listens to an Operator hears the new names beside the old. **Done:** #5059, live 2026-12-30, with migration 0161                                                                                                                                                                                                           | the console and our own tools                   |
| B     | Everything in the seat image and bundle. Says the new names and hears both; what is stored does not move. **Done**                                                                                                                                                                                                                         | one restart of each Operator                    |
| C     | One image update each of the client's workspace and smd-ops: a launcher in the checkout, the crontab installed whole at boot, `ops-idle-stop` reading its list from that crontab. **Done:** #5060, live 2026-12-30 (the client's workspace 1:52 PM MST, smd-ops 1:53 PM MST)                                                               | the workspace and smd-ops                       |
| D     | `eight`, `workrunner`, `workrunner_adapters` and `ops-machine/finisher` become `operator/document_deliverables`. **Done** 2026-12-30; the packages that answered the old names go in #5134                                                                                                                                                 | the workspace, by itself at its first idle pull |
| E     | The stored names still left, at boot, with a way back to B. **Done:** every running Operator took them on an image from before #5134                                                                                                                                                                                                       | one restart of each Operator                    |
| F     | Every reader of both names, the links and the rename tool come out: outside the Operator #5129, in it, on the workspace and in the workspace's image #5134, then the last readers on the workspace. The rename tool is gone (#5139). On the client's Operator since 2027-01-01, but for #5139's part, which it takes with its next release | each Operator, the workspace and smd-ops        |

Order: A now. B and C are built side by side. D merges only after B is live and C is deployed, both read back. E after B. F last. Each restart, image update and the merge of D needs the Captain's yes.

**Names settled:** `operator/eight` is `operator/document_deliverables`; `workrunner` is its `runs`, `workrunner_adapters` its `support`. Handover is "handed". The finisher's pickup is the Coordinator's, its walled account is `walled`, and work SMD finishes by hand stays "hand finish". `ops-monitor` is `ops-supervisor`. `~/workrunner/<row>` is `~/requests/<row>`. `JOBS_*` is `TASKS_*`. The card kind `lane_unproven` is `task_for_workspace`, which is what it means now.

**Found by name in text, so a rename can miss them without anything failing.** Each changes in the same commit as the code, with a test:

- The deny rules in `operator/eight/settings.json` and `ops-machine/finisher/settings.json`, `finisher/sudoers` and `workspace-automode.json`. A rule that names old code stops denying. One test per rule, old spelling and new.
- The workspace's crontab, which is on the volume and patched by script name, and `ops-idle-stop`, which matches process names cut to 15 characters.
- The four path lists in `.github/`: a folder missing from them builds no release or skips its tests. A test holds that every folder under `operator/` is on a list or named as excused.
- The hourly watch on smd-ops, which reads the workspace by path and updates separately: it learns both in B.
- The tools a skill names. An Operator takes its image before its skills, so the release that renamed them offered every one under both names. The image built since 2026-12-31 offers today's alone.
- Module names passed to `python -m`, `PYTHONPATH` lines, briefs and agent-read pages.

**Left as written, on purpose:** past Record entries and the vocabulary that checks them; the saved files of finished tasks on each Operator's disk (many shapes; one missed makes a finished task read as never finished). One generated reader of past names understands both.

**What is held, and what is not.** There is no test that fails on every old word. `operator/bin/tests/test_seat_stores_new_names.py` fails when a seat program asks a store by an old name, and `tests/ops-image-checkout.test.ts` when an image asks a checkout for something it lacks. `job`, `lane`, `handover` and `workrunner` are still in code names and comments under `operator/`; the counts are in [alignment.md](alignment.md).

## Slice D, as built

- **Where things are.** `operator/document_deliverables` is the system; `runs` was `workrunner`, `support` was `workrunner_adapters`, `pickup` was `ops-machine/finisher/candidates.py`. The plans moved to `docs/plans/document-deliverables`.
- **The old names are gone (2026-12-31).** `operator/eight`, `workrunner`, `workrunner_adapters` and `support/old_names.py` answered for a session or a run begun before the pull. A request stopped before it is finished by today's code: each step is a new agent, told today's command (`tests/plumbing/test_begun_before.py`). The lines of `document_deliverables/settings.json` that named them went with them.
- **The workspace's image (2026-12-31)** has one name for each script: no links, `ops-machine/walled/{settings.json,sudoers,offline}`, and its reason codes without `workrunner_`. The image after it (#5138) reads one spelling of `~/schedules-off`, says a hold's code in one, and goes on with the next routine update, either Machine first. Its tick still hears the other spelling, until both Machines run it.
- **What a deployed image asks of a checkout** is read off the image's own files by `tests/ops-image-checkout.test.ts`: every path, every program it asks the launcher for, and every setting must be there after a pull.
- **The programs' venv** is `runners/tasks/.venv`, made by the first tick after the pull. `runners/jobs/.venv`, the one before, was removed from both Machines by hand.
- **Not moved:** `~/workrunner`, `~/finisher`, `state/monitor/eight`, `needs_smd:*`, `workrunner_*` and the settings keys. They are stored names, slice E.
- **The tool that made the move** is gone, with the rest of `scripts/rename`.

## Slice E: the stored names that move

**Built 2026-12-30, and on every running Operator since.** The release before it (B2) hears both spellings, writes the old ones and undoes this one at its own boot. The seat's pairs have one home, `operator/connectors/_contract/records_contract/both_names.py`; the tables' and columns' were in `workspace_broker/task_tables.py` until 2026-12-31. The programs outside the seat hear both too: `operator/bin/lib/seat_names.py` and `src/lib/operator/request-card-wire-names.ts` hold their pairs, and `operator/bin/tests/test_stored_names_heard.py`, and in `operator/document_deliverables`, `support/tests/test_stored_names_read.py` and `tests/plumbing/test_stored_names.py`, hold the readers.

### Three rules

1. **A name is moved; what is written under it is not rewritten.** Tables, columns and folders are renamed whole. A Record entry, a saved request, a queued file, a row's text and a finished task's files keep the words they were written with, and every reader hears both. So a seat always holds both spellings, before the move and after it.
2. **Every program that reads hears both before any program writes the new one, inside the seat too.** B2 did that. A program keeps the known (old) name in memory and in a call; `both_names.stored*()` puts the new one in at the edge where a thing is stored, and F takes the old ones out of the programs.
3. **`task_id` alone is not proof that an id is ours.** Hermes writes its own `task_id` on every tool call's Record entry (`plugins/hermes-smd-audit/emit.py`), and the client's system calls the id of a calendar task the same. Ours is a ULID and theirs are not, so a reader takes `task_id` as ours only when it is a ULID. The seat's own readers need the same rule.

### Tables and columns, in the seat's `audit.db`

The boot step that moved the task tables (`workspace_broker/task_tables.py`, taken out 2026-12-31) did this, before the broker started and in its one transaction.

| Table                   | Old column or name  | New                   | Who writes                 | Who reads                                                                                                      |
| ----------------------- | ------------------- | --------------------- | -------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `handover_deliveries`   | the table           | `handed_deliveries`   | `handover_return.py`       | `handover_return.py`, `handover_correct.py`, `note_filed.py`; outside, `ops-machine/laptop/requests_digest.py` |
| `demand_spend`          | `job_id`            | `task_id`             | `demand_ledger.py`         | the same ledger                                                                                                |
| `drafting_spend`        | `job_id`            | `task_id`             | `drafting_ledger.py`       | the same ledger                                                                                                |
| `litigation_spend`      | `job_id`            | `task_id`             | `litigation_ledger.py`     | the same ledger                                                                                                |
| `negotiation_spend`     | `job_id`            | `task_id`             | `negotiation_ledger.py`    | the same ledger                                                                                                |
| `negotiation_notices`   | `job_id`            | `task_id`             | `negotiation_ledger.py`    | the same ledger, which also sends the column's name on in its answers                                          |
| `drafting_waiting`      | `after_job_id`      | `after_task_id`       | `drafting_waiting.py`      | the same file, `drafting_additions.py`                                                                         |
| `medchron_page_credits` | `job_id`            | `task_id`             | `medchron_credits.py`      | the same file; the console through the chronology page (`src/lib/admin/medchron-tasks-read.ts`)                |
| `medchron_redo_handled` | `job_id`, `for_job` | `task_id`, `for_task` | `medchron_redo_handled.py` | the same file                                                                                                  |

- These tables keep their own names except the first, so no view can cover their columns. The boot step gains a second list, (table, old column, new column), run in the same transaction. Each view of a renamed table is made as today.
- Index names stay. `audit_log` is not touched: past entries are part of its chain.

### Values a row or a Record entry holds

Written new from E on; past ones stay.

| Where                                             | Old                                                                                                 | New                                       | Who writes                                                                                                     | Who reads                                                                                                                                                            |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------- | ----------------------------------------- | -------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Record entries (`audit_log.metadata`), keys       | `job_id`, `lane`, `wake_job_id`                                                                     | `task_id`, `work_kind`, `wake_task_id`    | each kind's ledger, `delivery_proof.py`, `smd_owed.py`, `audit_verbs.py`, `reply_binding.py`, the reply plugin | the seat's queries listed below; outside, `bin/lib/work_health*.py`, `miss_derive.py`, `finisher/candidates.py`, `participant-fence-replay.py`, `requests_digest.py` |
| Record entries, other keys                        | `job_kind`, `seat_delivered_job`                                                                    | `task_kind`, `seat_delivered_task`        | `library_setup_ledger.py`, the reply plugin                                                                    | nobody asks the Record for them                                                                                                                                      |
| `smd_owed.kind`                                   | `drafting_job_stopped`, `medchron_job_stopped`, `demand_job_stopped`, `workspace_job_stopped`       | the same with `_task_stopped`             | `handover.py`, `handover_return.py`                                                                            | `handover.py`, `handed_cards.py`, `handed_record.py`; outside, `work_health_owed.py`                                                                                 |
| `smd_owed.reason`, and a proof's `code`           | `job_stopped`                                                                                       | `task_stopped`                            | `handover.py`, `delivery_proof.py`                                                                             | `handed_cards.py`; outside, `finisher/candidates.py` and its list in `workspaces.json`, `work_health_proof.py`                                                       |
| `smd_owed.detail`                                 | `job <id> had ended`                                                                                | `task <id> had ended`                     | `smd_owed.py`                                                                                                  | outside, `work_health_owed.py`, `miss_subs.py`                                                                                                                       |
| `smd_owed.envelope_json`, and each of its `tasks` | `lane`, `prior_job_id`                                                                              | `work_kind`, `prior_task_id`              | `task_intake.py`, `handover.py`, `handover_return.py`                                                          | `handover.tasks_of`, `handed_cards.py`; outside, `eight/plumbing/ops.py`, `workrunner_adapters/seat_handover.py`                                                     |
| `smd_owed.closed_why`                             | `handover_delivered`, `handover_already_answered`, `handover_nothing_asked`, `handover_covered:`    | the same with `handed_`                   | `handover_settle.py`, `handover_return.py`                                                                     | `handed_cards.py`; the laptop's digest prints it as it is                                                                                                            |
| The kind of a reply's binding and of a wake       | `<kind>_job` for demand, drafting, litigation, medchron, negotiation, note, records; `handover_job` | `<kind>_task`; `handed_task`              | the reply plugin, `task_notes.py`, `handover_seat.py`                                                          | `reply_binding.py`, `delivery_proof.py`, `reply_text.py`, `fixed_wording.py`, `participant_fence.py`, `review_task.py`; outside, `participant-fence-replay.py`       |
| Two other stored words                            | `sent_by: job_note`; a chronology's requester `workspace-handover`                                  | `task_note`; `workspace-handed`           | `task_notes.py`; `handover_chron.py`                                                                           | `handover_chron.py` for the second; nobody outside                                                                                                                   |
| A task's note while it waits on the workspace     | `lane_unproven`                                                                                     | `task_for_workspace`: B writes it already | the runner's gate                                                                                              | both spellings heard on both sides since B                                                                                                                           |

The participant fence and its replay name the binding's kind in a key that ties a reply to its task (`<kind>_job:<id>`). They change in one commit, and that commit teaches both files both kinds: a wake queued before the restart is answered after it. In the fence's own key `lane` names a route, not a kind of work, and stays. `job_stopped` also stays where a client's settings file lists it as a value of the hand-over switch, and `exhibits.job_cap_usd` in the firm's authored file.

### Files and folders, under the run directory (`/run/smd-tasks`, which is `/opt/data/tasks`)

| Old                                                                               | New                                                  | Who writes                                                                                | Who reads                                                                                 |
| --------------------------------------------------------------------------------- | ---------------------------------------------------- | ----------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| `jobs/` (chronologies)                                                            | `tasks/`                                             | the runner (`tasks/work_kinds.py` `KIND_TASKS_DIR`)                                       | the runner; outside, `workrunner_adapters/seat_take.py`, `seat_calls.py`, `seat_chron.py` |
| `demand-jobs/`, `drafting-jobs/`, `litigation-jobs/`, `negotiation-jobs/`         | the same with `-tasks`                               | the same                                                                                  | the same                                                                                  |
| `lane-proofs/`                                                                    | `kind-proofs/`                                       | `tasks/proof_run.py`; made at boot by `entrypoint-work-kind-proofs.sh`                    | the runner; outside, `bin/work-kind-proof.sh pull`                                        |
| `lane-holds/`, and `lane-hold.json` in a task's folder with its key `lane_key`    | `kind-holds/`, `kind-hold.json`, `work_kind_key`     | `tasks/work_kind_proof.py`, `workspace_take.py`, `smd_stop.py`                            | the same, `retention.py`                                                                  |
| `lane-proofs.runtime.json`                                                        | `kind-proofs.runtime.json`                           | `tasks/work_kind_proof.py`                                                                | the same, `work_kind_takers.py`                                                           |
| A queued request and a task's `envelope.json`: `job_id`, `lane`, `prior_job(_id)` | `task_id`, `work_kind`, `prior_task(_id)`            | the broker at intake (`drafting_route.py`, `drafting_revise_units.py`, the ledgers)       | the runner; outside, `seat_take.py`, `seat_calls.py`, `seat_revise.py`                    |
| A task's saved files: `job`, `prior_job`, `by_lane`, `job_cap_usd`                | `task`, `prior_task`, `by_work_kind`, `task_cap_usd` | the runner (`drafting/served.py`, `forms/saved.py`, `exhibit_plan.py`, `matter/store.py`) | the runner. A finished task's files are never rewritten                                   |

`note-jobs/` is not renamed: no program writes it, and one seat check waits for it to be purged. `job.json` keeps its name (its keys are the new ones since F1: the runner writes it fresh before every run and every resume, so a release put back never reads one of these), and so do the queue folders, which never had an old word. Folders are renamed at boot, one rename each, after the tables. A task is moved whole with its folder. Its saved files name that folder in full, so the old name stays as a link to the new one, and a program that walks both counts each file once.

The bundle and the image must agree on these folders, so the bundle's layout number goes from 4 to 5: an image takes no bundle of another layout.

### What the client's settings hold

| Old                                                                                 | New                                  | Who writes                                                                                   | Who reads                                                                                                                                                            |
| ----------------------------------------------------------------------------------- | ------------------------------------ | -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `operator/customers/<slug>/lane-proofs.yaml`, its copy in the vault and on the seat | `kind-proofs.yaml`                   | us, in git; `scripts/lib/kind-proofs-publish.sh`, `bin/lib/stage-work-kind-proofs-inputs.sh` | the seat's boot and live apply, `work_kind_takers.py`, `tasks/work_kind_proof.py`; in the checkout, `work_health_revoked.py`, `miss-collect.py`, the Deploy workflow |
| in it, `handover_reasons`, `handover_options`                                       | `handed_reasons`, `handed_options`   | us, in git                                                                                   | `handover.py`, `task_intake.py`                                                                                                                                      |
| `customer.yaml`: `per_job_cap_usd`, `lane_memory_mb`                                | `per_task_cap_usd`, `work_memory_mb` | us, in git                                                                                   | both are heard already (`operator/contracts/client-settings-names.yaml`)                                                                                             |

The file in git and its readers in the checkout change in one commit. The publisher writes one vault object, `kind-proofs.yaml`, the file as reviewed, byte for byte, because the signed seat spec holds its sha256. Until 2026-12-31 it also wrote `lane-proofs.yaml`, the same file with each switch under both keys, for a seat on B; no running seat reads that name, and the copies already stored are still there. Whoever reads the file hears both keys, so the boot moves the file like any other and compares nothing: the vault's copy is fetched again at every boot and stands over the one on the seat.

### Forward

1. The release tool reads from the image that it can undo the names, and refuses one that cannot (`bin/lib/fleet/stored_names.py`). A list of files does not show it, so the image build records it: `stored_names` in the image's capabilities file, from `both_names.IMAGE`, says which names the image writes (2 from E on, 1 on B2) and which it can undo (2 on both). An image that undoes the newest names is taken at once. Any other is weighed against every image the seat was ever on, and refused when it cannot undo the newest names one of them may have written. An image whose build cannot be read counts as having written the newest there are, unless it is older than the image the seat would go to. No task is running.
2. The boot, once, before the broker: in one transaction the views are dropped, `handover_deliveries` is renamed, the listed columns are renamed, and the views are made again under the other table names. Then the folders and the files, each by one rename. Where a proofs file already stands under the new name, that one is the vault's and stands, and the older one is removed. A link under the new name, left by B2 going back, is taken away first.
3. Both names there: an empty one is removed; if two folders both hold something the boot stops and says which. A boot cut off half way finishes the rest at the next one, since each step first looks at what is there.
4. The rows are counted before and after, table by table, and the counts are put in the boot's own report.

### Back

The image before runs the same list the other way at its own boot. What E wrote meanwhile stays in the new words, so the image gone back to must hear them: a request accepted under E and finished under B, an entry that says a delivery was proven, a reply bound to its task. The volume epoch stays at 3.

### Before E can be released

- **The programs outside the seat are running first.** The client's workspace and smd-ops each report a checkout that contains the commit that merged `refactor/stored-names-readers`, read from the machine itself (`git merge-base --is-ancestor <that commit> HEAD` in its checkout), and the console is deployed from it. An older one does not find the new names, and reads a seat's tasks as missing. `fleet release` reads neither machine's checkout and not the console's, so nothing refuses E for this: whoever releases it reads all three and writes down what each said.
- The round trip B2, E, B2, E is run at $0 by `operator/bin/tests/test_stored_names_round_trip.py`, over the two boot blocks as they are written, and again with every boot cut off before each thing it changes.
- **What landed on main since is read again for stored names.** New code that asks for one in the old spelling merges with no conflict and finds nothing: the drafting cost limit did (its delivery table, kind of work, closing reason and alert id), and would have counted no request toward the limit. Its fix is in `refactor/last-old-names` (`workspace_broker/drafting_usage_store.py`, `drafting_usage_seat.py`) and goes with B2 or E, whichever meets that code first.

### Not in E

- Page names a seat serves (`medchron_jobs`; the console and the workspace have asked for `medchron_tasks` since 2026-12-31), reason codes and alert kinds (`job_failed`, `job_held`, `job_ended`, `bad_job`, `no_such_job`, `unknown_job`, `addition_job_ended`, `job_reply_*`, `job_stuck`, `job_hand_*`, `<kind>_job_failed`, `lane_not_enabled`, `handover_not_started`, `handover_staged_waiting`), and the stand-in packages: F. Open issues and the keys that stop a second alert hold the codes.
- What the two sides say to each other in a call (`for_job`, `exclude_job_id`, `job_state`, `job_reason`, `job_clients`, `job_pages_credited`, `job_ids`, `lanes_read`, `no_job`, `no_lane`, and the `handover_*` module): these are answers, not stored. D changes what the workspace says; the seat stops hearing the old ones in F.

### Slice F1, as built: the names inside the code

Every variable, parameter, attribute, function, class, module and test name says task and kind of work, and a program holds a field by the same name it is stored under. A program did it, since removed. No listener is gone: `both_names.py` now translates from the old name to the new, so a row, a file or an answer that says the old one is still heard.

`operator/bin/tests/test_seat_stores_new_names.py` fails when a seat program asks a store for something by the name it had before, or stores it so (a table, a column, a field, a folder); it follows what a program read, so it needs no list of excuses now. The month's cost limit merged that way on 2026-12-30: no conflict, and it counted nothing.

**What the two sides say to each other.** The hearer learns both names in F1; the sayer keeps the old one wherever the hearer live at that moment may not know the new one.

| Who says it to whom                                                                                                                 | Hears both from                                                       | What is said in F1, and what must be live before the new word is said                                                           |
| ----------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| Seat runner and gateway to the broker (`job_id`, `lane`, `for_job`, `exclude_job_id`, the actions)                                  | F1, at the broker's door, until the image built since 2026-12-31      | The new names. All three are in one release; bundle layout 6 keeps a new runner off an older image.                             |
| Workspace to seat (op arguments, `python -m tasks.handed_seat`)                                                                     | F1 on the seat                                                        | The new names since 2026-12-31: every running Operator hears them. The image built since 2026-12-31 hears no other.             |
| Seat to workspace (answers: `job`, `jobs`, `job_state`, `job_reason`, `job_clients`, `job_pages_credited`, `job_ids`, `lanes_read`) | F1 on the workspace (`known_answer`)                                  | Still the old names. The new ones once the workspace runs F1.                                                                   |
| Seat to the console (heartbeat, request cards) and to the release tool and hourly check                                             | F1 on the console, the laptop and smd-ops                             | The cards keep their old wire words until F2. The heartbeat says the new ones, and since 2026-12-31 the console hears no other. |
| Workspace checkout to the programs in its image (claim records, `dry-manifest.json`, `envelope.lane` in `workspaces.json`)          | the image of #5134 for a claim's code; the other two were not changed | A claim's code in one spelling, since the image after #5134. The other two keep the old names.                                  |
| smd-ops checkout to its image (the miss queue's `lane`, a kept case's `miss.json`)                                                  | not changed                                                           | The old names.                                                                                                                  |

So the order is: the workspace (it follows main), then every Operator, then the two images; then F2 says the new words and takes the old ones out.

**A client's own settings are not rewritten.** `per_job_cap_usd`, `machine.lane_memory_mb` and the rest of `operator/contracts/client-settings-names.yaml` are heard under both names.

### Kept in the spelling before

Since 2026-12-31 a seat writes `daemon.json`'s `proof_alerts` keys and the Record's alert about no one task in the new words too: every image it can be put back to reads both. What was written before stays as it is and is still read. These still say the old words:

- What the hourly check on smd-ops keeps: the key of a delivery that was not proven (kept as a hash, so no reader can translate it), and a miss's key, report name and `Miss-fixed:` trailer. `bin/lib/seat_names.py`, `kept_code`.

- One constant's name, `JOB_CAP_MICROS` (`packs/law_ca/negotiation/task.py`), which is what one task may spend. The merge check of the Captain's own calls (`scripts/captain-approval-proof.mjs`) reads a limit by its name, so a new name reads as the limit removed.
- `principal`, for an administrator. Open ([alignment.md](alignment.md), row 25): it is stored in the portal's access rows (`product_roles`) and the settings files of every Operator but `ashton-price` and `ap-staging`, which say `administrator`. Nobody at a client sees it, and changing it needs a stored-name move of its own.

To say the hourly check's in the new words, it has to look the old key up beside the new one, since a hash and a file name on smd-ops stay as they were written.

### What the workspace still calls by the old word, on its own side

The workspace's own calls (`handover_row`, `handover_deliver` and the other nine, `document_deliverables/plumbing/__init__.py` `OPS`) are names inside the workspace: the seat is sent the verb alone (`row`, `deliver`). They stay until the agents' settings file is changed with them, because its refusals name two of them (`document_deliverables/settings.json`), and a call renamed without it would no longer be refused.

### Not built yet, and what each waits for

These are missing pieces, not old names, so no slice here covers them. Each has its row in [alignment.md](alignment.md): the Library beyond documents (5), handing a departing client's data back by a program (32), the Document Deliverables System reaching a system other than Smokeball (33), and "Asks first" in the portal (2) are built when a client needs them. Experience (4) is built when a point about a client's work is found corrected twice for want of it.

## Before the finish

**Changed since the design was written:**

- **Pieces 2 and 3 are live on both running Operators since 2026-12-29 (#4978, #4979).** `ashton-price` took piece 2 at 2:22 AM MST and piece 3 at 8:26 AM; the test Operator took each first, and piece 3 there went forward, back and forward again. Every row count on both was the same before and after piece 3. A held Operator in ring 1 stops the automatic release for every later ring, so the test Operator goes first only by hand (`fleet release <image> --only ap-staging`).
- **Piece 1 touches nothing under `operator/`.** Every file under `operator/bin` is on the image path list, so changing the release tool or a generator there builds an image and restarts the Operators. The release tool's second bundle key, and the two files `operator/bin` generates into `src/lib/operator/` (`job-lanes.generated.ts`, `lane-takers.generated.ts`), move to piece 2. That is soon enough: no Operator writes a new name before piece 3.
- **The readiness sweep is gone (2026-12-29).** The `readiness_*` files were one hand-run program that replayed past requests; documents have their own replay (`eight.tests.replay_saved`). The one piece another program used, a file's earlier bytes for a rehearsal, is now `workrunner_adapters/rehearse_earlier.py`.
- **Piece 1 is live (#4967, 2026-12-28).** Three old API addresses redirect to the new ones, and `src/lib/operator/heartbeat-wire-names.ts` reads both heartbeat names. Left for later pieces: the card kinds `job_done` and `lane_unproven` (the table's own check refuses new words, so they need a migration first), and every name an `operator/` or `.github/` file still uses (`scripts/lib/lane-proofs-publish.sh`).
- **The release tool learns the new bundle key before any Operator sends it.** It looks up `jobs` only (`operator/bin/lib/fleet/bundles.py`), so an Operator that reported `tasks` first would never be seen to pass.
- **The test Operator is not a required first stop.** Stored-name moves are rehearsed on a copy of the data instead.
- **Emails to SMD say task, kind of work and the Document Deliverables System (#4972, #4973, 2026-12-28).** The console's own code does too. The wire fields and the two stored card kinds keep their old words until every reader accepts both: `operator/bin/work-health.py`, `work_health_revoked.py`, `scripts/kinds.ts`, `scripts/request-cards.ts`. The card key holds the kind and is what stops a second email for one event, so the kind and the key change together.
- **Piece 2 was measured on 2026-12-28, after the old task store's code was gone.** Across 3,613 Python files, 1,787 distinct names hold "job" or "lane" (21,857 uses). Of those, 193 are also written as text (keys, columns, flags; mostly `job_id`, `lane` and `job`), 17,680 uses. The rename tool changes the other names directly. The 193 need the reader of both names first, because a stored row, a message or another program may still say the old one. Only 6 functions already use both `job` and `task` as names and must be settled by hand.

## Counts

Counts are (files, excluding archives, migrations, docs/reviews, lock files)
lane 1,702 (1,382 under operator/) · work runner 799 · job runner 124 · entitlement 311 · ceiling/exposure 1,098 · handover 276 · finisher 111 · hosted agent 167 · persona 1,204 · job_id 670 · principal 354.
Folders: operator/eight 67 files, runners/jobs 988, workrunner 143, workrunner_adapters 370, workspace_broker 426, hermes-smd-overlay 977, ops-machine 87.

## Three facts that shape the order

1. Both names are needed only where one side says a name and a differently-versioned side resolves it. There are four such seams; everything else is a plain rename inside one release.
   a. Workspace image scripts name modules in the checkout: ops-machine/bin/ops-monitor:146 (`eight.supervisor`), ops-workrunner-run:241-254 (`workrunner_adapters.seat_job`, `eight.plumbing.take`), ops-library-keeper:26.
   b. The workspace (on main, moves when idle) calls the seat (on its release) by module name and by main's copy of the seat paths: eight/plumbing/seat.py:173 (`JOBS_PYTHON -m jobs.handover_seat`), workrunner_adapters/seat_calls.py:598, 650, 671. About 25 distinct `-m jobs.X` spellings outside the package.
   c. Seat to console and to the release tool: heartbeat `jobs_queued`, `jobs_running`, `jobs`, `bundles: {"jobs": v}`; card kinds `job_done`, `lane_unproven`; the read `medchron_jobs`. bin/lib/fleet/bundles.py judges a release by reading back the key `jobs`.
   d. What is on disk: the task tables in audit.db, /opt/data/jobs (volume, guarded by operator/fleet/volume-epoch), /opt/jobs (bundle mount, guarded by BundleSpec.layout), jobs-pointer.json (read at boot only), ~/workrunner/<row> and state/monitor/eight/<row> on the workspace.
2. Imports cannot prove code dead here. Of 931 non-test modules in the five packages, 32 are unreachable; the rest is one connected graph. What is closed is closed by switch (jobs/seat_verbs.py lists 9 commands; medchron/lane.py:69 RUNS_ON_SEAT False). So each piece deletes by a stated test, not by my list.
3. Model-facing words are not this step's. Tool names, SKILL.md and operator/eight/pages change what a model reads on a live seat; job-lanes.yaml's order is the tool-registration order, and the console derives its queued count from tool names (src/lib/operator/request-card.ts jobsQueued). The rename excludes them; the Product session changes them deliberately.

## The tool

one committed, re-runnable rename script with the word map as data (old to new for identifiers, file names, folders), with a --check mode. Each piece runs one slice. The Product session runs the same script on any open branch before rebasing, which is how two sessions avoid colliding. It is deleted in piece 5. No allow-list: the only exemptions are the fixed "leave alone" set below.

## Word map

- job (one piece of work) to task: job_id to task_id, <kind>_jobs to <kind>_tasks, package `jobs` to `tasks`, operator/runners/jobs to operator/runners/tasks (a folder operator/tasks would hide the package from anything with operator/ on its path), CLI `jobs` to `tasks`
- lane to kind of work: `work_kind`; `<skill>[.<kind>]` key to `task_kind` (as migration 0157 named the columns); contracts/job-lanes.yaml to work-kinds.yaml; job_lanes.py to work_kinds.py; .claude/bin/lanes to .claude/bin/kinds
- eight + workrunner + workrunner_adapters to one package, operator/document_deliverables
- monitor (ops-monitor, `monitor.*` settings, state/monitor) to supervisor
- /opt/data/jobs, /opt/jobs, /run/smd-jobs, /run/smd-lanes to /opt/data/tasks, /opt/tasks, /run/smd-tasks, /run/smd-kinds; unix user and group `jobs` to `tasks` (uid 10002 and gid 995 unchanged)
- jobs-pointer.json to tasks-pointer.json; hosted-agent files and routes to operator

## The pieces, in order

### Piece 1. Console and repo tools. No restart

What: src/, tests/, scripts/, workers/. Files and routes named hosted-agent (src/lib/db/hosted-agent-intake.ts, lib/email/hosted-agent-templates.ts, lib/portal/hosted-agent-access.ts and -state.ts, lib/webhooks/hosted-agent-checkout-handler.ts, components/admin/HostedAgentQueueCard.astro, api/admin/hosted-agent/_, api/portal/products/hosted-agent/_, api/checkout/hosted-agent); lib/admin/medchron-jobs-read.ts; job-lanes.generated.ts and lane-takers.generated.ts; scripts/lanes.ts, scripts/lib/lane-proofs-publish.sh. The console learns both wire names for seam (c): heartbeat fields, card kinds, the chronology read. The fleet tool learns both bundle keys.
Size: about 300 files. Callers of the renamed routes are all our own pages (agent.astro:126, 359; setup/intake.astro:88; api-key.astro:106; HostedAgentQueueCard:67, 94). Undo: revert the PR; nothing stored changes.

### Piece 2. Release S1 on the seats: code names, and "knows both stored names". Restart 1

What: operator/hermes-smd-overlay, workspace_broker, runners (runners/jobs is now runners/tasks; a small stand-in stays at runners/jobs until piece 5, so the workspace may say either name), adapter, bin, templates, contracts and their generated copies. Every identifier job -> task and lane -> work kind. The seat reads both spellings of everything in seam (d) and changes none of it: the table list and its renamer in both directions (the rule in seat-stores.md), either volume folder, either pointer file, either env name. For seam (b) the image keeps a ten-line `jobs` package that points at `tasks`, and /opt/jobs as a link to /opt/tasks, so the workspace's old spellings keep working.
State (2026-12-28): built and tested on one branch, not merged. It is released after the offer check of 2026-12-29 has been read.
Size: about 2,400 files, mostly moved whole. Undo: put the previous release back; nothing stored has changed.

### What is not renamed (2026-12-29)

The Captain: "stay focused on only building things that provide value to the product or the client and building them the right way." A name nobody at SMD or a client reads, whose change needs a release and code that knows both, is left: the Linux account `jobs`, the environment variables, the wire keys between the broker and the runner, the bundle's name `jobs`, and the folders per kind inside the task tree. Each is renamed only when a change that has its own reason opens it. Piece 4 keeps what merges duplicate code and drops what only renames folders. Piece 5 stands: it removes what the move needed.

### Piece 3. Release S2: the stored names move. Restart 2

What: at boot, once, before the broker starts: tables renamed (medchron_jobs, demand_jobs, drafting_jobs, litigation_jobs, negotiation_jobs, library_setup_jobs, note_jobs, records_jobs, medchron_job_units, medchron_job_work; job_id on those tables only), folders moved with the bundle layout raised to 3. The volume epoch stays at 3: raising it would refuse the way back to S1, so the release tool reads from each image whether it can undo the names (`bin/lib/fleet/stored_names.py`).
Size: about 120 files: the ledgers and verbs seat-stores.md lists, seat-layout.yaml and its 9 generated outputs, the entrypoints, bundles.py.
Order: ap-staging first, then ashton-price with no task open (the release already waits on a running task). Undo: back to S1, which renames the tables and folders back at its own boot. An image older than S1 is refused by the release tool.

### Piece 4. The workspace. No seat restart; one deploy each of ops-ashton-price and smd-ops, which the Captain is prompted for

**Decided 2026-12-29, agreed with the Product session: the three folders are not merged and not moved.** Measured that day, the three packages hold 8 groups of identical functions, about 72 lines that could go out of about 65,000, so the move would touch 667 files and take almost nothing away. What replaces it:

- **Folder names stay open rows** (13 and 22 in [alignment.md](alignment.md)). They still disagree with the Product Definition; each changes when a change that has its own reason opens that folder.
- **The few real copies go one at a time**, starting with the seat token's reader, by the Product session.
- **No file in `workrunner` or `workrunner_adapters` could be shown to be unused.** Traced from what starts a program on the workspace: 38,768 lines are loaded by live requests and 11,983 only by the hand-finish commands, which stay. The readiness sweep was run by hand only and was removed on 2026-12-29. One set is not settled: the runner's own scenario tests (`workrunner/reference`, 4,628). The hand tools shrink when they stop being needed, not by a rename.
- **The workspace image (slice C)** installs one whole crontab in place of the patches in `entrypoint.sh`, and its scripts ask `operator/ops-machine/run` for every program of the checkout. The `runners/jobs` virtual environment's move to `runners/tasks` is then a change to that one file, in slice D.
- The workspace says `tasks` in its imports and commands once #4990 is merged.

The plan as first written, kept for its map of what depends on what:

W1 (image): the scripts stop naming modules. One launcher in the checkout (operator/ops-machine/run supervisor | take | routine | library-keeper) is what they call, so names move with the code from then on. Scripts take their new names; the crontab is installed whole from the image at each boot.
W2 (checkout, arrives at an idle pull): eight + workrunner + workrunner_adapters become operator/document_deliverables; the settings keys in workspaces.json (`eight`, `monitor`, `workrunner`, `handover`) take their new names; ~/workrunner and state/monitor/eight move, with a link left at the old path; the workspace switches to the seat's new spellings.
Size: 667 files plus about 60 callers. This is the Product session's ground: it goes last, the script is run by or with that session at a moment it has no open branch, and nothing in pieces 1 to 3 edits those three folders except by the script.
Undo: revert W2; the links make the old paths resolve. W1 is undone by redeploying the previous image.

### Piece 5. Clean-up. Rides the next ordinary release; no restart of its own

The `jobs` shim, the /opt/jobs link, the table views, the both-name readers, the old wire names in the console, the rename script itself.

## Consolidated or deleted

Piece 1: tests/jobs-volume-old-path-allowlist.test.ts (an allow-list from the last path move); the request-card kind CHECK moves from the table into the one generated list the parser already has.
Piece 2:

- The modules nothing imports or names outside tests and docs (demand.summarize was one, removed 2026-12-29; drafting.review, demand.review, demand.crosscheck and the demand's take on the workspace, 2026-12-31): jobs.litigation_close, workspace_broker.rule_close, rule_record, rule_retire, sender_enrollment_cli (and, wrongly listed here until 2026-12-31, jobs.library_setup.filed_records and form_stock, a command run by hand that stocks a firm's own court form in its Document Library; until 2026-12-29, chron_keymatch and 7 workrunner/reference plugin.py: each has a runbook, a live import or a loader that uses it). Each is deleted only after a check that nothing loads it by name.
- Three vocabularies for "kind of work" become one file: job-lanes.yaml (medchron, drafting...), the workspace's enabled_kinds (medical_chronology, litigation_status...) and the proof keys (medical-chronology-maintainer, document-drafter.mediation_brief).
- One switch with two homes: `handover.reasons` in ops-machine/workspaces.json and `handover_reasons` in customers/ashton-price/lane-proofs.yaml:299. One home, in the client's settings.
- lane-proofs.yaml itself: 8 byte-identical empty copies (the template and seven seats). If a probe shows proofs gate nothing a real request reaches any more, the switch moves to customer.yaml and the file, scripts/lib/lane-proofs-publish.sh, jobs/lane_proof*.py and proof_run.py go; if they still gate, the file is renamed kind-proofs.yaml and the seven copies go. Read on 2026-12-28: they no longer judge whether a kind is proven for the firm's requests, but the file is still needed. A kind closed there with `taken_by: workrunner` leaves its queued task with the note `lane_unproven: <key>`, and that note is how the workspace finds a scheduled task (`ops-machine/finisher/candidates.py` `LANE_HOLD`); the 1:07 PM offer check that day was picked up this way. So the note and its reader change together, to a word that says the workspace has it, before the file goes.
- seat-layout.yaml:131 JOBS_LITIGATION_TEXTCACHE_DIR ("kept for one release"), /opt/data/jobs/page-index, templates/lane-memory-caps-probe.py, operator/migrations/0001 to 0009 if nothing applies them.
- operator/runners/supervisor (2 files) is a process starter that shares a name with the Supervisor component; it moves beside the entrypoints under a different word.
- Identical copies across install trees (seat_config x9, seat_layout x6, job_lanes x5, broker_socket x4, logic_in_code x3, mail_text x3, escalation_ledger x7, skill_helpers x9, pre_run x8) are right as copies; any without a generator and a --check gets one, so the rename edits one source each.
  Piece 4:
- Three packages become one, arranged by component: coordinator, lead, worker, checker, supervisor, library, seat access, ready-made runs.
- Same file name, different code, in two or three places: job_measures.py (tasks, broker, adapters), job_notes.py, firm_answer.py, firm_rules.py, smd_owed.py, thread_recent.py. They are two halves of one conversation, not copies (under 20% alike); each is named for its side.
- The cost limit is held in three places: jobs/budget.py with jobs/spend.py, workrunner/core/spend.py, eight/plumbing/cost.py. The definition gives it to the Coordinator. I name it and leave the merge to the Product session, because it is behavior.
- ops-machine/entrypoint.sh:122-168 patches the crontab with five grep-and-append blocks; replaced by one whole install.
- The old content checks (result_check.py and check_refuse, look_only, result_replay, revision_base) stay: the hand-finish tools use them, and those are kept on purpose.

## Risks and how each is handled

- shared/review_job.py:90 and review_answered.py:95 look for real tables only; on a view they find nothing and a completion could go twice. They move in the same commit as the table rename.
- ops-machine/laptop/requests_digest.py matches tables named %_jobs; it learns both in piece 2 or reports a day with no work.
- workspace_broker/negotiation_ledger.py:378 sends the column name on; job_id changes only on renamed tables.
- An update through a view reports no rows changed, which is how the broker checks a claim; views are read-only and for programs outside the image.
- bundles.py reads back `bundles.jobs` to judge a release; a seat reporting the new key would be rolled back. The tool learns both in piece 1.
- An image older than S1 on a moved volume boots as if empty (volume_epoch.py). S1 carries the epoch; the release tool refuses anything older.
- Saved records of finished tasks may hold absolute paths under /opt/data/jobs. The old run folder stays as a link for as long as those records are retained; nothing is linked under /opt/data. A search of the code found no table column named for a path, but two places write links with full paths (`jobs/drafting/exhibits.py` `raw`, `workrunner_adapters/case_folder.py`). First test of piece 3: search a copy of ap-staging's volume for such paths, link targets included.
- ops-workrunner-run:122 pulls main before a routine starts, while ops-monitor pulls only with no request running. Confirmed from the code on 2026-12-28, and not only for a routine: any request or routine that starts brings the checkout to main first, and requests on different matters may run at once (`ops-finisher-claim` `one_at_a_time`), so one that starts can change the code under one already running. ops-monitor avoids exactly this (`eight_running`). The runner takes the same condition in W1, before any folder moves; without it W2 would take the folders away from a running request.
- The workspace crontab lives on the volume and is patched by script name (entrypoint.sh:139, 156); a renamed script would leave the old line firing. W1's whole install removes that.
- Every kind's fingerprint changes (jobs/lane_fingerprint.py), so no running task pauses for S1 or S2; the release waits for it to end. That is the safe direction, and it means each release needs a quiet seat.
- The settings reader translates new words to old inside every program (contracts/client-settings-names.yaml). Piece 2 turns it round: new inside, old accepted for the paused Operators' files and stored client changes.

## Proof at $0

- Every piece: the script's --check; full CI; the generation checks (test_job_lanes_generation.py, test_seat_layout_generation.py); operator/contracts/seat-config-callers.json identical before and after over the eight real settings files.
- Piece 2: nothing a model or client can see moved. The registered tool schemas dumped before and after are byte-identical; the 159 goldens and tests/test_wire_snapshot.py unchanged; audit-action-vocabulary.json unchanged.
- Piece 3: the boot renamer on a copy of ap-staging's audit.db: forward, back, forward, with row counts and an integrity check each time; a claim made on a renamed table; a task opened under old names and finished under new ones in operator/rehearsal, delivered exactly once. Then ap-staging on the release, read from the seat.
- Piece 4: ops-selftest, the agent canary, operator/eight/tests, and the dry runs already in the tree (dry_sitting, check_dry, litigation_dry) on the workspace after W2.
- No paid run. The first real request after each release is watched by the hourly triage.

## Names the Product Definition does not settle

- persona (1,204 files, the settings key `personas`): no word given. I suggest "position". Until the Captain names it, it stays, and step 7 closes without it.
- handover: the definition only says the Operator Agent "hands" work to the Coordinator. Use "handed": the code already has handed.py, litigation_handed.py and card kinds handed*.
- finisher (the pickup tick, the walled unix user, ~/finisher/claims): the pickup is the Coordinator taking a request, so ops-coordinator-take; the hand-finish tools keep "hand finish".
- The seat-side package: `tasks`.
- The seat's process starter (runners/supervisor): "launcher".
- The stored switch `monitor.eight: standalone`: there is no other route, so a plain on/off under document_deliverables.
- The `workrunner` settings (stock_keeper, firm_standard_attorney, stock_reader) are Library settings: `library.*`.
- entitlement, ceiling, exposure (1,409 files) and `exposure_override`: the one permission scale (map piece 14) rebuilds this code. Renaming it here would touch every file twice. It changes once, with that piece; step 7 only turns the settings reader round. Step 7 is not fully closed until piece 14 lands.

## Leave alone

- audit_log.trust_ceiling (hashed into the Record's chain), every past Record entry and its job_id and lane keys, past request cards and their card_key (it embeds the kind and stops duplicates).
- Index names. Uid and gid numbers.
- Stripe: coupon hosted-agent-founding, product metadata smd_product=hosted-agent, metadata on the live subscription.
- src/lib/routing/legacy-redirects.ts: the old hosted-agent paths are in emails already sent; the redirects are the alignment.
- outbox_jobs (the SOW signing queue) and outreach_events.channel: not Operator work.
- Hermes' own names (profiles, its cron store, kanban), Fly app names, and the folder name hermes-smd-overlay: "hermes" is not a retired word and the app names are in DNS, secrets and the client's allow-lists.
- Past migrations, archives, docs/reviews, decommissioned customers' folders, dated quotes in the maps and ADRs, signed agreements.
- Tables seat-stores.md says wait for their own rebuild (smd_owed, handover_deliveries, help_requests, note_jobs, pending_rules, readback_*, exposure_override and the rest).
