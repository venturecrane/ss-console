---
name: auto-build
description: The build process for any change a client, a seat or the Captain on a live surface will notice. Decides how much process the change needs from the files it touches, asks whether a build is needed at all, keeps a one-page map when the work has more than one piece, designs and critiques only the current piece, gates on the Captain's approval, then builds, proves the real path once and carries that piece to READY. Run it for client-surface work whether or not the Captain typed it.
version: 4.0.0
scope: venture:ss
owner: captain
status: stable
depends_on:
  mcp_tools:
    - crane_skill_invoked
---

# /auto-build - From an ask to READY (SMD Services)

> **Forked from crane-console on 2026-11-09.** The fork point is commit `9d4f3b8c`.

> **Invocation:** As your first action, call `crane_skill_invoked(skill_name: "auto-build")`. Non-blocking; if it fails, continue.

Build one whole piece at a time, design it well, prove it once on real inputs, ship it. Usage: `/auto-build [critics]`, critics defaults to 1.

## Step 0: How much process

Run `.claude/bin/tier <paths the change will touch>`, adding `--new` when the work adds something that does not exist yet. The command decides.

| Tier         | What the change goes through                                                                                                                                         |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `none`       | An ordinary PR; leave this skill. `review: bug review required` still gets the Step 7 bug review; `review: this changes a check` still gets the Step 7 check replay. |
| `fix`        | Write the `/wired` sentence in one line and the failing case as the one example. Then name the root cause in one sentence and count how many past tasks of that kind had it (Law 19: fix the root cause, not the symptom). Then Step 7: replay that example, the bug review, ship, close. No plan mode. |
| `capability` | Every step below.                                                                                                                                                    |

## Step 1: The ask

1. **What is asked.** Quote it, and name the client outcome it serves as a line of `.claude/bin/kinds`, or "none: our own tooling". For a client, cite what they were told (the email by sender, date and subject; the site or `.claude/bin/register list --client <slug>` by path and line or key); never paste client text into this repo.
2. **Build or answer.** If it can be had today without building, say so with its time and cost. Stop for the Captain only when the choice turns on spend, client wording or scope; otherwise make it and say which.
3. **Corrections on file.** Search memory for the topic (`crane_memory` recall and the memory index). A standing correction is a requirement.

## Step 2: The map (only when the work is more than one whole piece)

Write one page at `docs/plans/<name>/map.md`: the main pieces in order; for each, one sentence on what a real request (or the reader) can do once it exists, and its state (not started / built / running). No design detail for later pieces. A piece is the smallest WHOLE thing a real request can use, not a line count; if the first piece must be large to run at all, it is large. The Captain approves the map once, in the same short form as the page in Step 4. Every later session starts by reading the map and updates a piece's state when it changes. If the map proves wrong, change it and tell him in one line; never write a new plan for the same goal.

## Step 3: The contract

Invoke `/wired` on the current piece. If a gate cannot be closed, stop and tell the Captain before designing.

## Step 4: The design (the current piece only)

Call `EnterPlanMode`. Locate code with Explore agents on Haiku or Sonnet.

One Fable Plan agent designs the piece; never skipped, never done by the lead in passing. Its brief carries the ask, the contract, and this instruction: "Read the code the change touches and everything it must interact with. Write the approach, the files and functions to change, what the reader will see, and how to verify it. State every risk and edge case as a concrete thing the build must handle (a named input, state, caller or seat), not as a general caution." Before designing, it lists by search everything that reads, writes or LISTS the thing being changed (registries, allow-lists, schemas, generated lists, docs that enumerate it), and it runs one real past case through today's code where one exists.

The plan file, in this order:

**`## For the Captain`**, first. At most 150 words not counting the request lines; no backticks, file paths or code. These lines:

- They will be able to: one sentence, the act the firm, the client or the reader can perform.
- Why now: the line of `.claude/bin/kinds` this moves, its current count, and how many real requests failed the way this piece fixes (write it in words, not as a command). A piece that fixes no failed request, such as rewriting a part that works, says "none: clean-up", carries a size limit, and asks for his yes under "Your call".
- Never: the two to four outcomes this piece must never cause, in what the client experiences. He sets this list. It is the whole bar: the piece is good when it does its job and causes none of them; anything else that goes wrong is caught by the Checker and the watch and fixed from the real request.
- Requests covered: for client work, each thing the client asked for, one line each, yes or no; the main ask is never narrowed into "not covered". Omit when no client request started the work.
- Steps: how many changes, and the first: the smallest whole act a real request, or a replay of one, can exercise. No clock time.
- Not covered: what, and its share of the whole job.
- Your call: a question about spend, client wording or scope, or "none". Never ask him to approve text he cannot judge. Never ask him how to build it, code or reasoning included: that is settled here. If the critic said "Reconsider approach" and the plan goes ahead, say so here in one plain sentence.

**The design**, with its named risks. **`## Who decides`**: a table with one row for each decision it makes (the decision; code, reasoning or both; why; what reasoning may return and what code checks), by the test in Law 18: would sensible people have to read and understand something to decide this? The plan gate refuses a client-work plan without it, and the critic judges each row. **Examples:** three to seven "when this arrives, the reader receives that", invented values, no client text, covering each ending touched, the awkward inputs named, and one "what works today still works"; for a kind of work, an Opus agent that is not the builder turns them into answer-key rows and `operator/runners/tasks/tests/lifecycle_matrix.py` rows before code is written. **The bill:** PRs times the merge time (`gh run list`), releases, and the added cost of a run measured on real inputs. **`## Premises`** as `.claude/hooks/plan-premise-gate.mjs` requires, then three build lines: builders, the files each owns, the bill.

## Step 5: Critique

Invoke `/critique` with the critic count (default 1, the fault-hunter). Fix what it raises in the plan, not in the build.

## Step 6: Approval

Call `ExitPlanMode`. Approved: go on. Rejected: the skill ends.

## Step 7: Build, prove, ship the piece

**Build.** One real path runs end to end at $0 before any parallel builder starts. Every builder brief carries a line `Tier: fix` or `Tier: capability` (a read-only agent's carries `Tier: read-only`); `.claude/hooks/builder-go-gate.mjs` refuses a `capability` builder until this session's plan was approved in Step 6. Then at most 4 Opus builders in the lead's worktree, each on files no other touches; one that needs another's code starts when it is in the tree. Every brief carries the winning line, the risk class, the examples, and verbatim: "You never wait on CI, the merge queue or a long command (no `until`/`sleep` loops, no `gh run watch`, no `--watch`). Return what you changed and the commands you ran; the lead commits, pushes, merges and watches." A brief for a fix also carries, verbatim: "Fix the root cause, not the symptom. Your return answers three questions, and review rejects a fix that cannot: (1) Cause: what is the root cause, in one sentence, and how many past tasks had it? (2) Unseen: which test covers at least one variation the fix was not built from? (3) No special lists: does the fix depend on a typed-in name, value, matter or document (an alias list, a special-case entry, a branch on one name or number)? If it does, it is a patch and does not ship; when the list reads what someone meant, the remedy is a model read that code checks, never a wider pattern." Before pushing Operator code, run the golden comparison and the Document Deliverables System's tests as `.github/workflows/operator-substrate.yml` runs them.

**Prove, once.** ONE $0 replay on real saved inputs through the code path the seat runs, covering the examples; endings no saved task shows are proven by their lifecycle-table rows. Client documents are opened only in that client's ops workspace. A change to a check (at any tier) replays a past failure it caught and shows it still fails. ONE Opus bug review of the diff: wrong results, any named risk the build does not handle, any decision made by the wrong thing (Law 18: a word list or pattern deciding what someone meant, tried on three ordinary sentences the builder did not use; or a model deciding what code can know), and any place the fix works only because of a typed-in name, value, matter or one case (the reviewer returns that as a hold, with the general rule that replaces it, and names the variation test or says there is none); two reviewers when `.claude/bin/tier` shows a send path or a client surface, the second on sending, rollback and money. Act on a finding only if it names the input, state, caller or seat that fails AND that failure is one of the plan's "Never" outcomes or stops the piece doing its job; every other finding is written in the PR under "Not fixed, by the bar" and left. Never first on a client's seat; never a paid proving run; what a $0 replay cannot show is listed as "watched on the first real request". A fix re-runs the replay. No second review round unless a fix touches a send path or a client surface; if that read finds new faults, stop: tell the Captain in one line (what the client can do now, what the second read found) and wait for his word. Never a third read.

**Ship.** `npm run verify`. For a fix, fill the PR's `## Root cause` section (Cause, Unseen, No special lists) and run `node scripts/fix-kind-proof.mjs --title "<title>" --body-file <file>` before opening it: the merge check holds a fix that lacks the section or leaves a typed-in value unanswered. The PR, then after the final push `gh pr merge <n> --auto` (a later push drops a queued PR; never queue a draft). A merge of Operator code releases to client seats within the hour: coordinate before queuing. Code reaches the seat in one release, then the config that switches it on. Destructive actions (production data, force-push, secret rotation, dropping schema, auth changes) need his explicit yes.

## Step 8: Close, or the next piece

When the piece is running, mark it in the map. Design the next piece now, from Step 3, only after this one has run (really or by replay). Close at READY for the last piece taken: `npm run deadcode` clean, every `/wired` row (for a `fix`, its sentence) closed against the five READY conditions with evidence, a message saying what the reader can now do and still cannot, then the handoff. The session never waits for a real request and never starts a different build.

## Rules throughout

1. Two failed fixes to the same problem end patching: invoke `/debug`; reproduce, read the evidence, write one cause, change one thing.
2. The stops in this skill go to the Captain, never to yourself. If the work grows past the steps he approved, a size limit in the plan is passed, a second review finds new faults, or a fifth builder is wanted, stop and send one line: what the client can do now, what is missing, how many more steps. Continue on his word. Reporting the number and carrying on is not a stop.
3. One build per session. Side work goes to another session unless this piece cannot ship without it.
4. No new measuring tool, counter or gauge inside a build; no guard without an example that fails without it; answer a review finding by removing code before adding a rule.
5. Report one line to the Captain at each stage: whether the client has it, what changes next, who it waits on. A time only when just read from the task or the queue. No term he has not been given. Technical and quality calls are made, not asked.
