---
title: The work runner
date: 2026-12-05
status: accepted
captain: Scott Durgan
supersedes: docs/adr/0051-operator-durable-task-execution-substrate.md (tenets 1, 2, 3 and 7), docs/adr/0103-the-jobs-runner.md (decisions 1 and 2, for new work only)
amends: docs/adr/0050-operator-task-execution-framework.md
related-adr: docs/adr/0050-operator-task-execution-framework.md, docs/adr/0051-operator-durable-task-execution-substrate.md, docs/adr/0103-the-jobs-runner.md, docs/adr/0104-logic-in-code-six-mechanisms.md, docs/adr/0007-per-customer-machine-isolation.md
enforced_by:
  - operator/document_deliverables/runs/tests/test_lead_scenarios.py
  - operator/document_deliverables/runs/tests/test_a_scenarios.py
  - operator/document_deliverables/runs/tests/test_b_scenarios.py
  - operator/document_deliverables/runs/tests/test_c_scenarios.py
  - operator/document_deliverables/runs/tests/test_c_names_nothing.py
  - operator/document_deliverables/runs/tests/test_c_second_kind_by_declaration_only.py
  - operator/document_deliverables/runs/tests/test_store.py
  - operator/document_deliverables/runs/tests/test_scenario_table.py
  - operator/document_deliverables/runs/tests/test_e_scenarios.py
  - operator/document_deliverables/runs/tests/test_kept_files.py
  - operator/document_deliverables/runs/tests/test_reference_kinds.py
  - operator/document_deliverables/runs/reference/selfcheck.py
  - operator/document_deliverables/runs/reference/in_image.sh
---

# ADR 0108: The work runner

- **Status:** Accepted (2026-12-05)
- **Decider:** Captain (the order to rebuild the job runner from the ground up); mechanism by the agent
- **Supersedes:** ADR 0051 tenets 1, 2, 3 and 7; ADR 0103 decisions 1 and 2 for new work only. The old runner (`operator/runners/jobs/`) stands, and keeps those decisions, until piece 7 of the map (`docs/plans/document-deliverables/map.md`) removes it.
- **Keeps:** ADR 0051 tenets 4 (lease fencing) and 5 (cost enforced before the spend).
- **Amends:** ADR 0050: fulfils its 2026-06-23 amendment, which asked for a synthetic reference suite that proves the rails before any real job rides them.

## The winning line

"Any client's request for any kind of work runs through one job runner that needs no client-specific or job-specific code."

## Context

On the client seat, 84 jobs ran between 2026-11-06 and 2026-12-05 and 5 were delivered first time (`.claude/bin/kinds`, measured 2026-12-05). The plan for piece 1 (`docs/plans/document-deliverables/piece-1-frame.md`) names what the old runner does with a job killed mid-step: a claim is two writes with nothing joining them, state is a bare file write that a kill can tear, a finished stage is skipped on its status alone with its input hash never compared, nothing is remembered inside a stage, and nothing stops two daemons running at once. Every kind of work after the first was added by code in the runner's own package, so the runner grew with each lane instead of carrying them.

## Decision

### 1. One runner, rebuilt, at `operator/workrunner/`

A new package beside `workspace_broker/`, standard library only (SQLite and `tomllib`). It is not under `operator/runners/`, which the seat image copies whole. No code of the old runner is reused or imported.

### 2. The model: routine, kind of work, task

- A **routine** is what a client has switched on, with its level (surfaces, prepares, handles). The level is read at the moment each effect is staged, so a routine lowered while a task waits is honoured.
- A **kind of work** is one declaration (`kind.toml`, a closed key set) and one plug-in (`plugin.py`). A declaration with an unknown key, an undeclared effect verb or question code, a step cycle, an agent step with no check, or a version that resumes from itself or later is refused at load, each by its own defect code. A plug-in imports only `workrunner.api`.
- A **task** is one request. It moves through one closed state machine of eight states (queued, running, waiting on the client, on an approver or on help; finished, could not, stopped), written as data. One function writes a task's state and refuses any change the table lacks.

### 3. How the runner keeps its word

- **Steps are remembered by their input hash**: the step's revision, the inputs it reads, the results it comes after, and what it consumed. A re-run redoes exactly the steps its new inputs touch. On a re-run of an ended task a step that acts outside goes out once more under a new key; whether that replaces the first act is the kind's verb, not the runner's. A re-run that reaches a task waiting on the client or an approver withdraws the open wait, its held acts and any reply not yet sent, and the task asks again only if the new run still needs to.
- **Every effect goes through an outbox** and is read back before it counts. A response, an outside act, a request to a helper or an approver is a row first, written in the transaction that decided it. A receiver that cannot be asked what happened makes an uncertain act unknown and asks for help; it is never sent twice. "Here it is." is not sent before the act it reports is read back.
- **One cost choke point.** A paid call reserves against the task's cap and the seat's allowance before it is made. At a limit the client is asked, with no figure, and the answer is theirs. A limit reached because of our own crash opens help instead: the client is never asked to pay for it.
- **Help hands back; a step-in hands back a result.** A step cannot end a task or summon a person. It returns done, retry, a declared question, or a request for help. Help clears the obstacle and the task goes back to the same step; past the round-trip cap the helper hands back the step's result and the runner files and answers.
- **Agent steps under Law 18 as amended 2026-12-05.** Code decides the order of steps, the limits, the cap, what is filed or sent, when to stop and the words of every reply. Inside a declared step the agent may choose what to read and how many passes to make, and its result is checked by code before it counts.
- **New code meets old tasks safely.** A release drains the runner: the running step pauses at its next check and the task is queued at the same step. A task continues on a new version of its kind only when the declaration lists the old version in `resumes_from`, every step with a saved result still exists, and the task's inputs still pass; otherwise it asks for help with `kind_version_incompatible`. A kind with no loadable declaration asks for help with `kind_missing`. A task is never run blind.

### 3a. One agent loop, and kept files (piece 2, step 1b)

- **The shared agent loop.** Every agent step of every kind runs `run_agent(ctx, *, brief, tools, max_turns)` (`operator/workrunner/agent.py`, exported from `workrunner.api`). It is plug-in-side code that touches only Ctx, so it adds no rule of its own: each turn is one `ctx.model("t<N>", request)`, counted from 1 on every attempt, so every turn reserves before it is made and settles once, and a retry, a resume after a kill or a release replays its settled turns at no cost. The request is a neutral tool-call exchange (the brief, the tool definitions, every earlier call and result) naming no model vendor, so a model adapter passes it through or translates it. A tool the step did not offer, or a reply that is neither a tool call nor a finish, is answered with an error and counts as a turn. The pause check runs between turns, never mid-call. Turns used up with no finish fail the attempt; the finish is the step's result, which code checks before it counts.
- **Kept files.** `Ctx.keep(name, data)` stores bytes for the task under the state directory, `kept/<task>/<sha256>`, written whole before it returns, the same bytes once; it returns a reference (name, sha256, size). `Ctx.kept(ref)` returns the bytes, and refuses a reference another task kept or whose bytes no longer match. A kept file is at most 16 MiB. Paths under the state directory are opened without following links, directories 0700 and files 0600. Tools return references, never documents, so a transcript stays small and a changed file is a new request while an unchanged one replays. Reading a kept file adds no fingerprint; what a tool read from the client's system does, so a re-run whose source changed runs the reading step again.

### 3b. One agent does the whole job (amended 2026-12-06)

The first real kind of work was first built as many small steps, some scripted and some turn-by-turn agent steps over the loop in 3a. A day of that produced no usable document, while the agent in the client's ops workspace, given a whole matter by hand, finished the same work. The Captain confirmed the split on 2026-12-06 (the map's mission section; Law 18 as amended that day).

- **The Worker port.** `ctx.work(call_key, brief, reads, timeout_s)` (`operator/workrunner/core/work.py`, `ports/worker.py`) lays the job's inputs out in a fresh folder, gives one agent an empty out folder and the job's remaining room under its cap, and keeps every file the run leaves. It goes through the same cost choke point as a model call. A run that settled is replayed after a kill and never run twice; the job's help round is part of the request, so a step a helper cleared is a new run.
- **A real kind is a brief and a check.** `discovery_responses` is three steps: code reads the firm's library and stops to ask when it holds no base or no finished example; one agent drafts every set on the firm's base, following its examples and numbered rules; a separate agent gives a verdict on every request from a closed list of codes. Code refuses a check that skips a request, checks that every exhibit a response names exists, allows one revision, then files each document once or asks for help.
- **The fence.** The agent runs as its own unprivileged user in the client's workspace, started by a root-owned wrapper under one sudoers rule (`operator/ops-machine/bin/workrunner-agent`). It may run a short list of reading programs; anything that can start another program runs only inside a network namespace with no route out. It writes only to its out folder. It runs on SMD's Claude subscription, one account at a time, never on the client's metered key (2026-12-07): its runs settle at 0 against the job's cap and the month allowance, with what they report kept as notional cost beside them.
- **The loop in 3a stays in the runner** for a kind that needs a turn-by-turn step; no real kind uses it today.

### 4. Atomic and single

Every transition is one transaction holding the state change, its event and what rides with it. Every write on a claimed task is fenced by its lease epoch (ADR 0051 tenet 4, kept). One runner process per database, held by a file lock; at start every task left running goes back to queued, so recovery waits on no timer. Each step attempt runs in its own child process, so a step's timeout is enforced by killing it.

### 5. Why a small core of our own and not an adopted framework

The parts that are ours whatever we adopt are most of the work: the closed state machine, the event ledger, the level check, the cost choke point with the client's consent, the outbox with read-back, and the help loop. A durable-execution framework would add step memoisation, here three tables and one hash. Its recovery model fits neither waits of days on one small machine, nor resuming a task on new code, nor the split between the root runner and an unprivileged step.

### 6. Proven by made-up tasks, the same in CI and in the seat image

The answer key (`operator/workrunner/reference/scenarios/`) is a table of made-up tasks, each with the exact ending and event list it must reach, written before the runner. Every row runs through the real runner, and again with a kill at every crash point it reaches. The same table runs without pytest (`python -m workrunner.reference.selfcheck matrix`), and `reference/in_image.sh` runs it inside the seat image as the tasks uid, after killing the container mid-step and starting it again. A test proves the runner names no seat, kind of work, connector, model vendor or trade, and that its imports keep the dependency rule; another adds a kind of work in a temporary directory and runs it to finished with every runner file unchanged.

## Consequences

- Adding a kind of work is a declaration and a plug-in. A change to the runner for one kind of work is a defect, and the tests above fail on it.
- Two runners stand side by side until piece 7: the old one carries every real request; the new one carries none until a later piece moves a kind of work onto it.
- ADR 0051's in-gateway worker, its fold into the broker's database and its delivery states do not apply to the new runner. ADR 0103's naming and its runner-core rule keep governing `operator/runners/jobs/` until it is removed.
- What the frame does not yet do: drop the step child's privileges and cap its memory, open files without following links, take signals over a socket, and mirror events to the broker's audit ledger. Each lands with the piece that first ships the runner to a seat.
- When kept files are removed on a seat is deferred to that same piece: `python -m workrunner purge-kept --job N` removes a task's kept files and `probe-kept --job N` exits non-zero while any remain, but nothing calls the purge yet.
- Who clears a drain on a real seat is deferred to that same piece. In the frame every runner start clears it; on a seat, a supervisor restart of the same release must not.

## Amended 2026-12-21: what was built after this record

This section records later decisions; the record above is left as it was decided.

- **Seat, then workspace, then seat (the Captain, 2026-12-08).** The firm's seat takes the request, the firm's ops workspace does the whole job, and the work comes back through the seat, which files it on the matter and replies as the Operator. As built, the seat sends no acknowledgement for a request it hands over (`docs/plans/document-deliverables/map.md`). Since 2026-12-15 a chronology, demand or drafting request is handed to the workspace at intake, before any job is written (#4679, `operator/workspace_broker/job_intake.py`).
- **The firm's own key (2026-12-11, #4548).** Agents that code starts on a client workspace run on that client's own API key. Hand work on a failed job, started through `ops-start`, runs on SMD's subscription (the Captain, 2026-12-14; `operator/ops-machine/bin/claude`).
- **One lead per conversation (2026-12-16, #4722, #4724).** On the workspace, `operator/ops-machine/bin/ops-monitor` runs one lead agent per email conversation, briefed by `operator/ops-machine/finisher/lead-brief.md`, with a worker of its own. Code stages and checks the result, files once, reads it back and sends the lead's one reply (`operator/workrunner_adapters/handover_finish.py`). This route does not run on the frame decided above; the frame carries colleagues' document requests, the negotiation watch and any job queued on a seat.
- **The runaway stop (the Captain, 2026-12-15).** The cost choke point's ask for the client's consent is replaced, on the lead route, by a runaway stop alone: $200 a request, a kind's own larger cap kept (`operator/workrunner_adapters/handover_job.py` `DEFAULT_CAP_USD`). Reaching it pages SMD; the firm is asked nothing.

- **Status, 2026-12-24: the lead route is deleted.** The workspace's roles (Coordinator, Lead, Worker, Checker, Supervisor) run every handed request, with their own save and reply (`operator/eight/README.md`). The runaway stop is unchanged and is now set in `operator/ops-machine/workspaces.json` (`eight.limit_usd`).

What the roles' route provides of this record's twelve guarantees, and what it does not, is in the map's "As built" paragraph.
