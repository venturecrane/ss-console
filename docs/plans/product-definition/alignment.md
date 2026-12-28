# Aligning everything to the Product Definition

Owner: the Product Definition session. Started 2026-12-27.

Goal, in the Captain's words (2026-12-27): "we need this entire venture to align around this and to build towards it, including retroactively going back and changing everything in the system that is misaligned to it", "including getting all the way down to the database level", and "this is our stated goal and that we will work towards complete alignment with this".

The definition is [Product Definition](../../handbook/product-definition.md). This file lists what does not match it yet. The build order for the Document Deliverables System is [its own map](../workspace-vocabulary/map.md); a piece already there is pointed at here, not planned twice.

## Rules for the work

- Risk decides the order and the care, never whether something is on the list.
- Signed agreements and past entries in the Record stay as written and are shown in today's words. New entries can use the new words.
- A stored name changes in a way that lets the old and the new both be read until every seat, workspace and page reads the new one; then the old one is removed.
- One session owns each change to a live client Operator, and nothing here is a go to change a seat.

## The Captain's list

The nineteen places the Captain named on December 26. State is read from the repository on 2026-12-27.

| #   | What does not match                                                                    | State                                                                                                                                        |
| --- | -------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | A client-wide rule from someone who is not an administrator waits for an administrator | open; map piece 13                                                                                                                           |
| 2   | Two permission scales; there should be one of four                                     | open; map piece 14. Routines: `src/lib/operator/entitlement-compiler.ts`. Actions: `operator/hermes-smd-overlay/shared/exposure_override.py` |
| 3   | User Profile mixes client-wide rules, style and personal preferences                   | open; map piece 7                                                                                                                            |
| 4   | Experience has no home                                                                 | open; map piece 8                                                                                                                            |
| 5   | The Library is built around documents, not examples in any medium                      | open; the map leaves it out                                                                                                                  |
| 6   | A component is named "Operator"                                                        | words done (#4900): it is the Operator Agent. Code names not checked                                                                         |
| 7   | The client hears nothing when a task is stuck                                          | open; map piece 9                                                                                                                            |
| 8   | Clarifying questions                                                                   | not for now, by the Captain's own note                                                                                                       |
| 9   | ADR 0100 lists the job runner as core                                                  | done: amended 2026-12-26                                                                                                                     |
| 10  | Everything the Operator does passes through the Enforcer                               | open: what the ops workspace saves and sends does not; map piece 6b                                                                          |
| 11  | Which owns the Library: Standards or the Document Deliverables System                  | decided 2026-12-27: Standards owns it, and the Document Deliverables System uses it. Code not checked                                        |
| 12  | "Job runner", and "job" for one piece of work                                          | started: 127 files still say job runner                                                                                                      |
| 13  | Doubled words: job runner and work runner; lane and kind of work                       | open: work runner in 787 files, lane in 1,568                                                                                                |
| 14  | "The recorder" means more than one thing                                               | open: 95 files under `operator/` use the word                                                                                                |
| 15  | Glossary                                                                               | done (#4900)                                                                                                                                 |
| 16  | SMD's own handbook is out of date                                                      | started (#4900)                                                                                                                              |
| 17  | "Implementation"                                                                       | what people read is done (the invoice label says Onboarding); the stored invoice type is still `implementation` (migration 0110)             |
| 18  | ADR 0040's rule against "AI employee"                                                  | done: withdrawn (#4901)                                                                                                                      |
| 19  | The "Operator Agent" stamp on finished documents, and "SMD operator" for a person      | open; the Captain decides what the stamp says. "SMD operator" is in 46 files                                                                 |

Found since:

| #   | What does not match                                                                                          | State                                                                                                                                                                        |
| --- | ------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 20  | "The roles" is used for the Document Deliverables System and its components                                  | open: about 70 files, including `CLAUDE.md` and both plan maps                                                                                                               |
| 21  | "Hosted agent", a retired product name                                                                       | open: 157 files, a database table and stored values                                                                                                                          |
| 22  | "Handover", "finisher" and "eight" name parts of the Document Deliverables System; none is a component of it | open: "handover" is in 279 files under `operator/`                                                                                                                           |
| 23  | "Admin console" is the admin portal                                                                          | open: not counted                                                                                                                                                            |
| 24  | One product: self-serve is a set of settings, not a separate offering                                        | open: the handbook, ADRs 0067 and 0090 and `seat.product` still treat it as its own kind                                                                                     |
| 25  | The people at a client are administrators and staff                                                          | open: the portal has three roles, `principal`, `staff` and `compliance` (`src/lib/portal/operator-access.ts`). Signed agreements say Named Administrator and stay as written |

## By layer

Counts are files that use the word, on 2026-12-27, leaving out archives, past reviews, migrations and lock files. They size the work. Not every use is wrong, and each is read before it changes.

| Layer                        | What is misaligned                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Words agents and SMD read    | job runner 127, the roles 70, user profile 29                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Code                         | lane 1,568, ceiling or exposure 1,109, work runner 787, entitlement 284. Folders: `operator/eight`, `operator/runners/jobs`, `operator/workrunner`, `operator/workrunner_adapters`                                                                                                                                                                                                                                                                                                                                                                                    |
| Client settings              | `customer.yaml` keys: `entitlements`, `exposure`, `exposure_ceiling`, `user_profile_enabled`, `channel`, `per_job_cap_usd`, `lane_memory_mb`                                                                                                                                                                                                                                                                                                                                                                                                                          |
| The console database         | Tables `operator_entitlement_changes`, `hosted_agent_intake`. Columns `job_lane`, `job_state`, `lane_key` and `jobs_queued` on `operator_request_cards`; `jobs_running` and `jobs_queued` on `fleet_status`; `channel_details` on `hosted_agent_intake`. Invoice type `implementation`                                                                                                                                                                                                                                                                                |
| The seat's own stores        | Tables named for a job: `medchron_jobs`, `demand_jobs`, `drafting_jobs`, `litigation_jobs`, `negotiation_jobs`, `note_jobs`, `library_setup_jobs` and the tables beside them that carry a `job_id` (`operator/workspace_broker/`). `trust_ceiling` on `audit_log` and `skill_state`; `ceiling` on `exposure_override`. `persona` or `persona_slug` on `sticky_stop_state`, `peer_preferences`, `persona_observations` and `agent_skills_inventory`. Folders: `/opt/data/jobs`, `/opt/jobs`, `/run/smd-jobs`, `/run/smd-lanes` (`operator/contracts/seat-layout.yaml`) |
| The Record's action names    | 44 of 160 say `JOB` for one task, such as `DRAFTING_JOB_DELIVERED` (`operator/contracts/audit-action-vocabulary.json`). Past entries stay as written; new entries take new names, and every reader knows both                                                                                                                                                                                                                                                                                                                                                         |
| The ops workspace's records  | `~/workrunner/<job>/`, and the settings keys `handover`, `workrunner`, `monitor` and `eight` in `operator/ops-machine/workspaces.json`                                                                                                                                                                                                                                                                                                                                                                                                                                |
| Published settings and files | `vaults/<slug>/bundles/jobs-pointer.json`, `lane-proofs.yaml` and the `customer.yaml` keys above, as each seat reads them                                                                                                                                                                                                                                                                                                                                                                                                                                             |

The database row was read from `migrations/`, not from the live database.

## Handbook pages that describe today, not the definition

Their words are aligned. What they describe is still true of the running system, so each changes with the behavior, in the Document Deliverables System's map.

| Page                                                                                              | What it says today                                                                                 |
| ------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| `glossary.md`, `operator-console.md`, `knowledge-memory.md`                                       | A client-wide rule or correction waits for an administrator                                        |
| `autonomy-governance.md`, `the-operator.md`, `changing-a-clients-operator.md`                     | Two settings with four stored values, and three routine levels, not one permission scale           |
| `glossary.md` (Enforcer)                                                                          | It does not check what the ops workspace saves and sends                                           |
| `glossary.md` (Supervisor), `operator-platform.md`                                                | How much of the Supervisor is code differs between the two pages; the definition calls it an agent |
| `operator-platform.md`                                                                            | Workspace code sends the reply; the definition has the Operator Agent deliver it                   |
| `docs/enablement/` (`product-model.md`, `05`, `06`, the bundle's `01` and `12`, `gen3.body.html`) | Three routine settings, without "Asks first"; an administrator approves larger acts                |
| `docs/enablement/product-model.md`, `docs/runbooks/operator/implementation-playbook.md`           | Two permission scales, not one                                                                     |
| `docs/enablement/product-model.md`                                                                | The client is told nothing when a task stops                                                       |

The blank service agreement and its addenda use the new terms since 2026-12-27, approved by the Captain. Signed agreements stay as they are.

## Order

Approved by the Captain on 2026-12-27; each later step goes back to him first. He approved starting steps 5 and 6 the same evening. Steps 1 and 2 are done for the portals, the online sign-up page and every document outside `operator/` and `docs/adr`. The words under `operator/` are the Document Deliverables System session's, because they change what a model reads on a live seat. The behavior changes (a change for everyone needs no administrator, one permission scale, Standards, Experience, a word when stuck, the Enforcer on the ops workspace) are pieces of the Document Deliverables System's map and run beside this order, not after it. Where one of them replaces a stored name, the name changes with it, once.

1. **The words people and agents read:** the handbook, instructions, runbooks and comments, then the pages agents work from.
2. **What people see in the portals:** Admin portal, administrators and staff, one product.
3. **Client settings:** each key gets its new name; both are read until every seat runs a release that knows the new one.
4. **The console database:** new names beside the old ones, filled from them and compared, then read from, then the old ones removed. Backed up first.
5. **The Record:** new entries take new action names; past entries are never touched. Design and order: [record-names.md](record-names.md).
6. **The seat's stores and the ops workspace's records:** stores nothing uses are removed. The task tables and folders change name once, with the code that uses them, in step 7. Design: [seat-stores.md](seat-stores.md).
7. **Code names and folders:** last, because the steps above remove most of the reasons to keep them. Dead code is deleted, not renamed.
