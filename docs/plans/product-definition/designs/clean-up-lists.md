# Clean-up design: the lists (commit dd0c332fa / f955b1ea9, 2027-01-01)

The item-level evidence is in three files beside this one, each built by a measured search, not by an import graph:

| File                | Holds                                                                                                                                                                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `cleanup-dead.md`   | every unused Python item under `operator/`, `path:line name, evidence`, grouped by folder; the test files and test functions that fall with it; leftover imports; the KEEP lists (loaded by name; reached from documented hand tools) |
| `cleanup-skills.md` | every skill's size, which Operator has it on, the measured copies, how a skill loads on a seat, the seven kit items                                                                                                                   |
| `cleanup-web.md`    | uncalled routes and what falls with each, unlinked pages, the industry pages, alert senders, clones, the two tables, `src/lib/operator` mapped file by file, the definitions stated twice                                             |

Working data: `map/dead-work/verdict.json` (one verdict per definition), `map/dead-work/solo.txt` (89 attribute names seen once), `map/web-work/api.txt` (caller of every route).

## A. Dead Python: how it was established

Reachability from real entry points (scripts, plugin registration, MCP tools, `python -m`, shell, Dockerfile, CI, YAML, seat-boot checks), dead-calling-dead not counted as a use, then every dead name searched as a whole word across all tracked files of every type. Names reached by getattr, importlib, registries or embedded snippets are roots. The whole list was cut from a scratch copy: every file parses, ruff finds no undefined name. **Test suites were not run on the cut copy.**

| Group                                                                                                               | Items          | Lines                        | Constants (lines) | Ships as                              | Piece |
| ------------------------------------------------------------------------------------------------------------------- | -------------- | ---------------------------- | ----------------- | ------------------------------------- | ----- |
| runners/tasks (drafting 8,826; neighbours 4,134)                                                                    | 637            | 12,960                       | 382 (1,102)       | tasks bundle, no seat restart         | D1    |
| document_deliverables                                                                                               | 19             | 122                          | 23 (48)           | workspace pull                        | D1    |
| packs                                                                                                               | 23             | 160                          | 7 (7)             | workspace pull                        | D1    |
| skills (edit the source, regenerate)                                                                                | 13             | 178                          | 13 (27)           | skills release, no restart            | K1    |
| overlay, incl. MCP dispatch (`webhook_gate.py` 755, 759, 836, 921 + constants)                                      | 54             | 577                          | 70 (240)          | image                                 | D2    |
| workspace_broker                                                                                                    | 26             | 177                          | 81 (236)          | image                                 | D2    |
| connectors (smokeball part is bundle)                                                                               | 40             | 561                          | 147 (290)         | image / bundle                        | D2    |
| safety_substrate `refusal.py`, `trust_ceiling_log.py`                                                               | 3              | 881                          | 0                 | image                                 | D2    |
| adapter `namespace_assertion.py`, `d1_env.py`, exports, `SuppressedWakeWriter`, `HttpD1Executor`, `writer_from_env` | 23             | 694 (about 760 with exports) | 7                 | image                                 | D2    |
| templates, bin                                                                                                      | 8              | 110                          | 74 (127)          | image                                 | D2    |
| `operator/migrations`                                                                                               | 10 files       | 1,010                        |                   | image path, not copied into the image | D2    |
| **Total**                                                                                                           | 846 + 10 files | 17,430                       | 804 (2,084)       |                                       |       |

Tests that fall: 11 whole files (1,249 lines), 269 test functions in 78 files (2,319), plus `test_refusal.py` 616, `test_trust_ceiling_log.py` 608, `test_namespace_assertion.py` 520, `test_namespace_adoption.py` 136, `operator/tests/test_migration_0009_*.py`, and 11 tests in `test_mcp_channel.py`. 844 more test functions touch dead and live code and are edited by hand.

Other files that must change with D2: `contracts/audit-action-type-producers.json:56,207`, `operator-function-size.json:67`, `overlay-pairs.json:11,18`, `seat-config-callers.json:8781`, `bin/lib/seat_callers/sites.py:196`, `ruff.toml:115-116`, `tests/customer-slug-pattern.test.ts:86`, `tests/retired-migrations.test.ts:27`, `.github/operator-substrate-paths.txt:50`, `docs/handbook/autonomy-governance.md`.

Not on the delete list:

- **Kept, loaded by name:** 245 of vulture's 688 (decorated MCP tools, `op_*`/`dry_*`/`rh_*` verbs, handler methods, pydantic validators).
- **Kept, hand-finish tools and what only they reach:** 261 items, 7,868 lines (the Captain's rule: they stay until the Operator is reliable).
- **Undetermined:** 202 attribute and variable candidates. Left alone.
- **For the Captain (question 1):** 32 unwired safeguards, 541 lines.
- **17 hand-run files no document names, 4,701 lines** (listed in `cleanup-dead.md`, "Needs a decision"). My verdict, file contents not read: delete the five `customers/pilot-smokeball/seed/*.py` (1,514), `bin/voice-survey-corpus.py` (1,081; the voice transform was removed 2026-11-07), `bin/goldens/*.py` (354), `bin/participant-fence-replay.py`, `bin/retire-output-class-spec.py`, `templates/drafting/corpus_measure.py`, `library_setup/filed_records.py`, `form_stock.py`, `litigation_close.py`; keep the three undo tools (`negotiation/take_back.py`, `layout_take_back.py`, `spec_applier/library_purge.py`) and name each in its runbook.

## B. Folders that belong to no component

"Image path" = a change builds a seat image (`.github/operator-substrate-paths.txt` minus `operator-artifact-paths.txt`).

| Folder                         | Size                     | What it is; who reads it                                                                                                                                                | Image path | Verdict                                                                                                                                                             |
| ------------------------------ | ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `grading/`                     | 42 files, 4,986          | 38 saved hand-grading runs, a rubric, a matrix. Named by `assessment-eval/run-writer.ts`, the PI add-on, `adr-0022-pi-prefix-gate.yml`                                  | no         | **goes** (a tracking store; the Captain had those removed 2026-11-21)                                                                                               |
| `assessment-eval/`             | 21, 1,246                | TypeScript harness for the consulting assessment call; no workflow or package script runs it                                                                            | no         | **goes**                                                                                                                                                            |
| `bundles/`                     | 1 README, 87             | prose about bundles                                                                                                                                                     | no         | **goes**; the text folds into `docs/handbook/deployment-release.md`                                                                                                 |
| `migrations/`                  | 10, 1,010                | seat schema nothing applies                                                                                                                                             | yes        | **goes** (D2)                                                                                                                                                       |
| `references/`                  | 1, 82                    | `send-posture.md`, model-read text cited by skills and the reply plugin                                                                                                 | no         | **moves** to `contracts/` beside `law-seat-writing-rules.md`                                                                                                        |
| `observability/`               | 1, 364                   | `heartbeat-fields.json`, read by the console                                                                                                                            | no         | **moves** to `contracts/` (a declared source)                                                                                                                       |
| `verticals/`                   | 46, 3,997                | starting settings by trade; read by `src/lib/admin/provisioning.ts`, `operator-packs/shared.ts`, `customer-yaml/types.ts`, `action_classes.py`, the Smokeball connector | yes        | **moves** to `presets/trades/`; 11 of 13 trade files name skills that do not exist (question 3)                                                                     |
| `roles/`                       | 6, 558                   | marketing, guide, couples: persona starters; copied into the image (`Dockerfile:675`), read by `bootstrap/role_persona.py`                                              | yes        | **moves** to `presets/` with the settings designer's persona removal                                                                                                |
| `customers/_template/presets/` | 3 presets                | the same idea a third time                                                                                                                                              | yes        | **moves** to `presets/`                                                                                                                                             |
| `rehearsal/`                   | 21, 3,501                | the $0 rehearsal harness (READY step 2)                                                                                                                                 | yes        | **stays**, as tooling                                                                                                                                               |
| `fixtures/`                    | 159, 12,323              | synthetic law-firm data; `provision-customer.sh` and tests                                                                                                              | yes        | **stays**                                                                                                                                                           |
| `npm/`                         | 4, 1,724                 | lockfiles for playwright and clio-mcp in the image (`Dockerfile:277,604`)                                                                                               | yes        | **moves** to the seat build folder in the Core designer's last piece. `clio-mcp`: no Operator binds Clio (assumed; check `customer.yaml` connectors before keeping) |
| `fleet/`                       | 5, 243                   | release state: seats, rings, volume epoch                                                                                                                               | no         | **stays**                                                                                                                                                           |
| `bin/`                         | 399, 103,260 (167 tests) | SMD's own tools                                                                                                                                                         | yes        | **stays** under its name; not a component. Loses the hand-run files above                                                                                           |
| `templates/`                   | 87, 22,485               | image build and boot; `templates/drafting/` (22) is document code                                                                                                       | yes        | Core designer moves it; `templates/drafting/` goes to the Document Deliverables designer's hand-finish home                                                         |
| `tests/`                       | 12, 2,095                | tests of skills and templates                                                                                                                                           | yes        | **goes as a folder**: each test moves beside what it tests                                                                                                          |
| `requirements/`                | 14, 7,093                | pinned dependencies per process; dependabot reads it                                                                                                                    | yes        | **stays**                                                                                                                                                           |

## E. Values typed into many files

| Value                                                                                                                                                                        | Files                                                     | Home today                                                                       | What is missing                                                                                                                                                                                                                         |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- | -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/opt/data` and paths under it                                                                                                                                               | 59                                                        | `contracts/seat-layout.yaml` → `gen-seat-layout.py` (9 outputs)                  | callers still spell the literal; replace with the generated constant, then ratchet `literal-baseline.json` down                                                                                                                         |
| `SMD_WORKSPACE_BROKER_SOCKET`, `SMD_AUDIT_BROKER_SOCKET`                                                                                                                     | 39, 18                                                    | `seat-layout.yaml:217` declares the first                                        | one socket client per process (K1 takes skills to 0); declare the second or retire it if both always name one socket (not checked on a seat)                                                                                            |
| `HERMES_HOME`, `CUSTOMER_SLUG`, `SMD_CUSTOMER_SLUG`, `SMD_CUSTOMER_YAML_PATH`, `SMD_SPEC_DIR`, `SMD_D1_AUDIT_BINDING`, `R2_*`, `RESEND_API_KEY`, `OPERATOR_RUNTIME_READ_URL` | 56, 44, 25, 22, 22, 23, 19, 31, 20                        | `contracts/env-consumption.yaml` → `gen-env-arrays.py` (shell only)              | a generated Python reader per tree (`seat_env.py`, stamped like `seat_layout.py`), so a name is read in one place per process. `CUSTOMER_SLUG` and `SMD_CUSTOMER_SLUG` are two names for one fact: one stays (settings designer's call) |
| Kinds of work                                                                                                                                                                | 18                                                        | `contracts/work-kinds.yaml` → `gen-work-kinds.py`                                | Python lists import the generated module; the six shell files read a new generated shell array                                                                                                                                          |
| Model ids                                                                                                                                                                    | 7 Python + `src/lib/llm/models.ts` + `provision.astro:46` | `packs/law_ca/documents/models.toml`, `shared/reader_models.py`, `llm/models.ts` | one `contracts/models.yaml`, generated into each tree                                                                                                                                                                                   |
| Record action names                                                                                                                                                          | 5 statements (233 TS lines, 188 Python)                   | overlay `schemas.py:61-248`                                                      | one yaml, everything else generated (G2)                                                                                                                                                                                                |
| Heartbeat fields and word lists                                                                                                                                              | 47 + 37 TS lines                                          | `heartbeat-fields.json`                                                          | generate the type; add the three word lists no test pins                                                                                                                                                                                |
| Kinds of action                                                                                                                                                              | 32 TS lines + two label maps                              | `shared/action_classes.py`                                                       | one yaml, both languages generated                                                                                                                                                                                                      |
| Writing standards properties, format rules                                                                                                                                   | 1 TS + six Python copies; 8                               | `output-classes.yaml`, `format_check.py:43`                                      | generate; the format test compares against a list typed into the test, not the Python                                                                                                                                                   |
| Words that hold an email                                                                                                                                                     | 20 TS                                                     | overlay `content_floor.py`                                                       | generate; today's test compares the console's list with a skill's table, not with the code that holds the email                                                                                                                         |

# Unused Python under operator/, proved by name

Measured at commit f955b1ea9 (origin/main is one docs-only commit ahead). Nothing in the repo was changed. Line counts are decorator to `end_lineno`; nested items are counted once.

## Totals

- Delete list, functions/classes/methods/whole modules: **846 items, 16,420 lines, 260 files**. Plus 804 unused module constants (2084 lines).
  - zero references: 172 items, 2,517 lines. Test-only references: 674 items, 13,903 lines.
- Test code that falls with it: 11 whole test files (1,249 lines), and 269 test functions (2,319 lines) inside 78 other test files. A further 844 test functions touch both dead and live code and need editing by hand.
- operator/migrations: 9 SQL files and a README, 1,010 lines, read only by tests (see below). Not in the Python totals.
- Not in the delete list, someone must decide: 32 functions and classes (541 lines) that read as safeguards but nothing calls, and 17 undocumented hand-run files (4,701 lines).
- Reached ONLY from documented hand-run tools: 261 items, 7,868 lines (239 functions/classes, 3,327 lines, mostly the old in-seat drafting render path). Kept. They become dead if those tools go.

### Vulture

Run with the repo's own arguments (scripts/sprawl-audit.ts:201) vulture reports **688** candidates today, not 634.

- Proved dead and on the delete list: **229**. Dead but kept or held for a decision: 12.
- Proved used (decorated MCP tools, `op_*`/`dry_*`/`rh_*` verbs called through getattr, HTTP/HTML handler methods, pydantic validators, documented tools): **245**.
- **Undetermined: 202**. These are instance attributes, class fields and local variables, which my method does not resolve. 89 attribute/variable candidates have a name that appears once in the whole repo; several of those are still live (docx and http.server attributes), so read each: `dead-work/solo.txt`.
- Vulture alone finds under half of the dead code, because it counts a test or another dead function as a use.

### Method and limits

- Every definition is reached, or not, from real entry points (scripts, plugins, MCP tools, `python -m` targets, shell, Dockerfile, CI, YAML, seat-boot invariants). Dead code calling dead code does not count as a use. Every dead name was then grepped as a word across all tracked files, every language.
- Names reached by getattr, importlib, registries, `sys.modules` or embedded snippets are roots. `demand/facts.py` is kept for the parts `seat_matter_record.py:38` uses.
- Cross-check: I cut the whole delete list from a scratch copy. Every file still parses, ruff finds no undefined name, and pyright finds only leftover imports (listed below), none used. **I did not run the test suites or a seat boot on the cut copy.**
- Method calls on objects are matched by name, so some dead methods sharing a name with a live one are missed. The list errs toward keeping.
- Files copied into skills by contract are listed only if dead in every copy. Delete at the source and regenerate.

## Summary table

| Group                 | Files touched | Items | Lines to delete | Of which zero-ref | Constants (lines) | Confidence                                                                                                                                 |
| --------------------- | ------------- | ----- | --------------- | ----------------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| overlay               | 41            | 54    | 577             | 49                | 70 (240)          | high                                                                                                                                       |
| workspace_broker      | 21            | 26    | 177             | 56                | 81 (236)          | high                                                                                                                                       |
| runners/tasks         | 124           | 637   | 12,960          | 2,320             | 382 (1102)        | high for whole modules and zero-ref; medium for single functions in drafting and demand (large, interlinked: cut by module, run its tests) |
| document_deliverables | 16            | 19    | 122             | 19                | 23 (48)           | high                                                                                                                                       |
| connectors            | 21            | 40    | 561             | 34                | 147 (290)         | high for zero-ref, medium for SDK surface meant for future connectors                                                                      |
| safety_substrate      | 3             | 3     | 881             | 0                 | 0 (0)             | high, four other files must change too                                                                                                     |
| adapter               | 5             | 23    | 694             | 3                 | 7 (7)             | high, but the files named in claim 5 must change too                                                                                       |
| bin                   | 4             | 5     | 21              | 0                 | 58 (111)          | high                                                                                                                                       |
| skills                | 10            | 13    | 178             | 0                 | 13 (27)           | high (edit the source copy, regenerate)                                                                                                    |
| templates             | 2             | 3     | 89              | 0                 | 16 (16)           | high                                                                                                                                       |
| ops-machine           | 0             | 0     | 0               | 0                 | 0 (0)             | nothing found                                                                                                                              |
| packs                 | 13            | 23    | 160             | 36                | 7 (7)             | high                                                                                                                                       |
| other                 | 0             | 0     | 0               | 0                 | 0 (0)             | nothing found                                                                                                                              |
| **Total**             | 260           | 846   | 16,420          | 2,517             | 804 (2084)        |                                                                                                                                            |

## The specific claims

1. **Drafting code only tests call (~2,000 lines claimed): the claim is low.** drafting/ has 394 items, 8,826 lines in 65 files, of which 16 whole modules are 4,139 lines. The neighbours under runners/tasks/tasks/ add 243 items, 4,134 lines. Items are in the runners/tasks section.
2. **safety_substrate/refusal.py (510) and trust_ceiling_log.py (361): confirmed, 871 lines.** Imported only by each other (`refusal.py:145`, `trust_ceiling_log.py:124` import adapter) and by test_refusal.py (616) and test_trust_ceiling_log.py (608). Also edit: `operator/contracts/audit-action-type-producers.json:56,207` (held by tests/operator-audit-producers.test.ts), `operator/contracts/operator-function-size.json:67`, `docs/handbook/autonomy-governance.md`, comments at `runtime-controls.yaml:516`, `control-probes.py:283`, `shared/audit_contract.py:96`. The rest of the directory runs at seat boot (`templates/bootstrap.sh:864`, `entrypoint.sh:1252,1284`), including `tests/test_invariant_*.py`: KEEP.
3. **Retired MCP dispatch in hermes-smd-overlay/webhook_gate.py: confirmed dead.** `_rpc_ok` 755 (2), `_rpc_err` 759 (2), `_mcp_tools_call` 836 (48), `_mcp_dispatch` 921 (32), and constants at 682, 683, 710, 739 and the `_JSON_RPC_*` codes. The route answers 410. Callers: test_mcp_channel.py only (11 of its tests, starting at 184, 191, 196, 201, 210, 234, 248, 253, 260, 265, 290; the rest of the file tests live code) and test_gate_unusable_secret.py:133-141. KEEP `_mcp_turn`, `_drive_agent_turn`, `ASK_TOOL_NAME` (used at 798).
4. **operator/migrations: nothing applies it.** 9 SQL files and a README, 1,010 lines; the `run_migrations.py` its header names no longer exists. Readers: `operator/tests/test_migration_0009_skill_inventory_r2_capture.py:26`, `tests/retired-migrations.test.ts:27-28`, path list `.github/operator-substrate-paths.txt:50`. Comments only: hermes-smd-audit/schemas.py:264, shared/audit_contract.py:48,53, shared/cost_breaker.py:75, migrations/0083:4,50, migrations/0102:2. Deletable with those.
5. **operator/adapter: mostly still used; only about 760 lines go.**
   - DELETE: `namespace_assertion.py` (647) and `d1_env.py` (87), then their exports in `__init__.py` (67), and in audit_log.py `SuppressedWakeWriter` 793 (125), `HttpD1Executor` 696 (49), `writer_from_env`. In the item list these two files show as their classes and functions; the whole files can go. Tests: test_namespace_adoption.py (136), test_namespace_assertion.py (520). Also edit: tests/customer-slug-pattern.test.ts:86, contracts/overlay-pairs.json:11,18, contracts/seat-config-callers.json:8781, bin/lib/seat_callers/sites.py:196, ruff.toml:115-116. SuppressedWakeWriter is imported by skills tests, which must change with it.
   - KEEP: audit_log.py (966; decommission.py:969, decommission_cli.py:139, and read as text by two TypeScript tests), all of evidence/ (bin/lib/evidence.py:45,51, decommission_archiver.py:51-52, decommission_backends.py:77), seat_config.py 331 and work_kinds.py 204 (copied/generated, used by the above), cost_telemetry/anthropic_pricing.json (plumbing/cost.py:22, runners budget.py:25, workers/cost-telemetry/src/pricing.ts:11, bin/lib/work_kind_fingerprints.py:66).
   - Once refusal.py and trust_ceiling_log.py go, no seat Python imports adapter/. Dockerfile:664 may then only be needed for the price list; not proven, check before narrowing it.
6. **Compatibility items.** A1 line numbers still match: workspace_broker/medchron_ledger.py:580, medchron_verbs.py:587,604, hermes-smd-tasks/**init**.py:159. A2 still matches: runners/tasks/tasks/litigation/verdicts.py:5,29,150,232. I confirmed positions only, not that their waiting period is over.

## Needs a decision, not a cleanup

All of these read as safeguards and have no production caller today. Wire them or drop them.

The audit ones: `immutability.py` (blocks edits to the audit log, mirrors rows) and `integrity.py` (compares the mirror) are described in docs/adr/0023 and docs/specs/operator/audit-log-immutability.md, but nothing on the seat uses them. In the delete list, `adapter/namespace_assertion.py` (stops cross-client storage access) and `safety_substrate/refusal.py` are the same sort of thing: unused, but named as protections, so say so in the PR.

limits.py is the important one: `check_before_first_paid` is the stop before a chronology's first paid stage. docs/handbook/incident-response.md:198 and medchron/allowance.py:19 describe it as running, but no production code calls it. A separate allowance hold exists (`seat_chron.py:195` op_chron_hold_allowance); I did not establish that it covers the same case.

- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:57 AuditLogImmutabilityError` (9, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:68 LegalHoldException` (19, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:133 is_mutation_against_audit_log` (15, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:166 MirroredAuditRow` (30, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:198 LogpushMirror` (11, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:211 NoopLogpushMirror` (12, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:230 D1Executor` (42, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:66 FindingKind` (4, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:87 IntegrityReport` (17, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:106 AuditRow` (67, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:253 check_audit_integrity` (77, test-only)
- `hermes-smd-overlay/shared/identifier_filter.py:654 ProvenanceRegister.add_name` (5, test-only)
- `hermes-smd-overlay/shared/identifier_filter.py:747 IdentifierResult.has_unverified` (3, test-only)
- `hermes-smd-overlay/shared/identifier_filter.py:754 IdentifierResult.annotations` (16, test-only)
- `hermes-smd-overlay/shared/identifier_filter.py:851 _self_check` (19, test-only)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:106 _strip_sql_comments` (5, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:113 _first_verb` (5, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:120 _touches_audit_log` (2, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:124 _is_multi_statement` (7, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/immutability.py:155 _Executor` (4, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:72 IntegrityFinding` (13, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:184 D1AuditLoader` (4, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:190 LogpushArchiveLoader` (4, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:201 _drain` (6, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:209 _parse_iso` (22, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:233 _normalize_ts` (9, zero refs)
- `hermes-smd-overlay/plugins/hermes-smd-audit/integrity.py:244 _within_lag_grace` (7, zero refs)
- `runners/tasks/tasks/limits.py:124 Limits.with_cap` (4, test-only)
- `runners/tasks/tasks/limits.py:133 Limits.month_label` (7, test-only)
- `runners/tasks/tasks/limits.py:142 Limits.check_before_first_paid` (45, test-only)
- `runners/tasks/tasks/limits.py:246 check_count` (12, zero refs)
- `safety_substrate/invariants/spec_dir_ownership.py:273 _self_check_fixtures` (39, test-only)

Hand-run scripts and their helpers that no runbook, handbook page, workflow or other code names. Whole files; someone who knows whether they are still run must say:

- `bin/goldens/host-matrix-coverage.py` (133 lines)
- `bin/goldens/ledger-aged-schemas.py` (221 lines)
- `bin/participant-fence-replay.py` (538 lines)
- `bin/retire-output-class-spec.py` (114 lines)
- `bin/voice-survey-corpus.py` (1081 lines)
- `connectors/smokeball/smokeball_connector/layout_take_back.py` (84 lines)
- `customers/pilot-smokeball/seed/delete_memo.py` (80 lines)
- `customers/pilot-smokeball/seed/seed_date_prep.py` (166 lines)
- `customers/pilot-smokeball/seed/seed_staging.py` (298 lines)
- `customers/pilot-smokeball/seed/seed_voice_letters.py` (859 lines)
- `customers/pilot-smokeball/seed/set_client_contact_email.py` (111 lines)
- `hermes-smd-overlay/spec_applier/library_purge.py` (111 lines)
- `runners/tasks/tasks/library_setup/filed_records.py` (112 lines)
- `runners/tasks/tasks/library_setup/form_stock.py` (225 lines)
- `runners/tasks/tasks/litigation_close.py` (78 lines)
- `runners/tasks/tasks/negotiation/take_back.py` (261 lines)
- `templates/drafting/corpus_measure.py` (229 lines)

Whole files with no production importer that should stay:

- `bin/gen-seat-layout.py` — generator of the checked-in seat layout (named in operator/contracts/seat-layout.yaml, templates/Dockerfile comments, run by tests/sprawl-analyze.test.ts)
- `bin/lib/function_size.py` — the function-size ratchet itself, run in CI by operator/bin/tests/test_function_size_ratchet.py
- `bin/lib/seat_layout_gen.py` — loaded by bin/gen-seat-layout.py
- `connectors/_sdk/operator_connector_sdk/conformance.py` — shared conformance test harness for connectors (test support by design)
- `document_deliverables/support/litigation_accept.py` — named in docs/plans/document-deliverables/map.md and ops-machine/workspaces.json: a hand/accept program
- `document_deliverables/support/usage_report.py` — named in ops-machine/workspaces.json
- `hermes-smd-overlay/shared/audit_chain.py` — declared copy (contracts/skill-shared-modules.yaml); drop only by editing that contract
- `hermes-smd-overlay/shared/layout_store.py` — declared source of a copied module (contracts/skill-shared-modules.yaml)
- `runners/tasks/tools/forms/build_catalog.py` — generator of the shipped forms catalog; its test checks the catalog against it

## Items by group

Paths are under operator/. Number in brackets is lines. "Name is common" means the word appears elsewhere and import resolution ties those uses to other definitions.

### overlay

#### Zero refs (8, 49 lines)

- `hermes-smd-overlay/shared/audit_failure_counter.py:181 root_dir` (3) — own file line 421 only (its **all** list)
- `hermes-smd-overlay/shared/config_snapshot.py:130 find_agent_env` (4) — own file line 413 only (its **all** list)
- `hermes-smd-overlay/shared/content_floor.py:46 ContentFloorCategory` (2) — own file line 278 only (its **all** list)
- `hermes-smd-overlay/shared/msgraph_client.py:184 has_body_content` (5) — own file line 727 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/pre_run_handoff.py:476 _parse_iso` (8) — name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/reminders.py:252 When.iso_day` (2) — name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/spec_manifest.py:187 entry_for_path` (23) — own file line 244 only (its **all** list)
- `hermes-smd-overlay/skills_applier/manifest.py:130 valid_skill_name` (2) — own file line 328 only (its **all** list)

#### Test-only refs (46, 528 lines)

- `hermes-smd-overlay/firm_inputs_applier/applier.py:162 sha8` (2) — reached only from tests, via named in bin/tests/test_agentmail_webhook_secret_probe.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/plugins/hermes-smd-audit/emit.py:227 ToolCallTimer` (34) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_audit_emit.py; own file line 1234 only (its **all** list)
- `hermes-smd-overlay/plugins/hermes-smd-initiation/help_state.py:311 read_sender` (35) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_help_state.py; own file line 500 only (its **all** list)
- `hermes-smd-overlay/plugins/hermes-smd-reply/relay_sent.py:122 audit_sent` (40) — reached only from tests, via the alias `_relay_audit_sent` (hermes-smd-reply/**init**.py:1506, remove that line too) in tests/test_relay_steps.py:466
- `hermes-smd-overlay/plugins/hermes-smd-trust/approval.py:145 maybe_capture_approval` (7) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_confirm_approval.py
- `hermes-smd-overlay/shared/capabilities.py:94 authors_work_kind` (2) — reached only from tests, via bin/tests/test_customer_yaml_block_conformance.py
- `hermes-smd-overlay/shared/casework_acts.py:221 CaseworkActs.set_writer` (2) — reached only from tests, via hermes-smd-overlay/tests/test_casework.py:50 _clean
- `hermes-smd-overlay/shared/casework_ledger.py:329 pending_decisions` (3) — reached only from tests, via bin/tests/test_skill_shared_generation.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/casework_ledger.py:334 needs_mention` (12) — reached only from tests, via bin/tests/test_skill_shared_generation.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/casework_ledger.py:348 is_kept_quiet` (5) — reached only from tests, via bin/tests/test_skill_shared_generation.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/consumes_conformance.py:156 Reconciliation` (8) — reached only from tests, via hermes-smd-overlay/shared/consumes_conformance.py:166 reconcile; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/consumes_conformance.py:166 reconcile` (11) — reached only from tests, via hermes-smd-overlay/tests/test_consumes_conformance.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/customer_config.py:676 CustomerConfig.external_send_as_staff_ceiling` (23) — reached only from tests, via hermes-smd-overlay/tests/test_send_as.py
- `hermes-smd-overlay/shared/d1_client.py:202 D1Client.binding_name` (4) — reached only from tests, via named in document_deliverables/tests/plumbing/test_ops.py; own file line 172 only (not a use of it); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/d1_client.py:279 D1Client.execute_many` (22) — reached only from tests, via hermes-smd-overlay/tests/test_d1_client.py
- `hermes-smd-overlay/shared/fabrication_markers.py:127 MarkerRegistry.contains_marker` (5) — reached only from tests, via hermes-smd-overlay/tests/test_outbound_gate.py
- `hermes-smd-overlay/shared/heartbeat.py:1634 read_audit_timestamps` (5) — reached only from tests, via hermes-smd-overlay/tests/test_heartbeat.py; own file line 2636 only (its **all** list)
- `hermes-smd-overlay/shared/identifier_filter.py:872 run` (7) — reached only from tests, via skills/statute-watch/tests/test_statute_watch_v2.py; own file line 905 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/identifier_filter.py:881 refusal_message` (14) — reached only from tests, via skills/statute-watch/tests/test_statute_watch_v2.py; own file line 904 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/inbound_message.py:378 has_normalizer` (3) — reached only from tests, via hermes-smd-overlay/tests/test_inbound_message.py; own file line 407 only (its **all** list)
- `hermes-smd-overlay/shared/layout_rules.py:519 compile_adjustments` (15) — reached only from tests, via runners/tasks/tests/test_drafting_firm_rules.py; own file line 553 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/matter_binding.py:267 MatterMembership.matters_for` (6) — reached only from tests, via hermes-smd-overlay/tests/test_matter_gate.py
- `hermes-smd-overlay/shared/matter_gate.py:155 MatterVerdict.is_mismatch` (3) — reached only from tests, via hermes-smd-overlay/tests/test_matter_number_extraction.py
- `hermes-smd-overlay/shared/mcp_tool_names.py:54 is_wire_mcp_name` (3) — reached only from tests, via hermes-smd-overlay/tests/test_mcp_tool_names.py; own file line 40 only (its **all** list)
- `hermes-smd-overlay/shared/pending_send.py:219 PendingSendRegister.mark_approved` (5) — reached only from tests, via hermes-smd-overlay/tests/test_send_outcome_unknown.py
- `hermes-smd-overlay/shared/pending_send.py:245 PendingSendRegister.has_approved_match` (9) — reached only from tests, via hermes-smd-overlay/tests/test_confirm_approval.py
- `hermes-smd-overlay/shared/provenance.py:494 last_resolution` (8) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_session_resolver.py; own file line 490 only (not a use of it)
- `hermes-smd-overlay/shared/provenance.py:912 drop` (5) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_session_resolver.py; own file line 963 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/read_volume.py:138 reset` (4) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_whole_email.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/recipient_classifier.py:106 UnclassifiedRecipientError` (8) — reached only from tests, via hermes-smd-overlay/tests/test_recipient_classifier.py
- `hermes-smd-overlay/shared/recipient_classifier.py:233 classify_recipient` (30) — reached only from tests, via hermes-smd-overlay/tests/test_recipient_classifier.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/recipient_classifier.py:265 classify_recipients` (23) — reached only from tests, via hermes-smd-overlay/tests/test_recipient_classifier.py
- `hermes-smd-overlay/shared/recipient_classifier.py:448 send_action_class` (22) — reached only from tests, via hermes-smd-overlay/tests/test_recipient_classifier.py
- `hermes-smd-overlay/shared/rewake_outcome.py:177 reset` (4) — reached only from tests, via hermes-smd-overlay/tests/test_rewake_replay_guard.py; name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/send_dispatch.py:139 available` (4) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_pause_stops_code_sends.py:35 sent; own file line 231 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/space.py:188 SpaceConfig.chat_for_space` (6) — reached only from tests, via hermes-smd-overlay/tests/test_space.py
- `hermes-smd-overlay/shared/space_delivery.py:112 subject_for` (3) — reached only from tests, via hermes-smd-overlay/tests/test_space_delivery_subject.py
- `hermes-smd-overlay/shared/staff_mailboxes.py:52 authored` (7) — reached only from tests, via hermes-smd-overlay/tests/test_msgraph_spool_message.py; own file line 29 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/turn_says.py:139 tier1_problem` (4) — reached only from tests, via hermes-smd-overlay/tests/test_stated_rules.py; own file line 494 only (its **all** list)
- `hermes-smd-overlay/shared/unknown_sends.py:95 held` (12) — reached only from tests, via on passed module hermes-smd-overlay/tests/test_send_outcome_unknown.py; own file line 132 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/shared/webhook_read_surface.py:290 missing_expected_tools` (5) — reached only from tests, via hermes-smd-overlay/tests/test_webhook_read_surface.py; own file line 358 only (its **all** list)
- `hermes-smd-overlay/shared/wording_rules_store.py:419 block` (14) — reached only from tests, via hermes-smd-overlay/tests/test_learned_items.py; own file line 493 only (its **all** list); name is common, other uses resolve to other definitions
- `hermes-smd-overlay/webhook_gate.py:755 _rpc_ok` (2) — reached only from tests, via hermes-smd-overlay/webhook_gate.py:921 _mcp_dispatch
- `hermes-smd-overlay/webhook_gate.py:759 _rpc_err` (2) — reached only from tests, via hermes-smd-overlay/webhook_gate.py:921 _mcp_dispatch
- `hermes-smd-overlay/webhook_gate.py:836 _mcp_tools_call` (48) — reached only from tests, via hermes-smd-overlay/webhook_gate.py:921 _mcp_dispatch
- `hermes-smd-overlay/webhook_gate.py:921 _mcp_dispatch` (32) — reached only from tests, via hermes-smd-overlay/tests/test_mcp_channel.py

#### Unused constants (70)

- `hermes-smd-overlay/config_applier/spec_verifier.py`: NEED_KINDS:86
- `hermes-smd-overlay/firm_inputs_applier/applier.py`: _LABEL:62, LANES_BY_NAME:139
- `hermes-smd-overlay/plugins/hermes-smd-escalation/__init__.py`: STRING:128
- `hermes-smd-overlay/plugins/hermes-smd-inbound/__init__.py`: _UNTRUSTED_DELIMITER:62
- `hermes-smd-overlay/plugins/hermes-smd-initiation/__init__.py`: _HELP_LINE_HEADER:660
- `hermes-smd-overlay/plugins/hermes-smd-initiation/help_state.py`: DB_PATH_ENV:111
- `hermes-smd-overlay/plugins/hermes-smd-peer-memory/schemas.py`: PEER_MEMORY_DDLS:116
- `hermes-smd-overlay/plugins/hermes-smd-reply/__init__.py`: _relay_audit_sent:1506
- `hermes-smd-overlay/plugins/hermes-smd-reply/binding.py`: _WAKE_TASK:64, _WAKE_TRIGGER:66
- `hermes-smd-overlay/plugins/hermes-smd-reply/relay.py`: AGENTMAIL_API_BASE:38, _SEND_TIMEOUT_S:39
- `hermes-smd-overlay/plugins/hermes-smd-webhook-router/daily_limit.py`: DB_ENV:55
- `hermes-smd-overlay/shared/advertising_gate.py`: DEFAULT_REGISTERS:68, REGISTERS_ENV:69
- `hermes-smd-overlay/shared/audit_contract.py`: JOIN_KEYS:129
- `hermes-smd-overlay/shared/format_check.py`: KNOWN_ASSERTIONS:43
- `hermes-smd-overlay/shared/gap_report.py`: NOT_COVERED:49
- `hermes-smd-overlay/shared/handed_cards.py`: TAKER_WORKSPACE:91
- `hermes-smd-overlay/shared/inbound.py`: _VERIFICATIONS:81, _SURFACES:75, VERIFICATION_VERIFIED:78
- `hermes-smd-overlay/shared/inbound_message.py`: ACCEPTED_PROVIDERS:39
- `hermes-smd-overlay/shared/mcp_tool_names.py`: MCP_WIRE_PREFIX:42
- `hermes-smd-overlay/shared/msgraph_broker.py`: SEND_AS_STATUSES:385
- `hermes-smd-overlay/shared/output_checklist.py`: SURFACES:107, PROFILES:124
- `hermes-smd-overlay/shared/own_state_writes.py`: ACTS_FOR_THE_FIRM:54
- `hermes-smd-overlay/shared/policy_profile.py`: LEVER_ENV:154
- `hermes-smd-overlay/shared/recipient_classifier.py`: ACTION_CLASS_EXTERNAL_SEND_INTERNAL:96, ACTION_CLASS_EXTERNAL_SEND:97, ACTION_CLASS_EXTERNAL_SEND_CLIENT:102, ACTION_CLASS_EXTERNAL_SEND_VENDOR:103, _RESTRICTIVENESS:141
- `hermes-smd-overlay/shared/review_answered.py`: CODES:46
- `hermes-smd-overlay/shared/rule_confirm.py`: OPS_REQUEST_KIND:44
- `hermes-smd-overlay/shared/sealed_reader.py`: ANTHROPIC_HOST:83
- `hermes-smd-overlay/shared/seat_layout.py`: ATTACHMENT_SPOOL:13, AUDIT_RUN:15, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_ROOT:32, HERMES_SHA:33, INSTALLS:35, KINDS_RUN:36, PROFILES:43, SELFTEST_STATE:46, SMOKEBALL_BUNDLE:49, SMOKEBALL_PYTHON:51, PATHS:66
- `hermes-smd-overlay/shared/sender_enrollment.py`: WELCOME_SUBJECT:92, CHAMPION_WELCOME_SUBJECT:93, DEMO_WELCOME_SUBJECT:94
- `hermes-smd-overlay/shared/smd_owed.py`: KIND_NOT_RECORDED:31
- `hermes-smd-overlay/shared/wording_rules_store.py`: CHAT_KINDS:120, TASK_KINDS:124, BLOCK_HEADING:203
- `hermes-smd-overlay/skills_applier/applier.py`: _CHUNK:81
- `hermes-smd-overlay/webhook_gate.py`: _JSON_RPC_PARSE_ERROR:695, _JSON_RPC_INVALID_REQUEST:696, MCP_PROTOCOL_VERSION:682, MCP_SERVER_INFO:683, _JSON_RPC_METHOD_NOT_FOUND:697, _JSON_RPC_INVALID_PARAMS:698, _JSON_RPC_INTERNAL_ERROR:699, _MCP_TOOLS:710, _MCP_TOOL_NAMES:739

#### Looks dead, KEEP

- `hermes-smd-overlay/shared/casework_ledger.py:169 serialize_event` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:364 _short_str` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:370 _validate_step` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:392 _check_complete` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:408 _validate_payload` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:449 _check_kind_shape` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:474 _validate_decided_by` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:487 _validate_identity` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:510 _witnessed` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:519 _check_raise` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:535 _check_answer` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:572 _check_call` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:589 _check_outcome` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:604 _check_followup` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:616 validate_append` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:653 _now_iso` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:658 _ulid` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:667 stamp_event` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/casework_ledger.py:677 append_line` — copied file; the same code is used in workspace_broker/casework_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:127 _now_iso` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:323 serialize_event` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:538 _validate_acked_by` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:577 _validate_determination` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:611 _refuse_foreign_ack_token` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:628 validate_append` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:759 _ulid` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:769 stamp_event` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/escalation_ledger.py:779 append_line` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `hermes-smd-overlay/shared/library_ledger.py:286 LedgerRead` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/ledger.py
- `hermes-smd-overlay/shared/library_ledger.py:300 slot_name` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/ledger.py
- `hermes-smd-overlay/shared/library_ledger.py:664 _unusable` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/ledger.py
- `hermes-smd-overlay/shared/library_ledger.py:668 _manifest_entry` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/ledger.py
- `hermes-smd-overlay/shared/library_ledger.py:687 read_installed` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/ledger.py
- `hermes-smd-overlay/shared/model_call.py:151 parse_json_object` — copied file; the same code is used in workspace_broker/model_call.py
- `hermes-smd-overlay/shared/model_call.py:193 load_credential` — copied file; the same code is used in workspace_broker/model_call.py
- `hermes-smd-overlay/shared/work_kinds.py:184 current_action` — copied file; the same code is used in adapter/work_kinds.py
- `hermes-smd-overlay/shared/work_kinds.py:195 both_actions` — copied file; the same code is used in adapter/work_kinds.py

### workspace_broker

#### Zero refs (9, 56 lines)

- `workspace_broker/act_event_set.py:170 require_exposure` (12) — own file line 209 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/act_event_set.py:184 payload_digest` (2) — own file line 207 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/establishment_ops.py:413 _close_view` (15) — name found nowhere else in the repo
- `workspace_broker/handed_mail.py:222 by_conversation` (6) — own file line 230 only (its **all** list)
- `workspace_broker/mailbox_keeper_classify.py:248 _empty` (2) — name is common, other uses resolve to other definitions
- `workspace_broker/mailbox_keeper_digest.py:53 local_day` (2) — own file line 149 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/mailbox_keeper_store.py:173 iter_lines` (12) — own file line 195 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/msgraph_attachments.py:145 carries_attachments` (3) — own file line 163 only (its **all** list)
- `workspace_broker/recipient_policy.py:328 _scope` (2) — name is common, other uses resolve to other definitions

#### Test-only refs (17, 121 lines)

- `workspace_broker/attachment_intake.py:192 write_spooled` (25) — reached only from tests, via workspace_broker/tests/test_msgraph_reply_files.py; own file line 256 only (its **all** list)
- `workspace_broker/bound_replies.py:66 claimed` (11) — reached only from tests, via workspace_broker/tests/test_reply_once_medchron.py; own file line 42 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/casework_ledger.py:329 pending_decisions` (3) — reached only from tests, via workspace_broker/tests/test_casework_ledger.py; name is common, other uses resolve to other definitions
- `workspace_broker/casework_ledger.py:334 needs_mention` (12) — reached only from tests, via workspace_broker/tests/test_casework_ledger.py; name is common, other uses resolve to other definitions
- `workspace_broker/casework_ledger.py:348 is_kept_quiet` (5) — reached only from tests, via workspace_broker/tests/test_casework_ledger.py; name is common, other uses resolve to other definitions
- `workspace_broker/delivered_record.py:59 attorney_of` (3) — reached only from tests, via workspace_broker/tests/test_knowledge_kept_examples.py; own file line 170 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/fixed_wording.py:248 delivered_templates` (13) — reached only from tests, via workspace_broker/tests/test_held_wording_parity.py; own file line 364 only (its **all** list)
- `workspace_broker/handed.py:310 admitted` (3) — reached only from tests, via workspace_broker/tests/test_handed.py; own file line 559 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/handed_return.py:554 HandedLedger.unmark_replied` (10) — reached only from tests, via workspace_broker/tests/test_reply_known_to_have_gone.py; name is common, other uses resolve to other definitions
- `workspace_broker/hold_class.py:164 wake_line` (3) — reached only from tests, via workspace_broker/tests/test_litigation_list_allowance.py; own file line 184 only (its **all** list); name is common, other uses resolve to other definitions
- `workspace_broker/library_setup_ledger.py:304 DraftingOrSetup.unmark_replied` (2) — reached only from tests, via workspace_broker/tests/test_reply_known_to_have_gone.py; name is common, other uses resolve to other definitions
- `workspace_broker/litigation_intake.py:196 _resolve` (3) — reached only from tests, via on passed module workspace_broker/tests/test_seat_layout_golden.py; name is common, other uses resolve to other definitions
- `workspace_broker/litigation_intake.py:211 resolve_attorneys` (5) — reached only from tests, via workspace_broker/tests/test_litigation_intake.py; own file line 239 only (its **all** list)
- `workspace_broker/litigation_intake.py:218 resolve_paralegals` (3) — reached only from tests, via workspace_broker/tests/test_litigation_intake.py; own file line 240 only (its **all** list)
- `workspace_broker/medchron_ledger.py:902 now_utc` (2) — reached only from tests, via named in hermes-smd-overlay/tests/test_scheduler_check.py; name is common, other uses resolve to other definitions
- `workspace_broker/negotiation_ledger.py:533 NegotiationLedger.unmark_replied` (11) — reached only from tests, via workspace_broker/tests/test_reply_known_to_have_gone.py; name is common, other uses resolve to other definitions
- `workspace_broker/work_kind_ledger.py:280 ReplyOnce.unmark_replied` (7) — reached only from tests, via workspace_broker/tests/test_reply_known_to_have_gone.py; name is common, other uses resolve to other definitions

#### Unused constants (81)

- `workspace_broker/delivery_proof.py`: VERBS:96
- `workspace_broker/demand_ledger.py`: RETIRED_AUDIT_TYPES:90
- `workspace_broker/dispatch_read.py`: VERB:21
- `workspace_broker/drafting_usage_verbs.py`: VERBS:32
- `workspace_broker/drafting_verbs.py`: REFUSAL_FIRM_CODES:136, REFUSAL_CODES:169
- `workspace_broker/enrollment_verbs.py`: VERBS:36
- `workspace_broker/establishment_constants.py`: RULE_DECLINED_ACTION_TYPE:29, RULE_CLOSED_BY_SMD_ACTION_TYPE:61, PROPOSAL_KINDS:201
- `workspace_broker/firm_answer.py`: VERBS:76
- `workspace_broker/fixed_wording.py`: HeldWordingRefused:162
- `workspace_broker/handed.py`: OPTIONS:197, VERBS:222
- `workspace_broker/handed_correct.py`: VERBS:25
- `workspace_broker/handed_return.py`: VERBS:78
- `workspace_broker/handed_settle.py`: VERBS:80
- `workspace_broker/help_signals.py`: VERB:36, WORK_KINDS:69
- `workspace_broker/hold_class.py`: CLASSES:50, FIRM_QUESTION:67
- `workspace_broker/library_setup_wording.py`: ACTIVITY:177
- `workspace_broker/litigation_intake.py`: FIRM_FILE:32
- `workspace_broker/litigation_ledger.py`: UNFINISHED:195
- `workspace_broker/litigation_report.py`: REPORTS:23
- `workspace_broker/mailbox_keeper_verbs.py`: VERBS:56, LANE:58, STATE_DIR_ENV:60
- `workspace_broker/medchron_coverage.py`: RECOMPUTE_OUTCOMES:208
- `workspace_broker/medchron_identity.py`: BACKFILL_OUTCOMES:158
- `workspace_broker/medchron_ledger.py`: OVERAGE_PROCEED:108
- `workspace_broker/medchron_progress.py`: ACTIVE:43
- `workspace_broker/msgraph_drafts.py`: VERB:31
- `workspace_broker/note_send.py`: VERBS:68
- `workspace_broker/note_verbs.py`: _TASK_ID:119
- `workspace_broker/participant_fence.py`: FENCES:98
- `workspace_broker/preference_purge.py`: VERBS:53
- `workspace_broker/reply_binding.py`: CODE_ONLY_KINDS:112, VERBS:767
- `workspace_broker/rule_record_verbs.py`: VERB_RECORD:102, VERB_PROBE:103, VERBS:104
- `workspace_broker/rule_retire_verbs.py`: VERB_RETIRE:82, VERB_PROBE:83, VERBS:84
- `workspace_broker/seat_layout.py`: ATTACHMENT_SPOOL:13, AUDIT_RUN:15, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_ROOT:32, HERMES_SHA:33, INSTALLS:35, KINDS_RUN:36, PROFILES:43, SELFTEST_STATE:46, SMOKEBALL_BUNDLE:49, SMOKEBALL_PYTHON:51, PATHS:66
- `workspace_broker/send_as_acts.py`: VERBS:706
- `workspace_broker/smd_owed.py`: VERBS:232, HANDLERS:697
- `workspace_broker/task_notes.py`: VERBS:44
- `workspace_broker/thread_recent.py`: VERBS:75
- `workspace_broker/transmit_verbs.py`: VERBS:34
- `workspace_broker/work_kinds.py`: KIND_TASK_KIND:34, QUEUED_KINDS:45, KIND_QUEUE_DIR:54, KIND_TASKS_DIR:63, KIND_CHILD_PID:72, WAKE_WORD_TASK_KIND:81, KIND_WAITS_FOR:91, SCHEDULED_TASK_KINDS:114, AUDIT_PREFIX_KIND:139, FIRM_INPUT_KINDS:148, FIRM_INPUT_FILE_KINDS:156, FIRM_INPUT_DIR_KINDS:159, KIND_FIRM_MODULE:166, BROKER_FIRM_COPY_KINDS:174, FIRM_INPUT_EXTRAS:177

#### Looks dead, KEEP

- `workspace_broker/escalation_ledger.py:291 make_event` — copied file; the same code is used in skills/client-verification-tracker/escalation_ledger.py
- `workspace_broker/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py

### runners/tasks

#### Zero refs (139, 2,320 lines)

- `runners/tasks/tasks/demand/facts.py:129 blocking_errors` (7) — name found nowhere else in the repo
- `runners/tasks/tasks/demand/firm_text.py:1 WHOLE FILE` (80) — name found nowhere else in the repo
- `runners/tasks/tasks/demand/gapaudit.py:119 GapAuditError` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:264 _scope` (16) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:81 front_keys` (2) — called only by dead code at runners/tasks/tasks/demand/house.py:433
- `runners/tasks/tasks/demand/house.py:247 parse` (16) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:265 table_kind` (11) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:278 out_name` (3) — called only by dead code at runners/tasks/tasks/demand/house.py:438
- `runners/tasks/tasks/demand/house.py:283 _underline_after_tab` (10) — called only by dead code at runners/tasks/tasks/demand/house.py:297
- `runners/tasks/tasks/demand/house.py:295 _re_block` (10) — called only by dead code at runners/tasks/tasks/demand/house.py:317
- `runners/tasks/tasks/demand/house.py:307 _header` (15) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:324 _Body` (88) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:414 render` (28) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:123 fold_dashes` (4) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:363
- `runners/tasks/tasks/demand/house_boxed.py:135 set_runs` (32) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:169 _flush_left` (11) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:231
- `runners/tasks/tasks/demand/house_boxed.py:182 table_kind` (9) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:194 _parse_date` (8) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:213 long_date` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:218 BoxedWriter` (93) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:327
- `runners/tasks/tasks/demand/house_boxed.py:321 _fill` (4) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:327 _header` (28) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:357 _Body` (105) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:464 _count_exhibits` (11) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:424
- `runners/tasks/tasks/demand/house_boxed.py:477 place_figure` (6) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:515
- `runners/tasks/tasks/demand/house_boxed.py:485 figure_text` (7) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:482
- `runners/tasks/tasks/demand/house_boxed.py:494 render` (42) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:132 table_kind` (20) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:154 _flags` (6) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:162 _force` (11) — called only by dead code at runners/tasks/tasks/demand/house_boxed.py:233
- `runners/tasks/tasks/demand/house_numbered.py:175 NumberedWriter` (86) — called only by dead code at runners/tasks/tasks/demand/house_numbered.py:263
- `runners/tasks/tasks/demand/house_numbered.py:263 _header` (13) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:278 _Body` (108) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:388 render` (23) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:90 premise_scan` (10) — called only by dead code at runners/tasks/tasks/demand/preflight.py:223
- `runners/tasks/tasks/demand/preflight.py:103 _tokens` (3) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:108 _head` (8) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:118 reconcile` (22) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:184 wall_printed_emails` (25) — called only by dead code at runners/tasks/tasks/demand/preflight.py:219
- `runners/tasks/tasks/demand/preflight.py:211 run` (23) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/terms.py:38 FigureUnclear` (2) — own file line 158 only (its **all** list); called only by dead code at runners/tasks/tasks/demand/terms.py:59
- `runners/tasks/tasks/demand/terms.py:42 _cents` (14) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/terms.py:58 demand_figure` (13) — own file line 158 only (its **all** list); called only by dead code at runners/tasks/tasks/demand/house_boxed.py:510
- `runners/tasks/tasks/demand/terms.py:73 money` (4) — own file line 158 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/terms.py:104 _under_thousand` (10) — called only by dead code at runners/tasks/tasks/demand/terms.py:127
- `runners/tasks/tasks/demand/terms.py:116 words` (14) — own file line 158 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/attorneys.py:92 text` (7) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:134 _planned_sets` (18) — called only by dead code at runners/tasks/tasks/drafting/caption.py:169
- `runners/tasks/tasks/drafting/caption.py:154 _paper_of` (10) — called only by dead code at runners/tasks/tasks/drafting/caption.py:167
- `runners/tasks/tasks/drafting/caption.py:166 _served_sources` (15) — called only by dead code at runners/tasks/tasks/drafting/caption.py:189
- `runners/tasks/tasks/drafting/caption.py:183 served_documents` (22) — found only in comments or docs
- `runners/tasks/tasks/drafting/evidence/shapes.py:206 Token` (17) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/evidence/shapes.py:225 Span` (21) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/evidence/shapes.py:248 Finding` (16) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exemplars.py:90 note` (8) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:418 _record` (14) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:434 at_gate` (17) — own file line 453 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/policy.py:198 authored` (5) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/outcome.py:190 DraftingError` (2) — name found nowhere else in the repo
- `runners/tasks/tasks/drafting/paper/target.py:103 label_match` (3) — own file line 597 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:370 has_slot` (3) — own file line 594 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:530 region_asked` (3) — own file line 604 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:535 _fold` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:539 restated` (5) — own file line 605 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:546 notes_blocks` (15) — own file line 600 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:563 restated_as_served` (13) — own file line 606 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/vocab.py:1 WHOLE FILE` (233) — name found nowhere else in the repo
- `runners/tasks/tasks/drafting/paper_profiles.py:51 for_sets` (9) — own file line 68 only (its **all** list)
- `runners/tasks/tasks/drafting/paper_profiles.py:62 path_for` (4) — own file line 68 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/response_scope.py:546 unit_pack` (4) — found only in comments or docs
- `runners/tasks/tasks/drafting/revise/layout.py:164 anchors` (16) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:117 notes_md` (16) — name found nowhere else in the repo
- `runners/tasks/tasks/drafting/rulebook/book.py:124 _clean_map` (6) — called only by dead code at runners/tasks/tasks/drafting/rulebook/book.py:133
- `runners/tasks/tasks/drafting/rulebook/book.py:132 _clean` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:136 tokens` (3) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:155 form` (15) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:172 Token` (11) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:185 Said` (52) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:239 _part_tokens` (11) — called only by dead code at runners/tasks/tasks/drafting/rulebook/book.py:194
- `runners/tasks/tasks/drafting/rulebook/types.py:21 Instruction` (15) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:38 Applied` (7) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:47 Left` (8) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:57 Finding` (9) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:117 Clause` (30) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:149 Cell` (14) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:165 Part` (12) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served.py:124 form_drafted_by` (4) — called only by dead code at runners/tasks/tasks/drafting/served.py:132
- `runners/tasks/tasks/drafting/served.py:130 found_drafted_by` (3) — called only by dead code at runners/tasks/tasks/drafting/served_formset.py:39
- `runners/tasks/tasks/drafting/served_papers.py:113 _kind` (7) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_papers.py:127 draft_of` (7) — called only by dead code at runners/tasks/tasks/drafting/served_fold.py:138
- `runners/tasks/tasks/drafting/served_papers.py:159 form_signature` (5) — called only by dead code at runners/tasks/tasks/drafting/served_fold.py:83
- `runners/tasks/tasks/drafting/served_slice.py:77 running_lines` (12) — called only by dead code at runners/tasks/tasks/drafting/served_slice.py:144
- `runners/tasks/tasks/drafting/served_slice.py:91 _heads_a_run` (4) — called only by dead code at runners/tasks/tasks/drafting/served_slice.py:100
- `runners/tasks/tasks/drafting/served_slice.py:97 _clean` (5) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_slice.py:104 _bare_start` (22) — called only by dead code at runners/tasks/tasks/drafting/served_slice.py:159
- `runners/tasks/tasks/drafting/served_slice.py:132 _whole_run` (5) — called only by dead code at runners/tasks/tasks/drafting/served_slice.py:124
- `runners/tasks/tasks/drafting/served_slice.py:139 _body` (7) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_slice.py:148 slice_requests` (21) — called only by dead code at runners/tasks/tasks/drafting/served_fold.py:26
- `runners/tasks/tasks/filing.py:593 file_into_folder` (28) — own file line 724 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:224 refreeze` (20) — own file line 384 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:246 demand_kind` (3) — own file line 382 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:251 freeze_or_hold` (13) — own file line 383 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:306 stated` (6) — own file line 381 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:332 attach` (5) — own file line 370 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:344 hold_reason` (3) — own file line 385 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/library_setup/frame_facts.py:245 is_case_fact` (3) — own file line 256 only (its **all** list)
- `runners/tasks/tasks/litigation/deadlines/book.py:220 summary` (15) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/inventory.py:56 staff_roster` (4) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/manifest.py:81 load_baseline` (3) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/manifest.py:168 is_candidate` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/manifest.py:252 candidates` (3) — own file line 319 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/matter/pdf.py:445 page_text` (8) — own file line 460 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:192 record_decision` (24) — called only by dead code at runners/tasks/tasks/medchron/gates/foreign_identity.py:257
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:227 tests_of` (9) — called only by dead code at runners/tasks/tasks/medchron/gates/foreign_identity.py:248
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:245 withhold_by_rule` (17) — found only in comments or docs
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:264 rule_tests` (14) — called only by dead code at runners/tasks/tasks/medchron/gates/foreign_identity.py:300
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:286 clear_by_rule` (29) — called only by dead code at runners/tasks/tasks/medchron/gates/foreign_identity.py:248
- `runners/tasks/tasks/medchron/icd_tables.py:29 TablesMissing` (2) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:69
- `runners/tasks/tasks/medchron/icd_tables.py:33 icd_dir` (3) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:66
- `runners/tasks/tasks/medchron/icd_tables.py:38 strip_dots` (2) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:81
- `runners/tasks/tasks/medchron/icd_tables.py:42 _load_icd10` (11) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:77
- `runners/tasks/tasks/medchron/icd_tables.py:55 _load_icd9` (8) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:77
- `runners/tasks/tasks/medchron/icd_tables.py:65 load` (13) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/icd_tables.py:80 describe` (11) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/icd_tables.py:108 _named_in` (8) — called only by dead code at runners/tasks/tasks/medchron/icd_tables.py:133
- `runners/tasks/tasks/medchron/icd_tables.py:118 resolve` (22) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/review.py:232 notes_section` (13) — own file line 314 only (its **all** list)
- `runners/tasks/tasks/proof/review.py:290 stage_cents` (4) — own file line 319 only (its **all** list)
- `runners/tasks/tasks/proof_mode.py:36 upload_stop` (8) — own file line 46 only (its **all** list)
- `runners/tasks/tasks/run_record.py:120 note_counts` (15) — own file line 213 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/run_record.py:137 counts` (8) — own file line 209 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/icd_fetch.py:89 run` (12) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:39 AskFailed` (8) — called only by dead code at runners/tasks/tasks/stages/saved_answers.py:49
- `runners/tasks/tasks/stages/saved_answers.py:49 Refused` (2) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:61 request_hash` (3) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:83 _save` (5) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:90 _read` (6) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:98 saved` (10) — name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/saved_answers.py:110 ask` (77) — name is common, other uses resolve to other definitions

#### Test-only refs (498, 10,640 lines)

- `runners/tasks/tasks/arrivals.py:308 arrivals` (19) — reached only from tests, via EMBEDDED runners/tasks/tests/test_negotiation_cross_version.py; own file line 275 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/attorneys/seat.py:1 WHOLE FILE` (35) — reached only from tests, via FILE tests/sprawl-concepts.test.ts
- `runners/tasks/tasks/budget.py:229 pages_read` (14) — reached only from tests, via runners/tasks/tests/test_runner_core_imports_no_work_kind.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/budget.py:245 scanned_pages` (18) — reached only from tests, via runners/tasks/tests/test_runner_core_imports_no_work_kind.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/facts.py:138 matter_number` (13) — reached only from tests, via on passed module document_deliverables/support/tests/test_prepare_matter.py; own file line 97 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:101 _firm` (5) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:108 firm_words` (9) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:123 output_max` (2) — reached only from tests, via DOTTED runners/tasks/tests/test_model_fact_goldens.py
- `runners/tasks/tasks/demand/gapaudit.py:127 Doc` (4) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:133 documents` (17) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:152 batches` (17) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:171 halves` (6) — reached only from tests, via named in bin/tests/test_ci_coverage_conformance.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:182 rows` (14) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:198 complete` (2) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:202 _key` (2) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:206 merge` (10) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/gapaudit.py:218 _sec_key` (3) — reached only from tests, via runners/tasks/tasks/demand/gapaudit.py:223 render
- `runners/tasks/tasks/demand/gapaudit.py:223 render` (39) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:85 RenderError` (2) — reached only from tests, via runners/tasks/tasks/demand/house.py:199 HouseWriter.table; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:89 _qn` (4) — reached only from tests, via runners/tasks/tasks/demand/house.py:224 HouseWriter.banner
- `runners/tasks/tasks/demand/house.py:95 _first_rpr` (4) — reached only from tests, via runners/tasks/tasks/demand/house.py:119 set_runs
- `runners/tasks/tasks/demand/house.py:101 _run` (16) — reached only from tests, via runners/tasks/tasks/demand/house.py:119 set_runs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:119 set_runs` (19) — reached only from tests, via runners/tasks/tasks/demand/house.py:193 HouseWriter._cell; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:140 _keep_next` (7) — reached only from tests, via runners/tasks/tasks/demand/house.py:199 HouseWriter.table
- `runners/tasks/tasks/demand/house.py:149 _text` (2) — reached only from tests, via runners/tasks/tasks/demand/house.py:154 HouseWriter.**init**; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house.py:153 HouseWriter` (83) — reached only from tests, via runners/tasks/tests/test_demand_library_stock.py
- `runners/tasks/tasks/demand/house.py:238 strip_custom_properties` (6) — reached only from tests, via runners/tasks/tasks/demand/house.py:230 HouseWriter.save
- `runners/tasks/tasks/demand/house_boxed.py:204 deadline` (7) — reached only from tests, via named in bin/tests/test_decommission.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_boxed.py:313 banner_lines` (6) — reached only from tests, via named in runners/tasks/tests/demand_numbered_testkit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/house_numbered.py:121 roman` (9) — reached only from tests, via named in connectors/smokeball/tests/test_render_house_style.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:45 _pdf_pages` (2) — reached only from tests, via runners/tasks/tasks/demand/preflight.py:52 extract_one; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/preflight.py:52 extract_one` (35) — reached only from tests, via runners/tasks/tests/reader_lanes.py:154 demand
- `runners/tasks/tasks/demand/preflight.py:149 estimate` (27) — reached only from tests, via EMBEDDED runners/tasks/tests/test_text_rule_goldens.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/pull.py:43 PullError` (2) — reached only from tests, via runners/tasks/tests/test_pull_retries_a_rate_limit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/pull.py:48 folder_paths` (2) — reached only from tests, via runners/tasks/tasks/demand/pull.py:221 run; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/pull.py:52 select` (19) — reached only from tests, via on passed module runners/tasks/tests/test_pull_retries_a_rate_limit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/pull.py:94 printed_email_wall` (4) — reached only from tests, via on passed module document_deliverables/support/prepare_layout.py:242 page_walled; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/pull.py:135 _email_text` (10) — reached only from tests, via runners/tasks/tasks/demand/pull.py:176 split_emails
- `runners/tasks/tasks/demand/pull.py:147 _attachment_rows` (27) — reached only from tests, via runners/tasks/tasks/demand/pull.py:176 split_emails
- `runners/tasks/tasks/demand/pull.py:176 split_emails` (43) — reached only from tests, via runners/tasks/tasks/demand/pull.py:221 run
- `runners/tasks/tasks/demand/pull.py:221 run` (49) — reached only from tests, via on passed module runners/tasks/tests/test_pull_retries_a_rate_limit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/demand/repeats.py:1 WHOLE FILE` (178) — reached only from tests, via STEM-STRING runners/tasks/tasks/demand/repeats.py:113 save
- `runners/tasks/tasks/demand/transcribe.py:1 WHOLE FILE` (292) — reached only from tests, via runners/tasks/tests/test_transcribe_handwriting_field.py
- `runners/tasks/tasks/drafting/attorneys.py:82 pick` (8) — reached only from tests, via runners/tasks/tests/test_drafting_attorneys.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:76 _norm` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:321 _email; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:80 _dated` (8) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:114 source_documents; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:90 _kind` (16) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:114 source_documents; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:108 source_document` (4) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:114 source_documents` (18) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:108 source_document
- `runners/tasks/tasks/drafting/caption.py:207 _court` (4) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:307 _court_fields
- `runners/tasks/tasks/drafting/caption.py:213 _county` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:307 _court_fields
- `runners/tasks/tasks/drafting/caption.py:217 _within` (3) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:307 _court_fields; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:222 RecordUnreadable` (2) — reached only from tests, via runners/tasks/tests/test_drafting_units.py
- `runners/tasks/tasks/drafting/caption.py:257 compare` (31) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:290 _case_number` (15) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:257 compare
- `runners/tasks/tasks/drafting/caption.py:307 _court_fields` (12) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:257 compare
- `runners/tasks/tasks/drafting/caption.py:321 _email` (9) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:257 compare; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:332 _names` (22) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:257 compare; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:356 _one` (6) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:379 record_from_client; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:364 case_item` (13) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:379 record_from_client; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:379 record_from_client` (37) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:418 read_record
- `runners/tasks/tasks/drafting/caption.py:418 read_record` (11) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption.py:431 block` (20) — reached only from tests, via EMBEDDED hermes-smd-overlay/tests/test_firm_question.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption_rules.py:35 same_name` (3) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:332 _names; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption_rules.py:40 close` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:332 _names; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption_rules.py:44 levenshtein` (8) — reached only from tests, via runners/tasks/tasks/drafting/caption_rules.py:54 misspelled_words; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption_rules.py:54 misspelled_words` (15) — reached only from tests, via runners/tasks/tasks/drafting/caption_rules.py:71 is_misspelling
- `runners/tasks/tasks/drafting/caption_rules.py:71 is_misspelling` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:332 _names
- `runners/tasks/tasks/drafting/caption_rules.py:75 _flat` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption_rules.py:79 dropped_zeros; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/caption_rules.py:79 dropped_zeros` (13) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:290 _case_number
- `runners/tasks/tasks/drafting/caption_rules.py:94 fillable` (2) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:290 _case_number; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/citations.py:133 policy_for` (3) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py
- `runners/tasks/tasks/drafting/citations.py:245 apply` (20) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/citations.py:267 for_class` (7) — reached only from tests, via on passed module runners/tasks/tasks/drafting/layout_rehearse.py:70 rehearse; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/counts.py:111 Facts` (18) — reached only from tests, via runners/tasks/tasks/drafting/counts.py:131 facts; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/counts.py:131 facts` (18) — reached only from tests, via EMBEDDED runners/tasks/tasks/drafting/evidence/prompts.py:52 MARKUP_BLOCK; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/counts.py:164 sizes_note` (31) — reached only from tests, via runners/tasks/tasks/drafting/render.py:623 attach
- `runners/tasks/tasks/drafting/counts.py:276 target_line` (16) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py
- `runners/tasks/tasks/drafting/counts.py:294 instruction` (8) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/counts.py:304 after_compose` (22) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py
- `runners/tasks/tasks/drafting/counts.py:328 at_gate` (27) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/endings.py:173 ending` (2) — reached only from tests, via runners/tasks/tests/test_drafting_uncoded_rule_stop.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/endings.py:194 problems` (12) — reached only from tests, via runners/tasks/tests/test_drafting_uncoded_rule_stop.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/evidence/shapes.py:188 Ledger.to_jsonl` (2) — reached only from tests, via runners/tasks/tests/test_drafting_evidence_verify.py
- `runners/tasks/tasks/drafting/evidence/shapes.py:191 Ledger.from_jsonl` (3) — reached only from tests, via runners/tasks/tests/test_drafting_evidence_verify.py
- `runners/tasks/tasks/drafting/evidence_config.py:52 Settings` (11) — reached only from tests, via runners/tasks/tasks/drafting/evidence_config.py:115 settings; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/evidence_config.py:115 settings` (15) — reached only from tests, via runners/tasks/tasks/drafting/evidence_cost.py:125 project; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/evidence_cost.py:1 WHOLE FILE` (251) — reached only from tests, via runners/tasks/tests/test_model_fact_goldens.py
- `runners/tasks/tasks/drafting/exemplar_gate.py:51 refused` (11) — reached only from tests, via runners/tasks/tasks/drafting/library_pick.py:186 _no_file; own file line 123 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exemplar_gate.py:64 require` (13) — reached only from tests, via runners/tasks/tests/test_drafting_exemplar_gate_rules.py; own file line 125 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exemplars.py:45 _type_of` (2) — reached only from tests, via runners/tasks/tasks/drafting/exemplars.py:83 pick
- `runners/tasks/tasks/drafting/exemplars.py:83 pick` (5) — reached only from tests, via runners/tasks/tasks/drafting/firm.py:468 DraftingFirm.exemplar_paths; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exhibit_plan.py:92 Table.by_letter` (2) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:389 delivery
- `runners/tasks/tasks/drafting/exhibit_plan.py:175 index_alone` (7) — reached only from tests, via named in runners/tasks/tests/test_drafting_standalone_index.py; own file line 61 only (its **all** list)
- `runners/tasks/tasks/drafting/exhibit_reads.py:1 WHOLE FILE` (345) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py
- `runners/tasks/tasks/drafting/exhibit_stage.py:1 WHOLE FILE` (458) — reached only from tests, via runners/tasks/tests/test_drafting_exhibits_task.py
- `runners/tasks/tasks/drafting/exhibits.py:266 _ink` (6) — reached only from tests, via runners/tasks/tests/test_drafting_exhibits_scale.py
- `runners/tasks/tasks/drafting/exhibits.py:368 cannot_read` (18) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:327 stage; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exhibits.py:520 certain` (13) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:251 _lost; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exhibits.py:686 enabled` (4) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:82 on; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/exhibits.py:692 run` (10) — reached only from tests, via on passed module runners/tasks/tests/test_drafting_exhibits_stage.py; own file line 771 only (not a use of it); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/extend.py:1 WHOLE FILE` (64) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py
- `runners/tasks/tasks/drafting/firm.py:468 DraftingFirm.exemplar_paths` (4) — reached only from tests, via runners/tasks/tests/test_drafting_exemplars_by_set_type.py
- `runners/tasks/tasks/drafting/firm_frame.py:190 Frame` (7) — reached only from tests, via runners/tasks/tests/test_firm_frame.py; own file line 453 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:199 _role_of` (4) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:216 frame_roles
- `runners/tasks/tasks/drafting/firm_frame.py:205 _cased` (4) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:233 swap_roles
- `runners/tasks/tasks/drafting/firm_frame.py:211 named_roles` (3) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:233 swap_roles
- `runners/tasks/tasks/drafting/firm_frame.py:216 frame_roles` (15) — reached only from tests, via runners/tasks/tests/test_firm_frame.py
- `runners/tasks/tasks/drafting/firm_frame.py:233 swap_roles` (40) — reached only from tests, via runners/tasks/tests/test_firm_frame.py
- `runners/tasks/tasks/drafting/firm_frame.py:275 _body_texts` (8) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:285 read
- `runners/tasks/tasks/drafting/firm_frame.py:285 read` (25) — reached only from tests, via runners/tasks/tests/test_firm_frame.py; own file line 453 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:321 renumber` (16) — reached only from tests, via runners/tasks/tests/test_firm_frame.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:339 _term` (3) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:344 _draft_definitions
- `runners/tasks/tasks/drafting/firm_frame.py:344 _draft_definitions` (6) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:367 apply
- `runners/tasks/tasks/drafting/firm_frame.py:352 _md` (13) — reached only from tests, via runners/tasks/tasks/drafting/firm_frame.py:367 apply; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:367 apply` (42) — reached only from tests, via runners/tasks/tests/test_firm_frame.py; own file line 453 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_frame.py:411 draft_values` (5) — reached only from tests, via runners/tasks/tests/test_firm_frame.py; own file line 453 only (its **all** list)
- `runners/tasks/tasks/drafting/firm_rules.py:101 read` (3) — reached only from tests, via runners/tasks/tests/test_drafting_firm_rules.py; own file line 451 only (not a use of it); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_rules.py:285 _refuse` (7) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:294 _proven; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_rules.py:294 _proven` (24) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start
- `runners/tasks/tasks/drafting/firm_rules.py:321 _pins_path` (3) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:326 _load_pins
- `runners/tasks/tasks/drafting/firm_rules.py:326 _load_pins` (9) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start
- `runners/tasks/tasks/drafting/firm_rules.py:337 _save_pins` (13) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start
- `runners/tasks/tasks/drafting/firm_rules.py:353 _effective` (19) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start
- `runners/tasks/tasks/drafting/firm_rules.py:381 start` (33) — reached only from tests, via runners/tasks/tests/test_drafting_firm_rules.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_rules.py:416 _record` (15) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/firm_rules.py:433 _unusable_row` (11) — reached only from tests, via runners/tasks/tasks/drafting/firm_rules.py:381 start
- `runners/tasks/tasks/drafting/format_check.py:343 headings` (5) — reached only from tests, via on passed module runners/tasks/tests/test_drafting_page_limits.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:42 AnswerError` (4) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:210 parse_section
- `runners/tasks/tasks/drafting/forms/answers.py:74 WorkUnit` (7) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:83 work_units
- `runners/tasks/tasks/drafting/forms/answers.py:83 work_units` (10) — reached only from tests, via runners/tasks/tests/test_forms_answers.py
- `runners/tasks/tasks/drafting/forms/answers.py:95 _keys` (11) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:210 parse_section; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:108 _text` (11) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:153 _item; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:121 _cite` (16) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:139 _value; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:139 _value` (12) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:153 _item; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:153 _item` (25) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:180 _answer; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:180 _answer` (28) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:210 parse_section; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/answers.py:210 parse_section` (15) — reached only from tests, via runners/tasks/tests/test_forms_render_checks.py
- `runners/tasks/tasks/drafting/forms/answers.py:227 _named` (2) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:210 parse_section; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/box_read.py:1 WHOLE FILE` (253) — reached only from tests, via runners/tasks/tasks/drafting/forms/reader.py
- `runners/tasks/tasks/drafting/forms/catalog.py:155 Catalogue.section_of` (3) — reached only from tests, via runners/tasks/tasks/drafting/forms/answers.py:83 work_units; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/catalog.py:238 revisions` (3) — reached only from tests, via named in document_deliverables/support/tests/test_chron_cuts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/checkbox.py:66 PixelRead.registered` (3) — reached only from tests, via runners/tasks/tasks/drafting/forms/reader.py:137 _sources; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/checked.py:28 _token` (15) — reached only from tests, via runners/tasks/tasks/drafting/forms/checked.py:45 expand; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/checked.py:45 expand` (18) — reached only from tests, via runners/tasks/tests/test_forms_checked.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/policy.py:185 PolicyMissing` (2) — reached only from tests, via runners/tasks/tests/test_forms_answer_stage.py
- `runners/tasks/tasks/drafting/forms/policy.py:189 load_policy` (7) — reached only from tests, via runners/tasks/tests/test_forms_answer_stage.py
- `runners/tasks/tasks/drafting/forms/policy.py:205 placed` (18) — reached only from tests, via named in bin/tests/test_seat_timezone.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/read_stage.py:1 WHOLE FILE` (430) — reached only from tests, via runners/tasks/tests/test_forms_vector.py
- `runners/tasks/tasks/drafting/forms/reader.py:1 WHOLE FILE` (226) — reached only from tests, via FILE tests/plan-premise-gate.test.ts
- `runners/tasks/tasks/drafting/forms/render_body.py:92 Block` (6) — reached only from tests, via runners/tasks/tasks/drafting/forms/render_body.py:145 to_markdown; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/render_body.py:100 _restated` (5) — reached only from tests, via runners/tasks/tasks/drafting/forms/render_body.py:118 render; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/render_body.py:107 _item_blocks` (9) — reached only from tests, via runners/tasks/tasks/drafting/forms/render_body.py:118 render
- `runners/tasks/tasks/drafting/forms/render_body.py:118 render` (25) — reached only from tests, via runners/tasks/tests/test_forms_render_checks.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/render_body.py:145 to_markdown` (4) — reached only from tests, via runners/tasks/tests/test_forms_render_checks.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/forms/render_body.py:151 to_plain` (2) — reached only from tests, via runners/tasks/tests/test_forms_render_checks.py
- `runners/tasks/tasks/drafting/forms/vector.py:1 WHOLE FILE` (180) — reached only from tests, via runners/tasks/tests/test_forms_vector.py
- `runners/tasks/tasks/drafting/howell.py:79 ExtractionError` (3) — reached only from tests, via runners/tasks/tests/test_drafting_units.py
- `runners/tasks/tasks/drafting/howell.py:84 is_billing` (22) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:223 extract; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:146 fmt` (2) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:559 totals; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:160 provider_key` (3) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:165 _in_text` (7) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:174 verify
- `runners/tasks/tasks/drafting/howell.py:174 verify` (27) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:206 _parse_json_array` (15) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:223 extract
- `runners/tasks/tasks/drafting/howell.py:223 extract` (78) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:306 Cell` (7) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:402 _outstanding; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:315 _uniq` (7) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:402 _outstanding
- `runners/tasks/tasks/drafting/howell.py:327 _combine` (30) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:398 _paid
- `runners/tasks/tasks/drafting/howell.py:359 _per_doc` (25) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:398 _paid
- `runners/tasks/tasks/drafting/howell.py:386 _billed` (10) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build
- `runners/tasks/tasks/drafting/howell.py:398 _paid` (2) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:402 _outstanding` (10) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build
- `runners/tasks/tasks/drafting/howell.py:414 _dates` (9) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:474 _distinct` (5) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:481 match_provider; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:481 match_provider` (20) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:503 build
- `runners/tasks/tasks/drafting/howell.py:503 build` (54) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:559 totals` (8) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/howell.py:569 _cell_md` (4) — reached only from tests, via runners/tasks/tasks/drafting/howell.py:575 markdown
- `runners/tasks/tasks/drafting/howell.py:575 markdown` (12) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/layout_facts.py:1 WHOLE FILE` (73) — reached only from tests, via runners/tasks/tasks/drafting/library_pick.py:300 ranked
- `runners/tasks/tasks/drafting/layout_into_library.py:60 _mode` (5) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:154 settle; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/layout_into_library.py:76 _laid` (8) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:128 _write; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/layout_into_library.py:86 _now` (2) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:90 _acceptance; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/layout_into_library.py:90 _acceptance` (19) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:128 _write
- `runners/tasks/tasks/drafting/layout_into_library.py:111 _why_not` (15) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:154 settle
- `runners/tasks/tasks/drafting/layout_into_library.py:128 _write` (24) — reached only from tests, via runners/tasks/tasks/drafting/layout_into_library.py:154 settle; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/layout_into_library.py:154 settle` (14) — reached only from tests, via runners/tasks/tasks/drafting/library_pick.py:300 ranked; own file line 197 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/library_pick.py:1 WHOLE FILE` (334) — reached only from tests, via FILE runners/tasks/tests/test_library_callers.py
- `runners/tasks/tasks/drafting/opening_demand.py:55 _norm` (2) — reached only from tests, via runners/tasks/tasks/drafting/opening_demand.py:59 _section; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/opening_demand.py:59 _section` (7) — reached only from tests, via runners/tasks/tasks/drafting/opening_demand.py:82 total; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/opening_demand.py:68 _cells` (2) — reached only from tests, via runners/tasks/tasks/drafting/opening_demand.py:82 total; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/opening_demand.py:72 _money` (8) — reached only from tests, via runners/tasks/tasks/drafting/opening_demand.py:82 total; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/opening_demand.py:82 total` (35) — reached only from tests, via runners/tasks/tasks/drafting/opening_demand.py:119 fill; own file line 50 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/opening_demand.py:119 fill` (12) — reached only from tests, via runners/tasks/tests/test_drafting_briefpage.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/outcome.py:186 DraftingHold` (2) — reached only from tests, via runners/tasks/tasks/drafting/library_pick.py:127 matter_attorney_or_stop
- `runners/tasks/tasks/drafting/outcome.py:198 markers` (8) — reached only from tests, via EMBEDDED runners/tasks/tests/test_drafting_work_kind.py:13 RUNNER; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/outcome.py:208 Verdict` (35) — reached only from tests, via runners/tasks/tests/test_drafting_served.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:54 Span` (15) — reached only from tests, via runners/tasks/tasks/drafting/page_limits.py:193 measure; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:75 limits_for` (2) — reached only from tests, via runners/tasks/tasks/drafting/page_limits.py:193 measure
- `runners/tasks/tasks/drafting/page_limits.py:138 _page_lines` (16) — reached only from tests, via runners/tasks/tasks/drafting/page_limits.py:165 spans; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:156 _find` (7) — reached only from tests, via runners/tasks/tasks/drafting/page_limits.py:165 spans; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:165 spans` (26) — reached only from tests, via runners/tasks/tests/test_drafting_page_limits.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:193 measure` (11) — reached only from tests, via on passed module runners/tasks/tests/test_drafting_page_limits.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:206 enforce` (36) — reached only from tests, via runners/tasks/tests/test_drafting_page_limits.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/page_limits.py:244 step` (11) — reached only from tests, via on passed module runners/tasks/tests/test_drafting_page_limits.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:81 ResponsesUnread` (2) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; own file line 591 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:108 _title_kind` (13) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:123 _resolve
- `runners/tasks/tasks/drafting/paper/target.py:123 _resolve` (21) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:146 Response` (16) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:184 Document; own file line 590 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:164 Exhibit` (8) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:174 Index; own file line 588 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:174 Index` (8) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:184 Document; own file line 589 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:184 Document` (38) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:330 numbered_as_served; own file line 587 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:224 _ends` (2) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:278 _response; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:228 _after_last` (5) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read
- `runners/tasks/tasks/drafting/paper/target.py:235 _index` (16) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:253 _index_file_start` (13) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read
- `runners/tasks/tasks/drafting/paper/target.py:268 _quiet` (8) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:278 _response` (15) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:295 read` (33) — reached only from tests, via runners/tasks/tests/test_drafting_served_continuation.py; own file line 516 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:330 numbered_as_served` (16) — reached only from tests, via runners/tasks/tests/test_drafting_served_continuation.py; own file line 601 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:348 changed` (15) — reached only from tests, via runners/tasks/tests/test_drafting_revise_reader.py; own file line 592 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:375 title_key` (3) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:392 fill; own file line 607 only (its **all** list)
- `runners/tasks/tasks/drafting/paper/target.py:380 _letters` (4) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:392 fill; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:386 _word` (4) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:392 fill; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:392 fill` (20) — reached only from tests, via runners/tasks/tests/test_drafting_revise_reader.py; own file line 593 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/paper/target.py:442 asks` (20) — reached only from tests, via EMBEDDED runners/tasks/tests/test_drafting_revise.py:21 BRIEF; own file line 598 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/parties.py:568 served_on` (4) — reached only from tests, via on passed module runners/tasks/tests/test_drafting_served.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/parties.py:686 drop_party_terms` (9) — reached only from tests, via runners/tasks/tests/test_drafting_parties.py
- `runners/tasks/tasks/drafting/party_lines.py:109 names_client` (5) — reached only from tests, via runners/tasks/tests/test_drafting_served_settles.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:71 OurFirm` (6) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py
- `runners/tasks/tasks/drafting/provenance.py:79 Evidence` (10) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:91 Whose` (11) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:222 whose; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:120 title_kind` (4) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:222 whose; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:126 title_area` (7) — reached only from tests, via runners/tasks/tasks/drafting/served_page.py:107 classify
- `runners/tasks/tasks/drafting/provenance.py:135 responding` (8) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:214 _ours_title; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:145 our_firm` (14) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py
- `runners/tasks/tasks/drafting/provenance.py:161 _distinct` (3) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:145 our_firm; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:166 our_attorney` (16) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py
- `runners/tasks/tasks/drafting/provenance.py:191 one_client` (10) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py
- `runners/tasks/tasks/drafting/provenance.py:203 _stem` (2) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:222 whose; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/provenance.py:207 _clues` (5) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:222 whose
- `runners/tasks/tasks/drafting/provenance.py:214 _ours_title` (6) — reached only from tests, via runners/tasks/tasks/drafting/provenance.py:222 whose
- `runners/tasks/tasks/drafting/provenance.py:222 whose` (21) — reached only from tests, via runners/tasks/tests/test_drafting_served_ours.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:67 needs_attorney` (10) — reached only from tests, via runners/tasks/tests/test_drafting_units.py
- `runners/tasks/tasks/drafting/render.py:79 _heading` (3) — reached only from tests, via runners/tasks/tasks/drafting/render.py:672 reserve_judgment; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:353 PriorOfKind` (9) — reached only from tests, via runners/tasks/tasks/drafting/render.py:364 prior_of_kind
- `runners/tasks/tasks/drafting/render.py:364 prior_of_kind` (21) — reached only from tests, via runners/tasks/tasks/drafting/render.py:435 prior_set_notes
- `runners/tasks/tasks/drafting/render.py:387 _fill_decl` (33) — reached only from tests, via runners/tasks/tasks/drafting/render.py:548 _declare
- `runners/tasks/tasks/drafting/render.py:435 prior_set_notes` (21) — reached only from tests, via runners/tasks/tasks/drafting/render.py:623 attach
- `runners/tasks/tasks/drafting/render.py:466 opposing_counsel` (25) — reached only from tests, via runners/tasks/tasks/drafting/render.py:493 fill_pos; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:493 fill_pos` (31) — reached only from tests, via runners/tasks/tasks/drafting/render.py:623 attach
- `runners/tasks/tasks/drafting/render.py:526 strip_attachments` (11) — reached only from tests, via runners/tasks/tasks/drafting/render.py:623 attach
- `runners/tasks/tasks/drafting/render.py:539 _form` (7) — reached only from tests, via runners/tasks/tasks/drafting/render.py:548 _declare; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:548 _declare` (43) — reached only from tests, via runners/tasks/tasks/drafting/render.py:623 attach; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:593 decl_problems` (28) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py
- `runners/tasks/tasks/drafting/render.py:623 attach` (40) — reached only from tests, via runners/tasks/tests/test_drafting_units.py; own file line 253 only (not a use of it); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/render.py:672 reserve_judgment` (25) — reached only from tests, via runners/tasks/tests/test_drafting_units.py
- `runners/tasks/tasks/drafting/response_cost.py:1 WHOLE FILE` (250) — reached only from tests, via runners/tasks/tests/test_drafting_response_scope.py
- `runners/tasks/tasks/drafting/response_scope.py:565 unit_terms` (9) — reached only from tests, via runners/tasks/tests/test_drafting_unit_writer.py
- `runners/tasks/tasks/drafting/response_scope.py:576 touched_pack` (16) — reached only from tests, via runners/tasks/tests/test_drafting_unit_writer.py
- `runners/tasks/tasks/drafting/response_scope.py:602 left_out_note` (9) — reached only from tests, via runners/tasks/tests/test_drafting_response_scope.py
- `runners/tasks/tasks/drafting/revise/charts.py:58 _sig` (5) — reached only from tests, via runners/tasks/tasks/drafting/revise/charts.py:84 look
- `runners/tasks/tasks/drafting/revise/charts.py:65 _child` (2) — reached only from tests, via runners/tasks/tasks/drafting/revise/charts.py:84 look; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/charts.py:69 _run_colour` (2) — reached only from tests, via runners/tasks/tasks/drafting/revise/charts.py:73 _cell
- `runners/tasks/tasks/drafting/revise/charts.py:73 _cell` (9) — reached only from tests, via runners/tasks/tasks/drafting/revise/charts.py:84 look; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/charts.py:84 look` (9) — reached only from tests, via runners/tasks/tasks/drafting/revise/layout.py:182 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:85 blocks` (18) — reached only from tests, via runners/tasks/tasks/drafting/paper/target.py:295 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:105 _row` (2) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:85 blocks; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:109 _role` (7) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:118 filed_blocks` (8) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content
- `runners/tasks/tasks/drafting/revise/inplace.py:128 _segments` (14) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:144 _set_runs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:144 _set_runs` (28) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:203 _apply_block
- `runners/tasks/tasks/drafting/revise/inplace.py:174 _text_of` (5) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:203 _apply_block; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:181 _set_table` (20) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:203 _apply_block
- `runners/tasks/tasks/drafting/revise/inplace.py:203 _apply_block` (8) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content
- `runners/tasks/tasks/drafting/revise/inplace.py:213 _level` (31) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:203 _apply_block; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:246 _template` (13) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:261 _same_role` (2) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content
- `runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content` (30) — reached only from tests, via runners/tasks/tests/test_drafting_revise_proof.py
- `runners/tasks/tasks/drafting/revise/inplace.py:297 _insert` (7) — reached only from tests, via runners/tasks/tasks/drafting/revise/inplace.py:265 edit_content; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:543 prove` (17) — reached only from tests, via runners/tasks/tests/test_drafting_revise_proof.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/inplace.py:562 save` (9) — reached only from tests, via runners/tasks/tests/test_drafting_revise_proof.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/layout.py:105 _page` (4) — reached only from tests, via runners/tasks/tasks/drafting/revise/layout.py:182 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/layout.py:121 _spacing` (11) — reached only from tests, via runners/tasks/tasks/drafting/revise/layout.py:182 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/layout.py:182 read` (22) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:151 prove; own file line 97 only (not a use of it); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/layout.py:206 compare` (22) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:151 prove; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:41 sha` (2) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:171 resolve; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:45 _blocks` (10) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:105 docx_to_md_doc; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:57 _segments` (12) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:83 block_md; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:71 _runs_md` (10) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:83 block_md
- `runners/tasks/tasks/drafting/revise/prior.py:83 block_md` (20) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:105 docx_to_md_doc
- `runners/tasks/tasks/drafting/revise/prior.py:105 docx_to_md_doc` (3) — reached only from tests, via runners/tasks/tasks/drafting/revise/prior.py:110 docx_to_md
- `runners/tasks/tasks/drafting/revise/prior.py:110 docx_to_md` (5) — reached only from tests, via runners/tasks/tests/test_drafting_revise_reader.py
- `runners/tasks/tasks/drafting/revise/prior.py:135 printed` (14) — reached only from tests, via runners/tasks/tests/test_drafting_revise_layout.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:151 prove` (18) — reached only from tests, via runners/tasks/tests/test_drafting_revise_layout.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/revise/prior.py:171 resolve` (23) — reached only from tests, via runners/tasks/tests/test_drafting_revise_layout.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rule_times.py:39 read` (13) — reached only from tests, via runners/tasks/tasks/drafting/layout_facts.py:42 facts; own file line 54 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:51 source_uses` (13) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:322 Book.uses
- `runners/tasks/tasks/drafting/rulebook/book.py:66 fill_item` (13) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:318 Book.text
- `runners/tasks/tasks/drafting/rulebook/book.py:81 norm` (3) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:364 Book.cased; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:86 fold` (3) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:91 bare; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:91 bare` (3) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:330 Book.find; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:96 exhibit_pattern` (5) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:330 Book.find
- `runners/tasks/tasks/drafting/rulebook/book.py:103 _bare_cached` (3) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:330 Book.find
- `runners/tasks/tasks/drafting/rulebook/book.py:141 Form` (12) — reached only from tests, via named in bin/tests/test_work_health_served_owed.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:252 _pattern` (13) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:96 exhibit_pattern; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:297 Entry` (11) — reached only from tests, via runners/tasks/tests/test_drafting_rulebook.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:310 Book` (64) — reached only from tests, via runners/tasks/tests/test_drafting_rulebook.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:376 BookError` (2) — reached only from tests, via runners/tasks/tasks/drafting/rulebook/book.py:380 parse
- `runners/tasks/tasks/drafting/rulebook/book.py:380 parse` (19) — reached only from tests, via runners/tasks/tests/test_drafting_rulebook.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/book.py:401 load` (6) — reached only from tests, via runners/tasks/tests/test_drafting_discovery_groundwork.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rulebook/types.py:68 Fresh` (12) — reached only from tests, via named in adapter/evidence/tests/test_packet.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rules_uncoded.py:83 carried` (16) — reached only from tests, via runners/tasks/tests/test_drafting_rule_set_types.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rules_uncoded.py:101 _frozen_by_id` (14) — reached only from tests, via runners/tasks/tasks/drafting/rules_uncoded.py:143 before_spend
- `runners/tasks/tasks/drafting/rules_uncoded.py:117 _coded` (7) — reached only from tests, via runners/tasks/tasks/drafting/rules_uncoded.py:143 before_spend; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/rules_uncoded.py:126 _unknown_set` (15) — reached only from tests, via runners/tasks/tasks/drafting/rules_uncoded.py:143 before_spend
- `runners/tasks/tasks/drafting/rules_uncoded.py:143 before_spend` (17) — reached only from tests, via runners/tasks/tests/test_drafting_exhibits_task.py
- `runners/tasks/tasks/drafting/served.py:592 plan_units` (12) — reached only from tests, via runners/tasks/tests/test_drafting_prior_draft.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served.py:635 outcomes` (20) — reached only from tests, via runners/tasks/tests/test_drafting_prior_draft.py; own file line 93 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served.py:682 prior_reason` (5) — reached only from tests, via runners/tasks/tests/test_drafting_prior_draft.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served.py:740 stop_note` (25) — reached only from tests, via named in runners/tasks/tests/test_silent_hold_reply_watch.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_docs.py:27 Doc` (29) — reached only from tests, via runners/tasks/tasks/drafting/served_docs.py:78 docs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_docs.py:58 _pages` (11) — reached only from tests, via runners/tasks/tasks/drafting/served_docs.py:78 docs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_docs.py:78 docs` (26) — reached only from tests, via runners/tasks/tasks/drafting/caption.py:108 source_document; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_fold.py:1 WHOLE FILE` (178) — reached only from tests, via runners/tasks/tests/test_drafting_served_settles.py
- `runners/tasks/tasks/drafting/served_formset.py:1 WHOLE FILE` (258) — reached only from tests, via runners/tasks/tasks/drafting/forms/read_stage.py
- `runners/tasks/tasks/drafting/served_holds.py:1 WHOLE FILE` (463) — reached only from tests, via runners/tasks/tests/test_forms_box_read.py
- `runners/tasks/tasks/drafting/served_page.py:1 WHOLE FILE` (143) — reached only from tests, via runners/tasks/tasks/drafting/served_holds.py
- `runners/tasks/tasks/drafting/served_papers.py:72 draft_name` (5) — reached only from tests, via runners/tasks/tasks/drafting/served_papers.py:79 was_served
- `runners/tasks/tasks/drafting/served_papers.py:79 was_served` (10) — reached only from tests, via runners/tasks/tests/test_drafting_served_proof.py
- `runners/tasks/tasks/drafting/served_papers.py:91 our_blank_proof` (9) — reached only from tests, via runners/tasks/tests/test_drafting_served_proof.py
- `runners/tasks/tasks/drafting/served_papers.py:102 has_proof` (4) — reached only from tests, via runners/tasks/tests/test_drafting_served_proof.py
- `runners/tasks/tasks/drafting/served_papers.py:108 asks_amended` (3) — reached only from tests, via runners/tasks/tests/test_drafting_served_find.py
- `runners/tasks/tasks/drafting/served_papers.py:122 set_number` (3) — reached only from tests, via runners/tasks/tasks/drafting/served_holds.py:229 settle; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/served_papers.py:136 _pixel` (21) — reached only from tests, via runners/tasks/tests/test_forms_vector.py
- `runners/tasks/tasks/drafting/served_papers.py:166 form_checked` (4) — reached only from tests, via named in runners/tasks/tests/test_forms_vector.py
- `runners/tasks/tasks/drafting/served_papers.py:200 draft_asks` (7) — reached only from tests, via runners/tasks/tests/test_drafting_served_find_drawn_form.py
- `runners/tasks/tasks/drafting/set_items.py:54 Item` (13) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:85 read; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:73 _last_end` (10) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:85 read
- `runners/tasks/tasks/drafting/set_items.py:85 read` (11) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:109 _reference` (4) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:233 renumber; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:130 _wide` (4) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:155 wide_refs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:136 _parts` (7) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:155 wide_refs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:145 _cited` (8) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:155 wide_refs; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:155 wide_refs` (11) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:233 renumber
- `runners/tasks/tasks/drafting/set_items.py:168 remap` (25) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:233 renumber; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:195 unparsed` (14) — reached only from tests, via named in hermes-smd-overlay/tests/test_send_outcome_unknown.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:217 Renumbered` (14) — reached only from tests, via runners/tasks/tasks/drafting/set_items.py:292 numbers_note
- `runners/tasks/tasks/drafting/set_items.py:233 renumber` (42) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:277 append` (13) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/set_items.py:292 numbers_note` (18) — reached only from tests, via runners/tasks/tests/test_drafting_counts.py
- `runners/tasks/tasks/drafting/sets.py:110 names_any_set` (3) — reached only from tests, via runners/tasks/tests/test_drafting_served.py
- `runners/tasks/tasks/drafting/sets.py:129 default_variants` (8) — reached only from tests, via runners/tasks/tests/test_drafting_served.py
- `runners/tasks/tasks/drafting/sets.py:153 defined_terms` (11) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:315 undefined_caps; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:174 _region` (9) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:315 undefined_caps
- `runners/tasks/tasks/drafting/sets.py:185 _outside` (8) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:315 undefined_caps
- `runners/tasks/tasks/drafting/sets.py:195 _term_pattern` (3) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:287 lowercase_uses
- `runners/tasks/tasks/drafting/sets.py:224 _in_compound` (4) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:251 _general
- `runners/tasks/tasks/drafting/sets.py:230 _modified` (7) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:251 _general; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:239 _in_title` (10) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:251 _general
- `runners/tasks/tasks/drafting/sets.py:251 _general` (3) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:287 lowercase_uses
- `runners/tasks/tasks/drafting/sets.py:256 enforce_caps` (29) — reached only from tests, via runners/tasks/tests/test_drafting_review.py
- `runners/tasks/tasks/drafting/sets.py:287 lowercase_uses` (18) — reached only from tests, via runners/tasks/tests/test_drafting_review.py
- `runners/tasks/tasks/drafting/sets.py:315 undefined_caps` (42) — reached only from tests, via runners/tasks/tests/test_drafting_review.py
- `runners/tasks/tasks/drafting/sets.py:359 is_abbreviation` (12) — reached only from tests, via runners/tasks/tests/test_drafting_review.py
- `runners/tasks/tasks/drafting/sets.py:373 undefined_caps_advice` (15) — reached only from tests, via runners/tasks/tests/test_drafting_review.py
- `runners/tasks/tasks/drafting/sets.py:414 _plain` (2) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:635 attorneys_for; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:443 head_lines` (18) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:463 signature` (9) — reached only from tests, via runners/tasks/tasks/drafting/sets.py:635 attorneys_for; own file line 78 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:474 authored_head` (15) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:491 align` (25) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:518 front_matter` (14) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:546 compound_markers` (18) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:586 strip_system_lines` (5) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:601 stated_set_number` (12) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:615 set_number` (18) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/sets.py:635 attorneys_for` (19) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:662 court_particulars` (13) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:677 particulars` (11) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/sets.py:693 alias_wording` (7) — reached only from tests, via runners/tasks/tests/test_drafting_proof_findings.py
- `runners/tasks/tasks/drafting/verify/config.py:49 Settings` (7) — reached only from tests, via runners/tasks/tasks/drafting/verify/config.py:150 projected_for; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/verify/config.py:93 settings` (12) — reached only from tests, via runners/tasks/tasks/drafting/evidence_cost.py:101 _parts; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/verify/config.py:124 projected_tokens` (19) — reached only from tests, via runners/tasks/tasks/drafting/verify/config.py:145 projected_usd
- `runners/tasks/tasks/drafting/verify/config.py:145 projected_usd` (3) — reached only from tests, via runners/tasks/tasks/drafting/verify/config.py:150 projected_for; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/drafting/verify/config.py:150 projected_for` (4) — reached only from tests, via runners/tasks/tasks/drafting/evidence_cost.py:101 _parts
- `runners/tasks/tasks/filing.py:100 shown` (9) — reached only from tests, via runners/tasks/tests/test_one_downloader_and_shown_names.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/filing.py:150 files_in` (7) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder; own file line 728 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/filing.py:217 SendRecord.predates_sent_flag` (3) — reached only from tests, via runners/tasks/tasks/filing.py:514 _predates_sent_flag
- `runners/tasks/tasks/filing.py:231 SendRecord.write_readback` (27) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder
- `runners/tasks/tasks/filing.py:259 SendRecord.mark_proven` (7) — reached only from tests, via runners/tasks/tasks/filing.py:433 prove
- `runners/tasks/tasks/filing.py:311 _proven_after_raise` (12) — reached only from tests, via runners/tasks/tasks/filing.py:325 send_missing
- `runners/tasks/tasks/filing.py:325 send_missing` (75) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder; own file line 737 only (its **all** list)
- `runners/tasks/tasks/filing.py:402 read_back` (29) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder; own file line 734 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/filing.py:433 prove` (31) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder; own file line 732 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/filing.py:467 _free_name` (16) — reached only from tests, via runners/tasks/tasks/filing.py:485 _new_folder
- `runners/tasks/tasks/filing.py:485 _new_folder` (17) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder
- `runners/tasks/tasks/filing.py:504 _note_unresolved` (8) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder
- `runners/tasks/tasks/filing.py:514 _predates_sent_flag` (12) — reached only from tests, via runners/tasks/tasks/filing.py:528 file_into_new_folder
- `runners/tasks/tasks/filing.py:528 file_into_new_folder` (48) — reached only from tests, via runners/tasks/tests/test_no_internal_marks.py; own file line 725 only (its **all** list)
- `runners/tasks/tasks/filing.py:579 Filed` (12) — reached only from tests, via on passed module document_deliverables/support/tests/test_seat_release_guard.py; own file line 719 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_levers.py:16 FirmLevers` (5) — reached only from tests, via runners/tasks/tasks/llm.py:308 Doorway.from_config; own file line 23 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:82 StoreUnusable` (2) — reached only from tests, via runners/tasks/tasks/firm_wording.py:164 freeze; own file line 368 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:94 _said` (3) — reached only from tests, via runners/tasks/tasks/firm_wording.py:99 _text_key; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:99 _text_key` (18) — reached only from tests, via runners/tasks/tasks/firm_wording.py:132 fold; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:123 _when` (7) — reached only from tests, via runners/tasks/tasks/firm_wording.py:132 fold; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:132 fold` (30) — reached only from tests, via runners/tasks/tasks/firm_wording.py:164 freeze; own file line 374 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:164 freeze` (19) — reached only from tests, via runners/tasks/tests/test_wording_rules_unknown_kind.py; own file line 375 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:190 _composing` (6) — reached only from tests, via runners/tasks/tasks/firm_wording.py:198 refresh
- `runners/tasks/tasks/firm_wording.py:198 refresh` (24) — reached only from tests, via runners/tasks/tests/test_firm_wording.py; own file line 376 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:275 covers` (13) — reached only from tests, via runners/tasks/tasks/firm_wording.py:321 covering; own file line 373 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:290 record` (9) — reached only from tests, via runners/tasks/tasks/firm_wording.py:326 rules_for; own file line 378 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:301 frozen` (3) — reached only from tests, via runners/tasks/tasks/firm_wording.py:164 freeze; own file line 377 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:314 scoped_ids` (5) — reached only from tests, via runners/tasks/tasks/drafting/rules_uncoded.py:126 _unknown_set; own file line 380 only (its **all** list)
- `runners/tasks/tasks/firm_wording.py:321 covering` (3) — reached only from tests, via runners/tasks/tasks/firm_wording.py:326 rules_for; own file line 372 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:326 rules_for` (4) — reached only from tests, via runners/tasks/tasks/firm_wording.py:339 block_for; own file line 379 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firm_wording.py:339 block_for` (3) — reached only from tests, via runners/tasks/tests/test_wording_rules_unknown_kind.py; own file line 371 only (its **all** list)
- `runners/tasks/tasks/firmbase/adopt.py:83 marked_by_properties` (3) — reached only from tests, via runners/tasks/tests/test_firmbase_uploader.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/adopt.py:88 marked_by_smd_styles` (3) — reached only from tests, via runners/tasks/tests/test_firmbase_uploader.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/adopt.py:93 marked_by_generic_styles` (3) — reached only from tests, via runners/tasks/tests/test_firmbase_uploader.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/adopt.py:127 Candidate` (8) — reached only from tests, via runners/tasks/tests/test_firmbase.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/adopt.py:137 choose` (7) — reached only from tests, via runners/tasks/tests/test_firmbase.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/base.py:76 Run` (6) — reached only from tests, via runners/tasks/tests/test_firmbase_split_fill.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/base.py:100 slot_names` (5) — reached only from tests, via runners/tasks/tests/test_firmbase_split_fill.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/markers.py:253 paragraph_text` (3) — reached only from tests, via runners/tasks/tests/test_firmbase_split_fill.py; own file line 378 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/markers.py:271 slot_names` (4) — reached only from tests, via runners/tasks/tests/test_firmbase_split_fill.py; own file line 378 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/own_papers.py:162 unmatched` (4) — reached only from tests, via runners/tasks/tests/test_firmbase_own_papers.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/firmbase/proof.py:249 layout_diff` (10) — reached only from tests, via runners/tasks/tests/test_library_setup_accept.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/library_edit/__init__.py:100 consider` (24) — reached only from tests, via runners/tasks/tests/test_library_edit.py; own file line 168 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/extract.py:102 _png` (2) — reached only from tests, via named in connectors/wordpress/tests/test_playground_integration.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/workspace_task.py:99 take` (2) — reached only from tests, via runners/tasks/tests/workspace_cross_version_seat.py; own file line 155 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/workspace_task.py:129 release` (2) — reached only from tests, via runners/tasks/tests/workspace_cross_version_seat.py; own file line 413 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/litigation/workspace_task.py:133 end` (2) — reached only from tests, via runners/tasks/tests/workspace_cross_version_seat.py; own file line 408 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/llm.py:62 model_for` (7) — reached only from tests, via runners/tasks/tasks/stages/vision.py:331 run
- `runners/tasks/tasks/llm.py:168 build_params` (2) — reached only from tests, via runners/tasks/tests/test_request_size_gate.py
- `runners/tasks/tasks/llm.py:308 Doorway.from_config` (21) — reached only from tests, via runners/tasks/tasks/stages/base.py:64 StageRun.doorway
- `runners/tasks/tasks/matter/readable.py:240 vision_pages` (22) — reached only from tests, via EMBEDDED runners/tasks/tests/test_drafting_exhibits_stage.py; own file line 375 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/config.py:354 FirmConfig.itemize_all_pre_incident` (5) — reached only from tests, via runners/tasks/tests/test_config_task.py
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:133 first_names` (3) — reached only from tests, via runners/tasks/tests/test_update_review_fixes.py
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:337 identities` (3) — reached only from tests, via named in fixtures/law-firm/pi/lien-ledger-tracker/seed/render_seed.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/gates/foreign_identity.py:342 pdf_text` (15) — reached only from tests, via document_deliverables/support/exhibit_check.py:97 _fi; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/workspace_task.py:71 take` (2) — reached only from tests, via runners/tasks/tests/test_medchron_workspace_task.py; own file line 154 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/workspace_task.py:75 progress` (2) — reached only from tests, via runners/tasks/tests/test_medchron_workspace_task.py; own file line 152 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/workspace_task.py:79 release` (2) — reached only from tests, via runners/tasks/tests/test_medchron_workspace_task.py; own file line 153 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/medchron/workspace_task.py:83 end` (2) — reached only from tests, via runners/tasks/tests/test_medchron_workspace_task.py; own file line 149 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/negotiation/text.py:58 render_png` (2) — reached only from tests, via on passed module runners/tasks/tasks/litigation/tools.py:195 MatterContext.view_page; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/negotiation/workspace_task.py:78 take` (2) — reached only from tests, via runners/tasks/tests/negotiation_ws_kit.py:267 Seat.take; own file line 126 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/negotiation/workspace_task.py:82 progress` (2) — reached only from tests, via runners/tasks/tests/test_negotiation_give_way.py; own file line 124 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/negotiation/workspace_task.py:86 release` (2) — reached only from tests, via runners/tasks/tests/test_negotiation_workspace.py; own file line 125 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/negotiation/workspace_task.py:90 end` (6) — reached only from tests, via runners/tasks/tests/test_negotiation_workspace.py; own file line 122 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/checks.py:126 future` (2) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; own file line 132 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/readback.py:40 ReadbackShort` (6) — reached only from tests, via runners/tasks/tasks/proof/readback.py:108 confirm_files; own file line 163 only (its **all** list)
- `runners/tasks/tasks/proof/readback.py:66 rows_in` (7) — reached only from tests, via runners/tasks/tasks/proof/readback.py:108 confirm_files; own file line 167 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/readback.py:108 confirm_files` (49) — reached only from tests, via runners/tasks/tests/reader_pulls.py:128 readback; own file line 164 only (its **all** list)
- `runners/tasks/tasks/proof/review.py:59 ReviewIncomplete` (10) — reached only from tests, via runners/tasks/tests/test_review_output_budget.py; own file line 307 only (its **all** list)
- `runners/tasks/tasks/proof/review.py:71 ReviewTruncated` (4) — reached only from tests, via runners/tasks/tasks/proof/review.py:125 run_model; own file line 308 only (its **all** list)
- `runners/tasks/tasks/proof/review.py:90 parse` (19) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; own file line 315 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/review.py:111 complete` (2) — reached only from tests, via on passed module runners/tasks/tests/text_rule_kit.py; own file line 310 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/proof/review.py:115 _next_budget` (8) — reached only from tests, via runners/tasks/tasks/proof/review.py:125 run_model
- `runners/tasks/tasks/proof/review.py:125 run_model` (41) — reached only from tests, via runners/tasks/tests/test_review_output_budget.py; own file line 317 only (its **all** list)
- `runners/tasks/tasks/proof/watch.py:254 wake_owed` (21) — reached only from tests, via runners/tasks/tests/scripted_work_kind.py:68 ScriptedChronologyWorkKind._report; own file line 505 only (its **all** list)
- `runners/tasks/tasks/request_additions.py:76 key_of` (3) — reached only from tests, via runners/tasks/tests/test_drafting_request_additions.py; own file line 272 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/request_additions.py:81 marker_name` (2) — reached only from tests, via runners/tasks/tests/test_drafting_request_additions.py; own file line 273 only (its **all** list)
- `runners/tasks/tasks/request_additions.py:94 DoorUnopenable` (3) — reached only from tests, via runners/tasks/tasks/request_additions.py:135 close_door; own file line 262 only (its **all** list)
- `runners/tasks/tasks/request_additions.py:135 close_door` (17) — reached only from tests, via workspace_broker/tests/test_drafting_add_to_request.py; own file line 271 only (its **all** list)
- `runners/tasks/tasks/request_size.py:265 as_hold` (20) — reached only from tests, via runners/tasks/tests/test_request_size_gate.py
- `runners/tasks/tasks/stages/base.py:23 StageRun` (69) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather
- `runners/tasks/tasks/stages/base.py:94 read_json` (4) — reached only from tests, via runners/tasks/tasks/stages/base.py:86 StageRun.manifest; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/page_images.py:47 Pages` (40) — reached only from tests, via runners/tasks/tasks/stages/vision.py:331 run; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/page_images.py:89 stream_pool` (43) — reached only from tests, via runners/tasks/tasks/stages/vision.py:292 _transcribe
- `runners/tasks/tasks/stages/saved_answers.py:53 CutOff` (2) — reached only from tests, via named in ops-machine/tests/test_workrunner_agent_api.py
- `runners/tasks/tasks/stages/saved_answers.py:57 Invalid` (2) — reached only from tests, via named in bin/tests/test_webhook_reconcile_orchestrator.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/transcript.py:71 citable_words` (3) — reached only from tests, via runners/tasks/tasks/stages/transcript.py:151 transcript_state
- `runners/tasks/tasks/stages/transcript.py:90 split_pages` (7) — reached only from tests, via runners/tasks/tasks/stages/transcript.py:103 merged; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/transcript.py:103 merged` (14) — reached only from tests, via runners/tasks/tests/test_vision_text_layer_failures.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/transcript.py:119 merge_pages` (6) — reached only from tests, via runners/tasks/tasks/stages/vision.py:255 _finish
- `runners/tasks/tasks/stages/transcript.py:127 recorded_ids` (22) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather
- `runners/tasks/tasks/stages/transcript.py:151 transcript_state` (29) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather
- `runners/tasks/tasks/stages/vision.py:85 load_partial` (8) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather
- `runners/tasks/tasks/stages/vision.py:95 load_skips` (15) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather
- `runners/tasks/tasks/stages/vision.py:149 _write_transcript` (7) — reached only from tests, via runners/tasks/tasks/stages/vision.py:255 _finish
- `runners/tasks/tasks/stages/vision.py:158 PageStore` (28) — reached only from tests, via runners/tasks/tasks/stages/vision.py:188 _gather; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/vision.py:188 _gather` (65) — reached only from tests, via runners/tasks/tests/test_vision_text_layer_failures.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/vision.py:255 _finish` (35) — reached only from tests, via runners/tasks/tests/test_vision_text_layer_failures.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/vision.py:292 _transcribe` (32) — reached only from tests, via runners/tasks/tasks/stages/vision.py:331 run; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/vision.py:331 run` (51) — reached only from tests, via on passed module runners/tasks/tests/test_vision_pool.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/vision_seed.py:37 _hashes` (6) — reached only from tests, via runners/tasks/tasks/stages/vision_seed.py:84 seed
- `runners/tasks/tasks/stages/vision_seed.py:45 prior_delivered` (27) — reached only from tests, via runners/tasks/tests/test_vision_seed.py
- `runners/tasks/tasks/stages/vision_seed.py:74 delivered_same_matter` (8) — reached only from tests, via runners/tasks/tests/test_vision_seed.py
- `runners/tasks/tasks/stages/vision_seed.py:84 seed` (30) — reached only from tests, via runners/tasks/tests/test_vision_seed.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stages/whose_page.py:1 WHOLE FILE` (55) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:273 reprice
- `runners/tasks/tasks/stop_request.py:70 arm` (4) — reached only from tests, via runners/tasks/tests/test_smd_task_stop.py; own file line 137 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/stop_request.py:88 requested` (3) — reached only from tests, via named in adapter/evidence/tests/test_packet.py; own file line 113 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/unopened.py:32 is_password` (2) — reached only from tests, via runners/tasks/tests/test_locked_pdf_every_work_kind.py
- `runners/tasks/tasks/unopened.py:61 password_protected` (11) — reached only from tests, via named in workspace_broker/tests/test_medchron_uncovered_reasons.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/wording_rules_store.py:419 block` (14) — reached only from tests, via runners/tasks/tests/test_wording_rules_unknown_kind.py; own file line 493 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/work_kinds.py:195 both_actions` (10) — reached only from tests, via on passed module bin/tests/test_task_work_kinds_generation.py; name is common, other uses resolve to other definitions
- `runners/tasks/tasks/workspace_seat.py:88 SeatNotPermitted` (2) — reached only from tests, via runners/tasks/tests/test_litigation_reassign_writes.py; own file line 206 only (its **all** list); name is common, other uses resolve to other definitions
- `runners/tasks/tasks/workspace_seat.py:92 SeatLimitUnread` (2) — reached only from tests, via runners/tasks/tests/test_seat_limit_handed.py; own file line 205 only (its **all** list); name is common, other uses resolve to other definitions

#### Unused constants (382)

- `runners/tasks/tasks/demand/facts.py`: REQUIRED_READS:126
- `runners/tasks/tasks/demand/gapaudit.py`: SENTINEL:51, TRAILERS:52, COLUMNS:53, CONTRACT:55, _THE_DIGEST:92, _DIGEST:93, _PREFLIGHT:96, _ROW:179
- `runners/tasks/tasks/demand/house.py`: NOTES_MARK:61, LITIGATION_FRONT_KEYS:67
- `runners/tasks/tasks/demand/house_boxed.py`: OPTIONAL_KINDS:90, _BOLD_ONLY:93, TOTAL_LEADS:95, FRONT_KEYS:97, OPTIONAL_FRONT:98, RE_ROWS:101, FIGURE_TOKEN:109, POLICY_LIMITS:110, INDEX:111, TABLES_HELP:112, _EXHIBIT:117, _EXHIBIT_ITEM:118, HEADERLESS:120, _MARKS:132, _LETTERED:129
- `runners/tasks/tasks/demand/house_numbered.py`: FRONT_KEYS:88, RE_ROWS:102, FOOTER_SLOTS:111, ENCLOSURES:112, TABLES_HELP:113
- `runners/tasks/tasks/demand/preflight.py`: BILL_NAME:40, IMAGE_EXTS:38, docx_text:39, _needs_reading:49, Tail:146
- `runners/tasks/tasks/demand/pull.py`: ATTACH_KEEP:39, wall_reason:79, fetch_all:103, _retryable:104, _refused:105, RETRY_PASSES:106, RETRY_PAUSE_SECONDS:107
- `runners/tasks/tasks/demand/terms.py`: _NUM:28, _BEFORE:30, _AFTER:33, _ONES:79, _TENS:101
- `runners/tasks/tasks/drafting/caption.py`: SERVED:68, ANSWER_NAME:40, PLEADING_NAME:41, NOTICE_NAME:42, SUMMONS_NAME:43, PAPERWORK_NAME:48, FILING_NAME:54, CASE_NO:57, COURT:58, RENDERABLE:60, CASE_KEY:61, HEAD_CHARS:62, RANKS:64, _DOES:73
- `runners/tasks/tasks/drafting/caption_rules.py`: CLOSE:25, CASE_FORMAT:27
- `runners/tasks/tasks/drafting/counts.py`: FILE:46
- `runners/tasks/tasks/drafting/deliver_by_smd.py`: QUIET:120
- `runners/tasks/tasks/drafting/endings.py`: OWNERS:22, ENDS:23, SILENT_DELIVERED:182
- `runners/tasks/tasks/drafting/evidence/prompts.py`: EXTRACT_VERSION:14, RETRY:46, LINT_REPAIR:87, EXTRACT_PROMPT:16, MARKUP_BLOCK:52
- `runners/tasks/tasks/drafting/evidence/shapes.py`: Kind:21, STATUSES:33, UNITS:37, TOKEN_KINDS:44, Role:29, Status:32
- `runners/tasks/tasks/drafting/evidence_config.py`: DEFAULT_WINDOW:37, DEFAULT_IMAGE_PAGES:38, DEFAULT_REVIEW_FIRST:48
- `runners/tasks/tasks/drafting/exemplar_gate.py`: ON_RESUME:48, CODE:38
- `runners/tasks/tasks/drafting/exhibits.py`: BUILT:72, INK_BLANK_TRUSTED:257
- `runners/tasks/tasks/drafting/firm_format.py`: FORMAT_KEY_HOME:64
- `runners/tasks/tasks/drafting/firm_frame.py`: TYPE_VALUES:61, VALUES:72, _W:46, LEAD:49, HOLE:51, FRONT_NAME:52, CLOSING_NAME:56, SET_TYPE:57, _R:107, ROLE_WORD:108, OPPOSITE:111, ROLES_KEPT:112, ROLES_LOWER:117, _SIDE_AT:123, _DEFINES:313, _NUMBERED:318
- `runners/tasks/tasks/drafting/firm_rules.py`: RULE_CLASS:68, LAYOUT_REL:69, SCHEMA_VERSION:70, RELATIVE_STEP:71, STATE_KEY:73, PINS_NAME:76
- `runners/tasks/tasks/drafting/forms/answers.py`: KINDS:35, EXCERPT_MAX:36, _UNSAFE:39
- `runners/tasks/tasks/drafting/forms/checked.py`: _TOKEN:17
- `runners/tasks/tasks/drafting/forms/policy.py`: BODY_SLOT:47, RESPONSE_KIND:66
- `runners/tasks/tasks/drafting/forms/render_body.py`: ROLES:32
- `runners/tasks/tasks/drafting/howell.py`: BILLING_TEXT:40, NOT_IN_RECORD:34, MEDICALS_TAB:35, BILLING_NAME:36, _AMOUNT:44, _TABLE:45, _LIEN:49, SHORT_DOC_CHARS:50, _STRONG:51, _NOT_A_BILL:54, KINDS:58, DOC_CHARS:59, _STOP:60, PROMPT:63, RETRY:203, Record:324, _GENERIC:427, _MEDICAL:462, _VENDOR:468, OFF_TAB:471
- `runners/tasks/tasks/drafting/layout_into_library.py`: SWITCH:51
- `runners/tasks/tasks/drafting/layout_precedence.py`: WINNERS:47
- `runners/tasks/tasks/drafting/memo_base.py`: CLS:46
- `runners/tasks/tasks/drafting/no_hand_filing.py`: ACTION_TYPE:26
- `runners/tasks/tasks/drafting/opening_demand.py`: _MONEY:33, _NONE:34, _ROMAN:35
- `runners/tasks/tasks/drafting/outcome.py`: WALL_SENTENCE:11, DRAFT_MARKER_WORDS:21, MARKER_WORDS:16, MARKERS:17, REASON_CODES:28, REASON:183
- `runners/tasks/tasks/drafting/page_limits.py`: Converter:41, RECORD:47
- `runners/tasks/tasks/drafting/paper/target.py`: EXHIBIT_UNRESOLVED:367, MODES:428, PARTS:429, NOT_IN_FILE:500, _REGION:502, _CLOSING:60, _INDEX:67, _NOTES:68, _EXHIBIT:71, _SLOT:74, _TITLE_FORM:75, ACT_KINDS:431
- `runners/tasks/tasks/drafting/provenance.py`: WORD_EXTS:51, _RESPONSE_NAME:64, _SBN:66, _ATTORNEYS_FOR:67, _OF_RECORD:68, _ROLE:185
- `runners/tasks/tasks/drafting/render.py`: DISCOVERY:45, NEEDS_ATTORNEY:47, SPECIAL_LIMIT:48, POS_LINE:50, ATTORNEY_MARKER:57, COMMENT:58, _KIND_OF_VARIANT:428, _BAR:460, _FOR_DEFENSE:461, _CONTACT:462, _TITLE:463
- `runners/tasks/tasks/drafting/response_scope.py`: PACK:158, UNIT_TERMS:562
- `runners/tasks/tasks/drafting/revise/charts.py`: RPR:32, _TBL_CARRIED:39, _TC_CARRIED:40
- `runners/tasks/tasks/drafting/revise/inplace.py`: _HEADING:44, _BULLET:45, _SEPARATOR:46, _EMPH:47
- `runners/tasks/tasks/drafting/revise/prior.py`: Render:38
- `runners/tasks/tasks/drafting/rule_times.py`: SPEC_REL:23, _BULLET:24
- `runners/tasks/tasks/drafting/rulebook/book.py`: _DROP:114, _MARKER:115, _WORD:116, _STOP:118, _OPENS:120, _TOKEN_SLOT:121, KINDS:32, ENTRY_KEYS:33, LEAD_WORDS:35, _LETTERS:39, _SLOT:40, _SLOT_START:43, _COUNT:44, _DOC_REF:48
- `runners/tasks/tasks/drafting/rulebook/types.py`: Mode:14, Ask:18, DOC_TYPES:84, SET_OF:88, SET_DOC:93, ITEM_WORD:100, ACTS:108, MADE:110, ROLES:114, CHECKED:112
- `runners/tasks/tasks/drafting/rules_uncoded.py`: REASON:47
- `runners/tasks/tasks/drafting/served.py`: FOUND_DRAFTED_BY:116, PLANNED_CLASSES:771, SHAPE:718, FIND_STOPS:777, PLAN_STOPS:787
- `runners/tasks/tasks/drafting/served_docs.py`: EXCERPT_CHARS:21, _PAGE:24
- `runners/tasks/tasks/drafting/served_papers.py`: _DRAFT_OF:58, _MONTHS:29, _DATE:30, _PROOF:32, _OUR_SLOT:40, _DATED:42, _SIGNED:44, STAMP:49, _DRAFT_NAME:52, _AMENDED:64, _DRAFT_ASK:189, _NUMBERED:195, _SENTENCES:197
- `runners/tasks/tasks/drafting/served_slice.py`: PARTY_SHAPED:52, _LABELLED:63, _BARE:70, _END:71, _BLANK_RESPONSE:73, _MARGIN:74, LOCATED:129
- `runners/tasks/tasks/drafting/set_items.py`: _LIST_RE:125, _ANY_NO:127, NAMES:33, _HEAD:51, _WIDE:119, _SEP:124, _RANGE_SEP:126, FRESH:214
- `runners/tasks/tasks/drafting/sets.py`: _ANY_SET:98, _TERM:147, _PROTECTED:149, _LABEL_LINE:150, _SIGNATURE:171, _CAPS:308, _COMMON:309, _COURT:399, _ATTACHMENT:401, _SET_NOUN:406, _ATTORNEYS_FOR:411, _COMPOUND:536, COMPOUND_MARKER:539, _SYSTEM_LINE:583, _ORDINAL:593, _CARDINAL:594, _STATED:595, _SET_NO:598, _PARTICULAR:658, _LABELS_OUT:659, _RECORD_ALIAS:690
- `runners/tasks/tasks/drafting/verify/config.py`: DEFAULT_CLASSES:31, DEFAULT_LOOPS:32, DEFAULT_PARALLELISM:33, WORDS_PER_PART:112, TOKENS_PER_WORD:113, ITEMS_PER_WORD:114, INSTRUCTION_TOKENS:115, ORIENTATION_TOKENS:116, EVIDENCE_TOKENS:117, FLAG_RATE:118, IMAGE_RATE:119, RECHECK_SHARE:121
- `runners/tasks/tasks/filing.py`: EXIT_MARKED:61, FOLDER_SUFFIX_LIMIT:64, _DOUBLED:97
- `runners/tasks/tasks/firm_wording.py`: FILE:70, DEMAND_KIND:79, REFRESHED:186, ADDED:187, SET_KINDS:272
- `runners/tasks/tasks/firmbase/own_papers.py`: SKIP_CODES:47
- `runners/tasks/tasks/firmbase/uploader.py`: OWNER_CODES:89, CODES:67
- `runners/tasks/tasks/library_edit/handoff.py`: HANDED:55
- `runners/tasks/tasks/library_setup/chronology_make.py`: KIND:55
- `runners/tasks/tasks/library_setup/demand_make.py`: TAG:46
- `runners/tasks/tasks/library_setup/frame_make.py`: VOCAB:61
- `runners/tasks/tasks/library_setup/make.py`: _REL:54
- `runners/tasks/tasks/litigation/courtdays.py`: LAW_CHECK_DUE:66
- `runners/tasks/tasks/litigation/extract.py`: _REAL_WORD:134, _MUPDF:93
- `runners/tasks/tasks/litigation/reassign/spec.py`: ROLES:29
- `runners/tasks/tasks/litigation/rehearse_report.py`: REPORT_KEYS:26
- `runners/tasks/tasks/litigation/upcoming.py`: TAGS:40
- `runners/tasks/tasks/litigation/update.py`: set_identity:402
- `runners/tasks/tasks/litigation/vocab.py`: DOC_REF:102, FROM_SEED:83
- `runners/tasks/tasks/matter/policy.py`: DRAFTING:152
- `runners/tasks/tasks/matter/word.py`: FORMS:73
- `runners/tasks/tasks/medchron/config.py`: DEFAULT_AUDIT_WORKERS:226, IDENTITY_MODEL:239
- `runners/tasks/tasks/medchron/gates/foreign_identity.py`: ALL_TESTS:222, KEPT_CANNOT_RETEST:224
- `runners/tasks/tasks/medchron/icd_tables.py`: ICD10_FROM:94, OCR_SWAP:96, _GENERIC:98
- `runners/tasks/tasks/medchron/visit_classes.py`: HOLD_LEVER:20, DEFAULT_HOLD:21, REPAIR_LEVER:28, DEFAULT_REPAIR_ON:29
- `runners/tasks/tasks/medchron/workspace_task.py`: HOLD_NAME:51, DEBIT_NOW:52, TAKEN:50
- `runners/tasks/tasks/paid/stub_client.py`: STUB:28
- `runners/tasks/tasks/proof/holds.py`: CLASSES:50, FIRM_QUESTION:67
- `runners/tasks/tasks/proof/review.py`: GRADES:39, REVIEW_MAX_TOKENS_CEILING:53, _ROW:54, _VERDICT:55, _CHECK_NO:56
- `runners/tasks/tasks/proof/watch.py`: record_proven:171
- `runners/tasks/tasks/proof_mode.py`: UPLOAD_WHY:29
- `runners/tasks/tasks/request_size.py`: CHRONOLOGY_HOLD:92
- `runners/tasks/tasks/run_record.py`: COUNTS_NAME:40
- `runners/tasks/tasks/seat_layout.py`: ATTACHMENT_SPOOL:13, AUDIT_RUN:15, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_ROOT:32, HERMES_SHA:33, INSTALLS:35, KINDS_RUN:36, PROFILES:43, SELFTEST_STATE:46, SMOKEBALL_BUNDLE:49, SMOKEBALL_PYTHON:51, PATHS:66
- `runners/tasks/tasks/stages/transcript.py`: CONTENTLESS_WORDS:61, _PAGE_HEADER:66, _ILLEGIBLE:67, _WORD:68, ABSENT:76, EMPTY:77, UNRECORDED:78, CONTENTLESS:79, PRESENT:80, UNREAD:84, _MARK:87, FAILED_PAGE:100
- `runners/tasks/tasks/stages/vision.py`: PAGE_TIMEOUT:44, VISION_WORKERS:49, SKIPPED:51
- `runners/tasks/tasks/stages/vision_seed.py`: NOT_READ:34
- `runners/tasks/tasks/text_rules.py`: ENTRY_START:46, DATE_HEAD:48, EXHIBIT_CITE:51, EXHIBIT_CITE_PLAIN:53, EXHIBIT_CITE_LENIENT:56, EXHIBIT_PAGE_MENTION:58, US_DATE:60
- `runners/tasks/tasks/unopened.py`: _PASSWORD:29
- `runners/tasks/tasks/wording_rules_store.py`: TASK_KINDS:124, CHAT_KINDS:120, BLOCK_HEADING:203
- `runners/tasks/tasks/workspace_plan.py`: SHARED:42

#### Looks dead, KEEP

- `runners/tasks/tasks/attorneys/roster.py:252 letters_entry` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/roster.py
- `runners/tasks/tasks/attorneys/roster.py:257 disagreements` — copied file; the same code is used in connectors/_sdk/operator_connector_sdk/library/roster.py
- `runners/tasks/tasks/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py

### document_deliverables

#### Zero refs (5, 19 lines)

- `document_deliverables/runs/core/registry.py:27 Kind.plugin_path` (3) — name found nowhere else in the repo
- `document_deliverables/runs/core/registry.py:31 Kind.module_name` (3) — own file line 106 only (not a use of it); name is common, other uses resolve to other definitions
- `document_deliverables/support/case_class.py:45 is_revision` (2) — name found nowhere else in the repo
- `document_deliverables/support/handed_from_worker.py:95 refused` (4) — name is common, other uses resolve to other definitions
- `document_deliverables/support/handed_from_worker.py:101 nothing_made` (7) — name found nowhere else in the repo

#### Test-only refs (14, 103 lines)

- `document_deliverables/runs/api.py:265 Plugin` (6) — reached only from tests, via named in hermes-smd-overlay/tests/conftest.py; own file line 64 only (its **all** list); name is common, other uses resolve to other definitions
- `document_deliverables/runs/core/crashpoint.py:70 reset` (2) — reached only from tests, via document_deliverables/runs/tests/test_crashpoint.py; name is common, other uses resolve to other definitions
- `document_deliverables/runs/core/runner.py:409 open_runner` (4) — reached only from tests, via ops-machine/tests/test_workrunner_venv_in_checkout.py; name is common, other uses resolve to other definitions
- `document_deliverables/support/accounts.py:66 MachineAccounts.detect` (17) — reached only from tests, via hermes-smd-overlay/tests/test_rep_desk.py; name is common, other uses resolve to other definitions
- `document_deliverables/support/case_class.py:31 named` (7) — reached only from tests, via document_deliverables/support/tests/test_case_class.py; name is common, other uses resolve to other definitions
- `document_deliverables/support/check_agent.py:512 dry` (5) — reached only from tests, via on passed module document_deliverables/support/tests/test_structure_question.py; own file line 540 only (its **all** list); name is common, other uses resolve to other definitions
- `document_deliverables/support/facts_plants.py:139 rate` (2) — reached only from tests, via document_deliverables/support/tests/test_facts_plants.py; own file line 43 only (its **all** list); name is common, other uses resolve to other definitions
- `document_deliverables/support/facts_words.py:179 seeds` (4) — reached only from tests, via document_deliverables/support/tests/test_check_retrieval.py; own file line 193 only (its **all** list); name is common, other uses resolve to other definitions
- `document_deliverables/support/form_sets.py:48 write_stocked` (23) — reached only from tests, via document_deliverables/support/tests/test_form_sets_fill.py; own file line 253 only (its **all** list)
- `document_deliverables/support/handed.py:146 held` (11) — reached only from tests, via document_deliverables/support/tests/test_handed.py; own file line 232 only (its **all** list); name is common, other uses resolve to other definitions
- `document_deliverables/support/seat_errors.py:75 raise_if_timed_out` (3) — reached only from tests, via on passed module document_deliverables/support/tests/test_seat_release_guard.py; name is common, other uses resolve to other definitions
- `document_deliverables/support/seat_task.py:113 _drive` (11) — reached only from tests, via on passed module STR document_deliverables/support/tests/test_lead_says.py; name is common, other uses resolve to other definitions
- `document_deliverables/support/stock_keeper_state.py:215 remove_all` (4) — reached only from tests, via document_deliverables/support/tests/test_stock_keeper_state.py; own file line 232 only (its **all** list)
- `document_deliverables/support/verify_gate.py:15 verified` (4) — reached only from tests, via on passed module document_deliverables/support/tests/test_result_structure.py; own file line 66 only (its **all** list); name is common, other uses resolve to other definitions

#### Unused constants (23)

- `document_deliverables/runs/core/executor.py`: CHILD_ENV_NAMES:37
- `document_deliverables/runs/core/responses.py`: RESPONSES:22
- `document_deliverables/runs/core/states.py`: WAITING:12
- `document_deliverables/runs/ports/worker.py`: ERROR_CODES:48
- `document_deliverables/support/accounts.py`: LOGIN:44
- `document_deliverables/support/check_call.py`: PAID_ROUTE:36
- `document_deliverables/support/chron_records.py`: TEXT_FLOOR:88
- `document_deliverables/support/direct_model.py`: PAID_ROUTE:57
- `document_deliverables/support/litigation_sitting.py`: MARGIN_S:88
- `document_deliverables/support/matter_copies.py`: CODES:48
- `document_deliverables/support/prepare_ondemand.py`: PAID_ROUTE:44
- `document_deliverables/support/prepare_reads.py`: PAID_ROUTE:28
- `document_deliverables/support/result_check.py`: FORMAT_DIFFERS:118
- `document_deliverables/support/row_examples.py`: VERBS:27
- `document_deliverables/support/row_recipe.py`: PAID_ROUTE:77
- `document_deliverables/support/seat_chron_task.py`: PAID_ROUTE:97, LIBRARY_KIND:101
- `document_deliverables/support/seat_stock.py`: SPOOL_PREFIX:55
- `document_deliverables/support/seat_task.py`: PAID_ROUTE:55
- `document_deliverables/support/stock_keeper_state.py`: CODES:47
- `document_deliverables/support/verify_reader.py`: PAID_ROUTE:41
- `document_deliverables/support/work_kind_sitting.py`: PAID_ROUTE:48
- `document_deliverables/support/worker_cli.py`: PAID_ROUTE:84

#### Looks dead, KEEP

- `document_deliverables/support/seat_task.py:82 unbuilt` — the merge check that every switched-on kind has code behind it (ops-machine/tests/test_workrunner_kinds_built.py)

### connectors

#### Zero refs (5, 34 lines)

- `connectors/_sdk/operator_connector_sdk/library/resolver.py:241 resolve_entry` (8) — own file line 311 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/client.py:660 SmokeballClient.delete_webhook_subscription` (5) — name found nowhere else in the repo
- `connectors/smokeball/smokeball_connector/letter_pages.py:74 PagedText` (8) — own file line 682 only (its **all** list)
- `connectors/smokeball/smokeball_connector/readback.py:110 is_shortfall` (2) — own file line 295 only (its **all** list)
- `connectors/smokeball/smokeball_connector/records_orders.py:323 resolve_facility` (11) — own file line 491 only (its **all** list)

#### Test-only refs (35, 527 lines)

- `connectors/_contract/records_contract/batches.py:54 continuation_text` (4) — reached only from tests, via connectors/_contract/tests/test_batches.py; own file line 66 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/_contract/records_contract/both_names.py:128 stored_file` (3) — reached only from tests, via runners/tasks/tasks/drafting/exhibit_stage.py:187 price; own file line 252 only (its **all** list)
- `connectors/_contract/records_contract/file_marks.py:147 read_layout` (8) — reached only from tests, via document_deliverables/support/tests/test_file_marks_writers.py; own file line 456 only (its **all** list)
- `connectors/_contract/records_contract/pages.py:34 _phrase` (21) — reached only from tests, via connectors/_contract/records_contract/pages.py:78 stated
- `connectors/_contract/records_contract/pages.py:66 _loose_range` (10) — reached only from tests, via connectors/_contract/records_contract/pages.py:78 stated
- `connectors/_contract/records_contract/pages.py:78 stated` (19) — reached only from tests, via EMBEDDED packs/law_ca/tests/test_chronology_visit_reviser.py; own file line 108 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/_contract/records_contract/wordxml.py:120 outside_unchanged` (13) — reached only from tests, via packs/law_ca/chronology/update.py:64 _prove; name is common, other uses resolve to other definitions
- `connectors/_sdk/operator_connector_sdk/library/caller.py:271 precedence_problems` (10) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/caller.py:323 record_problems; own file line 448 only (its **all** list)
- `connectors/_sdk/operator_connector_sdk/library/caller.py:323 record_problems` (28) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/caller.py:382 add_to_record; own file line 305 only (not a use of it); name is common, other uses resolve to other definitions
- `connectors/_sdk/operator_connector_sdk/library/caller.py:353 _frame_problems` (10) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/caller.py:323 record_problems
- `connectors/_sdk/operator_connector_sdk/library/caller.py:365 examples_problems` (15) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/caller.py:323 record_problems; own file line 444 only (its **all** list)
- `connectors/_sdk/operator_connector_sdk/library/caller.py:382 add_to_record` (14) — reached only from tests, via runners/tasks/tasks/drafting/library_pick.py:300 ranked; own file line 439 only (its **all** list)
- `connectors/_sdk/operator_connector_sdk/library/caller.py:398 write_record` (9) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/caller.py:382 add_to_record; own file line 450 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/_sdk/operator_connector_sdk/library/memory.py:16 _File` (6) — reached only from tests, via connectors/_sdk/operator_connector_sdk/library/memory.py:39 MemoryLibrary.add; name is common, other uses resolve to other definitions
- `connectors/_sdk/operator_connector_sdk/library/memory.py:24 MemoryLibrary` (73) — reached only from tests, via runners/tasks/tests/test_library_edit.py; own file line 99 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/_sdk/operator_connector_sdk/resolution.py:84 MatterArg` (16) — reached only from tests, via connectors/_sdk/operator_connector_sdk/resolution.py:102 matter_arg; own file line 254 only (its **all** list)
- `connectors/_sdk/operator_connector_sdk/resolution.py:102 matter_arg` (3) — reached only from tests, via connectors/smokeball/tests/test_resolution_gate.py; own file line 260 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/draft_sources.py:89 forget` (3) — reached only from tests, via on passed module connectors/smokeball/tests/test_render_never_hangs.py; own file line 177 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/form_docx.py:305 document_paragraphs` (5) — reached only from tests, via connectors/smokeball/tests/test_rep_letter_form_builder.py; own file line 377 only (its **all** list)
- `connectors/smokeball/smokeball_connector/matter_files.py:103 load_recipients` (19) — reached only from tests, via connectors/smokeball/smokeball_connector/page_finder_tools.py:64 find_pages; own file line 555 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/matter_files.py:257 Request` (4) — reached only from tests, via on passed module connectors/smokeball/tests/test_page_finder.py:263 _staff_seat; name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/matter_files.py:263 parse_requests` (19) — reached only from tests, via connectors/smokeball/smokeball_connector/matter_files.py:427 stage; own file line 557 only (its **all** list)
- `connectors/smokeball/smokeball_connector/matter_files.py:284 parse_pages` (14) — reached only from tests, via on passed module connectors/smokeball/tests/test_page_finder.py:263 _staff_seat; own file line 556 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/matter_files.py:371 spool_dir` (2) — reached only from tests, via connectors/smokeball/smokeball_connector/page_finder_tools.py:64 find_pages; name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/matter_files.py:375 _prune` (8) — reached only from tests, via on passed module connectors/smokeball/tests/test_page_finder.py:263 _staff_seat; name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/matter_files.py:385 spool_write` (15) — reached only from tests, via connectors/smokeball/smokeball_connector/matter_files.py:427 stage; own file line 560 only (its **all** list)
- `connectors/smokeball/smokeball_connector/matter_files.py:402 _fetch_one` (23) — reached only from tests, via connectors/smokeball/smokeball_connector/matter_files.py:427 stage
- `connectors/smokeball/smokeball_connector/matter_files.py:427 stage` (76) — reached only from tests, via on passed module connectors/smokeball/tests/test_page_finder.py:263 _staff_seat; own file line 561 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/outcome_ledger.py:219 observations` (16) — reached only from tests, via connectors/smokeball/tests/test_logic_switches.py; own file line 216 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/page_cut.py:240 cut` (4) — reached only from tests, via connectors/smokeball/tests/test_matter_files.py; own file line 191 only (its **all** list); name is common, other uses resolve to other definitions
- `connectors/smokeball/smokeball_connector/page_finder.py:635 locate_cached` (11) — reached only from tests, via connectors/smokeball/tests/test_page_finder_hook.py; own file line 733 only (its **all** list)
- `connectors/smokeball/smokeball_connector/page_finder.py:648 locate_index` (10) — reached only from tests, via connectors/smokeball/tests/test_page_finder_hook.py; own file line 734 only (its **all** list)
- `connectors/smokeball/smokeball_connector/page_finder_tools.py:57 _for_the_model` (5) — reached only from tests, via connectors/smokeball/smokeball_connector/page_finder_tools.py:64 find_pages
- `connectors/smokeball/smokeball_connector/page_finder_tools.py:64 find_pages` (28) — reached only from tests, via connectors/smokeball/tests/test_page_finder_facts.py; own file line 301 only (its **all** list)
- `connectors/smokeball/smokeball_connector/paper_on_file.py:237 forget` (3) — reached only from tests, via connectors/smokeball/tests/test_paper_on_file.py; own file line 242 only (its **all** list); name is common, other uses resolve to other definitions

#### Unused constants (147)

- `connectors/_contract/records_contract/file_marks.py`: CROCKFORD:107
- `connectors/_contract/records_contract/pages.py`: _WORD:24, _WHOLE_BEFORE:25, _NUM:26, _TO:27, _LIST:28, _END:29, _RANGE:58, _MATTER:63
- `connectors/_sdk/operator_connector_sdk/library/caller.py`: LAYOUT_PRECEDENCE:91, _PRECEDENCE_KEYS:92, FRAME:97, _FRAME_KEYS:98, EXAMPLES:106, EXAMPLE_SOURCES:107, _EXAMPLE_KEYS:108, _EXAMPLE_FILE_KEYS:109, VOICE:112, _OPTIONAL_KEYS:113, _RECORD_KEYS:114, _BASE_KEYS:118
- `connectors/_sdk/operator_connector_sdk/library/copies.py`: MANIFEST_FILES_KEY:45
- `connectors/_sdk/operator_connector_sdk/seat_layout.py`: SPECS:53, ATTACHMENT_SPOOL:13, AUDIT_DB:14, AUDIT_RUN:15, AUDIT_VOLUME_DB:16, BROKER_PYTHON:17, BROKER_ROOT:18, BROKER_SOCKET:19, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, DATA:23, DEMAND_INPUTS:24, DEMAND_QUEUE:25, DRAFTING_INPUTS:26, DRAFTING_QUEUE:27, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_PYTHON:30, HERMES_PYTHON3:31, HERMES_ROOT:32, HERMES_SHA:33, HERMES_VENV:34, INSTALLS:35, KINDS_RUN:36, LITIGATION_BROKER_FIRM_YAML:37, LITIGATION_INPUTS:38, LITIGATION_QUEUE:39, MARKETING_REGISTERS:40, MEDCHRON_FIRM_YAML:41, NEGOTIATION_QUEUE:42, PROFILES:43, REQUESTS_DB:44, SELFTEST_RESULTS:45, SELFTEST_STATE:46, SKILLS:47, SMD_CONFIG:48, SMOKEBALL_BUNDLE:49, SMOKEBALL_EXTRACT_CACHE:50, SMOKEBALL_PYTHON:51, SMOKEBALL_REFRESH_TOKEN:52, TASKS_BIN:54, TASKS_BUNDLE:55, TASKS_DATA:56, TASKS_PAGE_INDEX:57, TASKS_PRICING:58, TASKS_PYTHON:59, TASKS_QUEUE:60, TASKS_RUN:61, TASKS_SPEND_WATCH:62, TASKS_TEXTCACHE:63, VOLUME_CUSTOMER_YAML:64, PATHS:66
- `connectors/smokeball/smokeball_connector/draft_budget.py`: TOOL_TIMEOUT_SECONDS:46, FILING_WINDOW_MIN:58
- `connectors/smokeball/smokeball_connector/event_delete.py`: _ENTRY_KEYS:76
- `connectors/smokeball/smokeball_connector/extract.py`: REASONS:123, METHODS:85
- `connectors/smokeball/smokeball_connector/form_letters.py`: SLEEP:165, READBACK_WAITS:164
- `connectors/smokeball/smokeball_connector/letter_pages.py`: PAGE_TEXT_FLOOR:51
- `connectors/smokeball/smokeball_connector/matter_files.py`: CONFIG_BLOCK:63, SPOOL_DIR_ENV:67, DEFAULT_SPOOL_DIR:68, SPOOL_TTL_SECONDS:69, TOKEN_RE:70, MAX_FILES:76, MAX_TOTAL_BYTES:78, MAX_EXTRACT_PAGES:83, _RANGE_RE:90
- `connectors/smokeball/smokeball_connector/medicals_layout.py`: _PROV_NAME:15
- `connectors/smokeball/smokeball_connector/page_finder_tools.py`: TOOL_NOTE:46
- `connectors/smokeball/smokeball_connector/resolution_token.py`: CODES:87
- `connectors/smokeball/smokeball_connector/seat_layout.py`: CUSTOMER_YAML:22, SPECS:53, TASKS_DATA:56, ATTACHMENT_SPOOL:13, AUDIT_DB:14, AUDIT_RUN:15, AUDIT_VOLUME_DB:16, BROKER_PYTHON:17, BROKER_ROOT:18, BROKER_SOCKET:19, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, DATA:23, DEMAND_INPUTS:24, DEMAND_QUEUE:25, DRAFTING_INPUTS:26, DRAFTING_QUEUE:27, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_PYTHON:30, HERMES_PYTHON3:31, HERMES_ROOT:32, HERMES_SHA:33, HERMES_VENV:34, INSTALLS:35, KINDS_RUN:36, LITIGATION_BROKER_FIRM_YAML:37, LITIGATION_INPUTS:38, LITIGATION_QUEUE:39, MARKETING_REGISTERS:40, MEDCHRON_FIRM_YAML:41, NEGOTIATION_QUEUE:42, PROFILES:43, REQUESTS_DB:44, SELFTEST_RESULTS:45, SELFTEST_STATE:46, SKILLS:47, SMD_CONFIG:48, SMOKEBALL_BUNDLE:49, SMOKEBALL_EXTRACT_CACHE:50, SMOKEBALL_PYTHON:51, SMOKEBALL_REFRESH_TOKEN:52, TASKS_BIN:54, TASKS_BUNDLE:55, TASKS_PRICING:58, TASKS_PYTHON:59, TASKS_QUEUE:60, TASKS_RUN:61, TASKS_SPEND_WATCH:62, TASKS_TEXTCACHE:63, VOLUME_CUSTOMER_YAML:64, PATHS:66
- `connectors/smokeball/smokeball_connector/unplaced.py`: CODES:42

#### Looks dead, KEEP

- `connectors/_sdk/operator_connector_sdk/library/ledger.py:194 AcceptanceInvalid` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:316 slot_problems` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:545 _entry_json` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:592 dump_ledger` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:605 accept` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:648 _listed_key` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/_sdk/operator_connector_sdk/library/ledger.py:652 _add_listed` — copied file; the same code is used in hermes-smd-overlay/shared/library_ledger.py
- `connectors/msgraph-mail/msgraph_mail_connector/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py
- `connectors/smokeball/smokeball_connector/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py

### safety_substrate

#### Test-only refs (3, 881 lines)

- `safety_substrate/invariants/spec_dir_ownership.py:314 run` (10) — reached only from tests, via safety_substrate/tests/test_spec_dir_ownership.py; own file line 331 only (its **all** list); name is common, other uses resolve to other definitions
- `safety_substrate/refusal.py:1 WHOLE FILE` (510) — reached only from tests, via safety_substrate/tests/test_refusal.py
- `safety_substrate/trust_ceiling_log.py:1 WHOLE FILE` (361) — reached only from tests, via safety_substrate/tests/test_trust_ceiling_log.py

### adapter

#### Zero refs (1, 3 lines)

- `adapter/evidence/packet.py:276 _iso_utc` (3) — name is common, other uses resolve to other definitions

#### Test-only refs (22, 691 lines)

- `adapter/audit_log.py:696 HttpD1Executor` (49) — reached only from tests, via adapter/tests/test_namespace_surface_lockdown.py
- `adapter/audit_log.py:793 SuppressedWakeWriter` (125) — reached only from tests, via skills/deadline-miss-escalator/test_escalator_pre_run.py; own file line 964 only (its **all** list); name is common, other uses resolve to other definitions
- `adapter/audit_log.py:925 writer_from_env` (19) — reached only from tests, via adapter/d1_env.py:34 namespaced_executor_from_env; own file line 965 only (its **all** list)
- `adapter/d1_env.py:34 namespaced_executor_from_env` (41) — reached only from tests, via DOTTED adapter/tests/test_namespace_surface_lockdown.py; own file line 87 only (its **all** list); name is common, other uses resolve to other definitions
- `adapter/d1_env.py:77 _require_env` (8) — reached only from tests, via adapter/d1_env.py:34 namespaced_executor_from_env; name is common, other uses resolve to other definitions
- `adapter/evidence/signing.py:102 SigningResult` (17) — reached only from tests, via adapter/evidence/signing.py:195 sign_manifest_bytes
- `adapter/evidence/signing.py:121 _unsigned` (8) — reached only from tests, via adapter/evidence/signing.py:195 sign_manifest_bytes
- `adapter/evidence/signing.py:136 signing_configured` (4) — reached only from tests, via adapter/evidence/tests/test_signing.py
- `adapter/evidence/signing.py:195 sign_manifest_bytes` (17) — reached only from tests, via adapter/evidence/tests/test_signing.py
- `adapter/namespace_assertion.py:142 _validate_slug` (8) — reached only from tests, via adapter/namespace_assertion.py:301 NamespacedD1Executor.**init**; name is common, other uses resolve to other definitions
- `adapter/namespace_assertion.py:157 NamespaceAssertionError` (31) — reached only from tests, via adapter/namespace_assertion.py:312 NamespacedD1Executor.execute; own file line 643 only (its **all** list); name is common, other uses resolve to other definitions
- `adapter/namespace_assertion.py:213 _emit_violation_audit` (47) — reached only from tests, via adapter/namespace_assertion.py:312 NamespacedD1Executor.execute
- `adapter/namespace_assertion.py:267 _Executor` (2) — reached only from tests, via adapter/namespace_assertion.py:301 NamespacedD1Executor.**init**; name is common, other uses resolve to other definitions
- `adapter/namespace_assertion.py:283 NamespacedD1Executor` (74) — reached only from tests, via adapter/d1_env.py:34 namespaced_executor_from_env; own file line 644 only (its **all** list); name is common, other uses resolve to other definitions
- `adapter/namespace_assertion.py:373 _R2Client` (4) — reached only from tests, via adapter/namespace_assertion.py:486 NamespacedR2Client.**init**
- `adapter/namespace_assertion.py:379 _R2KeyDecision` (5) — reached only from tests, via adapter/namespace_assertion.py:386 _classify_r2_key
- `adapter/namespace_assertion.py:386 _classify_r2_key` (81) — reached only from tests, via adapter/namespace_assertion.py:497 NamespacedR2Client._assert_key
- `adapter/namespace_assertion.py:469 NamespacedR2Client` (57) — reached only from tests, via adapter/tests/test_namespace_assertion.py; own file line 645 only (its **all** list); name is common, other uses resolve to other definitions
- `adapter/namespace_assertion.py:540 _VectorizeClient` (6) — reached only from tests, via adapter/namespace_assertion.py:599 NamespacedVectorizeClient.**init**
- `adapter/namespace_assertion.py:548 _IndexDecision` (5) — reached only from tests, via adapter/namespace_assertion.py:555 _classify_index_name
- `adapter/namespace_assertion.py:555 _classify_index_name` (32) — reached only from tests, via adapter/namespace_assertion.py:610 NamespacedVectorizeClient._assert_index
- `adapter/namespace_assertion.py:589 NamespacedVectorizeClient` (51) — reached only from tests, via adapter/tests/test_namespace_assertion.py; own file line 646 only (its **all** list); name is common, other uses resolve to other definitions

#### Unused constants (7)

- `adapter/evidence/pdf.py`: MARGIN_RIGHT:39, SECTION_GAP:50
- `adapter/evidence/signing.py`: ALGORITHM_UNSIGNED:82
- `adapter/namespace_assertion.py`: _SLUG_PATTERN:139, _HERMES_BINDING_TOKEN:279, _VAULTS_PATH_TOKEN:280, _ALLOWED_INDEX_SUFFIXES:537

#### Looks dead, KEEP

- `adapter/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py

### bin

#### Test-only refs (5, 21 lines)

- `bin/lib/machine_credential.py:60 verify` (3) — reached only from tests, via bin/tests/test_machine_credential.py; name is common, other uses resolve to other definitions
- `bin/lib/machine_credential.py:99 count_sql` (5) — reached only from tests, via bin/tests/test_machine_credential.py
- `bin/lib/miss_derive.py:363 misses_from_rows` (2) — reached only from tests, via bin/tests/test_miss_work_kinds.py; own file line 367 only (its **all** list)
- `bin/lib/secret_custody.py:312 placeholder_for` (3) — reached only from tests, via bin/tests/test_secret_custody.py
- `bin/spec_fixed_strings.py:247 approved_strings` (8) — reached only from tests, via bin/tests/test_spec_fixed_strings.py; name is common, other uses resolve to other definitions

#### Unused constants (58)

- `bin/lib/decommission_backends.py`: CUSTOMER_CONFIG_BUCKET:156
- `bin/lib/decommission_console.py`: CONSOLE_SEAT_TABLES:47
- `bin/lib/fleet/fly.py`: EXEC_COMMAND_MAX:83
- `bin/lib/miss_signature.py`: Ancestor:74
- `bin/lib/seat_bound.py`: timeout_words:17
- `bin/lib/seat_layout.py`: ATTACHMENT_SPOOL:13, AUDIT_DB:14, AUDIT_RUN:15, AUDIT_VOLUME_DB:16, BROKER_PYTHON:17, BROKER_ROOT:18, BROKER_SOCKET:19, CASEWORK_LEDGER:20, CONNECTORS_ROOT:21, DATA:23, DEMAND_INPUTS:24, DEMAND_QUEUE:25, DRAFTING_INPUTS:26, DRAFTING_QUEUE:27, ESCALATION_LEDGER:28, HERMES_PLAYWRIGHT:29, HERMES_PYTHON:30, HERMES_PYTHON3:31, HERMES_ROOT:32, HERMES_SHA:33, HERMES_VENV:34, INSTALLS:35, KINDS_RUN:36, LITIGATION_BROKER_FIRM_YAML:37, LITIGATION_INPUTS:38, LITIGATION_QUEUE:39, MARKETING_REGISTERS:40, MEDCHRON_FIRM_YAML:41, NEGOTIATION_QUEUE:42, PROFILES:43, REQUESTS_DB:44, SELFTEST_RESULTS:45, SELFTEST_STATE:46, SKILLS:47, SMD_CONFIG:48, SMOKEBALL_BUNDLE:49, SMOKEBALL_PYTHON:51, SMOKEBALL_REFRESH_TOKEN:52, TASKS_BIN:54, TASKS_BUNDLE:55, TASKS_PRICING:58, TASKS_PYTHON:59, TASKS_QUEUE:60, TASKS_RUN:61, TASKS_SPEND_WATCH:62, TASKS_TEXTCACHE:63, VOLUME_CUSTOMER_YAML:64, PATHS:66, CUSTOMER_YAML:22, SPECS:53
- `bin/lib/secret_custody.py`: ALL_CLASSES:48
- `bin/lib/send_verify.py`: CANON_VECTORS_PATH:169
- `bin/spec_fixed_strings.py`: _SENTENCE_SPLIT:143

#### Looks dead, KEEP

- `bin/lib/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py
- `bin/lib/secret_custody.py:306 looks_like_placeholder` — used by assert_no_real_customer_secret
- `bin/lib/secret_custody.py:317 assert_no_real_customer_secret` — a guard the tests call by design
- `bin/lib/work_kinds.py:195 both_actions` — copied file; the same code is used in adapter/work_kinds.py

### skills

#### Test-only refs (13, 178 lines)

- `skills/client-verification-tracker/render.py:177 render_chase` (10) — reached only from tests, via on passed module skills/client-verification-tracker/test_render_envelope.py; name is common, other uses resolve to other definitions
- `skills/client-verification-tracker/render.py:189 authored_return_link` (20) — reached only from tests, via on passed module skills/client-verification-tracker/test_render_envelope.py
- `skills/client-verification-tracker/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/deadline-miss-escalator/casework_ledger.py:329 pending_decisions` (3) — reached only from tests, via skills/deadline-miss-escalator/test_render_routing.py; name is common, other uses resolve to other definitions
- `skills/deadline-miss-escalator/casework_ledger.py:334 needs_mention` (12) — reached only from tests, via skills/deadline-miss-escalator/test_render_routing.py; name is common, other uses resolve to other definitions
- `skills/deadline-miss-escalator/casework_ledger.py:348 is_kept_quiet` (5) — reached only from tests, via skills/deadline-miss-escalator/test_render_routing.py; name is common, other uses resolve to other definitions
- `skills/deadline-miss-escalator/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/lien-ledger-tracker/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/medical-records-chaser/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/operator-help/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/post-intake-daily-list/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/records-order-chase/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions
- `skills/statute-watch/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions

#### Unused constants (13)

- `skills/client-verification-tracker/render.py`: _CHASE_TEMPLATE:167
- `skills/deadline-miss-escalator/pre_run.py`: _parse_iso_date:1122
- `skills/lien-ledger-tracker/pre_run.py`: STALL_SOURCE_PREFIX:175, ACTION_SURFACE_STALL:388, ACTION_SUPPRESS:390, _handoff_values:805, _is_iso_day:808
- `skills/medical-records-chaser/pre_run.py`: STALL_SOURCE_PREFIX:151, ACTION_SUPPRESS:264, _handoff_values:503, _is_iso_day:506, _parse_iso_date:673
- `skills/post-intake-daily-list/pre_run.py`: PLACED_CHECK:58

#### Looks dead, KEEP

- `skills/daily-needs-you-digest/escalation_ledger.py:127 _now_iso` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:291 make_event` — copied file; the same code is used in skills/client-verification-tracker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:323 serialize_event` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:513 is_pre_identity_epoch` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:538 _validate_acked_by` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:577 _validate_determination` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:611 _refuse_foreign_ack_token` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:628 validate_append` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:759 _ulid` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:769 stamp_event` — copied file; the same code is used in workspace_broker/escalation_ledger.py
- `skills/daily-needs-you-digest/escalation_ledger.py:779 append_line` — copied file; the same code is used in workspace_broker/escalation_ledger.py

### templates

#### Test-only refs (3, 89 lines)

- `templates/drafting/ledger.py:111 record` (32) — reached only from tests, via EMBEDDED templates/tests/test_gateway_liveness_supervisor.py; name is common, other uses resolve to other definitions
- `templates/drafting/ledger.py:303 append_calibration` (41) — reached only from tests, via on passed module templates/drafting/tests/test_ledger.py
- `templates/skill_helpers.py:90 local_day` (16) — reached only from tests, via on passed module STR tests/test_skill_helpers_sync.py; name is common, other uses resolve to other definitions

#### Unused constants (16)

- `templates/drafting/advertising_rules_channels.py`: _FIRM_REF:41, _sentences:51, _plain:52
- `templates/drafting/advertising_rules_identity.py`: _FIRM_REF:42, _sentences:52, _plain:53
- `templates/drafting/advertising_rules_posts.py`: _FIRM_REF:41, _sentences:51, _plain:52, _NAMED_ENTITY:209
- `templates/drafting/advertising_rules_results.py`: _FIRM_REF:41, _sentences:51, _plain:52
- `templates/drafting/advertising_rules_reviews.py`: _FIRM_REF:39, _sentences:49, _plain:50

### ops-machine

Nothing dead found.

### packs

#### Zero refs (5, 36 lines)

- `packs/law_ca/chronology/cite_files.py:113 mapped_text` (8) — own file line 150 only (its **all** list)
- `packs/law_ca/chronology/facts/write.py:198 _of` (2) — name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/write.py:281 repeats` (2) — own file line 286 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/task.py:56 _revising` (2) — name found nowhere else in the repo
- `packs/law_ca/documents/format_numbering.py:120 Numbering.id_for` (22) — name found nowhere else in the repo

#### Test-only refs (18, 124 lines)

- `packs/law_ca/chronology/cut/api.py:207 visits` (5) — reached only from tests, via packs/law_ca/tests/test_chronology_cut_api.py; own file line 99 only (not a use of it); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/reading.py:199 key_fields` (4) — reached only from tests, via packs/law_ca/tests/test_chron_facts_reading.py; own file line 241 only (its **all** list)
- `packs/law_ca/chronology/facts/write.py:138 _words_of` (2) — reached only from tests, via packs/law_ca/chronology/facts/write.py:142 in_paragraph; name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/write.py:142 in_paragraph` (14) — reached only from tests, via packs/law_ca/tests/test_chron_facts_write.py; own file line 286 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/write.py:202 unstated` (3) — reached only from tests, via packs/law_ca/tests/test_chron_facts_write.py; own file line 286 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/write.py:268 entry` (6) — reached only from tests, via packs/law_ca/tests/test_chron_facts_write.py; own file line 286 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/facts/write.py:276 cite_words` (3) — reached only from tests, via packs/law_ca/tests/test_chron_facts_write.py; own file line 285 only (its **all** list)
- `packs/law_ca/chronology/pagecheck/check.py:98 by_class` (5) — reached only from tests, via named in runners/tasks/tests/test_litigation_rehearse.py; own file line 241 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/pagecheck/request.py:121 same_date` (5) — reached only from tests, via packs/law_ca/tests/pagecheck_names.py; own file line 139 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/pagecheck/rules.py:283 coverage` (4) — reached only from tests, via packs/law_ca/tests/pagecheck_names.py; own file line 289 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/short_form.py:116 check_base` (3) — reached only from tests, via packs/law_ca/tests/test_chronology_short_form.py; own file line 121 only (its **all** list)
- `packs/law_ca/chronology/table.py:47 Table` (15) — reached only from tests, via packs/law_ca/chronology/update.py:64 _prove; own file line 24 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/table.py:64 find` (9) — reached only from tests, via packs/law_ca/tests/test_chronology_table_spans.py; own file line 28 only (its **all** list); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/table.py:100 replace_data` (5) — reached only from tests, via packs/law_ca/tests/test_chronology_table_spans.py; own file line 32 only (its **all** list)
- `packs/law_ca/chronology/update.py:21 Unchanged` (2) — reached only from tests, via packs/law_ca/tests/test_chronology_table_spans.py; name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/update.py:46 insert` (16) — reached only from tests, via packs/law_ca/tests/test_chronology_table_spans.py; own file line 42 only (not a use of it); name is common, other uses resolve to other definitions
- `packs/law_ca/chronology/update.py:64 _prove` (19) — reached only from tests, via packs/law_ca/tests/test_chronology_table_spans.py; name is common, other uses resolve to other definitions
- `packs/law_ca/documents/revise/units.py:105 Units.sections_named` (4) — reached only from tests, via packs/law_ca/tests/test_revise_units.py

#### Unused constants (7)

- `packs/law_ca/chronology/common.py`: WRITE_CEILING_MICROS:33, CHECK_CEILING_MICROS:34, CHECK_TIMEOUT_S:52
- `packs/law_ca/chronology/facts/check.py`: VERDICTS:246
- `packs/law_ca/chronology/pagecheck/check.py`: HOLD_CLASSES:42, REPAIR_CLASSES:44
- `packs/law_ca/chronology/pagecheck/entry.py`: RESIDUAL:63

### other

#### Looks dead, KEEP

- `rehearsal/seat_config.py:92 changed_level` — copied file; the same code is used in hermes-smd-overlay/shared/seat_config.py

## Looks dead but loaded by name: KEEP

- `runners/tasks/tasks/demand/facts.py` (the parts used) — document_deliverables/support/seat_matter_record.py:38
- `runners/tasks/tasks/drafting/asked.py` — import_module in filed_answers.py:50,142,173
- `document_deliverables` `op_*` — getattr, support/seat_calls.py:286; `dry_*` — dry_sitting.py:205; `rh_*` — rehearse_seat.py:142. I found no literal caller for op_chron_progress, op_chron_end, op_litigation_release, op_litigation_end, op_negotiation_take/progress/release/end: undetermined, kept
- `packs/law_ca/kinds/*/plugin.py` and `runs/reference/kinds/*/plugin.py` — runs/core/registry.py:108
- `document_deliverables/plumbing/ops.py:37 __getattr__` — module attribute hook used by finish.py, reply.py, files.py, library.py, thread.py
- `runners/tasks/tasks/library_setup` and `firmbase` command modules — tasks/**main**.py:250 _LAZY
- `icd_fetch.vendor` — bin/lib/medchron-vendor-icd.sh:41
- `bin` secret_shape.check_staged_secret — stage_shape_gate.py:23,41; deadline_replies.rows — seat-readiness.py:434; git_pathspecs — fleet/ordering.py:45
- `classify_authored`, `materialize_credential` — templates/entrypoint-mailbox-keeper.sh:47,51
- skills/deadline-miss-escalator routing functions — dispatch_envelope.py:180,470
- overlay calendar_inbox.mark — calendar plugin **init**.py:314; reply plugin siblings — its **init**.py:152-155
- workspace_broker `_METHODS` — establish_verbs.py:84
- connectors `@tool` functions in every server.py — MCP registration

## Tests

### Whole files left testing only deleted code

Every operator/ name these use is on the delete list.

- `runners/tasks/tests/test_drafting_caption_source.py` (81 lines, 4 tests)
- `runners/tasks/tests/test_drafting_demand_contract.py` (22 lines, 1 tests)
- `runners/tasks/tests/test_drafting_revise_reader.py` (268 lines, 14 tests)
- `runners/tasks/tests/test_drafting_rule_set_types.py` (193 lines, 7 tests)
- `runners/tasks/tests/test_drafting_served_find_drawn_form.py` (47 lines, 1 tests)
- `runners/tasks/tests/test_drafting_served_proof.py` (141 lines, 8 tests)
- `runners/tasks/tests/test_drafting_settle.py` (114 lines, 8 tests)
- `runners/tasks/tests/test_forms_answers.py` (98 lines, 5 tests)
- `runners/tasks/tests/test_pull_takes_a_file_edited_since_listing.py` (72 lines, 3 tests)
- `runners/tasks/tests/test_review_output_budget.py` (60 lines, 2 tests)
- `runners/tasks/tests/test_vision_seed.py` (153 lines, 8 tests)

### Every test in the file touches deleted code, but it also uses live helpers (30 files, 6,124 lines)

Read each: most go whole.

- `adapter/evidence/tests/test_signing.py` (156 lines, 8 tests)
- `adapter/tests/test_namespace_adoption.py` (136 lines, 4 tests)
- `adapter/tests/test_namespace_assertion.py` (520 lines, 29 tests)
- `bin/tests/test_boot_from_the_image_before.py` (161 lines, 2 tests)
- `connectors/_sdk/tests/test_library_resolver.py` (241 lines, 17 tests)
- `connectors/_sdk/tests/test_resolution_gate.py` (331 lines, 19 tests)
- `document_deliverables/support/tests/test_form_sets_fill.py` (166 lines, 4 tests)
- `runners/tasks/tests/test_attorney_voice.py` (201 lines, 3 tests)
- `runners/tasks/tests/test_chronology_cut_short.py` (209 lines, 7 tests)
- `runners/tasks/tests/test_drafting_caption_fix.py` (196 lines, 10 tests)
- `runners/tasks/tests/test_drafting_exhibits_price_review.py` (37 lines, 1 tests)
- `runners/tasks/tests/test_drafting_exhibits_task.py` (110 lines, 3 tests)
- `runners/tasks/tests/test_drafting_format_key_home.py` (28 lines, 3 tests)
- `runners/tasks/tests/test_drafting_hold_firm_switch.py` (50 lines, 2 tests)
- `runners/tasks/tests/test_drafting_library_pick.py` (138 lines, 3 tests)
- `runners/tasks/tests/test_drafting_served_find.py` (163 lines, 2 tests)
- `runners/tasks/tests/test_drafting_unit_writer.py` (53 lines, 2 tests)
- `runners/tasks/tests/test_firmbase_markers.py` (118 lines, 5 tests)
- `runners/tasks/tests/test_forms_answer_stage.py` (78 lines, 1 tests)
- `runners/tasks/tests/test_forms_box_read.py` (348 lines, 20 tests)
- `runners/tasks/tests/test_forms_checked.py` (47 lines, 5 tests)
- `runners/tasks/tests/test_forms_read_found.py` (222 lines, 12 tests)
- `runners/tasks/tests/test_medchron_overage_standing.py` (89 lines, 2 tests)
- `runners/tasks/tests/test_model_fact_goldens.py` (327 lines, 3 tests)
- `runners/tasks/tests/test_page_memory_bounded.py` (297 lines, 7 tests)
- `runners/tasks/tests/test_paid_stages.py` (265 lines, 5 tests)
- `runners/tasks/tests/test_vision_pool.py` (148 lines, 3 tests)
- `runners/tasks/tests/test_vision_text_layer_failures.py` (65 lines, 4 tests)
- `safety_substrate/tests/test_refusal.py` (616 lines, 17 tests)
- `safety_substrate/tests/test_trust_ceiling_log.py` (608 lines, 21 tests)

### Partly affected

| Test file                                                       | Tests that only test deleted code (lines) | Tests that mix |
| --------------------------------------------------------------- | ----------------------------------------- | -------------- |
| bin/tests/test_customer_yaml_block_conformance.py               | 0 (0)                                     | 2              |
| bin/tests/test_fleet_busy.py                                    | 0 (0)                                     | 1              |
| bin/tests/test_machine_credential.py                            | 0 (0)                                     | 3              |
| bin/tests/test_miss_collect.py                                  | 0 (0)                                     | 5              |
| bin/tests/test_miss_learn.py                                    | 0 (0)                                     | 4              |
| bin/tests/test_miss_work_kinds.py                               | 0 (0)                                     | 2              |
| bin/tests/test_seat_reads_both_names.py                         | 1 (7)                                     | 1              |
| bin/tests/test_secret_custody.py                                | 0 (0)                                     | 3              |
| connectors/_contract/tests/test_batches.py                      | 1 (4)                                     | 0              |
| connectors/_contract/tests/test_both_names.py                   | 0 (0)                                     | 1              |
| connectors/_contract/tests/test_file_marks.py                   | 0 (0)                                     | 4              |
| connectors/_sdk/tests/test_library_caller.py                    | 0 (0)                                     | 15             |
| connectors/_sdk/tests/test_library_copies.py                    | 0 (0)                                     | 5              |
| connectors/_sdk/tests/test_library_examples_ledger.py           | 0 (0)                                     | 2              |
| connectors/_sdk/tests/test_library_ledger.py                    | 0 (0)                                     | 1              |
| connectors/_sdk/tests/test_library_readers.py                   | 0 (0)                                     | 1              |
| connectors/smokeball/tests/test_conformance.py                  | 0 (0)                                     | 1              |
| connectors/smokeball/tests/test_form_letters.py                 | 0 (0)                                     | 7              |
| connectors/smokeball/tests/test_health_notice_and_sr1.py        | 0 (0)                                     | 23             |
| connectors/smokeball/tests/test_letter_pages.py                 | 0 (0)                                     | 2              |
| connectors/smokeball/tests/test_letter_tools.py                 | 0 (0)                                     | 1              |
| connectors/smokeball/tests/test_library_pick.py                 | 0 (0)                                     | 16             |
| connectors/smokeball/tests/test_logic_switches.py               | 0 (0)                                     | 10             |
| connectors/smokeball/tests/test_matter_files.py                 | 16 (149)                                  | 6              |
| connectors/smokeball/tests/test_page_finder.py                  | 2 (11)                                    | 1              |
| connectors/smokeball/tests/test_page_finder_facts.py            | 1 (9)                                     | 0              |
| connectors/smokeball/tests/test_page_finder_hook.py             | 0 (0)                                     | 3              |
| connectors/smokeball/tests/test_page_finder_purge.py            | 0 (0)                                     | 1              |
| connectors/smokeball/tests/test_paper_on_file.py                | 0 (0)                                     | 4              |
| connectors/smokeball/tests/test_render_never_hangs.py           | 0 (0)                                     | 2              |
| connectors/smokeball/tests/test_rep_letter_form_builder.py      | 0 (0)                                     | 1              |
| connectors/smokeball/tests/test_resolution_gate.py              | 0 (0)                                     | 7              |
| connectors/smokeball/tests/test_unplaced.py                     | 0 (0)                                     | 28             |
| connectors/smokeball/tests/test_vision_extraction.py            | 0 (0)                                     | 2              |
| document_deliverables/runs/tests/test_crashpoint.py             | 0 (0)                                     | 1              |
| document_deliverables/runs/tests/test_executor.py               | 0 (0)                                     | 1              |
| document_deliverables/runs/tests/test_responses.py              | 0 (0)                                     | 1              |
| document_deliverables/support/tests/test_case_class.py          | 0 (0)                                     | 2              |
| document_deliverables/support/tests/test_check_agent.py         | 1 (14)                                    | 1              |
| document_deliverables/support/tests/test_check_retrieval.py     | 0 (0)                                     | 2              |
| document_deliverables/support/tests/test_check_review.py        | 1 (7)                                     | 0              |
| document_deliverables/support/tests/test_facts_plants.py        | 0 (0)                                     | 1              |
| document_deliverables/support/tests/test_file_marks_writers.py  | 0 (0)                                     | 2              |
| document_deliverables/support/tests/test_handed.py              | 1 (4)                                     | 0              |
| document_deliverables/support/tests/test_lead_says_closed.py    | 0 (0)                                     | 1              |
| document_deliverables/support/tests/test_seat_release_guard.py  | 0 (0)                                     | 1              |
| document_deliverables/support/tests/test_stock_keeper_state.py  | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_advertising_gate_faults.py        | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_advertising_gate_outbound.py      | 0 (0)                                     | 11             |
| hermes-smd-overlay/tests/test_audit_joins.py                    | 1 (13)                                    | 0              |
| hermes-smd-overlay/tests/test_audit_vocabulary_completeness.py  | 1 (13)                                    | 0              |
| hermes-smd-overlay/tests/test_consumes_conformance.py           | 2 (16)                                    | 0              |
| hermes-smd-overlay/tests/test_drafting_tools.py                 | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_firm_inputs_applier.py            | 0 (0)                                     | 2              |
| hermes-smd-overlay/tests/test_gate_unusable_secret.py           | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_heartbeat.py                      | 5 (36)                                    | 0              |
| hermes-smd-overlay/tests/test_identifier_filter.py              | 1 (3)                                     | 1              |
| hermes-smd-overlay/tests/test_inbound.py                        | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_inbound_message.py                | 1 (5)                                     | 1              |
| hermes-smd-overlay/tests/test_layout_reach.py                   | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_layout_rules.py                   | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_learned_items.py                  | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_mcp_channel.py                    | 11 (98)                                   | 0              |
| hermes-smd-overlay/tests/test_mcp_tool_names.py                 | 0 (0)                                     | 2              |
| hermes-smd-overlay/tests/test_msgraph_spool_message.py          | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_policy_matrix.py                  | 0 (0)                                     | 2              |
| hermes-smd-overlay/tests/test_provenance.py                     | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_provenance_sources.py             | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_read_volume_gate_placement.py     | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_recipient_aware_send.py           | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_recipient_classifier.py           | 0 (0)                                     | 25             |
| hermes-smd-overlay/tests/test_rep_desk.py                       | 1 (3)                                     | 0              |
| hermes-smd-overlay/tests/test_rule_reader_registry.py           | 1 (17)                                    | 1              |
| hermes-smd-overlay/tests/test_sealed_reader.py                  | 0 (0)                                     | 5              |
| hermes-smd-overlay/tests/test_seat_facts.py                     | 0 (0)                                     | 2              |
| hermes-smd-overlay/tests/test_send_outcome_unknown.py           | 0 (0)                                     | 2              |
| hermes-smd-overlay/tests/test_settlement_statement_rules.py     | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_space_delivery_subject.py         | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_stated_rules.py                   | 0 (0)                                     | 1              |
| hermes-smd-overlay/tests/test_webhook_read_surface.py           | 0 (0)                                     | 3              |
| hermes-smd-overlay/tests/test_whole_email_hold.py               | 0 (0)                                     | 1              |
| packs/law_ca/tests/test_chron_facts_check.py                    | 0 (0)                                     | 1              |
| packs/law_ca/tests/test_chron_facts_reading.py                  | 0 (0)                                     | 1              |
| packs/law_ca/tests/test_chron_facts_write.py                    | 0 (0)                                     | 11             |
| packs/law_ca/tests/test_chronology_cut_api.py                   | 3 (14)                                    | 3              |
| packs/law_ca/tests/test_chronology_short_form.py                | 1 (9)                                     | 0              |
| packs/law_ca/tests/test_chronology_table_spans.py               | 0 (0)                                     | 2              |
| runners/tasks/tests/test_arrivals.py                            | 2 (9)                                     | 4              |
| runners/tasks/tests/test_demand_firm_names.py                   | 0 (0)                                     | 1              |
| runners/tasks/tests/test_demand_library_stock.py                | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_attorneys.py                  | 1 (6)                                     | 0              |
| runners/tasks/tests/test_drafting_authored_inputs.py            | 0 (0)                                     | 6              |
| runners/tasks/tests/test_drafting_brief_base.py                 | 0 (0)                                     | 4              |
| runners/tasks/tests/test_drafting_briefpage.py                  | 3 (39)                                    | 0              |
| runners/tasks/tests/test_drafting_citations.py                  | 3 (13)                                    | 1              |
| runners/tasks/tests/test_drafting_counts.py                     | 15 (131)                                  | 4              |
| runners/tasks/tests/test_drafting_deliver_by_smd.py             | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_discovery_groundwork.py       | 1 (5)                                     | 3              |
| runners/tasks/tests/test_drafting_endings.py                    | 2 (10)                                    | 4              |
| runners/tasks/tests/test_drafting_evidence_work_kind.py         | 1 (14)                                    | 3              |
| runners/tasks/tests/test_drafting_exemplar_gate.py              | 0 (0)                                     | 5              |
| runners/tasks/tests/test_drafting_exemplar_gate_rules.py        | 0 (0)                                     | 6              |
| runners/tasks/tests/test_drafting_exhibits_cap.py               | 0 (0)                                     | 6              |
| runners/tasks/tests/test_drafting_exhibits_ink_review.py        | 0 (0)                                     | 2              |
| runners/tasks/tests/test_drafting_exhibits_rehearsal5.py        | 0 (0)                                     | 3              |
| runners/tasks/tests/test_drafting_exhibits_rules.py             | 0 (0)                                     | 3              |
| runners/tasks/tests/test_drafting_exhibits_scale.py             | 0 (0)                                     | 4              |
| runners/tasks/tests/test_drafting_exhibits_stage.py             | 1 (15)                                    | 42             |
| runners/tasks/tests/test_drafting_firm_rules.py                 | 6 (39)                                    | 9              |
| runners/tasks/tests/test_drafting_format_check.py               | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_library_examples.py           | 0 (0)                                     | 2              |
| runners/tasks/tests/test_drafting_no_hand_filing.py             | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_page_limits.py                | 2 (11)                                    | 7              |
| runners/tasks/tests/test_drafting_parties.py                    | 1 (11)                                    | 1              |
| runners/tasks/tests/test_drafting_prior_draft.py                | 0 (0)                                     | 3              |
| runners/tasks/tests/test_drafting_proof_findings.py             | 17 (164)                                  | 2              |
| runners/tasks/tests/test_drafting_request_additions.py          | 0 (0)                                     | 8              |
| runners/tasks/tests/test_drafting_response_scope.py             | 0 (0)                                     | 6              |
| runners/tasks/tests/test_drafting_review.py                     | 4 (48)                                    | 0              |
| runners/tasks/tests/test_drafting_revise.py                     | 0 (0)                                     | 3              |
| runners/tasks/tests/test_drafting_revise_layout.py              | 1 (5)                                     | 5              |
| runners/tasks/tests/test_drafting_revise_proof.py               | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_rulebook.py                   | 2 (7)                                     | 0              |
| runners/tasks/tests/test_drafting_served.py                     | 1 (5)                                     | 3              |
| runners/tasks/tests/test_drafting_served_continuation.py        | 1 (10)                                    | 0              |
| runners/tasks/tests/test_drafting_served_form.py                | 0 (0)                                     | 3              |
| runners/tasks/tests/test_drafting_served_holds.py               | 1 (5)                                     | 0              |
| runners/tasks/tests/test_drafting_served_ours.py                | 12 (114)                                  | 0              |
| runners/tasks/tests/test_drafting_served_settles.py             | 6 (61)                                    | 1              |
| runners/tasks/tests/test_drafting_set_package.py                | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_subpart_indent.py             | 1 (3)                                     | 5              |
| runners/tasks/tests/test_drafting_uncoded_rule_stop.py          | 0 (0)                                     | 1              |
| runners/tasks/tests/test_drafting_units.py                      | 23 (195)                                  | 2              |
| runners/tasks/tests/test_firm_frame.py                          | 8 (54)                                    | 19             |
| runners/tasks/tests/test_firm_wording.py                        | 0 (0)                                     | 8              |
| runners/tasks/tests/test_firmbase.py                            | 1 (13)                                    | 10             |
| runners/tasks/tests/test_firmbase_markers_word_saved.py         | 1 (8)                                     | 0              |
| runners/tasks/tests/test_firmbase_own_papers.py                 | 2 (5)                                     | 0              |
| runners/tasks/tests/test_firmbase_split_fill.py                 | 0 (0)                                     | 9              |
| runners/tasks/tests/test_firmbase_uploader.py                   | 0 (0)                                     | 2              |
| runners/tasks/tests/test_forms_checkbox.py                      | 3 (25)                                    | 6              |
| runners/tasks/tests/test_forms_render_checks.py                 | 0 (0)                                     | 9              |
| runners/tasks/tests/test_forms_vector.py                        | 0 (0)                                     | 12             |
| runners/tasks/tests/test_handed_attach.py                       | 0 (0)                                     | 1              |
| runners/tasks/tests/test_hold_classes.py                        | 0 (0)                                     | 1              |
| runners/tasks/tests/test_layout_precedence.py                   | 2 (20)                                    | 0              |
| runners/tasks/tests/test_library_callers.py                     | 0 (0)                                     | 2              |
| runners/tasks/tests/test_library_edit.py                        | 0 (0)                                     | 4              |
| runners/tasks/tests/test_library_setup_accept.py                | 0 (0)                                     | 1              |
| runners/tasks/tests/test_litigation_events.py                   | 0 (0)                                     | 1              |
| runners/tasks/tests/test_litigation_extract_memory.py           | 0 (0)                                     | 1              |
| runners/tasks/tests/test_litigation_pause_filing.py             | 0 (0)                                     | 2              |
| runners/tasks/tests/test_litigation_people.py                   | 0 (0)                                     | 1              |
| runners/tasks/tests/test_litigation_reassign_writes.py          | 1 (10)                                    | 0              |
| runners/tasks/tests/test_litigation_rehearse.py                 | 0 (0)                                     | 1              |
| runners/tasks/tests/test_litigation_upcoming.py                 | 1 (3)                                     | 1              |
| runners/tasks/tests/test_litigation_workspace.py                | 0 (0)                                     | 9              |
| runners/tasks/tests/test_litigation_workspace_route.py          | 0 (0)                                     | 8              |
| runners/tasks/tests/test_llm_ledger.py                          | 4 (55)                                    | 3              |
| runners/tasks/tests/test_locked_pdf_every_work_kind.py          | 0 (0)                                     | 3              |
| runners/tasks/tests/test_medchron_deliver_workrunner.py         | 0 (0)                                     | 1              |
| runners/tasks/tests/test_medchron_workspace_task.py             | 0 (0)                                     | 17             |
| runners/tasks/tests/test_negotiation_give_way.py                | 0 (0)                                     | 3              |
| runners/tasks/tests/test_negotiation_plan_budget.py             | 0 (0)                                     | 1              |
| runners/tasks/tests/test_negotiation_workspace.py               | 0 (0)                                     | 5              |
| runners/tasks/tests/test_no_internal_marks.py                   | 0 (0)                                     | 1              |
| runners/tasks/tests/test_one_downloader_and_shown_names.py      | 1 (13)                                    | 1              |
| runners/tasks/tests/test_page_store.py                          | 0 (0)                                     | 3              |
| runners/tasks/tests/test_pause_slots.py                         | 0 (0)                                     | 1              |
| runners/tasks/tests/test_pleading_margin.py                     | 1 (7)                                     | 0              |
| runners/tasks/tests/test_proof_readback_checks.py               | 4 (17)                                    | 2              |
| runners/tasks/tests/test_pull_retries_a_rate_limit.py           | 5 (44)                                    | 1              |
| runners/tasks/tests/test_request_size_gate.py                   | 0 (0)                                     | 3              |
| runners/tasks/tests/test_saved_is_answered.py                   | 0 (0)                                     | 17             |
| runners/tasks/tests/test_seat_limit_handed.py                   | 0 (0)                                     | 1              |
| runners/tasks/tests/test_smd_task_stop.py                       | 0 (0)                                     | 1              |
| runners/tasks/tests/test_transcribe_handwriting_field.py        | 0 (0)                                     | 2              |
| runners/tasks/tests/test_update_review_fixes.py                 | 3 (46)                                    | 1              |
| runners/tasks/tests/test_wording_rules_unknown_kind.py          | 0 (0)                                     | 2              |
| runners/tasks/tests/test_work_kind_registries.py                | 0 (0)                                     | 1              |
| safety_substrate/tests/test_identifier_filter.py                | 1 (3)                                     | 1              |
| safety_substrate/tests/test_spec_dir_ownership.py               | 1 (3)                                     | 0              |
| skills/client-verification-tracker/test_verification_pre_run.py | 0 (0)                                     | 11             |
| skills/deadline-miss-escalator/test_escalator_pre_run.py        | 0 (0)                                     | 9              |
| workspace_broker/tests/test_casework_event_append.py            | 0 (0)                                     | 2              |
| workspace_broker/tests/test_casework_ledger.py                  | 0 (0)                                     | 3              |
| workspace_broker/tests/test_delivery_proof.py                   | 1 (9)                                     | 0              |
| workspace_broker/tests/test_drafting_add_to_request.py          | 0 (0)                                     | 10             |
| workspace_broker/tests/test_drafting_stopped_notes.py           | 0 (0)                                     | 1              |
| workspace_broker/tests/test_drafting_verbs.py                   | 0 (0)                                     | 1              |
| workspace_broker/tests/test_fixed_wording_delivered.py          | 1 (5)                                     | 0              |
| workspace_broker/tests/test_hand_reply_is_the_tasks_reply.py    | 0 (0)                                     | 1              |
| workspace_broker/tests/test_handed.py                           | 0 (0)                                     | 2              |
| workspace_broker/tests/test_handed_attach_reply.py              | 0 (0)                                     | 6              |
| workspace_broker/tests/test_handed_return.py                    | 0 (0)                                     | 1              |
| workspace_broker/tests/test_held_wording_parity.py              | 1 (4)                                     | 1              |
| workspace_broker/tests/test_help_signals.py                     | 1 (6)                                     | 1              |
| workspace_broker/tests/test_knowledge_kept_examples.py          | 0 (0)                                     | 1              |
| workspace_broker/tests/test_litigation_handed.py                | 0 (0)                                     | 1              |
| workspace_broker/tests/test_litigation_intake.py                | 1 (7)                                     | 1              |
| workspace_broker/tests/test_litigation_list_allowance.py        | 0 (0)                                     | 1              |
| workspace_broker/tests/test_msgraph_reply_files.py              | 0 (0)                                     | 1              |
| workspace_broker/tests/test_rehearsal_fence.py                  | 0 (0)                                     | 1              |
| workspace_broker/tests/test_reply_binding.py                    | 0 (0)                                     | 9              |
| workspace_broker/tests/test_reply_once_medchron.py              | 0 (0)                                     | 1              |
| workspace_broker/tests/test_request_tasks.py                    | 0 (0)                                     | 1              |
| workspace_broker/tests/test_task_work_kind_lists.py             | 1 (2)                                     | 2              |

## Leftover imports to remove in the same change

- `adapter/__init__.py:51` imports namespaced_executor_from_env
- `adapter/__init__.py:52` imports NamespaceAssertionError
- `adapter/__init__.py:52` imports NamespacedD1Executor
- `adapter/__init__.py:52` imports NamespacedR2Client
- `adapter/__init__.py:52` imports NamespacedVectorizeClient
- `adapter/d1_env.py:29` imports HttpD1Executor
- `adapter/d1_env.py:29` imports writer_from_env
- `adapter/d1_env.py:30` imports NamespacedD1Executor
- `bin/lib/decommission_backends.py:80` imports CONSOLE_SEAT_TABLES
- `connectors/_sdk/operator_connector_sdk/__init__.py:29` imports matter_arg
- `connectors/_sdk/operator_connector_sdk/library/__init__.py:40` imports MemoryLibrary
- `connectors/_sdk/operator_connector_sdk/library/__init__.py:41` imports resolve_entry
- `connectors/smokeball/smokeball_connector/sr1_form.py:47` imports READBACK_WAITS
- `packs/law_ca/chronology/cut/__init__.py:14` imports visits
- `packs/law_ca/chronology/table.py:16` imports outside_unchanged
- `runners/tasks/tasks/demand/house_boxed.py:57` imports HouseWriter
- `runners/tasks/tasks/demand/house_boxed.py:57` imports RenderError
- `runners/tasks/tasks/demand/house_boxed.py:57` imports _first_rpr
- `runners/tasks/tasks/demand/house_boxed.py:57` imports _keep_next
- `runners/tasks/tasks/demand/house_boxed.py:57` imports _qn
- `runners/tasks/tasks/demand/house_boxed.py:57` imports _run
- `runners/tasks/tasks/demand/house_boxed.py:57` imports out_name
- `runners/tasks/tasks/demand/house_boxed.py:57` imports parse
- `runners/tasks/tasks/demand/house_boxed.py:58` imports _flags
- `runners/tasks/tasks/demand/house_boxed.py:58` imports _force
- `runners/tasks/tasks/demand/house_boxed.py:58` imports roman
- `runners/tasks/tasks/demand/house_numbered.py:50` imports HouseWriter
- `runners/tasks/tasks/demand/house_numbered.py:50` imports RenderError
- `runners/tasks/tasks/demand/house_numbered.py:50` imports _keep_next
- `runners/tasks/tasks/demand/house_numbered.py:50` imports _qn
- `runners/tasks/tasks/demand/house_numbered.py:50` imports out_name
- `runners/tasks/tasks/demand/house_numbered.py:50` imports parse
- `runners/tasks/tasks/demand/house_numbered.py:50` imports set_runs
- `runners/tasks/tasks/drafting/endings.py:20` imports REASON_CODES
- `runners/tasks/tasks/drafting/firm.py:107` imports FORMAT_KEY_HOME
- `runners/tasks/tasks/firmbase/__init__.py:26` imports Candidate
- `runners/tasks/tasks/firmbase/__init__.py:26` imports choose
- `runners/tasks/tasks/firmbase/__init__.py:28` imports layout_diff
- `runners/tasks/tasks/litigation/rehearse.py:53` imports REPORT_KEYS
- `runners/tasks/tasks/llm.py:37` imports FirmLevers
- `runners/tasks/tasks/stages/icd_fetch.py:28` imports icd_dir
- `runners/tasks/tasks/stages/icd_fetch.py:29` imports StageRun
- `runners/tasks/tasks/stages/vision.py:41` imports StageRun
- `runners/tasks/tasks/stages/vision.py:42` imports UNREAD
- `runners/tasks/tasks/stages/vision.py:42` imports merge_pages
- `runners/tasks/tasks/stages/vision.py:42` imports merged
- `runners/tasks/tasks/stages/vision.py:42` imports recorded_ids
- `runners/tasks/tasks/stages/vision.py:42` imports transcript_state
- `runners/tasks/tasks/stages/vision_seed.py:31` imports StageRun
- `workspace_broker/handed_return.py:67` imports attorney_of

## Documented hand tools and what only they reach (261 items, 7,868 lines): KEEP

- `bin/gen-skill-shared.py` (whole file): 1 items, 61 lines
- `bin/gen-work-kinds.py` (whole file): 1 items, 51 lines
- `bin/lib/seed_fixtures/__init__.py`: 1 items, 5 lines
- `bin/lib/skill_shared_gen.py` (whole file): 1 items, 209 lines
- `bin/lib/skill_text_blocks.py` (whole file): 1 items, 146 lines
- `bin/lib/work_kind_takers_gen.py` (whole file): 1 items, 120 lines
- `bin/lib/work_kinds_gen.py` (whole file): 1 items, 525 lines
- `bin/mint-agentmail-keys.py` (whole file): 1 items, 218 lines
- `bin/publish-output-class-spec.py` (whole file): 1 items, 155 lines
- `bin/seed-staging-matter.py` (whole file): 1 items, 162 lines
- `connectors/smokeball/smokeball_connector/form_docx.py`: 6 items, 65 lines
- `connectors/smokeball/tools/build_rep_letter_forms.py` (whole file): 1 items, 259 lines
- `document_deliverables/support/chron_keymatch.py` (whole file): 1 items, 107 lines
- `hermes-smd-overlay/shared/staged_send.py` (whole file): 1 items, 428 lines
- `runners/tasks/tasks/demand/deliver_by_smd.py` (whole file): 1 items, 337 lines
- `runners/tasks/tasks/drafting/base_lay.py` (whole file): 1 items, 57 lines
- `runners/tasks/tasks/drafting/brief_base.py`: 20 items, 173 lines
- `runners/tasks/tasks/drafting/briefpage.py`: 12 items, 147 lines
- `runners/tasks/tasks/drafting/citations.py`: 10 items, 119 lines
- `runners/tasks/tasks/drafting/counts.py`: 1 items, 11 lines
- `runners/tasks/tasks/drafting/exemplar_gate.py` (whole file): 1 items, 129 lines
- `runners/tasks/tasks/drafting/firm_rules.py`: 11 items, 161 lines
- `runners/tasks/tasks/drafting/format_check.py`: 24 items, 412 lines
- `runners/tasks/tasks/drafting/frontpage.py`: 4 items, 48 lines
- `runners/tasks/tasks/drafting/house.py`: 2 items, 41 lines
- `runners/tasks/tasks/drafting/layout_into_library.py`: 1 items, 7 lines
- `runners/tasks/tasks/drafting/layout_precedence.py`: 10 items, 138 lines
- `runners/tasks/tasks/drafting/layout_props.py`: 5 items, 68 lines
- `runners/tasks/tasks/drafting/layout_rehearse.py` (whole file): 1 items, 128 lines
- `runners/tasks/tasks/drafting/memo_base.py`: 15 items, 162 lines
- `runners/tasks/tasks/drafting/pleading.py`: 23 items, 437 lines
- `runners/tasks/tasks/drafting/render.py`: 18 items, 238 lines
- `runners/tasks/tasks/drafting/response_page.py`: 15 items, 230 lines
- `runners/tasks/tasks/drafting/revise/charts.py`: 1 items, 13 lines
- `runners/tasks/tasks/drafting/revise/inplace.py`: 14 items, 224 lines
- `runners/tasks/tasks/drafting/revise/layout.py`: 1 items, 9 lines
- `runners/tasks/tasks/drafting/rule_times.py`: 1 items, 10 lines
- `runners/tasks/tasks/drafting/set_items.py`: 1 items, 3 lines
- `runners/tasks/tasks/drafting/sets.py`: 1 items, 3 lines
- `runners/tasks/tasks/drafting/subparts.py` (whole file): 1 items, 67 lines
- `runners/tasks/tasks/drafting/wording.py`: 5 items, 39 lines
- `runners/tasks/tasks/firmbase/base.py`: 15 items, 289 lines
- `runners/tasks/tasks/firmbase/merge.py`: 4 items, 37 lines
- `runners/tasks/tasks/firmbase/proof.py`: 1 items, 18 lines
- `runners/tasks/tasks/firmbase/xmlproof.py`: 1 items, 24 lines
- `runners/tasks/tasks/ledger.py`: 2 items, 74 lines
- `runners/tasks/tasks/library_edit/check.py`: 9 items, 92 lines
- `runners/tasks/tasks/proof/readback.py`: 1 items, 7 lines
- `runners/tasks/tasks/wording_rules_store.py`: 4 items, 23 lines
- `runners/tasks/tools/draft_attorney_roster.py` (whole file): 1 items, 283 lines
- `runners/tasks/tools/library_setup_rehearse.py` (whole file): 1 items, 423 lines
- `templates/drafting/ledger.py` (whole file): 1 items, 374 lines
- `workspace_broker/rule_record.py` (whole file): 1 items, 180 lines
- `workspace_broker/rule_retire.py` (whole file): 1 items, 122 lines

# operator/skills: measured facts for the consolidation design

Read at commit f955b1ea9 (operator/ identical to dd0c332fa). Repo files only: no seat, machine or database was read. Paths are under `operator/` unless they start elsewhere. Scripts: `skills-work/`. Short names: CVT = client-verification-tracker, DME = deadline-miss-escalator, MRC = medical-records-chaser, lien = lien-ledger-tracker.

## 0. Findings that change the brief

1. **Of 75,173 lines in 81 folders, only 12,355 are hand-kept code.** Generated copies are 15,236, tests 13,392, SKILL.md 20,363, references and the rest 13,827.
2. **14 of the 22 skills with a `pre_run.py` have no schedule row on any seat.** The three trackers, DME and all seven gate skills are among them. Most of the duplicated tracker code is not fired by a schedule today.
3. **The delivery-channels section is already stamped by the generator** (31 of 41 files). Ten keep their own text, not eleven.
4. **The pause helper in nine files is one template and eight generated copies.** It is not hand-kept.
5. **The "13 socket clients" are not all in skills:** 10 are in skills, one is the gate template, one is the shared client itself, one is `safety_substrate/invariants/invariant_7.py:624`.
6. **A `pre_run.py` can already import the overlay's `shared` package**, and several do. That is a second route besides stamped copies (section 4).

## 1. Inventory

"Generated copies" = files `skill-shared-modules.yaml` stamps. "Tests" includes `test_*.py` at a skill's root. "gate" = the stamped 936-line `templates/pre_run_gate.py`.

| skill                               | files | SKILL.md | hand code | generated copies | tests | other | total | pre_run.py | shared modules carried                                   |
| ----------------------------------- | ----- | -------- | --------- | ---------------- | ----- | ----- | ----- | ---------- | -------------------------------------------------------- |
| blog-post-draft                     | 5     | 332      | 0         | 0                | 0     | 172   | 504   | -          | -                                                        |
| business-profile-post               | 3     | 146      | 0         | 0                | 0     | 39    | 185   | -          | -                                                        |
| calendar                            | 1     | 77       | 0         | 0                | 0     | 0     | 77    | -          | -                                                        |
| client-verification-tracker         | 19    | 639      | 2302      | 1773             | 2368  | 346   | 7428  | own 1096   | skill_helpers, escalation_ledger, routing, broker_writer |
| combined-post-intake                | 2     | 703      | 0         | 0                | 0     | 129   | 832   | -          | -                                                        |
| conflict-intake-router              | 3     | 147      | 0         | 0                | 0     | 80    | 227   | -          | -                                                        |
| connector-auth-check                | 2     | 85       | 185       | 0                | 0     | 0     | 270   | own 185    | -                                                        |
| consult-scheduler                   | 6     | 150      | 0         | 0                | 15    | 140   | 305   | -          | -                                                        |
| couples-checkin                     | 1     | 162      | 0         | 0                | 0     | 0     | 162   | -          | -                                                        |
| couples-settings                    | 1     | 169      | 0         | 0                | 0     | 0     | 169   | -          | -                                                        |
| daily-needs-you-digest              | 6     | 326      | 0         | 1727             | 49    | 210   | 2312  | gate       | pre_run_gate, escalation_ledger                          |
| date-night-planner                  | 1     | 141      | 0         | 0                | 0     | 0     | 141   | -          | -                                                        |
| dates-to-remember                   | 1     | 161      | 0         | 0                | 0     | 0     | 161   | -          | -                                                        |
| deadline-and-sol-tracker            | 5     | 184      | 0         | 0                | 20    | 154   | 358   | -          | -                                                        |
| deadline-miss-escalator             | 24    | 214      | 3488      | 1916             | 5108  | 655   | 11381 | own 1345   | skill_helpers, escalation_ledger, casework_ledger        |
| demand-letter-drafter               | 8     | 245      | 0         | 0                | 456   | 586   | 1287  | -          | -                                                        |
| discovery-response-staging          | 4     | 301      | 0         | 0                | 44    | 160   | 505   | -          | -                                                        |
| discovery-response-tracker          | 5     | 476      | 0         | 936              | 57    | 281   | 1750  | gate       | pre_run_gate                                             |
| discovery-served-watch              | 4     | 370      | 0         | 0                | 45    | 228   | 643   | -          | -                                                        |
| document-drafter                    | 5     | 310      | 0         | 0                | 129   | 93    | 532   | -          | -                                                        |
| document-library-establishment      | 1     | 263      | 0         | 0                | 0     | 0     | 263   | -          | -                                                        |
| document-receipt-logger             | 2     | 145      | 0         | 0                | 0     | 48    | 193   | -          | -                                                        |
| engagement-letter-chaser            | 6     | 145      | 0         | 0                | 15    | 192   | 352   | -          | -                                                        |
| file-work-requests                  | 2     | 473      | 0         | 0                | 0     | 185   | 658   | -          | -                                                        |
| gratitude-prompts                   | 1     | 167      | 0         | 0                | 0     | 0     | 167   | -          | -                                                        |
| inbox-triage                        | 7     | 161      | 0         | 0                | 19    | 766   | 946   | -          | -                                                        |
| lien-ledger-tracker                 | 8     | 469      | 1374      | 1228             | 860   | 192   | 4123  | own 1374   | skill_helpers, escalation_ledger                         |
| litigation-status                   | 6     | 437      | 123       | 0                | 302   | 82    | 944   | own 123    | -                                                        |
| mailbox-keeper                      | 3     | 142      | 173       | 0                | 201   | 0     | 516   | own 173    | -                                                        |
| marketing-analytics-note            | 2     | 144      | 0         | 0                | 0     | 25    | 169   | -          | -                                                        |
| marketing-request-router            | 2     | 220      | 0         | 0                | 0     | 60    | 280   | -          | -                                                        |
| marketing-topic-slate               | 2     | 184      | 0         | 0                | 0     | 37    | 221   | -          | -                                                        |
| matter-document-review              | 5     | 171      | 0         | 0                | 21    | 142   | 334   | -          | -                                                        |
| matter-inbox-router                 | 3     | 238      | 0         | 0                | 0     | 139   | 377   | -          | -                                                        |
| matter-initiation-setup             | 4     | 375      | 0         | 0                | 49    | 180   | 604   | -          | -                                                        |
| matter-memo-on-update               | 5     | 167      | 0         | 0                | 18    | 111   | 296   | -          | -                                                        |
| matter-records                      | 1     | 112      | 0         | 0                | 0     | 0     | 112   | -          | -                                                        |
| matter-status-digest                | 2     | 151      | 0         | 0                | 0     | 22    | 173   | -          | -                                                        |
| matter-status-responder             | 6     | 132      | 0         | 0                | 15    | 131   | 278   | -          | -                                                        |
| mediation-settlement-tracker        | 5     | 298      | 0         | 936              | 47    | 212   | 1493  | gate       | pre_run_gate                                             |
| medical-chronology-maintainer       | 6     | 917      | 0         | 0                | 53    | 413   | 1383  | -          | -                                                        |
| medical-records-chaser              | 8     | 497      | 896       | 1228             | 763   | 156   | 3540  | own 896    | skill_helpers, escalation_ledger                         |
| meet-and-confer-drafter             | 4     | 310      | 0         | 0                | 49    | 178   | 537   | -          | -                                                        |
| memory-journal                      | 1     | 107      | 0         | 0                | 0     | 0     | 107   | -          | -                                                        |
| minors-compromise-packet            | 5     | 317      | 0         | 936              | 46    | 172   | 1471  | gate       | pre_run_gate                                             |
| motion-calendar-tracker             | 5     | 337      | 0         | 936              | 48    | 217   | 1538  | gate       | pre_run_gate                                             |
| motion-package-assembler            | 4     | 366      | 0         | 0                | 52    | 225   | 643   | -          | -                                                        |
| negotiation-watch                   | 5     | 218      | 123       | 0                | 121   | 48    | 510   | own 123    | -                                                        |
| new-matter-intake                   | 7     | 175      | 0         | 0                | 15    | 222   | 412   | -          | -                                                        |
| open-house-visitor-capture          | 1     | 556      | 0         | 0                | 0     | 0     | 556   | -          | -                                                        |
| operator-help                       | 6     | 245      | 429       | 437              | 226   | 156   | 1493  | own 429    | skill_helpers                                            |
| operator-introduce                  | 1     | 456      | 0         | 0                | 0     | 0     | 456   | -          | -                                                        |
| operator-self-initiation            | 1     | 292      | 0         | 0                | 0     | 0     | 292   | -          | -                                                        |
| operator-self-test                  | 1     | 200      | 0         | 0                | 0     | 0     | 200   | -          | -                                                        |
| opposing-response-deficiency-review | 4     | 280      | 0         | 0                | 61    | 197   | 538   | -          | -                                                        |
| partner-messages                    | 1     | 80       | 0         | 0                | 0     | 0     | 80    | -          | -                                                        |
| pitch-practice                      | 5     | 165      | 0         | 0                | 0     | 517   | 682   | -          | -                                                        |
| post-intake-daily-list              | 5     | 119      | 560       | 437              | 323   | 39    | 1478  | own 560    | skill_helpers                                            |
| press-release-draft                 | 3     | 155      | 0         | 0                | 0     | 65    | 220   | -          | -                                                        |
| product-guide                       | 26    | 340      | 54        | 0                | 0     | 2740  | 3134  | own 54     | -                                                        |
| records-order-chase                 | 7     | 108      | 741       | 437              | 242   | 43    | 1571  | own 337    | skill_helpers                                            |
| rep-desk                            | 2     | 249      | 52        | 0                | 0     | 0     | 301   | own 52     | -                                                        |
| rep-training                        | 5     | 116      | 37        | 0                | 0     | 439   | 592   | own 37     | -                                                        |
| review-reply-draft                  | 3     | 177      | 0         | 0                | 0     | 108   | 285   | -          | -                                                        |
| separate-statement-assembler        | 4     | 326      | 0         | 0                | 49    | 183   | 558   | -          | -                                                        |
| service-confirmation-watcher        | 5     | 392      | 0         | 936              | 51    | 220   | 1599  | gate       | pre_run_gate                                             |
| settlement-statement-feeder         | 5     | 297      | 0         | 0                | 75    | 193   | 565   | -          | -                                                        |
| shared-lists                        | 1     | 133      | 0         | 0                | 0     | 0     | 133   | -          | -                                                        |
| smd-note                            | 1     | 108      | 0         | 0                | 0     | 0     | 108   | -          | -                                                        |
| social-post-draft                   | 3     | 160      | 0         | 0                | 0     | 70    | 230   | -          | -                                                        |
| stalled-matter-nudge                | 6     | 136      | 0         | 0                | 15    | 131   | 282   | -          | -                                                        |
| status-report-assembler             | 7     | 211      | 0         | 0                | 19    | 722   | 952   | -          | -                                                        |
| statute-watch                       | 14    | 103      | 1818      | 437              | 1218  | 123   | 3699  | own 339    | skill_helpers                                            |
| travel                              | 1     | 183      | 0         | 0                | 0     | 0     | 183   | -          | -                                                        |
| trial-binder-assembler              | 5     | 444      | 0         | 936              | 52    | 187   | 1619  | gate       | pre_run_gate                                             |
| trust-balance-nudge                 | 6     | 141      | 0         | 0                | 15    | 144   | 300   | -          | -                                                        |
| vendor-invoice-intake               | 3     | 270      | 0         | 0                | 61    | 70    | 401   | -          | -                                                        |
| voice-establishment                 | 1     | 439      | 0         | 0                | 0     | 0     | 439   | -          | -                                                        |
| weekly-checkin-agenda               | 1     | 98       | 0         | 0                | 0     | 0     | 98    | -          | -                                                        |
| workspace                           | 1     | 61       | 0         | 0                | 0     | 0     | 61    | -          | -                                                        |
| youtube-episode-post                | 3     | 147      | 0         | 0                | 0     | 52    | 199   | -          | -                                                        |

Totals: 81 folders, 362 files. 22 have a `pre_run.py`: 7 gate, 15 their own.

## 2. Which skills are on where

"on cron" = on, with a live schedule row. Blank = absent. The last columns are decommissioned seats and the role, preset or vertical naming the skill.

| seat                                   | who                       | state in repo                |
| -------------------------------------- | ------------------------- | ---------------------------- |
| ashton-price                           | **the paying client**     | live                         |
| ashton-price-marketing                 | **same client**           | not provisioned (no Fly app) |
| brokery, captain-mark                  | bought online             | paused                       |
| ap-staging                             | SMD, twin of ashton-price | running                      |
| pilot-smokeball, smd-guide, smd-office | SMD                       | paused                       |

| skill                               | ashton-price | ashton-price-marketing | brokery      | captain-mark | ap-staging | pilot-smokeball | smd-guide    | smd-office | decom             | named by                                                                                                                                                                                                                               |
| ----------------------------------- | ------------ | ---------------------- | ------------ | ------------ | ---------- | --------------- | ------------ | ---------- | ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| blog-post-draft                     |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| business-profile-post               |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| calendar                            |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| client-verification-tracker         | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| combined-post-intake                | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| conflict-intake-router              | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| connector-auth-check                | on cron      |                        |              |              | on cron    | on cron         |              |            |                   |                                                                                                                                                                                                                                        |
| consult-scheduler                   | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm, vert:med-spa                                                                                                                                                                                                            |
| couples-checkin                     |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| couples-settings                    |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| daily-needs-you-digest              | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| date-night-planner                  |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| dates-to-remember                   |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| deadline-and-sol-tracker            | on           |                        |              |              | on         | on              |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| deadline-miss-escalator             | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| demand-letter-drafter               | on           |                        |              |              | on         |                 |              |            | smd-staging       | vert:law-firm/pi                                                                                                                                                                                                                       |
| discovery-response-staging          | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| discovery-response-tracker          | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| discovery-served-watch              | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| document-drafter                    | on           |                        |              |              | on         |                 |              |            | smd-staging       | vert:law-firm/pi                                                                                                                                                                                                                       |
| document-library-establishment      | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| document-receipt-logger             | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| engagement-letter-chaser            | on           |                        |              |              | on         |                 |              |            |                   | vert:accounting, vert:law-firm                                                                                                                                                                                                         |
| file-work-requests                  | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| gratitude-prompts                   |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| inbox-triage                        |              |                        |              | on mail      |            |                 |              |            | scott,smd-staging | preset:couples, preset:self-serve, role:couples, vert:accounting, vert:marketing-agency, vert:home-services, vert:title, vert:ria, vert:veterinary, vert:property-management, vert:med-spa, vert:mortgage, vert:dental, vert:insurance |
| lien-ledger-tracker                 | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| litigation-status                   | on           |                        |              |              | on         |                 |              |            | smd-staging       | vert:law-firm/pi                                                                                                                                                                                                                       |
| mailbox-keeper                      |              |                        |              |              |            |                 |              | off        |                   |                                                                                                                                                                                                                                        |
| marketing-analytics-note            |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| marketing-request-router            |              | on mail                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| marketing-topic-slate               |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| matter-document-review              | on           |                        |              |              | on         | on              |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| matter-inbox-router                 | on mail      |                        |              |              | on mail    | on mail         |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| matter-initiation-setup             | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| matter-memo-on-update               | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| matter-records                      | on           |                        |              |              | on         |                 |              |            | smd-staging       |                                                                                                                                                                                                                                        |
| matter-status-digest                | on           |                        |              |              | on         | on              |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| matter-status-responder             | on           |                        |              |              | on         | on              |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| mediation-settlement-tracker        | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| medical-chronology-maintainer       | on           |                        |              |              | on         |                 |              |            | smd-staging       | vert:law-firm/pi                                                                                                                                                                                                                       |
| medical-records-chaser              | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| meet-and-confer-drafter             | on           |                        |              |              | on         | on              |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| memory-journal                      |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| minors-compromise-packet            | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| motion-calendar-tracker             | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| motion-package-assembler            | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| negotiation-watch                   | on cron      |                        |              |              | on         |                 |              |            | smd-staging       | vert:law-firm/pi                                                                                                                                                                                                                       |
| new-matter-intake                   | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| open-house-visitor-capture          |              |                        | on cron mail |              |            |                 |              |            | scott             | vert:real-estate                                                                                                                                                                                                                       |
| operator-help                       | on cron      | on                     |              |              | on         | on              |              |            |                   |                                                                                                                                                                                                                                        |
| operator-introduce                  | on           |                        |              |              | on         | on              |              |            |                   |                                                                                                                                                                                                                                        |
| operator-self-initiation            | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| operator-self-test                  | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| opposing-response-deficiency-review | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| partner-messages                    |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| pitch-practice                      |              |                        |              |              |            |                 | on           |            |                   | role:guide                                                                                                                                                                                                                             |
| post-intake-daily-list              | on cron      |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| press-release-draft                 |              | on                     |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| product-guide                       |              |                        | on           |              |            |                 | on cron mail |            |                   | role:guide                                                                                                                                                                                                                             |
| records-order-chase                 | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| rep-desk                            |              |                        |              |              |            |                 | on cron      |            |                   | role:guide                                                                                                                                                                                                                             |
| rep-training                        |              |                        |              |              |            |                 | on cron      |            |                   | role:guide                                                                                                                                                                                                                             |
| review-reply-draft                  |              | on                     |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| separate-statement-assembler        | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| service-confirmation-watcher        | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| settlement-statement-feeder         | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| shared-lists                        |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| smd-note                            | on           |                        |              |              | on         |                 |              |            | smd-staging       |                                                                                                                                                                                                                                        |
| social-post-draft                   |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |
| stalled-matter-nudge                | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| status-report-assembler             |              |                        |              |              |            |                 |              |            | scott             | preset:self-serve, vert:accounting, vert:marketing-agency, vert:home-services, vert:title, vert:ria, vert:veterinary, vert:property-management, vert:med-spa, vert:mortgage, vert:dental, vert:insurance                               |
| statute-watch                       | on cron      |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| travel                              |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| trial-binder-assembler              | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| trust-balance-nudge                 | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm                                                                                                                                                                                                                          |
| vendor-invoice-intake               | on           |                        |              |              | on         |                 |              |            |                   | vert:law-firm/pi                                                                                                                                                                                                                       |
| voice-establishment                 | on           |                        |              |              | on         |                 |              |            |                   |                                                                                                                                                                                                                                        |
| weekly-checkin-agenda               |              |                        |              | on           |            |                 |              |            |                   | preset:couples, role:couples                                                                                                                                                                                                           |
| workspace                           |              |                        |              | on           |            |                 |              | on         | scott,smd-staging | preset:couples, preset:self-serve, role:couples                                                                                                                                                                                        |
| youtube-episode-post                |              | on cron                |              |              |            |                 |              |            |                   | role:marketing                                                                                                                                                                                                                         |

| group                                                                                                 | skills | files | lines  |
| ----------------------------------------------------------------------------------------------------- | ------ | ----- | ------ |
| On for no seat: `mailbox-keeper` (authored `enabled: false` on smd-office), `status-report-assembler` | 2      | 10    | 1,468  |
| On only for SMD's own seats: `pitch-practice`, `rep-desk`, `rep-training` (smd-guide)                 | 3      | 12    | 1,575  |
| On for brokery or captain-mark (some also SMD's), never the paying client                             | 15     | 46    | 6,175  |
| Sum: on for neither seat of the paying client                                                         | 20     | 68    | 9,218  |
| On for ashton-price-marketing only                                                                    | 9      | 26    | 2,293  |
| On for ashton-price                                                                                   | 52     | 268   | 63,662 |

- **Named only by a preset, role or vertical:** `status-report-assembler` (preset self-serve, 11 market verticals, a decommissioned seat). `packs/` names no skills. All 19 skills in the ashton-price routine grid are on there.
- **Named by verticals but with no folder:** 11 or 12 of 14 in each of the 11 non-law market files, and every skill in four add-ons (bookkeeping, specialty-er, ortho, commercial). Law-firm, its PI add-on and real-estate are complete.
- **`pre_run.py` with no schedule row on any seat (14 skills, 111 files, 41,285 lines including everything else in those folders):** CVT, DME, lien, MRC, litigation-status, mailbox-keeper, records-order-chase, and the seven gate skills. They can still be used on request, and several have commented-out rows the firm can switch on (`customers/ashton-price/customer.yaml:1087-1101`).

### What a removal would touch

None of the five is in `work-kinds.yaml`, `capabilities.py` or `selftest.sh`. All five are in `output-classes.yaml` and `skill-summaries.ts`. Docs plans/reviews and saved logs are left out.

| skill                   | further live references                                                                                                                                                                                                                                                                                       |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| mailbox-keeper          | the largest: `templates/entrypoint-mailbox-keeper.sh`, `entrypoint.sh`, four `workspace_broker/mailbox_keeper_*.py`, `action_classes.py`, the workspace plugin, `bin/lib/work_health_keeper.py`, `send-invariants.json`, `env-consumption.yaml`, `send-render.yaml`, `seat-config-callers.json`, 6 test files |
| status-report-assembler | `send-render.yaml`, 2 presets, 11 verticals plus the template, `grading/`, text in 3 matter skills, `test_send_verify.py`, 18 docs                                                                                                                                                                            |
| pitch-practice          | guide role, `champion_fence.py`, `shared/training.py`, `scripts/build-rep-bundle.ts`, product-guide and rep-training text, 6 overlay test files, 4 root tests                                                                                                                                                 |
| rep-desk                | guide role, plugin `hermes-smd-desk`, `person_digest.py`, `reminders.py`, `send-render.yaml`, 4 overlay test files, 2 other operator tests, 3 root tests                                                                                                                                                      |
| rep-training            | guide role, plugin `hermes-smd-training`, `training.py`, `training_report.py`, `material_check.py`, `build-rep-bundle.ts`, `send-render.yaml`, 10 overlay test files, 3 root tests                                                                                                                            |

The 15 brokery/captain-mark skills are all in `output-classes.yaml` and `skill-summaries.ts`; none is in `capabilities.py` or `selftest.sh` (`workspace` hits `work-kinds.yaml` only as an ordinary word). Any deletion also adds the name to `templates/retired-skills.txt`, which the seat start-up reads to prune its disk.

## 3. Duplication, measured

### Tracker pre_run.py files

| files                      | shared lines (line diff, blanks included) |
| -------------------------- | ----------------------------------------- |
| lien (1,374) and MRC (896) | 547                                       |
| MRC and CVT (1,096)        | 468                                       |
| lien and CVT               | 368                                       |
| all three                  | about 354 (233 not blank)                 |

Much of this is thin wrappers over `skill_helpers.py`. Bodies worth acting on:

| body                                   | where                                                                      | difference                                                                       |
| -------------------------------------- | -------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `BrokerSuppressedWakeWriter`, 92 lines | lien 1222-1313, MRC 774-865, DME `broker_writer.py:30-128`                 | docstrings only. The cited 1229-1267 and 781-819 are the first part of the class |
| `_load_skill_helpers`, 26 lines        | 8 `pre_run.py`, plus an 18-line form in CVT and DME `dispatch_envelope.py` | none in the 8                                                                    |
| sibling loader, about 20 lines         | CVT 287-306, DME 258-278; ledger-only form lien 333-349, MRC 237-253       | skill name, comment. `skill_helpers.load_sibling` (335) already does this        |
| Smokeball subprocess source            | CVT 1009-1030, MRC 750-771 (0.80); lien 1189-1219 (0.61)                   | types and method name; lien passes inputs                                        |
| `run_once`                             | lien 866-942, MRC 569-631 (0.68)                                           | real differences in what is pulled                                               |

**Guard:** `contracts/pre-run-shared-symbols.json` with `tests/operator-vendored-symbols.test.ts` holds the lien and MRC class equal. It compares `pre_run.py` files only, so nothing ties those two to `broker_writer.py`.

### Other pairs

| pair                                                                                 | common lines                                         | difference                                                                                                                               |
| ------------------------------------------------------------------------------------ | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `handoff_writer.py` CVT, statute-watch (98 each)                                     | 97                                                   | line 24, the date keys. **No guard test.** The statute copy still carries the chase skill's docstring                                    |
| `dispatch_envelope.py` CVT (459), DME (594)                                          | 222                                                  | one real copy inside: `write_failure_note_envelope`, CVT 148-247, DME 330-429 (100 lines, 4 differ). `build_and_write` is different work |
| `blind_wake.py` CVT (157), DME (139)                                                 | 85                                                   | `render_failure_note` same but for a module name. `write_row`: CVT handles an already-running loop, DME calls `asyncio.run` bare         |
| `pre_run.py` litigation-status, negotiation-watch (123 each)                         | 96; 91 of 97-99 code lines once prefixes are aligned | skill, broker verb, status word, two entries of the reason table                                                                         |
| `build_envelope` records-order-chase 228-249, post-intake-daily-list 410-431         | 21 of 22                                             | the slot name                                                                                                                            |
| wake-row function: operator-help 337-360, post-intake 451-474, statute-watch 144-168 | 23-24                                                | timeout constant, docstring, name in the warning. records-order-chase splits it in two (144-159, 174-184)                                |
| zone readers, same four skills                                                       | same body                                            | docstrings                                                                                                                               |
| recipient readers, same four                                                         | two pairs                                            | post-intake and records-order-chase refuse a comma; operator-help and statute-watch do not                                               |

Other clones of 30+ lines exist only in tests: CVT 1526-1573 = DME 1749-1796 (48), CVT 1402-1437 = DME 1673-1708 (36).

### The socket clients (11 hand-kept sources shipping in 18 skill files)

The same 11-line connect/send/read/parse block is in every one. All send one JSON line and read to a newline.

| function                                                                       | socket line    | env read first | timeout | on failure                                 |
| ------------------------------------------------------------------------------ | -------------- | -------------- | ------- | ------------------------------------------ |
| lien, MRC `_append`; DME `broker_writer.py` `_append` (stamped to CVT)         | 1300; 852; 115 | AUDIT          | 10 s    | raises unless `ok`                         |
| gate template `_append_wake_row` (stamped to 7)                                | 837            | AUDIT          | 10 s    | warns, returns False                       |
| post-intake `_wake_row`, operator-help `_wake_row`, statute-watch `_heartbeat` | 461; 347; 155  | AUDIT          | 10 s    | warns, returns False                       |
| records-order-chase `_broker_call`                                             | 148            | AUDIT          | 10 s    | raises with no path; `{}` for a non-object |
| connector-auth-check `_broker`                                                 | 124            | WORKSPACE      | 10 s    | raises                                     |
| litigation-status `_lit_broker`, negotiation-watch `_neg_broker`               | 48; 50         | WORKSPACE      | 20 s    | raises                                     |

**Against `hermes-smd-overlay/shared/broker_socket.py`:** same framing. It reads 65,536 bytes at a time (skills 4,096, except records-order-chase). It writes UTF-8 where skills write escaped ASCII; both decode to the same values. It takes the path as an argument, returns raw bytes, and leaves parsing, the `ok` check and the env order to the caller. Whether the two env names ever hold different sockets on a seat was not checked. `mailbox-keeper/pre_run.py:150` already uses the shared client.

### Delivery channels section

The text is `contracts/law-seat-writing-rules.md` (45 lines), stamped as block `law_seat_writing_rules` of `contracts/skill-text-blocks.yaml` by `bin/lib/skill_text_blocks.py`. Ten skills are listed under `own_text`, with ten different bodies:

| skill (line)                                            | lines shared with the 45 / own length |
| ------------------------------------------------------- | ------------------------------------- |
| DME (165)                                               | 42 / 50                               |
| medical-chronology-maintainer (872)                     | 32 / 46                               |
| demand-letter-drafter (220), document-drafter (276)     | 7 / 21 each                           |
| litigation-status (406)                                 | 7 / 18                                |
| combined-post-intake (685), vendor-invoice-intake (252) | 6 / 16 each                           |
| file-work-requests (456)                                | 5 / 18                                |
| negotiation-watch (195)                                 | 5 / 11                                |
| smd-note (96)                                           | 5 / 7                                 |

Only the first two are drifted copies; the other eight are short texts for their own kind of work. The yaml says each is reconciled one skill per release, because it changes what the client's model reads. The generator can stamp markdown today, but only a whole `## ` section, with no parameters.

## 4. How a skill loads on the seat

- **The scheduler gets `pre_run.py` alone.** `_real_script_stager` (`hermes-smd-overlay/bootstrap/translate.py:2681`) copies only that file to `<profile>/scripts/<skill>/`. `import sibling` therefore fails.
- **Siblings load by path:** beside the file, then `/opt/data/skills/<skill>/`, then `/app/skills/<skill>/` (`templates/skill_helpers.py:335-358`).
- **Another skill's folder is not safe to load from.** `bootstrap.sh:380-474` prunes retired and not-enabled skills from the seat's disk. Each folder has to be self-contained.
- **Templates do not reach a seat by themselves.** `templates/skill_helpers.py` and `pre_run_gate.py` arrive only as stamped copies; the image copies `operator/skills/` (`Dockerfile:667`).
- **`from shared import ...` works.** The overlay is installed in the Hermes environment (`Dockerfile:520` on), and the scheduler runs scripts on the gateway's own Python (`bootstrap/pm_state.py:21-29`). Used today by `skill_helpers.py:370,392`, `pre_run_gate.py:284`, mailbox-keeper, rep-desk, rep-training and product-guide.
- **Cost of that route:** a missing import is not caught by the skills capability check, which reads paths, tools, verbs and action classes. Only the "skills follow the image" ordering protects it (`docs/handbook/deployment-release.md`, "A skills release").

## 5. Proposal the measurements support

Line figures are hand-kept lines. "Removed" is counted from the ranges above; "net" is my estimate after the shared source and call sites are written.

| #   | module                                | source                                                                                                                                                    | receives                                                       | removed   | net        |
| --- | ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- | --------- | ---------- |
| 1   | `broker_writer` (exists)              | keep in DME, or move to `templates/`                                                                                                                      | add lien, MRC                                                  | 184       | about -175 |
| 2   | `handoff_writer` (new)                | `templates/handoff_writer.py`, date keys as an argument                                                                                                   | CVT, statute-watch                                             | 196       | about -95  |
| 3   | `failure_note` (new)                  | `templates/failure_note.py`: the failure envelope, its render and `write_row`, with CVT's running-loop handling; module name and render mode as arguments | CVT, DME                                                       | about 285 | about -125 |
| 4   | additions to `skill_helpers` (exists) | `wake_row`, one broker call over `shared.broker_socket`, zone reader, one-recipient reader, one-dispatch envelope                                         | operator-help, post-intake, statute-watch, records-order-chase | about 195 | about -110 |
| 5   | sibling loader                        | existing `skill_helpers.load_sibling`                                                                                                                     | CVT, DME, lien, MRC                                            | about 75  | about -60  |
| 6   | `task_starter` (new)                  | overlay `shared/`, imported not stamped                                                                                                                   | litigation-status, negotiation-watch                           | about 195 | about -60  |
| 7   | socket block only                     | `shared.broker_socket`                                                                                                                                    | gate template, connector-auth-check, `broker_writer`           | 33        | about -20  |

**Total: about 645 fewer hand-kept lines, 5% of the 12,355.** Socket clients in skills and templates go from 11 to 0, leaving the shared client and `invariant_7`. Stamped copies grow: item 1 alone ships 272 generated lines in place of 184 hand lines.

**Generator additions**

- Items 1-3: none, only entries in `skill-shared-modules.yaml`. Item 1 also drops the class from `pre-run-shared-symbols.json`.
- Item 6 is not worth stamping: each starter would need the 26-line loader, which uses up the saving.
- `_load_skill_helpers` (26 lines in 8 files) cannot be a stamped sibling, since it is what finds siblings. Removing it by hand needs a new ability, stamping a marked region inside a `.py` file. It is already guarded by the shared-symbols test, so this is optional.
- Delivery section: none. Reconcile DME and medical-chronology-maintainer by the yaml's own process; leave the other eight.

**Not supported:** one merged tracker driver. `run_once`, the pulls and `decide` differ in substance.

**Behaviour to settle first**

- Item 3: DME's `write_row` gains the running-loop handling.
- Item 4: one rule for a comma in a recipient, and one env order.
- Items 6-7: litigation-status and negotiation-watch keep 20 s.
- Items 2, 4, 6 and 7 touch schedules live for the paying client: statute-watch, post-intake-daily-list, operator-help, negotiation-watch, connector-auth-check.
- Items 1, 3 and 5 touch only skills with no live schedule.

Moves also update files that name these paths: `contracts/seat-config-callers.json`, `operator-module-size.json`, `operator-function-size.json`, and for the trackers `shared/heartbeat.py` and the escalation plugin.

## 6. Publishing

- **A change only under `operator/skills/**` builds no image and restarts nothing.** `publish-skills` in `.github/workflows/deploy.yml` uploads the files; the release tick rolls them through the rings; the seat swaps them in place and refreshes profile copies and staged scripts (`skills_applier/sync.py:118-153`). The handbook says "No restart, no busy gate". New turns read the new files.
- **This proposal is not skills-only.** Anything under `operator/templates/`, `operator/contracts/`, `operator/bin/` or the overlay is an image path, so each item builds a seat image and restarts seats.
- **A merge with both waits for its own image** before its skills reach a seat, which makes a new `shared` import safe in the same merge.
- Batching the items limits the number of image releases.

# Web app clean-up map

Measured on branch `docs/persona-retired` (f955b1ea9), read-only. No live database or machine was read.
How: import graph and caller search over every route; `knip --production` run on a copy of the tree after deleting the uncalled routes, repeated until nothing new fell out; jscpd (15-line minimum) over `src/`. Line counts include comments. "No caller" means none in this repo: request logs were not read, so a hand-run `curl` or an old bookmark would not show.

## Totals

| What                                                       | Lines that go | Certainty                                                   |
| ---------------------------------------------------------- | ------------- | ----------------------------------------------------------- |
| Four groups of uncalled routes and the code only they use  | 3,784         | measured                                                    |
| Uncalled tombstones and probe (`/api/mcp`, `sentry-probe`) | 48            | measured                                                    |
| Industry pages to one template plus data                   | about 1,330   | data measured, template estimated                           |
| `fleet-alerts` senders to one                              | about 100     | counted by hand                                             |
| `rollout_failed` email text that cannot send               | about 30 more | counted by hand                                             |
| Portal pages nothing links to                              | 2,152         | measured; product decision (remove or link)                 |
| Admin alerts page nothing links to                         | 518           | measured; product decision (the handbook says it is linked) |
| Magic-link sign-in                                         | 435           | measured; sign-in decision                                  |

Tests are not in these numbers; see section 9.

## 1. Routes and pages

### API routes with no caller

`src/pages/api` totals 12,489 lines. Every other route has a page or component caller, or is listed in the next table.

| Route file under `src/pages/api/`                | Method | Lines | Note                                                                                                                                                                        |
| ------------------------------------------------ | ------ | ----- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `admin/assessments/index.ts`                     | POST   | 52    | old assessments API                                                                                                                                                         |
| `admin/assessments/[id].ts`                      | POST   | 175   |                                                                                                                                                                             |
| `admin/assessments/[id]/complete.ts`             | POST   | 211   | replaced by `entities/[id]/meetings/[meetingId]/complete`; `src/pages/admin/assessments/[id].astro:12` says it was kept for a monitoring window                             |
| `admin/assessments/[id]/transcript.ts`           | GET    | 65    |                                                                                                                                                                             |
| `admin/assessments/[id]/live-notes.ts`           | PUT    | 47    | replaced by the meetings route                                                                                                                                              |
| `admin/time-entries/index.ts`                    | POST   | 100   | `docs/handbook/admin-console.md:125` says it is on the engagement page; no form calls it                                                                                    |
| `admin/time-entries/[id].ts`                     | POST   | 93    | same                                                                                                                                                                        |
| `admin/quotes/index.ts`                          | POST   | 91    | quotes are made through `entities/[id]/quotes`                                                                                                                              |
| `admin/engagements/index.ts`                     | POST   | 129   | only user of `createEngagement`                                                                                                                                             |
| `admin/entities/[id]/merge.ts`                   | POST   | 40    | named only in `docs/api/README.md:37`                                                                                                                                       |
| `portal/operator/settings/skill-toggle.ts`       | POST   | 76    |                                                                                                                                                                             |
| `portal/operator/settings/output-class-specs.ts` | POST   | 313   | its header says the portal no longer posts here; the seat writes the vault object itself (`establish_intake/intake.py:155`, `operator/bin/publish-output-class-spec.py:50`) |
| `portal/operator/settings/trust-ceiling.ts`      | POST   | 11    | answers 410                                                                                                                                                                 |
| `mcp.ts`                                         | all    | 16    | answers 410 (ADR 0057)                                                                                                                                                      |
| `internal/sentry-probe.ts`                       | POST   | 32    | run by hand                                                                                                                                                                 |
| `auth/magic-link.ts`                             | POST   | 111   | sign-in page is Clerk only                                                                                                                                                  |

### Called from outside the app

| Caller                      | Routes                                                                                        |
| --------------------------- | --------------------------------------------------------------------------------------------- |
| Outside webhook or redirect | stripe 431, signwell 200, resend 261, sentry 317, healthchecks 121, Google OAuth callback 112 |
| Seat or worker              | `internal/heartbeat` 177, `internal/operator-request-card` 106, `health` 51                   |
| claude.ai                   | `operator/[customer]/mcp` 96                                                                  |

The full per-route caller list is in `web-work/api.txt` beside this file.

### What each group takes with it

| Group                      | Total | Whole files                                                                                                                                                        | Parts of files                                                                                   | Tables                                                                                                     |
| -------------------------- | ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| Assessments                | 1,785 | 5 routes 550; `scripts/e2e-extraction-test.ts` 342; `src/lib/claude/extract.ts` 149; `src/portal/assessments/extraction-prompt.ts` 351, `extraction-schema.ts` 316 | `storage/r2.ts` 43, `db/assessments.ts` 31, `llm/models.ts` 3                                    | `assessments` **stays**: booking (`availability.ts:304`, `rollback.ts:40`) and `db/meetings.ts:217` use it |
| Settings trio              | 1,221 | 3 routes 400; `portal/operator/voice-corrections.ts` 286                                                                                                           | `output-class-specs.ts` 343 of 667, `format-assertions.ts` 156 of 333, `config-governance.ts` 36 | `operator_voice_corrections` goes                                                                          |
| Quotes, engagements, merge | 394   | 3 routes 260                                                                                                                                                       | `db/engagements.ts` 88, `db/entities-extra.ts` 46                                                | none                                                                                                       |
| Time entries               | 384   | 2 routes 193; `db/time-entries.ts` 191                                                                                                                             |                                                                                                  | `time_entries` goes                                                                                        |

Caution on assessments: `extraction-schema.ts` is named as the source of truth for the five-category extraction taxonomy in ADR 0001, ADR 0039:51, `decision-stack.md:645` and `CLAUDE.md`. Removing it changes those documents. `operator/assessment-eval/` (1,246 lines, an evaluation harness no workflow or package script runs) only mentions this code in a comment (`llm.ts:5`), so it is not affected.

### Pages nothing links to

| Page                                                         | Lines with what only it uses | Note                                                                                                                       |
| ------------------------------------------------------------ | ---------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Portal `[instance]/calendar`                                 | 1,055                        | each row links to `calendar/<id>` (`CalendarItemRow.astro:74`), a page that **does not exist**                             |
| Portal `[instance]/compliance` and `compliance/audit-record` | 693                          | the handbook (`operator-console.md:42,121`) tells clients' administrators to read the Record here; no portal page links in |
| Portal `[instance]/skills`, `[instance]/onboarding`          | 404                          | described in `operator-console.md:126,144`                                                                                 |
| `/admin/operator/alerts`                                     | 518                          | only its own line 175 links to it; `admin-console.md:39` says "Fleet, then Alerts"                                         |
| `src/pages/dev/*`, `src/pages/design-preview/*`              | 1,099                        | return 404 in production                                                                                                   |
| `/patterns`                                                  | 65                           | flag off, `wrangler.toml:52,234`                                                                                           |

The Operator page links out only to `activity` and `settings` (`[instance]/index.astro:348,357`). These compliance pages are where "how do I know what it did?" is answered, so linking them may be right and removal wrong.

Five redirect stubs (account, configure, people, scope, work; 60 lines) keep old addresses alive.

## 2. Unused exports and files

`knip --production` reports one file, `scripts/lib/doc-paths.ts` (40 lines, used only by `tests/docs-paths.test.ts`), and no unused export or type. The gate works, but it treats every route as used, so dead code hides behind uncalled routes.

| Directory                          | Hidden dead lines (four groups) |
| ---------------------------------- | ------------------------------- |
| `src/pages/api`                    | 1,403                           |
| `src/lib/operator`                 | 499                             |
| `src/lib/db`                       | 356                             |
| `src/lib/portal/operator`          | 322                             |
| `src/lib/claude`, `storage`, `llm` | 195                             |
| `src/portal/assessments`           | 667                             |
| `scripts`                          | 342                             |
| `src/components`                   | 0                               |

`src/lib/portal/operator/facet-registry.ts` (376) has no importer except two tests. `src/lib/db/obligation-capture.ts` (300) has none in `src` but is used by `.claude/bin/register`. Keep it.

## 3. Industry pages

`src/pages/packs/` has 12 pages, 3,336 lines. Eleven have the same sequence of components (3,079 lines); `law-firm` (257) adds one "In Use Today" section.

| Part of each page                      | Differs between pages?    |
| -------------------------------------- | ------------------------- |
| 10 component imports (a 17-line clone) | no                        |
| `productSchema`                        | name and description only |
| `lifecycleSteps`                       | text                      |
| 90 to 98 of 150 to 180 markup lines    | identical to `dental`     |
| Titles, headings, paragraphs           | text                      |

A script pulled all the text of the 12 pages into typed data formatted by the repo's Prettier settings: **1,843 lines** (144 to 158 a page). With one `[slug].astro` template and a type, estimated at 160 lines, the total is about 2,000, a saving of about 1,330. The saving is markup; the text stays. Inline links and emphasis must survive as rich text.

## 4. Alert emails

Five senders in `workers/fleet-alerts/src` repeat the same block: no-key branch, POST to Resend, headers, from and to defaults, status check, id parse, catch.

| Sender                      | Lines | Differs by                                                                               |
| --------------------------- | ----- | ---------------------------------------------------------------------------------------- |
| `shortfalls.ts:384-417`     | 34    | already general: `sendEmail(env, subject, html)`, also used by `shortfall-digest.ts:135` |
| `rollout-failed.ts:146-178` | 33    | nothing                                                                                  |
| `send-refused.ts:173-205`   | 33    | nothing                                                                                  |
| `sink-notify.ts:115-148`    | 28    | nothing                                                                                  |
| `transition-email.ts:52-76` | 25    | thread headers                                                                           |

Keep the `shortfalls.ts` one, add optional headers, move it to its own file: about 100 lines go. None retries.

**Finding.** The `rollout_failed` email can never send. `mail-policy.ts` lists `rollout_failed` as quiet, and `rollout-failed.ts` checks that before sending. The sender and its subject and body builders are dead (about 30 lines beyond the sender counted above); only the marker write is live.

`workers/cost-anomaly/src/notify.ts:41-83` is the only sender in its worker, so nothing to merge there. In `src/`, `request-card-email.ts:588-637` has its own POST beside `src/lib/email/resend.ts`. Folding it in needs four options there (idempotency key, plain text, several recipients, from), and the two disagree when the key is missing: `resend.ts` reports success, the card sender reports failure. Concept ratchet `resend-senders` is 11, target one per language.

## 5. Parallel code

jscpd: 118 clones, 2,149 repeated lines, 1.86% of `src/`.

| Lines                   | Where                                                                                  |
| ----------------------- | -------------------------------------------------------------------------------------- |
| 60 + 29                 | `portal/engagement/proposals/[id].astro` 128-187 and 309-368; 191-219 and 368-396      |
| 59                      | `components/admin/EntityContactsPanel.astro` 43-101 and 110-168                        |
| 58                      | `connector-reconsent.ts` and `skill-toggle.ts` (the second has no caller)              |
| 57                      | `invitations.ts:14-70` and `role-action.ts:18-71`                                      |
| 52 + 19                 | `AuditLogTable.astro` and `CalendarAgenda.astro` (the second is unlinked)              |
| 49                      | `layouts/AdminLayout.astro` and `PortalShell.astro`; repeated in 7 preview pages       |
| 46, 44, 45              | opening blocks of portal connections, skills, team; Operator page and `settings/users` |
| 39 + 18                 | `db/assessments.ts` and `db/meetings.ts`                                               |
| 39, 32, 24-28 (8 pages) | opening blocks of `admin/operator/[customer]/*`, plus 20-23 lines of header            |
| 39                      | portal activity, calendar, onboarding                                                  |
| 31-34                   | portal billing, engagement, setup, home                                                |
| 33                      | OAuth providers `google-workspace.ts:62` and `ms-graph.ts:59`                          |
| 32 + 17                 | `PortalNav.astro` and `PortalTabs.astro`                                               |
| 28                      | `aliveness.ts:303` and `audit.ts:687`; `alerts.astro:257` and `costs/index.astro:395`  |

Largest single win: one "open this instance's page" helper for the portal and one for the admin Operator pages.

**Admin and portal doing the same job**

| Job                             | Admin                                                               | Portal                                          | State                                                  |
| ------------------------------- | ------------------------------------------------------------------- | ----------------------------------------------- | ------------------------------------------------------ |
| Page shell                      | `AdminLayout`                                                       | `PortalShell`                                   | copied, 49 lines                                       |
| Words for the permission levels | `src/lib/admin/governance.ts:186` ("Autonomous", "Confirm to send") | `tier-language.ts` ("Handles it", "Asks first") | **two vocabularies; admin's are not the definition's** |
| Words for the kinds of action   | `governance.ts:207`                                                 | `tier-language.ts` `KIND_LABEL`                 | two lists                                              |
| Activity and Record             | `runtime-observe.ts` 94                                             | `activity-read.ts` 401, `audit.ts` 757          | not compared in depth                                  |
| People, client systems          | `people-view.ts` 107, `connectors-view.ts` 145                      | `team-read.ts` 115, `connections.ts` 134        | not compared in depth; no clone found                  |

## 6. Two tables

|                   | `operator_voice_corrections`                                                                                                                | `captain_time_events`                                                                                                              |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| Created by        | `migrations/0102_operator_voice_corrections.sql:88`                                                                                         | `migrations/0083_central_cost_telemetry.sql:55`; an earlier seat copy in `operator/migrations/0006_cost_attribution_rollup.sql:55` |
| Writer            | `voice-corrections.ts:137,185`, called only by the uncalled `output-class-specs.ts:207,301`                                                 | none in the repo; ADR 0062:61 says the command "remains unbuilt"                                                                   |
| Reader            | none                                                                                                                                        | none                                                                                                                               |
| A page writes it? | no                                                                                                                                          | no                                                                                                                                 |
| To remove         | drop migration; the library (286) and route; row at `decommission_inventory.py:148`; `tests/voice-corrections.test.ts`; `data-model.md:114` | drop migration; row at `decommission_inventory.py:129`; `data-model.md:118`; `cost-telemetry-events.md:14`; a note on ADR 0062     |

`docs/plans/product-definition/console-database.md:100` keeps the first table as "live code paths". The code path has no caller, so that reason does not hold. Count the rows of both before dropping; they were not queried here.

## 7. `src/lib/operator` by the definition

19,149 lines, 596 of them a fixture. "Old word" means the file's **name** uses a retired or superseded word. "Persona" is newly retired on this branch.

| Files (lines)                                                                      | Definition's term                            | Old word in name                                                                                                             | Target folder                                                       |
| ---------------------------------------------------------------------------------- | -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| `entitlement-compiler` 269                                                         | Permissions                                  | **entitlement**                                                                                                              | `permissions/compile`                                               |
| `vertical-floors` 105                                                              | Permissions                                  | floors; the header says "Ceilings"                                                                                           | `permissions/` (see 8)                                              |
| `floor-triggers` 68                                                                | Enforcer, words that hold an email           | floor                                                                                                                        | `permissions/held-words`                                            |
| `permission-scale` 50                                                              | Permissions                                  | no                                                                                                                           | `permissions/scale`                                                 |
| `authority` 188                                                                    | who may change a setting                     | authority: in the definition it is the question, not this switch                                                             | `permissions/who-may-change`                                        |
| `routine-grid` 446, `send-render` 262                                              | Routines                                     | grid                                                                                                                         | `routines/`                                                         |
| `heartbeat-*` 1,022 (5 files)                                                      | Caretaker                                    | no                                                                                                                           | `caretaker/`                                                        |
| `sticky-stop-clear` 112                                                            | Pause                                        | sticky-stop                                                                                                                  | `pause/`                                                            |
| `credential-*` 339, `infisical-secret-transport` 108                               | Broker, credentials                          | no                                                                                                                           | `credentials/`                                                      |
| `capabilities/types` 57                                                            | Connectors, kinds of client system           | capability                                                                                                                   | `connectors/`                                                       |
| `audit-head` 120, `runtime-read*` 359                                              | the Record                                   | audit                                                                                                                        | `record/`                                                           |
| `request-card*` 1,606 (5 files)                                                    | Updates to SMD about a Request               | card                                                                                                                         | `requests/`                                                         |
| `output-class-specs` 667, `format-assertions` 333                                  | Knowledge: how the firm wants things written | output-class                                                                                                                 | `standards/`                                                        |
| `fly-app-registry*`, `machine-url`, `seat-*.generated`, `work-kind*.generated` 349 | seat facts and kinds of work                 | no                                                                                                                           | `generated/`, with `machine-url` and the registry reader in `seat/` |
| `mcp/` 1,806 (11 files)                                                            | Communication channel: Claude                | no; two headers still say "SPIKE SCAFFOLD"                                                                                   | `channels/claude/`                                                  |
| `customer-yaml/` 10,883 (42 files)                                                 | the client's settings                        | `sections-personas` 345, `-persona-skills` 423, `-personas-send-as` 111 (**persona**); `-capabilities` 119; `-authority` 126 | `settings/`, sub-folders by the six questions                       |

Settings by question: `access/` (connectors, MCP connector, Google auth, Gmail push, record stores, document readers, custody guard); `communication/` (people, Telegram, staff send-as, send policy, sender enrollment, note recipients, device senders, escalation); `knowledge/` (firm identity, output classes, relationship); `authority/` (personas, scope, authority, logic-in-code); `work/` (persona skills, bundles and cron, webhook triggers, drafting cost limit); `seat/` (identity, vertical, addons, seat, observability). `types.ts` (1,572) would split the same way.

**`src/lib/portal/operator`** (8,750)

| Group                     | Files (lines)                                                                                                                                                    | Target                                           |
| ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| The Record                | audit 757, activity-language 633, object-audit-record 599, activity-read 401, rbac-audit 165, compliance 119, action-events 126, customer-yaml-audit 58          | `record/`                                        |
| Permissions               | permission-change 455, config-governance 193, tier-language 56, client-rbac 92, people-access-gate 34, advanced-settings-auth 56                                 | `permissions/` ("governance", "tier", "rbac" go) |
| Settings                  | customer-yaml-editor 650, customer-config-reconstruct 201, settings-page 197, settings 113, configure 99, scope 135, change-request 137, change-request-flash 27 | `settings/`                                      |
| Work                      | facets/work 323, skill-summaries 186, skills 103, calendar 446, schedule 58                                                                                      | `work/`                                          |
| Health and pause          | aliveness 442, pause-control 222                                                                                                                                 | `caretaker/`, `pause/`                           |
| People and client systems | team-read 115, people 50, account-read 142, connections 134, onboarding-read 109                                                                                 | `people/`, `client-systems/`                     |
| Page helpers              | overview 135, hero 120, pagination 35, return-to 51, domain-surface 75, facet-registry 376                                                                       | `page/`                                          |
| Knowledge                 | stated-preference 39, voice-corrections 286 (dead)                                                                                                               | `knowledge/`                                     |

Retired words also name routes (`settings/entitlement.ts`, `settings/trust-ceiling.ts`), admin pages (`authority.astro`, `governance.astro`) and the seat endpoint `/runtime/entitlements` (`permission-change.ts:333`). The endpoint needs both ends changed together.

## 8. Definitions stated twice, web and seat

| Definition                         | Declared today                                                                                                                                                  | Generated?                                    | What holds them equal                                                                                                                   | Hand lines in `src`                                                            | Proposal                                                             |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | -------------------------------------------------------------------- |
| Permission scale, settings names   | `operator/contracts/client-settings-names.yaml`                                                                                                                 | no                                            | `permission-scale.test.ts`, `settings-names.test.ts`                                                                                    | about 40 (`permission-scale.ts:11`, `settings-names.ts:35-64`, `types.ts:151`) | generate from the yaml                                               |
| Kinds of action                    | `shared/action_classes.py`                                                                                                                                      | no                                            | `operator-action-class-parity.test.ts` for `types.ts`                                                                                   | 32 (`types.ts:192,233`, `request-card.ts:152`), plus two label maps            | new yaml; generate both languages                                    |
| Kinds of work                      | `operator/contracts/work-kinds.yaml`                                                                                                                            | **yes**, `gen-work-kinds.py`                  | `test_task_work_kinds_generation.py`, `work-kind-lists.test.ts`                                                                         | 0                                                                              | done in `src`; `request_cards.py:118` still lists five by hand       |
| Heartbeat fields                   | `operator/observability/heartbeat-fields.json` (45)                                                                                                             | no                                            | `heartbeat-field-parity.test.ts` posts every field                                                                                      | about 47 (`HeartbeatBody`, `heartbeat-parsers.ts:19`)                          | generate the type; keep the test                                     |
| Heartbeat word lists               | the Python emitters                                                                                                                                             | no                                            | same test, for supervisor states and stop conditions only. No parity test found for `SPEC_VERDICTS`, shortfall classes or refusal kinds | about 37 (`:75`, `:103`, `:296`, `:424`, `:542`)                               | add to the JSON; generate                                            |
| Record action names                | overlay `schemas.py:61-248` (188 lines), and again in `adapter/audit_log.py`, `audit.ts:53`, `audit-action-vocabulary.json`, `audit-action-type-producers.json` | no; only the old-to-new rename is generated   | `audit-vocabulary-parity`, `activity-language-producers`, `operator-audit-producers`, `portal-operator-audit` tests                     | 233 (`audit.ts:53-285`)                                                        | one yaml: name, producer, shown or hidden and why; generate the rest |
| Writing standards                  | `operator/contracts/output-classes.yaml`                                                                                                                        | no                                            | `output-class-declarations.test.ts`                                                                                                     | 1 (`SPEC_PROPERTIES`), and **six Python copies**                               | generate one constant per tree                                       |
| Format rules                       | `shared/format_check.py:43`                                                                                                                                     | no                                            | `format-assertions.test.ts:78` compares with a list typed into the test, **not with the Python**                                        | 8                                                                              | put in `output-classes.yaml`; generate                               |
| Vertical floors                    | `shared/action_classes.py:112`                                                                                                                                  | no                                            | tests on both sides check the shape and that it is empty                                                                                | 105-line file for an **empty** map on both sides                               | Captain's call (removes a safeguard's machinery); else generate      |
| Verticals, add-ons, retention days | `types.ts:32,65,126`                                                                                                                                            | no                                            | shared fixtures (`customer-yaml-parity-contract.test.ts`) for the vertical list, also in `validate.py:55`                               | 51                                                                             | read from `operator/verticals/*/vertical.yaml`                       |
| Client-system kinds                | `capabilities/types.ts:41` and `types.ts:13`                                                                                                                    | no                                            | compiler, one way                                                                                                                       | 18, both inside `src`                                                          | derive the type from the list                                        |
| Request-card words                 | `shared/request_cards.py`                                                                                                                                       | no                                            | `request-card-wire-names.test.ts`, `operator-request-card.test.ts` (reads `reply_could_not.py`)                                         | 21 (`request-card.ts:49,69`), plus the 69-line rename file                     | yaml; delete the rename file once every seat sends the new words     |
| Words that hold an email           | overlay `content_floor.py`                                                                                                                                      | no                                            | `chase-voice-signature.test.ts`, against a skill's table and **not the Python**                                                         | 20 (`floor-triggers.ts:37`)                                                    | generate                                                             |
| Model prices                       | `operator/adapter/cost_telemetry/anthropic_pricing.json`                                                                                                        | imported directly by `workers/cost-telemetry` | n/a                                                                                                                                     | 0                                                                              | none                                                                 |
| Model ids                          | `src/lib/llm/models.ts:40`; packs' `models.toml` on the seat                                                                                                    | no                                            | `llm-models.test.ts`                                                                                                                    | 1 stray                                                                        | fix `admin/operator/provision.astro:46`                              |

Hand-kept lines in `src` that would become generated: **about 510**, 233 of them Record action names. `SKILL_SUMMARIES` (162) and `CLIENT_LANGUAGE` (166) are authored client wording, not copies, and stay.

**Finding.** `provision.astro:46` sets new seats to `claude-opus-4-7`. No seat in `operator/customers` uses it (seven are on `claude-sonnet-5-5`, three on `claude-sonnet-4-6`).

## 9. Scripts and tests

| Script                               | Lines | Referenced by                                                                 |
| ------------------------------------ | ----- | ----------------------------------------------------------------------------- |
| `scripts/e2e-extraction-test.ts`     | 342   | one old review document                                                       |
| `scripts/test-signwell-text-tags.sh` | 132   | nothing but itself and a sprawl snapshot (`scripts/sprawl/snapshot.json:600`) |
| `scripts/lib/doc-paths.ts`           | 40    | only `tests/docs-paths.test.ts` (32); they live or go together                |

No other script is referenced only by docs or tests.

| Test                                                                                                                                  | Lines | Goes with                             |
| ------------------------------------------------------------------------------------------------------------------------------------- | ----- | ------------------------------------- |
| `time-entries`                                                                                                                        | 228   | time entries                          |
| `voice-corrections`                                                                                                                   | 343   | settings trio                         |
| `claude-extract`, `extraction-prompt`                                                                                                 | 430   | assessments                           |
| `assessments`                                                                                                                         | 91    | assessments; check each case first    |
| `magic-link`                                                                                                                          | 273   | magic link, if removed                |
| `sentry-probe`                                                                                                                        | 83    | the probe                             |
| `output-class-specs` 744, `format-assertions` 303, `config-governance` 311, `content-disposition` 37, `quotes` 546, `engagements` 458 | part  | only the cases for removed functions  |
| `operator-facet-legibility` 97, `operator-shared-viewer` 30                                                                           | stay  | the only users of `facet-registry.ts` |

Whole-file tests for the four groups: about 1,090 lines. `tests/assessments-behaviour.test.ts` (233) tests the live database code and stays.

## Not measured

- Live traffic and row counts.
- Whether removal passes the full test suite; only knip was run on the trimmed copy.
- The admin and portal pairs marked "not compared in depth".
