Corrections and switch-over design (read-only; nothing edited, no seat or workspace contacted)

Root for all paths: /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/. Built on the decided designs in docs/plans/job-runner/control/ (hand-off-coordinator.md, checklist-supervisor.md and its addendum, proof-bench.md): `operator/control/`, `checklist.toml`, `request_control: off|shadow|on`, `control_release`, `ops-correct <row> --text-file F`. This adds only what those leave open.

Three things need a decision before building:

- **How the switch is flipped.** The decided key lives in `lane-proofs.yaml`, which is published on every merge (scripts/lib/lane-proofs-publish.sh:5-13) and adopted by the seat within 15 s (config_applier/**main**.py:64). So as decided, a merge is the flip. Section 4 proposes a fix.
- **The clock's new home.** The coordinator's step 0 puts it in a thread of `jobs.daemon`, which is not launched on a seat that authors no job lane (templates/entrypoint.sh:680).
- **`filed -> closed` without a reply.** A silent re-file needs this transition; the coordinator's table does not have it.

## 1. Every door a rule or correction enters by, and every reader

**Doors (all end in `pending_rules`, then the vault's `output-classes.json`, then specs `wording.json` / `layout.json`)**

| #   | Door                                                 | Where                                                                                                                                                                                                                                                         |
| --- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Administrator chat, confirm by reply                 | overlay `plugins/hermes-smd-establishment/__init__.py:360-364`; broker `workspace_broker/verbs.py:195-208`; row written at `pending_rule_store.py:256`                                                                                                        |
| 2   | Administrator's written rule, in force the same turn | `rule_record_stated.py:51`, `verbs.py:221` (only seats with `rules_by_hand: enforce`)                                                                                                                                                                         |
| 3   | A person's own rule, reopened or restated            | `own_rule_verbs.py:54-57`, `verbs.py:238-241`                                                                                                                                                                                                                 |
| 4   | Signer's sentence in a revision request              | `ops-machine/finisher/lead-brief.md:185-186`; `workrunner_adapters/result_preferences.py:50` (20 to 300 chars, 3 per request); `seat_handover.py:118`; `workspace_broker/preference_record.py:65-72` (5 per person and kind, 30 per property); `verbs.py:229` |
| 5   | SMD by hand                                          | `rule_record_verbs.py:103` (`verbs.py:217`), `rule_retire_verbs.py:82` (`verbs.py:224`), `rule_close_by_smd` (`verbs.py:213`), `preference_purge` (`verbs.py:230`); owed tasks at `smd_owed.py:78-91`, listed by `bin/lib/work_health_owed.py:60`             |
| 6   | Portal spec write                                    | `src/pages/api/portal/operator/settings/output-class-specs.ts`; fixture scripts `operator/bin/publish-output-class-spec.py` and `retire-output-class-spec.py` (proving and demo seats only)                                                                   |

- Reach (which kinds, whose) is decided in overlay `shared/rule_reach.py:180` against word lists (`:102`); the broker checks shape only (`workspace_broker/rule_reach.py:95`, at most 10 kinds at `:29`).
- Door 4 is "built, not yet on the seat" per the map's row V4.
- Two doors are unmerged branches, not on main:
  - `feat/standing-rules-from-any-request`: any request form, 5 per request, dropped ones listed to triage.
  - `feat/signer-said`: `signer_said.py` scans the matter's saved emails into `case-files/signer-said.txt`. That file is for one row only; it never enters the rule store.
- No door exists for: an instruction only in a matter's saved emails, a paralegal relaying an attorney, an answer to a fixed question that states a correction (map row 2b says it stays SMD's), an SMD finding, or a Supervisor finding.

**Readers**

- **Workspace `rules.txt`:** `workrunner_adapters/seat_calls.py:470-489` calls `firm_rules.py` `compose` (:210) and `for_lead` (:249). It is laid by `row_library.py:65,122,172`, `handover_job.py:80`, `demand_sitting.py:83`.
- **Pack briefs that cite it:** `packs/law_ca/documents/briefs.py:53-231`, `documents/job.py:234`, `documents/revise/flow.py:94`, `discovery/briefs.py:95-195`, `demand/briefs.py:67-101`, `chronology/compose.py:179`; also `exhibit_names.py:76`.
- **The lead route's only rules check is prose:** `lead-brief.md:122-126`. No code under `workrunner_adapters` checks a draft against `rules.txt` on that route.
- **Voice:** `voice_inputs.py:50-60,141`; `connectors/_sdk/operator_connector_sdk/library/voice.py:137`.
- **Seat lanes:** `runners/jobs/jobs/firm_wording.py:171,202,350` through `wording_rules_store.read`. One rule naming an unknown kind voids the whole store (`:178-180`, `:253-255`); the kinds list is 10 (`:53-64`).
- **Overlay:** `shared/wording_rules.py:403`; chat turns read `classes/work_product/<property>.md`.
- **Triage:** `work_health_owed.py:60`.
- The workspace reader (`firm_rules._stored`) drops a bad rule singly and says the store was not read whole. The all-or-nothing failure is the seat-side readers only.

## 2. Corrections, and its seam with the User Profile

**A correction is one Profile entry. Corrections owns no store.**

Entry fields:

- `id`
- `scope`: `person` (roster id, or none for the firm) and `kind` (a Kinds List key, or none for every document)
- `text`: the stated sentence, verbatim
- `about`
- `source`: `door`, `message_id` or `file_id`, `quote`, `stated_by`, `stated_on`, `request_id`
- `status`: active, withdrawn, or replaced by another id
- `proof`: `served_in`, `answered_in`

**Seam (the Profile owns all three calls):**

- `profile.add(entry)` answers accepted, already recorded, or refused with a reason.
- `profile.withdraw(id, by, quote)`.
- `profile.served(person, kind)` returns numbered lines, each with its entry id.

**Corrections owns three things:**

- Gathering candidates.
- Deciding authority, verbatim and scope.
- The proof receipts on the request record.

Until the Profile lands, an adapter writes through today's install path (`rule_record_verbs._record`). The Profile's reader must validate rule by rule and accept every Kinds List key; that fixes the 10-kind limit and the void-the-store behaviour.

**Who may create one**

- A roster attorney, for their own documents, from their own words.
- A Named Administrator (`scope.admins`), firm-wide.
- Nobody else:
  - A paralegal's relay is this request's instruction only.
  - SMD's finding and the Supervisor's memory never become Profile entries; code refuses those doors.
  - SMD's one remaining door is recording the firm's own quoted email, through the same function.

**How code decides scope** (the Lead proposes in a fixed form; code decides)

- The Lead answers `corrections: [{quote, applies: this_document | every_of_kind | every_document, about}]`.
- Code then:
  1. Checks the quote is whole sentences of one message whose sender is read from the mailbox. This reuses `result_preferences.whole` and the seat's re-check in `preference_record`.
  2. Maps sender to person by the roster, never from text.
  3. Sets `person`: the sender, or none only when the sender is an administrator and the Lead said firm-wide.
  4. Sets `kind`: the record's own kind for `every_of_kind`; none for `every_document`; no entry at all for `this_document`.
- Code only narrows. No word lists.

**Matter saved emails**

- A quote from `signer-said.txt` is accepted when `signer_read` attributed the file to the signer.
- It is scoped to that matter as well, by default.
- It crosses matters only when the seat pulls that one file by id and confirms the sender against the roster.
- This matter dimension is an addition for the Profile owner to accept or reject.

**How a wrong rule is caught and removed**

- The Checklist's `profile_line` item answers every served line: met, broken, or does not apply.
- Code flags three patterns to triage, ids only:
  - A line answered "does not apply" on N consecutive documents in its scope.
  - Two lines answered as unable to both be met.
  - A revision arriving on a point whose line was answered "met".
- Removal is never automatic. Three ways out:
  - The person or an administrator withdraws it in their own words. The Lead names `withdraws: {line, quote}`; code verifies the quote and the author.
  - The Supervisor's finding goes against the profile.
  - SMD runs one purge command with a probe across all four places listed in `.claude/rules/removal-layers.md` (generalises `preference_purge.py`).

**Proof it reached the next draft** (all by code, on the request record)

- The served line ids are stored at take.
- The Checklist holds when any active in-scope entry created before the take is not in the served set.
- Every served id has an answer.
- At close, the entry's `proof` gains the request id.
- Proof Bench case: the revision that created the rule, then the next request of that kind, with the rule planted as broken.

## 3. The SMD correction path

1. SMD runs `ops-correct <request id> --text-file F`. It attaches no file and edits nothing.
2. The seat door `control_correct` (root) checks that the record is this firm's. It stores the text as a correction event; this is client text and needs a removal-layers entry.
3. The door then routes by the record's state:
   - Still open before filing: it attaches like a later email and bumps `mail_seq`, so a result built before it is refused `new_mail`.
   - Closed: it opens a new record with `follows` set to the corrected request and origin `correction`, straight to `offered`, skipping Intake.
   - Between filing and reply: it is queued and opened at close.
4. The workspace takes it as any pass.
5. The Lead receives the delivered files (read back by file id and version), the thread, and the correction shown as an SMD correction line.
6. The Lead may refute the finding with a cited source. Then nothing is re-filed and the outcome shows in triage.
7. Otherwise the Worker revises. The Checklist runs whole, plus one item: "the correction is resolved".
8. The Supervisor reads it.
9. The file door files a new version of the same file id with `base_sha256`. If the firm changed the file since, it stops and flags; it never overwrites.
10. Reply, decided by code:
    - None by default.
    - A message goes only when the firm wrote in the thread after the delivery. That rule is my proposal and a Captain decision.
    - The Lead writes it; the existing asks-nothing check applies; it shares no six-word run with SMD's text; it goes in the same thread through the reply door.
11. Close needs a new legal transition, `filed -> closed` with why `corrected`, for records of origin `correction` only. The Coordinator's table does not have it today.
12. Code writes the Supervisor's `miss` entry. The corrected version is saved as the Proof Bench answer key (`ops-case-save`).
13. A failed pass ends by its limit and is flagged. SMD's only next act is another `ops-correct`.

**Retired**

- `still_ours.held_by_person` (`workrunner_adapters/still_ours.py:66-82`) and its users in `ops-machine/bin/ops-monitor:117,424`.
- Hand use of `seat_job --finish-from` (`finish_from.py`), `hand_closed.py`, `handover_staged.py`.
- The `note_by_hand.py` command line. The broker's `note_send` stays for a job's fixed question.
- The three `deliver_by_smd.py` files under `runners/jobs/jobs/{drafting,demand,medchron}/`.
- `operator/contracts/work-health-closed.yaml` as a way to close a request.
- Triage kinds `hand_work_waiting` and `handover_staged_waiting` (`work_health_owed.py:163`).
- Runbooks `finisher.md` and `smd-note.md` (hand sections), and the drafting-deliver-by-smd runbook.

## 4. The switch, in-flight handling, readiness

**Where it lives**

- `request_control` in the seat's `lane-proofs.yaml`, as decided.
- The workspace has none; it learns from `offers()`.
- Skew is already safe on the seat:
  - Old seat code ignores an unknown top-level key (`shared/lane_proofs.py:113-126` checks only schema and lanes).
  - Unknown list values switch nothing on (`handover.py:218-226`).
- The publish validator must learn the key in the same merge (`runners/jobs/jobs/lane_proof.py:418`).

**How it is flipped (proposal)**

- Git holds only a ceiling. `on` takes effect only with a root runtime event in the existing `lane-proofs.runtime.json`.
- That event is written through `operator/bin/lane-proof.sh <slug> control on|shadow --by --why`.
- One reader computes both: `operator/control/live/switch.py`.
- Flip-back then takes seconds, not a deploy.
- A weaker alternative is a switch-only PR with a CI test that refuses any other file in it. That is still a merge.

**In flight**

- Flip `on` only from `shadow`, after shadow has run at least `REQUEST_MAX_S` (24 h). Then every live conversation already has a shadow record, and a later email attaches to it and stays on the old route.
- Flip back to `shadow`, never `off`.
- The seat driver and the workspace's `ops-control` run while any record is open, not while the switch is on. A record filed but not replied at flip-back must finish on the new control; `control_release` is refused once anything is filed.
- The old tick keeps two hand-overs off the same matter (`ops-machine/finisher/candidates.py:416-465`). The new take must defer to a running old row on that matter, and the old claim to a new pass, or two jobs lay out one matter.

**Readiness at no cost**

- Seat: a read-only root verb `control_ready` answers:
  - the release commit;
  - the switch as read;
  - the schema;
  - the last clock tick;
  - that the roster and the Profile are readable, with a line count;
  - a dry `listed` of a fixture email inside a rolled-back transaction.
- Workspace: `python -m operator.control.ready` checks:
  - the checkout commit and venv pins;
  - imports and `checklist.toml` loading;
  - the Supervisor memory path;
  - the Claude sign-in, with no call;
  - `offers()` with `speaks`, which proves the seat path and protocol;
  - one stub pass through every state with stand-in answers (the frame's stand-ins).
- It prints `CONTROLREADY <commit>` last, read in the triage's existing workspace listing. No sentinel is a gap, never clean.

**Count to retire the old route (proposal; the Captain sets the number)**

- 20 real requests closed `delivered` or `answered` on the new control, each with no `control_release`, no `ops-correct` and no flag.
- The last 10 in a row.
- Over at least 5 business days.
- Covering a new document, a revision, a non-document ask, two emails minutes apart, a follow-up mid-run, and a firm correction proven on a later draft.
- It is a query over `read.requests`, printed as one line in the existing triage report. No stored counter.

**What triage must read**

- The Coordinator's `requests` page (overlay `shared/runtime_read.py`, in the coordinator's plan), through the existing seam read used by `work_health_owed.py`.
- One rule: any open record with `due_at` in the past is flagged, naming `limit_name`.
- Plus:
  - every closed `why` that is a failure;
  - any `control=live` record while the workspace sentinel is absent;
  - the Corrections flags from section 2;
  - a missing listing sentinel as a gap.
- `handover_not_started` (`work_health_owed.py:181`) stays for old rows until removal.

## 5. Removal list, in order, with layers

1. **The clock moves first.**
   - Today: `runners/jobs/jobs/handover_tick.py:17`, called from `sweeps.py:24`, drives `handover.sweep_verb` (`workspace_broker/handover.py:416-431`).
   - That verb also runs `handover_mail.fill` and `_ops_reconcile` (`:434`).
   - Prefer the root config applier loop, which runs on every seat, or launch the daemon unconditionally.
   - Layers: git (image and jobs bundle), running Machine.
2. **The hand route** (section 3's list).
   - Workspace volume: `~/inbox/pending-*`, `task-*`, `closed-*`; `~/work/<slug>/seat/<row>/` (each folder holds a row; 13 were stuck this way on 12-23); `~/workrunner/<row>/staged/`.
   - Seat audit database: open `smd_owed` rows with taker `smd`.
   - Monitoring: the two triage kinds.
   - Git: the runbooks.
3. **The old checks** (checklist-supervisor.md section 9) and `result_preferences.py`, `preference_record.py`, `preference_purge.py`, replaced by Corrections.
   - Seat: broker verbs at `verbs.py:229-231`; `pending_rules` rows marked `operator:stated-in-revision`, migrated to Profile entries first.
4. **The old lead route on the workspace.**
   - `ops-monitor`; `handover_job.py`, `handover_finish.py`, `handover_from_worker.py`, `lead_says*.py`, `lead_seat.py`; the control rules in `lead-brief.md`.
   - Workspace volume: the cron line in `/home/ops/.crontab` (the volume copy, not only `crontab-workspace`); `~/state/monitor/`; lead sessions under `~/.claude/projects/`.
5. **The old seat hand-over** (hand-off-coordinator.md section 10).
   - Seat audit database: tables `seat_answered_marks`, `handover_deliveries`, `drafting_class_refusals`; `smd_owed` kinds.
   - Overlay memory: the in-process state of `shared/whole_email.py`, dropped by a gateway restart.
6. **Configuration.**
   - `handover_reasons` and `handover_options` in `operator/customers/<slug>/lane-proofs.yaml`.
   - The R2 object `vaults/<slug>/lane-proofs.yaml` and the installed copy at `<JOBS_DATA_DIR>/lane-proofs.yaml`.
   - The validators.
   - `workspaces.json`: `handover.reasons`, `monitor.lead`, `monitor.verify`, `monitor.check_max_usd`, `workrunner.firm_answers`.
7. **smd-ops.** The hand-over half of `ops-finisher-tick` and `candidates.py:416-465`.
8. **Monitoring and docs.**
   - The triage kinds above; the map's status rows.
   - Entries in `.claude/rules/removal-layers.md` for `seat_notes`, `seat_answered_marks` and the rule stores.
   - Tests and sprawl baselines.
9. **Last:** the `off` and `shadow` values and the runtime event. Each step is proven with a negative probe on seat, workspace and R2.

## 6. Files to create, and build order

**Builder 1 (seat)**

- `operator/control/corrections/decide.py`
- `operator/control/corrections/proof.py`
- `operator/control/corrections/store_adapter.py` (today's install path until the Profile lands)
- `operator/control/live/correct_door.py`
- `operator/control/live/ready_seat.py`
- Edits Builder 1 alone owns: `verbs.py` rows; `lane_proof.py` validate; `switch.py` runtime read; the `lane-proof.sh control` action; the clock's home.

**Builder 2 (workspace, smd-ops, laptop)**

- `operator/control/corrections/found.py` (candidates from the Lead's answer and `signer-said.txt`)
- `operator/control/ready.py`
- `operator/ops-machine/bin/ops-correct`
- `operator/bin/lib/work_health_requests.py`, with its wiring in `work-health.py`
- The mutual matter deferral in `candidates.py` and `control_ws.py`
- The runbook

**Order**

1. The clock.
2. Switch ceiling and runtime read, inert; in parallel, the ready probes and the triage reader.
3. Corrections seat side; in parallel, `found.py`.
4. `control_correct`; in parallel, `ops-correct`.
5. Bench cases: a correction reaches the next draft; a silent re-file; flip and flip-back with a record in each state; old workspace against new seat.
6. Shadow.
7. Flip.
8. Removals.

**Depends on:** the Coordinator's record and doors, the Profile's three calls, the Kinds List.

## 7. Risks

- A merge to main re-publishes `lane-proofs.yaml`; with the switch in git alone, any merge can flip it.
- A seat that authors no job lane has no clock at all if the clock stays in the jobs daemon.
- Flip from `off` straight to `on`: email 1's old turn has no row yet, and email 2 gets a new record. Two leads then answer one conversation.
- Flip-back with a record in `filed`: if drivers are gated on the switch, the firm gets a filed document and no reply.
- An old route row and a new pass on the same matter at once: shared `~/workrunner/.matter` and the prepared cache, and duplicate folders.
- A hold folder left in `~/work/<slug>/seat/<row>/` holds an old row forever during the bake.
- The Lead marks a one-document fix as `every_of_kind`: a wrong standing rule. The only catches are the three flags and withdrawal.
- A sender address not on the roster (a personal address): the correction is dropped. It must be listed, never silent.
- Two entries by one person that conflict: both are served. The newer date and the Checklist's conflict answer are the only signals.
- A firm-wide entry written by a non-administrator attorney must be narrowed to that person, never refused outright.
- A saved email in a matter that is forwarded or quoted: someone else's words attributed to the signer.
- SMD's correction text relayed to the firm in the reply, or kept as a rule.
- `ops-correct` on a file the firm has edited: a silent overwrite, unless `base_sha256` stops it.
- A correction to a request delivered before the control existed has no record; the door must refuse plainly.
- Profile lines past about 60 (the Checklist's cost risk) once corrections accumulate.
- Migrating `pending_rules` entries: one unknown kind still voids the seat-side store until its reader is replaced.

## 8. Examples (invented values)

1. **Standing rule from a revision.** Attorney Dana Reyes writes on a delivered set: "Put the verification on its own page in every response." The firm receives the revised set and a reply that asks nothing. Her next discovery response arrives with the verification on its own page, and its record shows line 7 served and answered met.
2. **A relay.** Paralegal Sam Ortiz writes "Dana wants shorter objections." The firm receives this document revised. No rule is kept, and triage lists nothing.
3. **Silent re-file.** SMD runs `ops-correct` on a mediation brief with "paragraph 12 cites the wrong treatment date; the record on page 41 says March 3." The firm receives nothing. The matter shows version 2 of the same file.
4. **Correction with a message.** Same, but the attorney had replied "thanks, sending today" after delivery. The firm receives version 2 and one message in that thread from the Operator saying what changed, with no question.
5. **Flip-back.** A request is taken at 2:10. The switch goes back to shadow at 2:30. The firm receives that request's document and reply from the new control at 3:05. An email at 2:40 in a new conversation is answered by the old route.

## 9. Not verified

- `run_on_seat.sh` is not in this repository.
- Which list has 19 kinds; I found the 10 (`wording_rules_store.py:53-64`).
- No User Profile or Kinds List design exists in `docs/plans/job-runner/control/`; the seam is assumed.
- `signer-said` and standing-rules were read from local branches; I did not fetch, so their merge state on origin is unknown.
- Whether door 4 is live on the seat.
- The portal door and the spec applier's render were not read line by line.
- Whether the root config applier may call root broker verbs.
- What an old `ops-finisher-claim` does with a record it does not know.
- Whether a matter listing shows that the firm changed or copied a file.
- The clock's home is not settled between this report and the coordinator's step 0.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/docs/plans/job-runner/control/hand-off-coordinator.md
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/preference_record.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/result_preferences.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/handover.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/bin/lib/work_health_owed.py
