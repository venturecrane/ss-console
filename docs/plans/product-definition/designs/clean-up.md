# Design: clean-up and everything outside the two systems (commit dd0c332fa, 2027-01-01)

Item lists and evidence: `design-cleanup-lists.md` (which points at `cleanup-dead.md`, `cleanup-skills.md`, `cleanup-web.md` in the same folder). Counts are measured unless marked "assumed" or "about".

## Facts that changed the brief

- **Dead Python is 17,430 lines, not the claimed few thousand**: 846 functions, classes and modules in 260 files, plus 804 unused constants (2,084 lines). Unused drafting code is 8,826 lines (claim: about 2,000). Vulture alone sees under half, because it counts a test or another dead function as a use; today it reports 688, not 634.
- **Two protections the documents describe do not run.** `limits.py:142 check_before_first_paid` (`incident-response.md:198` says it stops a chronology before its first paid step) has no caller. The Record's `immutability.py` and `integrity.py` (ADR 0023) have no caller.
- **Three checks compare against the wrong thing**: the console's words-that-hold-an-email list is tested against a skill's table, not the seat's code; the format rules against a list typed into the test; three heartbeat word lists against nothing.
- **Skills**: 12,355 of 75,173 lines are hand-kept code. The generator already stamps the writing-rules section (31 of 41) and the pause helper. Real hand copies total about 1,200 lines; the kit removes about 645.
- **The web app's unused-code gate treats every route as used**, so 3,784 lines hide behind sixteen uncalled routes.
- **`provision.astro:46` starts new Operators on `claude-opus-4-7`**; no Operator runs it.
- **The `rollout_failed` alert email can never send** (`mail-policy.ts` marks it quiet before its own sender checks).

## 1. Target layout

```
operator/
  core/                    the Core System (its designer's)
  document_deliverables/   the Document Deliverables System (its designer's)
  skills/                  the Handbook's skills; released alone, unchanged path
  customers/               each Operator's settings file, and _template/
  presets/                 starting settings by trade and by role (today verticals/, roles/, customers/_template/presets/)
  contracts/               every declared source and nothing else; gains heartbeat-fields.json, send-posture.md, models, record actions, kinds of action
  ops-machine/             the ops workspace image
  fleet/                   release state: seats, rings, volume epoch
  bin/                     SMD's own tools: provision, fleet, work-health, the generators
  rehearsal/               the $0 rehearsal harness
  fixtures/                synthetic test data
  requirements/            pinned dependencies per process
```

Twenty-eight folders become twelve. Gone: `grading`, `assessment-eval`, `bundles`, `migrations`, `tests` (deleted or scattered, mine); `references`, `observability` (into `contracts/`, mine); `verticals`, `roles` (into `presets/`, mine, after the settings designer); `adapter`, `safety_substrate`, `templates`, `hermes-smd-overlay`, `workspace_broker`, `connectors`, `npm` (the Core designer's); `runners`, `packs` (the Document Deliverables designer's).

```
src/lib/operator/
  settings/       today customer-yaml/ (42 files, 10,883), sub-folders by the six questions; the settings designer rewrites it
  permissions/    scale, compile (today entitlement-compiler), who-may-change (authority), held-words (floor-triggers)
  routines/       routine-grid, send-render
  caretaker/      heartbeat-* (5 files)
  pause/          sticky-stop-clear
  credentials/    credential-*, infisical-secret-transport
  connectors/     capabilities/types
  record/         audit-head, runtime-read*
  requests/       request-card* (5 files)
  standards/      output-class-specs, format-assertions
  channels/claude/  mcp/ (11 files)
  seat/           machine-url, the registry reader
  generated/      every *.generated.ts, old and new
```

`src/lib/portal/operator` takes the same names: `record/`, `permissions/`, `settings/`, `work/`, `caretaker/`, `pause/`, `people/`, `client-systems/`, `knowledge/`, `page/`.

## 2. Pieces, in build order

**R0. The path rail.** Delivers a check that every `operator/` and `src/` path named in the four `.github/` lists, the size and caller baselines in `operator/contracts/`, the sprawl baselines, `CLAUDE.md` files, `.claude/rules/` and the 273 root tests that name an operator path exists, and one tool that applies an old-to-new path map to all of them (baseline keys renamed, numbers never raised; the `.github/` lists keep old paths under a "past" marker because the base-commit walk reads history with them). Extends `tests/docs-paths.test.ts` and `scripts/lib/doc-paths.ts`. New, about 200 lines. Follows nothing. Owns those two files and a new `scripts/move-paths.ts`. Restarts none. Proof: it fails on one planted dead path and passes on main. Way back: revert.

**W1. Uncalled web routes and what only they use.** Out: 3,832 lines of product code (assessments 1,785; the settings trio 1,221; quotes, engagements, merge 394; time entries 384; two tombstones and a probe 48), about 1,090 lines of whole-file tests, `scripts/test-signwell-text-tags.sh` (132). Then make the gate count a route only if something calls it. Follows nothing. Owns the sixteen route files, `src/lib/claude/extract.ts`, `src/portal/assessments/extraction-*`, `src/lib/db/time-entries.ts`, `voice-corrections.ts`, the cut halves of `output-class-specs.ts`, `format-assertions.ts`, `config-governance.ts`, `db/engagements.ts`, `db/entities-extra.ts`, `storage/r2.ts`; the handbook lines that describe them. Must NOT touch: `src/lib/operator/customer-yaml/**`, `entitlement-compiler.ts`, `settings/entitlement.ts`, `permission-change.ts` (the settings designer's). Assessments, time entries and magic-link wait on question 4. Restarts: console deploy. Proof: `npm run verify`; `knip --production` clean; every page in the app still builds. Way back: revert and redeploy.

**W2. One of each in the web app.** Out: about 1,460 lines. Twelve industry pages become one template plus typed text (about 1,330); five alert senders in `workers/fleet-alerts` become one, and the unsendable `rollout_failed` text goes (about 130); one "open this Operator's page" helper each for portal and admin pages. Parallel with W1: owns `src/pages/packs/**`, `workers/fleet-alerts/src/*`, the two helpers. Must NOT touch portal or admin wording (the settings designer's pass). Restarts: console deploy and the alerts worker. Proof: rendered HTML of all twelve pages byte-identical before and after; the worker's tests. Way back: revert.

**W3. Three tables nothing reads.** `operator_voice_corrections`, `time_entries`, `captain_time_events`: count rows, export, drop in one migration; rows at `decommission_inventory.py:129,148`; `data-model.md`. Follows W1 and question 6. Restarts: console deploy. Way back: the export.

**I1. The instruction pages.** Rewrite `operator/README.md` (89 lines: "10 product components" becomes the two systems and fifteen components, each with its home today) and the words in `operator/CLAUDE.md` (143). Neither is an image path. Follows nothing; the folder table is re-run through R0's tool when the trees move. The three dead links to `docs/plans/job-runner/` and the false rows of `alignment.md` are the settings designer's P2, not this piece. Restarts none.

**D1. Dead code in the document trees.** Out: 13,242 lines of code and 1,157 of constants in `runners/tasks` (637 items, drafting 8,826), `document_deliverables` (19), `packs` (23); eleven whole test files (1,249) and the dead test functions; the hand-run files in those trees. **Must land before the Document Deliverables designer's P1 opens**, so 13,000 fewer lines are moved and `hand_finish/` receives only code something reaches. Two builders: `runners/tasks/tasks/drafting/**` with its tests; everything else in the list. The 261 items reached only from hand-finish tools stay. `limits.py`'s unwired stop is not deleted: it goes to that designer's P2 (question 1). Restarts none: tasks bundle and workspace pull (held seat: assumed it takes no bundle while held). Proof: the runner and Document Deliverables suites CI runs, plus `tests/replay_saved.py` ending as on main. Way back: revert.

**D2. Dead code in the image trees.** Out: 3,066 lines of code and about 900 of constants across overlay (incl. the retired MCP dispatch in `webhook_gate.py`), Broker, connectors, `adapter` (760), `safety_substrate/refusal.py` and `trust_ceiling_log.py` (871), templates, bin; `operator/migrations` (1,010); their tests (about 1,900 whole-file lines); the hand-run files in those trees. Also here, because each touches one image-path file: `grading/` (4,986), `assessment-eval/` (1,246), `bundles/` (87), `operator/tests/` scattered beside its subjects, `references/` and `observability/` into `contracts/`. **One PR, merged before the Core designer's builders branch**; if they have started, each group attaches to the Core piece that owns the folder (Recorder: `safety_substrate`, `adapter`, `migrations`; Gatekeeper: the MCP dispatch) and nobody else edits those files. Builds an image; restarts nothing by itself; **rides the Core designer's restart 1**. Proof: the overlay, Broker, connector and bin suites; `test_ci_coverage_conformance.py`; R0. Way back: previous image.

**K1. One skill kit through the generator.** Seven items in `cleanup-skills.md` section 5: `broker_writer` to the two trackers, a stamped `handoff_writer`, a stamped `failure_note`, four helpers added to `skill_helpers`, the existing `load_sibling`, one task starter in the overlay's shared package, and every socket block replaced by the one client. Out: about 645 hand-kept lines; socket clients in skills 11 to 0; the unguarded copies gain the generator's check. No merged tracker: their pulls and decisions differ in substance. Behaviour settled before building: one rule for a comma in a recipient, one order for the two socket names, the two starters keep 20 seconds. Follows nothing, but **must merge before the settings designer's P6 and P7 rename words across skills**, and does not touch `skill_helpers.py:389` (the Core designer's pause reader) or `pre_run_gate.py`'s location. Owns `operator/skills/**/*.py`, `contracts/skill-shared-modules.yaml`, `pre-run-shared-symbols.json`. Restarts: touches templates and the overlay, so **rides restart 1**; skills follow that image. Proof: `gen-skill-shared.py --check`, every skill's tests, `tests/operator-vendored-symbols.test.ts`, and a dry start of the five routines live for the firm (statute-watch, post-intake-daily-list, operator-help, negotiation-watch, connector-auth-check) on the test Operator. Way back: previous skills release.

**G1. Generated console copies, console side only.** The heartbeat type from `heartbeat-fields.json`; the new-Operator model read from `src/lib/llm/models.ts` instead of typed into `provision.astro:46`. Out: about 50 hand lines. Follows nothing; owns `heartbeat-parsers.ts` and `provision.astro`. Restarts: console deploy. Proof: `heartbeat-field-parity.test.ts`.

**G2. One declared source per definition, both ends.** New yaml in `contracts/` for Record action names (name, producer, shown or hidden), kinds of action, the three heartbeat word lists, models; format rules and the words that hold an email move into existing yaml. Each generates Python per tree and TypeScript. Out: about 510 hand lines in `src` and about 400 in Python, and the three wrong comparisons become real ones. Follows the Core designer's Recorder and Enforcer pieces and the Document Deliverables designer's kinds piece (generated files land in their new homes once). Permission scale, settings names and request-card words are the settings designer's. Restarts: rides restart 1 if ready, else restart 2. Proof: each generator's `--check`; the parity tests; the Core designer's captured decisions unchanged.

**E1. Typed values read from their one home.** `/opt/data` (59 files), the socket names (39, 18), environment names (a generated reader per tree from `env-consumption.yaml`), kinds of work (18 files, six of them shell, through a generated shell array). No new value, only readers. Follows the Core designer's P7 and the settings designer's P7; lands before the Core designer's tree move opens; **rides restart 2**. Proof: `seat-layout-probe.py` and the env contract test; `literal-baseline.json` and `concept-baseline.json` fall. Way back: previous image.

**P1. `presets/`.** `verticals/`, `roles/` and `customers/_template/presets/` become one folder; each trade file lists only skills that exist. Follows the settings designer's persona removal and shape flip. Edits `Dockerfile:675`, `bootstrap/role_persona.py`, `provisioning.ts`, `operator-packs/shared.ts`. **Rides restart 2.** Proof: provisioning tests; each preset compiles to the same settings as before.

## 3. Can start now, colliding with nothing

R0, W1 (less the three groups waiting on question 4), W2, I1, G1, and **D1 and D2, which must go first** because every other designer's builders move those files. K1 can start now and merges before the word renames reach skills.

## 4. For the Captain

1. **Protections that are described but do not run (32 items, 541 lines).** Recommend: connect the stop before a chronology's first paid step to the one cost limit, and remove the Record's unused edit-block and mirror-compare code and correct ADR 0023, since the chain is what runs (assumed). Also being deleted as unused: `refusal.py` and `namespace_assertion.py` (1,518 lines), both named as protections.
2. **Skills no client uses.** Two are on for no Operator (1,468 lines; one is SMD's mailbox cleaner, which also has about 2,400 lines in the Broker); three only on SMD's guide Operator (1,575); fifteen only on the two paused online purchases (6,175); nine only on the firm's marketing Operator, which is not set up (2,293). Recommend removing the first two now and deciding the rest when those Operators' future is decided.
3. **Empty per-trade minimum permissions.** A 105-line table on each end that holds nothing. Recommend removing the machinery; hard limits are untouched.
4. **Three unreachable web features.** The AI reading of assessment-call transcripts (1,785 lines; `CLAUDE.md` and ADR 0001 cite its schema), time entries (384 and a table; the handbook says the page has it, it does not), magic-link sign-in (435; sign-in is Clerk only). Recommend removing all three and correcting the documents.
5. **Portal pages nothing links to (2,152 lines).** Recommend linking the Record pages from the Operator page (they answer "how do I know what it did?"), removing the calendar (every row links to a page that does not exist), and deciding skills and onboarding with the portal wording pass.
6. **Dropping three tables** is permanent. Recommend: count, export, drop.

## 5. Not read, assumed

- **assumed:** a held Operator takes no skills or bundle release while held.
- **assumed:** the Record's chain covers what `immutability.py` and `integrity.py` were meant to; not compared.
- **assumed:** `tests/docs-paths.test.ts` can be widened to non-document files without a rewrite.
- **assumed:** no Operator binds Clio, so `npm/clio-mcp` may be removable; settings files not searched for it.
- The 17 hand-run files were judged by name and references, not read.
- No test suite was run on the trimmed trees; the dead list was checked by parse, ruff and pyright only.
- Live traffic and row counts were not read; an uncalled route could still be hit by hand.
- The 202 undetermined vulture candidates, the 118 same-named files, and the admin and portal pairs marked "not compared in depth" were not examined.
- The other designers' files were read for their layout and piece order only; I did not check their line counts.
