# Design: the Document Deliverables System in one package (commit dd0c332fa, 2027-01-01)

T = `operator/runners/tasks/tasks`. DD = `operator/document_deliverables`. Counts are non-test Python lines, measured today.

What the measurements say, and what the design rests on:

- DD's own core (coordinator, finish, save, reply, record, tool, plumbing, pickup: 5,120 lines) was designed as a whole on 2026-12-24 and imports nothing from `support`, `runs` or `packs`. It directly needs 9,224 lines of T (seat access, the matter file, filing read-back, the spend ledger, stated rules).
- Everything else is one ball: any seat command or any ready-made run imports about 66,800 lines of T, and `row_tools` alone pulls 38,319 of `support`'s 41,615. That ball was never designed; it is the chronology's runner with each later kind bolted on. Imports cannot split it. Folders by component can.
- So: the core is **moved**. The ball is **cut along component lines and moved**, not rewritten, where its output is measured (chronology bar, litigation lists, negotiation watch). Three things are **rewritten**: the cost limit, the workspace's bash pickup, and the Library's reading side. Nothing that a measured past result depends on is rewritten.

## 1. Target layout

```
operator/document_deliverables/
  coordinator/   code: one record per request, the order of the steps, THE cost limit, routines, hand back
  lead/          lead.md and what only the Lead is given (the plan's shape)
  worker/        worker.md, the agents' one tool (tool.py keeps its module name), starting a ready-made run
  checker/       checker.md, the list code makes for it (changes, left out, rules marked), the two code stops
  supervisor/    the look, supervisor.md, pickup of handed requests (today's bash tick, in Python)
  library/       reading the Library and Standards for a request; the keeper's workspace half
  delivery/      save once, read back, last look, one reply: code that acts through the seat (seam to Core)
  seat/          the one doorway to the client's Operator: Seat.call(op), the list of ops, stand-ins for tests
  matter_file/   list, fetch, pages, page store, hide/strip: reading and making files of one matter
  kinds/         one folder per kind of work: chronology, litigation, negotiation, demand, records, drafting_forms
  task_host/     the one frame a ready-made run or routine runs on (today `runs/core`, ports)
  hand_finish/   SMD's by-hand tools, fenced and unchanged, kept until the Operator is reliable
  settings.json  the agents' allow and deny rules
operator/runners/tasks/tasks/   the seat's own: its nine commands, its queue, and the doorway modules the workspace calls by name
operator/ops-machine/           the workspace image: timers that call `run`, nothing that knows a module or a folder
```

`packs/law_ca/*` folds into `kinds/*` (a trade's knowledge stays apart inside each kind as `law_ca/`). `runs`, `support`, `plumbing`, `pickup` cease to exist.

## 2. Pieces, in build order

**P0. The rails.** Delivers: three tests and one baseline, so every later move is checked by code. (1) A frozen list of what the workspace says to a seat by name (`-m tasks.handed_seat`, `tasks.<kind>.workspace_task`, `enter_by_workspace`, `plan_by_workspace`, `deliver_by_smd`, `library_stock_seat`, `textcache`, `task_measures`, and every import inside the `-c` scripts in `support/seat_*.py`): each must exist in T, and none may change. (2) Deny rules generated from the folder listing: every sub-folder of DD but the tool must have its lines in `settings.json`, old spelling and new, or the build fails. (3) `.github/workflows/operator-substrate.yml` covers every new folder. Baseline: run `tests/replay_saved.py`, `support/dry_sitting.py`, `check_dry.py`, `litigation_dry.py`, `chron_replay.py` on main and keep each ending as the answer key. New code: about 300 lines. Follows nothing. One builder. Restarts: none. Way back: revert.

**P1. `seat/` and `matter_file/`.** Move (the op list in `plumbing/__init__.py` is already one contract). In: `plumbing/seat.py`, `ops.py`, `reads.py` (528); `support/seat_*.py` (5,109); T `seat.py`, `seat_env`, `seat_bound`, `case_turn`, `workspace_seat`, `broker_client` (about 1,150); T `matter/` (3,755), `textcache`, `paid/`, `stages/`, `plumbing/files.py`, `strip.py`. T keeps each moved name as a two-line module that points at the new home, because an old seat is called by those names. Interface: `Seat.call(op, **args)`; `matter_file.list/fetch/pages`. Follows P0. Two builders, by folder. Restarts: workspace idle pull. Proof: `replay_saved`, `dry_sitting`, `rehearse_seat`; the op list byte-identical before and after. Way back: revert.

**P2. One cost limit, in `coordinator/limit.py`.** Rewrite: eleven homes, none the owner. In: `plumbing/cost.py` (135), T `ledger.py`, `budget.py`, `spend.py`, `limits.py` (1,055), and the amounts now at `handed_task.py:55`, `seat_task.py:69`, `worker_cli.py:91`, `stock_reader.py:93`, `packs/law_ca/negotiation/task.py:65`, `negotiation_verbs.py:100`. Out: the second $200, the second $10, `handed_task.kind_cap_usd`. One table of named amounts and one pair, `give(request, run)` and `settle(run, spent)`; `task_host`'s per-call reserve (`runs/core/spend.py`, 448) and T's `Budget` stay as mechanics but ask `limit` for their figure. Every dollar amount and every name is unchanged (`DEFAULT_LIMIT_USD` 200, `DEFAULT_CAP_USD` 30, `WALLED_MAX_USD` 50, `PASS_MAX_USD` 3, `JOB_CAP_MICROS` 10,000,000, `limit_usd` 450 and 200 in `workspaces.json`). `scripts/captain-approval-proof.mjs` pairs a removed limit with an added one only inside one file, so this move reads as limits removed: see open point 3. Follows P1. One builder; owns `coordinator/limit.py` and the six lines. Restarts: workspace idle pull (the seat's $10 copy is equal, so mixed versions agree). Proof: for every saved request in the replay set, `limit()` gives the same dollars before and after, printed as a table; `test_eight.py`, `test_seat_limit_*`, `test_routine.py`. Way back: revert.

**P3. `coordinator/`, `lead/`, `worker/`, `checker/`, `delivery/`.** Move. In: `coordinator.py`, `finish.py`, `record.py`, `agents.py`, `asks.py`, `plumbing/ready_made.py`, `scripts.py`, `take.py`, `thread.py` to coordinator; `save.py`, `reply.py`, `attach.py` to delivery; `changes.py`, `support/result_bar.py` callers and the rule marks to checker; the four pages to their folders; `tool.py` stays at `document_deliverables/tool.py` because a stopped request's next agent, the allow rule and `run says tool` all name it. Interface: `coordinator.run(request)`; its last act is `delivery.hand_back(request, files, reply)`. `ops-machine/run` edited in the same commit (its names for the image do not change). Follows P1. One builder. Restarts: workspace idle pull. Proof: every test under `document_deliverables/tests` (32 files), `replay_saved`, `tests/ops-run.test.ts`, `tests/ops-image-checkout.test.ts`, `test_begun_before.py`. Way back: revert.

**P4. `kinds/` and `task_host/`.** Move, one kind per builder, each owning its folder. chronology: T `medchron/` 2,923, `packs/law_ca/chronology` 14,804, `support/chron_*` 2,517. litigation: T `litigation/` 18,347, `support/litigation_*` 840. negotiation: T `negotiation/` 5,596, pack 756, support 572. demand: T `demand/` 4,005, pack 151. records: T `records/` 292, `handed_attach`. `task_host/`: `runs/core` 7,132, `ports`, `api`, `agent`. What is common stays common and is not per kind: one task host, one ledger (P2), one verdict reader (T `verdict.py`); `scripts/sprawl/concepts.ts` targets (`kind-host`, `verdict-readers`, `kind-ledger-classes`) must read 1 after this piece. Per kind stays only: what makes the document, what accepts it, and the seat's writer for it. Each kind declares itself in one file in its folder; `workspaces.json` `ready_made` then names the kind, not a module path. T keeps the doorway names. The task host's table `jobs` (`schema.py:27`) is renamed `tasks` when the store is opened, in one transaction, and the opener goes both ways as slice E's did. Follows P1, P2. Five builders at once. Restarts: workspace idle pull; rides the Operator release for the seat's writers. Proof: chronology `chron_replay` and the bar; litigation `litigation_dry` and its golden lists; negotiation `dry_sitting` over past slots; `operator/rehearsal` scenarios; table round trip on a copy. Way back: revert; the opener renames back.

**P5. `library/`.** Rewrite of the reading side only: it is spread over `plumbing/library.py` (274), `support/library_*` (1,397), `paper_slot`, `voice`, T `drafting/library_pick.py` (334) and the connector's `library_pick.py` (335), two pickers for one choice. One owner call: `library.lay(kind, person, matter)`, which asks the seat two questions and nothing else: `knowledge_for` (what applies) and the Library's list and get. The keeper (`support/stock_*`, 3,030) moves in unchanged. Every write stays with the seat's one root writer. The seat-side homes (broker, connector kit, Smokeball connector, `spec_applier`, `establish_intake`, T `library_setup`/`library_edit`/`firmbase`) are Standards' and the Core designer's: the seam is those two questions plus `submit`. Follows P1. One builder. Restarts: workspace idle pull. Proof: for each kind and attorney the firm's library holds, the laid-out folder (file hashes, `rules.txt`, `voice.txt`, `choice.json`) is identical before and after; `stock_reader_dry`. Way back: revert.

**P6. `hand_finish/`.** Move, whole and unchanged, on purpose. In: `row_tools` and `row_*` (2,428, less `recipe-run` and `prepare-run`, which go to their kinds), `result_check` and `result_*` (3,748), `check_*`, `verify_*`, `facts_*`, `exhibit_*`, `structure_*`, `lead_*`, `hand_*`, `note_by_hand` (about 9,000), and T `drafting/` (30,477), which no request reaches since 2026-12-27 except its form filler. One command in, the one SMD uses now. Follows P3, P4. One builder. Restarts: workspace idle pull. Proof: `check_dry`, `verify_dry`, `result_replay`, `result_structure_replay`; `ops-handoff` tests. Way back: revert.

**P7. `supervisor/` and the workspace's own names.** Rewrite of `ops-coordinator-tick`, `-take`, `-run` (1,446 lines of bash in the image) into `supervisor/pickup.py` beside `pickup/candidates.py` (545) and `supervisor.py` (159): the image cannot follow main, and 55 of those lines name stored folders. The image keeps timers that call `run`. Then the names, through one module that is the only place a path is spelled: `~/workrunner` to `~/requests`, `~/finisher` to `~/pickup`, `state/monitor/eight` to `state/requests`; settings keys `handover` to `handed`, `workrunner` to `library`, `monitor` to `supervisor`, `eight` to `document_deliverables`, `monitor.eight: standalone` to `on: true`. Folders are renamed once, at a tick with no request open, and the old path stays as a link because finished requests hold full paths; their files are not rewritten. `settings.json` carries both spellings in the same commit. `lanes:` and `taken_by: workrunner` in `kind-proofs.yaml` become `kinds:` and `workspace`: the seat must hear both first (its file is fetched from the vault at boot and applied live), so the readers ride the Operator release and the file changes in a later PR. Follows P3. One builder for Python, one for the image. Restarts: one workspace image update, then idle pull. Proof: `ops-selftest`, `tests/ops-finisher.test.ts`, `ops-idle-stop`, `ops-image-checkout`; a folder round trip on a copy of the workspace's tree, cut off before each step. Way back: the previous image; the links keep old paths answering.

**What is left in T (the seat's nine commands).** `firmbase`, `lane-proof`, `library-list`, `library-setup`, `library-stock`, `litigate`, `litigate-d12-seed`, `rewake`, `validate-config`; the queue and its host (`daemon`, `child`, `resume`, `requeue`, `retention`, `run_record`, `task_state`, `verdict`, `work_kind_*`); and the doorway modules. The first five are the Library's writer, the queue is the Scheduler's: both are the Core designer's. Everything else in T (about 80,000 lines) is in DD after P1 to P6.

## 3. The fewest restarts

1. P0 to P6 merge one by one. The workspace takes each at its next idle pull by itself. No restart, no prompt. Every merge must run whole by itself, because the workspace may stop on any commit.
2. One workspace image update (the client's workspace and smd-ops, one prompt each), before P7's names: thin timers, and hears both spellings.
3. One release of the client's Operator (test Operator first), after P6: the doorway modules over the new homes, and hears `kinds:` and `workspace`. It needs the Captain's yes naming it, and a quiet seat: every kind's fingerprint changes.
4. One follow-up PR with no restart says the new words in `kind-proofs.yaml`. The old hearing comes out with the next ordinary release.

## 4. Open points for the Captain

1. The definition says the Operator Agent "delivers what comes back"; today code saves and sends the Checker-read reply through the seat, with no agent turn. Making the agent deliver is a change of behaviour (a paid turn per request, and words nobody checked could go out); I recommend keeping today's behaviour and calling that code the hand-back, with `delivery/` as its folder word.
2. The definition calls the Supervisor an agent; it is a five-minute timer in code that asks an agent only when a request has stopped or hourly. I recommend keeping it and accepting that as the Supervisor.
3. Moving each spend limit to one home with the same name and the same number trips the merge check, which reads a moved limit as removed. I recommend letting the check pass a limit that reappears in the same PR under the same name and number; otherwise that one PR carries his approval line.
4. `~/requests`, `~/pickup` and "hand finish" are words the definition does not give; I recommend them as internal names only.

## 5. Not read, assumed

- assumed: `docs/handbook/ops-machine.md`, `map.md` lines 185 to 221, and the other reviewers' reports say nothing that changes this.
- assumed: the seat's tasks bundle can carry any folder under `operator/`, so doorway modules may import from DD on the seat.
- assumed: `packs/law_ca/chronology` (14,333 lines no import reaches) is loaded by name by the recipe, so it is live; and `runs/reference` and `standins` (5,158) are test scenarios, the dead-code designer's.
- assumed: `litigate` still has a caller on the seat; if not, it leaves with its kind.
- assumed: how much of T `drafting/` the form filler needs was not traced; P6 moves it whole either way.
- assumed: the bodies of the three bash pickup scripts hold no behaviour beyond what their headers and `pickup/candidates.py` describe.
- assumed: the task host's store is on the workspace only, so its table rename needs no seat release.
