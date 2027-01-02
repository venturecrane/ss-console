# Routine lifecycle: define, change, add, retire

**Status:** current, checked against the code 2026-12-15.

A routine is what the firm bought: a named duty, a way it starts, a level of autonomy, and any
limit on its volume. Its definition lives in **six** artifacts. This file says which, who owns
each step, and which check catches a step that is skipped.

It exists because of 2026-09-17. Routine 11's running-note form was retired in the agreement on
09-16; the firm's portal went on describing it for a day, and routine 5's review threshold had
been stale on the portal since the 08-28 amendment. Both were honest single-artifact edits. The
lifecycle, not the diligence, was the defect.

## The six artifacts

| Artifact                                                   | Holds                                                                                                      | Read by                          |
| ---------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | -------------------------------- |
| Agreement Exhibit A + Schedule A-1 (engagements repo)      | The definition of record: name, starting permission, highest permission, allowance                         | The firm                         |
| `operator/customers/<slug>/routine-grid.yaml`              | The same row, verbatim, mapped onto skills and enforcement                                                 | The client portal's Duties grid  |
| `operator/customers/<slug>/customer.yaml`                  | Which skill is on, its settings, initiation, the persona's permissions (stored as `entitlements.exposure`) | The seat, at boot                |
| `operator/skills/<skill>/SKILL.md`                         | What the Operator actually does, and how it describes itself                                               | The seat                         |
| `src/lib/portal/operator/facets/skills/skill-summaries.ts` | The one-line client summary per skill                                                                      | The client portal                |
| `customer.yaml` `routine_names`                            | The routine's name in the firm's words                                                                     | The Operator, asked about itself |

Two rules that follow from the table:

1. **The agreement is the source; the grid copies it.** A grid that declares `source_agreement`
   is pinned to its agreement row by the grid parity test in the engagements repo,
   which reads this public repo at a SHA recorded there. This repo's CI cannot read the private
   one, which is why the gate lives on that side.
2. **A definition change reaches the portal on merge; the seat gets it live or on a rebuild.**
   The deploy workflow projects config to D1 and R2. On the seat, the root config applier
   polls R2 about every 15 seconds and applies only the fields on its allow-list (routine
   levels and skill settings, permissions, `scope.inbound_allow_from`, `scope.admins`, and the
   other paths in `operator/core/caretaker/settings_safety.py`); a diff that touches any other
   path is deferred whole and reaches the seat only when it is rebuilt
   (`operator/bin/reprovision.sh <slug>`). Rebuilding a seat after a merge is agent work
   (Captain, 2026-09-11). Until the seat has it, the portal and
   the seat disagree, and only the seat's behavior is what the client experiences.

## Onboarding (before an agreement exists)

1. **Author the matrix** in the engagement letter, in the firm's words. That letter is the
   commitment until the agreement supersedes it.
2. **Copy it into the grid.** Start from `operator/customers/_template/routine-grid.yaml`. Every
   row's `routine`, `start_verbatim` and `ceiling_verbatim` is the letter's text verbatim, in the
   letter's order. `source_letter` cites the email it was sent in (sender, date, subject; the
   email stays in the mailbox, never a saved copy); `source_agreement` stays absent until the
   paper exists.
3. **Normalize each tier honestly.** A `start_verbatim` that does not simply name a level
   ("Prepares it", or an older agreement's "Prepare-and-route") needs a `start_tier_note` quoting
   the phrase the mapping rests on. The parser refuses the row without it, because `start_tier`
   is what the client's page renders as the level.
4. **Wire the skills.** Enable them in `customer.yaml` with their initiation, author the persona's
   permissions, and give each skill a `routine_names` entry.
5. **Write the client summary** for any skill new to the catalog. `tests/skill-summaries.test.ts`
   refuses a skill with no reviewed summary.
6. **Project and provision.** Seed the D1 row (the first projection of a new customer is a
   Captain-gated step) and provision the Machine.

## After the agreement (live service)

**Changing a level up to its highest permission.** An administrator does it in Settings. It applies on
the seat immediately and is logged. No repo change, no reprovision. This is the only self-service
path today.

**Changing a definition** (what it delivers, how it starts, its limit):

1. The firm asks, or we propose, in writing. §2.7 is the process for work that is not in
   Schedule A-1 yet.
2. Amend the agreement. While the amendment is open and the grid has not caught up, declare the
   divergent rows in `agreements/pending-amendments.yaml` so the parity gate stays meaningful
   rather than red for the duration.
3. Mirror the row into both grids in the same pass, with its `start_tier_note` if the wording is
   not a level's name.
4. Update `customer.yaml` (settings, initiation), the SKILL.md if behavior changes, and the
   client summary if the product changed.
5. Merge. If the applier deferred the change, reprovision the seat yourself. Report what the
   client can do only after the seat carries it.

**Adding a routine.** Build the skill in its vertical pack, write its client summary, add the
grid row and the `routine_names` entry, enable it in `customer.yaml`, amend Exhibit A, reprovision.
A routine that is not in Schedule A-1 is not a routine yet; it is work performed under §2.7.

**Retiring a routine or one of its forms.** Gone means gone, so enumerate the layers:

1. Remove the grid row (or restate it), the `routine_names` entry, the `customer.yaml` skill entry
   and any cron that names it, and the client summary if the skill itself is going.
2. Set `initiation.scheduled: false` for a skill that must never be scheduled again, which makes
   a future cron entry a validation error rather than a decision someone has to remember.
3. Delete a now-orphaned `pre_run.py` in the same change.
4. Amend Exhibit A, and state the retirement to the firm in a letter. The paper is what the
   client holds.
5. Reprovision, then **probe each runtime layer for absence**: the seat's cron store, the seat's
   skill body, the D1 projection, and the portal page. Record each probe with `crane_verify`. A
   removal reported from the diff that deleted it is a repo-layer claim only.

## Covered sets (routine 11 updates)

The seat's own chronology run, its update into a delivered chronology and the
`medchron-backfill-covered.py` tool that rebuilt a covered set went with that run
(2026-12-12, 2026-12-14): the firm's workspace makes every chronology and every update
(`operator/packs/law_ca/chronology`), and reads what a delivered chronology covered from
the matter's ledger rows (`medchron_task_status(matter_id=...)`).

## Preconditions for a reprovision

`reprovision.sh` checks both itself. It waits until the seat is idle (`fleet busy --wait`), so a
rebuild never kills a running task; `FLEET_FORCE_MID_JOB=1` overrides that and should not be
used on a client seat. Its build-source guard refuses a checkout that is dirty or behind
`origin/main`, so the image is what merged.
