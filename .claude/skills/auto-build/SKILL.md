---
name: auto-build
description: The build process for any change a client, a seat or the Captain on a live surface will notice. Decides how much process the change needs from the files it touches, asks whether a build is needed at all, runs a dedicated design pass, critiques, gates on the Captain's approval, then builds, proves the real path once and carries the work to READY. Run it for client-surface work whether or not the Captain typed it.
version: 3.1.0
scope: venture:ss
owner: captain
status: stable
depends_on:
  mcp_tools:
    - crane_skill_invoked
---

# /auto-build - From an ask to READY (SMD Services)

> **Forked from crane-console on 2026-11-09.** The fork point is commit `9d4f3b8c`.
> Version 3 is a redesign, not a patch. Its evidence lives in
> `docs/doctrine/agent-operating-doctrine.md`, "Where designs miss".

> **Invocation:** As your first action, call `crane_skill_invoked(skill_name: "auto-build")`. Non-blocking; if it fails, continue.

Effort goes to the design and one real proof. Usage: `/auto-build [critics]`, critics defaults to 1.

## Step 0: How much process

Run `.claude/bin/tier <paths the change will touch>`, adding `--new` when the work adds something that does not exist yet. The command decides.

| Tier           | What the change goes through                                                                                                             |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `none`         | An ordinary PR; leave this skill. `review: bug review required` still gets the Step 6 bug review; `review: this changes a check` still gets the Step 6 check replay. |
| `fix`          | Write the `/wired` sentence in one line and the failing case as the one example. Then Step 6: replay that example, the bug review, ship, close. No plan mode. |
| `capability`   | Every step below.                                                                                                                        |

## Step 1: The ask

Before any design, write three things.

1. **Build or answer.** If the client or the Captain can have what they need today from what already exists, say so, with its time and cost. Stop for his choice only when the choice turns on spend, client wording or scope; otherwise make it and say which.
2. **The words.** Quote what was asked. For a client, quote what they were told: the letter, the site, the welcome message, `.claude/bin/register list --client <slug>`. Cite the path and line; never paste client text into this repo.
3. **Corrections on file.** Search memory for the topic (`crane_memory` recall, and the memory index) and list the standing corrections that apply. A correction already given is a requirement.

## Step 2: The contract

Invoke `/wired` on the ask. If a gate cannot be closed, stop and tell the Captain before planning.

## Step 3: The design

Call `EnterPlanMode`. Use Explore agents, on Haiku or Sonnet, to locate code.

**A dedicated design pass, every time.** One Fable Plan agent designs the change. Never skipped, never done by the lead in passing. Its brief carries the ask from Step 1, the contract from Step 2, and this instruction: "Read the code the change touches and everything it must interact with. Write the approach, the files and functions to change, what the reader will see, and how to verify it. State every risk and edge case as a concrete thing the build must handle (a named input, state, caller or seat), not as a general caution." The designer reads the table under "Where designs miss" in `docs/doctrine/agent-operating-doctrine.md` as reference, not as a form.

The plan file has these parts, in this order. The design comes first in time; the Captain's page is written from it and goes first in the file.

**`## For the Captain`**, the plan's first section. At most 150 words not counting the request lines; no backticks, file paths or code. These lines:

- They will be able to: one sentence, the act the firm, the client or the reader can perform.
- Why now: the line of the lane table (`.claude/bin/lanes`) this moves and its current count, or "none: this is our own tooling".
- Requests covered: for client work, each thing the client asked for, one line each, yes or no. The main ask is never narrowed into "not covered". Omit when no client request started the work.
- Steps: how many changes, and the first: the smallest whole act a real request, or a replay of one, can exercise. No clock time, no duration.
- Not covered: what, and its share of the whole job.
- Your call: a question about spend, client wording or scope, or "none". He is never asked to approve text he cannot judge. If the critic said "Reconsider approach" and the plan goes ahead, say so here in one plain sentence.

**The design**, from the design pass, with its named risks.

**Examples.** Three to seven sentences of the form "when this arrives, the reader receives that", with invented values and no client text. They cover each ending the change touches, the awkward inputs the design named, and one "what works today still works". For a job lane, an Opus agent that is not the builder turns them into answer-key rows and rows in `operator/runners/jobs/tests/lifecycle_matrix.py` before any code is written. A lane with no answer key gets one first.

**The bill.** PRs times the merge time (measure it with `gh run list`), plus releases, plus the cost of a run measured on real inputs and stated as added cost with its basis.

**`## Premises`**, as `.claude/hooks/plan-premise-gate.mjs` requires, and three lines for the build: builders, the files each owns, the bill. Do not call `ExitPlanMode` yet.

## Step 4: Critique

Invoke `/critique` with the critic count (default 1, the fault-hunting critic; a second only when the caller asks). Fix what it raises in the plan, not later and not in the build.

## Step 5: Approval

Call `ExitPlanMode`. Approved: go on. Rejected: the skill ends.

## Step 6: Build, prove, ship, close

**Build.** First, one real path runs end to end at $0 before any parallel builder starts (doctrine, Pace). The first increment is the smallest whole act; the next starts after a real or replayed run of the previous one, not when it merges. Then at most 4 builders, on Opus, in the lead's worktree, each owning files no other builder touches. A builder that needs another's code starts when that code is in the tree, never when it merged or reached a seat. Every builder's brief carries the winning line, the risk class, the examples, and this line verbatim: "You never wait on CI, the merge queue or a long command (no `until`/`sleep` loops, no `gh run watch`, no `--watch`). Return what you changed and the commands you ran; the lead commits, pushes, merges and watches." Before pushing Operator code, the lead runs the two CI jobs that fail most, the golden comparison and the job-runner tests, as `.github/workflows/operator-substrate.yml` runs them.

**Prove, once.**

- One $0 replay on real saved inputs through the code path the seat runs, covering the examples. Client documents are opened only in that client's ops workspace.
- Endings no saved job shows are proven by their lifecycle-table rows.
- A change to a check (the `review: this changes a check` line from Step 0, at any tier) replays a past failure that check caught and shows it still fails.
- One Opus bug review of the diff: wrong results, and any risk the design named that the build does not handle (for a `fix`, that the failing case now passes and nothing beside it broke). Two reviewers when `.claude/bin/tier` shows a send path or client lane, the second on sending, rollback and money. A finding is acted on only if it names the input, state, caller or seat that fails; one that names none is dropped, not answered with a guard.
- Never first on the client's seat. Never a paid proving run. What a $0 replay cannot show is listed as "watched on the first real request".

**Re-run rule.** A fix re-runs the replay. A reviewer reads a fix only when it touches a send path or client lane. If that read finds new faults, the design is at fault: re-plan and bring the Captain a new plan.

**Two rules against drift.** A review finding is answered by removing code before adding a rule, and no guard is added without an example that fails without it. No new measuring tool is built inside a feature build and no check waits on a clock; adding a row to an existing answer key or table is the work.

**Report.** One line to the Captain at each stage: whether the client has it, what changes next, and who it is waiting on. A time only when read from the job or the queue just now; otherwise "not measured". No term he has not been given. Technical and quality calls are made, not asked; he is asked only about spend, client wording and scope. Past the promised PR count, he gets one line with the new bill.

**Ship.** `npm run verify`, then the PR, then merge through the queue: after the final push, `gh pr merge <n> --auto`. Never queue in the same breath as a push that is not the last one (a push drops a queued PR), and never queue a draft. All code reaches the seat in one release, then the config that switches it on. Destructive actions (production data, force-push, secret rotation, dropping schema, auth changes) still need his explicit yes.

**Close.** `npm run deadcode` is clean. Every row of the `/wired` contract (for a `fix`, its one sentence) is closed against the five READY conditions, each with evidence. The closing message says what the reader can now do and what they still cannot. Then the session writes its handoff and ends; it never waits for a real request.
