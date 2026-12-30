---
name: critique
description: Plan Critique & Auto-Revision
version: 2.0.0
scope: venture:ss
owner: captain
status: stable
---

# /critique - Plan Critique & Auto-Revision (SMD Services)

> **Forked from crane-console on 2026-11-09.** This is SMD's own copy and no
> longer receives enterprise updates; improvements originate here.
> The fork point is commit `ec197443`
> (crane `.agents/skills/critique/SKILL.md`, the
> last commit to touch it; unchanged at crane `origin/main` `55c766a6`);
> everything after it is ours. It lives in `.claude/skills/` for the reason
> `/sos` does, and the load order is the one recorded in
> `.claude/skills/wired/SKILL.md`: this project skill wins over crane's synced
> `.claude/commands/critique.md`. If `/critique` runs crane's copy instead,
> follow the fallback ladder in `.claude/skills/sos/SKILL.md`.
>
> **Changes since the fork:**
>
> 1. **Every critic runs on Fable** (`model: "fable"` on each Agent call).
>    Crane's copy spawned critics with no model, so they inherited the
>    session's model, whatever it was. The venture's routing rule: Fable plans,
>    designs and critiques; Opus builds; Sonnet or Haiku only search or re-run a
>    named probe (VERDICT section 5, PREV-16, 2026-11-09). Measure critic use
>    against Fable's weekly limit; each critic carries the full session
>    baseline.
> 2. **Critics are kept, and what was overruled is in the plan** (wave 2,
>    PREV-3, 2026-11-09). Each critic's raw output is saved beside the plan
>    file in `<plan file without .md>.critics/<perspective>.md`, and the plan
>    carries `## Critic findings not adopted` with each critic's own Verdict
>    line. `.claude/hooks/plan-premise-gate.mjs` denies the plan-mode exit when
>    the critics directory exists and the section is missing or leaves a
>    critic out. Since 2026-12-01 the section goes at the END of the plan; the
>    Captain's page opens it.
> 3. **One fault-hunting critic by default** (2026-12-01). In 20 sampled
>    critiques the "argue for less" critic found no real fault, and plans grew
>    after critique in 21 of 25 builds; the fault hunter found nearly every
>    finding that would have produced a wrong result. The Simplifier now runs
>    only when asked for by name.

> **Invocation:** As your first action, call `crane_skill_invoked(skill_name: "critique")`. This is non-blocking; if the call fails, log the warning and continue. Usage data drives `/skill-audit`.

This command spawns critic subagents to challenge the current plan or approach in conversation, then auto-revises based on the critique.

No files required - works against whatever plan, proposal, or approach is in the current conversation context.

## Arguments

```
/critique [agents]
```

- `agents` - number of critics to spawn in parallel (default: **1**, the fault hunter). More only when the caller asks. If `$ARGUMENTS` is empty or not a number, use 1. A perspective named in the arguments (for example "simplifier") is added to the set. Store the count as `AGENT_COUNT`.

## Execution

### Step 1: Identify the Plan

Scan the current conversation for the most recent plan, approach, or proposal. This could be:

- A plan written during plan mode
- A proposed implementation approach
- A technical design or architecture decision
- A strategy or workflow proposal
- Any structured "here's what I'm going to do" statement

**If no plan is identifiable**, stop and tell the user:

> I don't see a plan or proposal in our current conversation to critique.
>
> Describe your approach first, then run `/critique`.

**If a plan IS found**, capture it as `PLAN_TEXT` and display a brief confirmation:

```
Critiquing: {one-line summary of what's being critiqued}
Agents: {AGENT_COUNT}
```

Do NOT ask for confirmation - proceed immediately.

### Step 2: Assign Critic Perspectives

Assign from the top of this list:

| #   | Perspective               | Focus                                                                                                   |
| --- | ------------------------- | ------------------------------------------------------------------------------------------------------- |
| 1   | Devil's Advocate          | Hunts faults: where the plan as written produces a wrong result, on which input, state, caller or seat. |
| 2   | Pragmatist                | Feasibility, hidden costs, operational burden. "Will this actually work in practice?"                   |
| 3   | Product Strategist        | Scope, opportunity cost, venture priority fit. "Is this the right thing to build now?"                  |
| 4   | Contrarian                | Fundamentally different approaches. "What if the entire framing is wrong?"                              |
| 5   | User/Stakeholder Advocate | End-user impact and stakeholder concerns. "How does this affect the people who use it?"                 |
| 6   | Security & Reliability    | Data integrity, security surface, recovery paths. "How does this break?"                                |
| -   | Simplifier                | On request only. Over-engineering and simpler alternatives. "Is there a simpler way?"                   |

- **1 agent** gets "Devil's Advocate", the fault hunter. It is the default.
- **2+ agents** each get a distinct perspective from the list, in order. Past 6, assign "Senior" variants that dig deeper than the first.
- **The Devil's Advocate always also checks who makes each decision, in both directions (Law 18).** Append this to its perspective description: "List every decision the plan makes, and who makes it: code or reasoning (a model). Check the plan's "Who decides" table against the design itself: a decision it leaves out, or one described more kindly than it is built, is an issue. Ask of each: would sensible people have to read and understand something to decide this? (1) Yes, and code decides (a word or phrase list, a pattern, a word count that says what a person meant, whether they agreed, or what a document is): an issue at Critical. Write three ordinary sentences the plan does not list and say what it would do with each; the fix is a model read that returns a small fixed value, one of them 'unclear', never a longer list. (2) No, and a model decides (who may, which files, how many passes, limits, cost, dates, sums, whether it was already done, when to stop): an issue; code owns it. (3) Reasoning decides and nothing checks its value before something is changed, filed or sent: an issue; name the facts code checks it against."
- **The Devil's Advocate always also checks that the plan fixes the root cause, not the symptom (Law 19).** Append this to its perspective description: "Ask three questions of every fix or remedy in the plan, and reject any that cannot answer them. (1) Cause: what is the root cause, in one sentence, and how many past tasks had it? (2) Unseen: which test covers at least one variation the fix was not built from? (3) No special lists: does the fix depend on a typed-in name, value, matter or document (an alias list, a special-case entry, a branch on one name or number)? If it does, it is a patch and does not ship. A remedy that fails the third is an issue at Critical, with what should replace it: a general rule, or, when the list reads what someone meant or what a document is, a model read that code checks." The merge check `scripts/fix-kind-proof.mjs` holds the PR on the same three questions; this step asks them while the design can still change.

### Step 3: Spawn Critic Agents

Launch `AGENT_COUNT` agents **in a single message** using the Agent tool (`subagent_type: general-purpose`, `model: "fable"`). Every critic gets `model: "fable"`, whatever model the session runs on. In a harness without subagent support, run each perspective yourself and label each section.

Each agent receives:

- The full `PLAN_TEXT`
- Their assigned perspective
- Conversation context summary (what problem is being solved, key constraints mentioned)

Agent prompt template:

```
You are a {PERSPECTIVE_NAME} critic reviewing a plan. Your job is to find weaknesses and suggest improvements from your specific angle.

## The Plan Being Critiqued

{PLAN_TEXT}

## Context

{BRIEF_SUMMARY_OF_WHAT_PROBLEM_IS_BEING_SOLVED_AND_KEY_CONSTRAINTS}

## Your Perspective: {PERSPECTIVE_NAME}

{PERSPECTIVE_DESCRIPTION}

## Instructions

1. Start with `## {PERSPECTIVE_NAME} Critique`
2. **Strengths** (1-3 bullets): What's good about this plan? Acknowledge what works before attacking.
3. **Issues Found** (numbered list): Each issue must include:
   - **The problem**: the concrete input, state, caller or seat on which the plan as written goes wrong
   - **Why it matters**: what the reader or client gets wrong if ignored
   - **Suggested fix**: prefer removing or narrowing over adding
4. **Alternative Approach** (optional): only if genuinely superior, not just different.
5. **Verdict**: One line - "Proceed as-is", "Proceed with fixes", or "Reconsider approach"

CONSTRAINTS:
- An issue that names no concrete input, state, caller or seat is not an issue; leave it out. "The query in step 3 table-scans because there is no index on user_id" is an issue; "this might have edge cases" is not.
- Every issue has a suggested fix, and the fix prefers removing or narrowing over adding a guard, a check or a step.
- Don't pad. If the plan is solid from your perspective, say so in 2-3 lines and move on. A short critique of a good plan is more valuable than a long critique full of nitpicks.
- Prioritize. If you find 10 issues, lead with the 3 that matter most.
- Do NOT write files. Return your critique as your final response message.
```

Wait for all agents to complete.

### Step 3b: Keep the Critics Beside the Plan File

**When a plan file is in use** (plan mode names one, `~/.claude/plans/<name>.md`, or the plan under critique is a file in the repo), save each critic's final response, verbatim and unedited, to:

```
<plan file path without .md>.critics/<perspective>.md
```

`<perspective>` is the perspective name in lowercase with hyphens: `devils-advocate.md`, `simplifier.md`, `pragmatist.md`, `senior-devils-advocate.md`. One file per critic, written by you (the critics themselves write nothing). A second round of `/critique` on the same plan replaces the files of the perspectives it re-ran and leaves the others.

The files are what the plan gate reads. They are the critics' own words, so the plan cannot quietly drop a finding it chose not to act on. When no plan file is in use (a plan stated only in conversation), skip this step and Step 5's section is part of the revised plan in conversation instead.

### Step 4: Synthesize (if AGENT_COUNT > 1)

If multiple critics ran, synthesize their output before revising:

1. Read all critic responses
2. Deduplicate overlapping issues (if 2+ critics flagged the same thing, note the convergence - it's more credible)
3. Rank issues by severity and frequency
4. Note any contradictions between critics (one says "too simple," another says "too complex")
5. Present a brief **Critique Summary**:

```
## Critique Summary ({AGENT_COUNT} perspectives)

### Consensus Issues (flagged by 2+ critics)
- ...

### Unique Issues
- ...

### Contradictions
- ...

### Verdicts
- Devil's Advocate: Proceed with fixes
- Simplifier: Reconsider approach
- ...
```

If `AGENT_COUNT == 1`, skip synthesis - use the single critic's output directly.

### Step 5: Auto-Revise

Using the critique (or synthesized critique), revise the plan:

1. Address each issue that has a "Suggested fix" - apply fixes that improve the plan without changing its fundamental intent
2. If a critic suggested "Reconsider approach" AND provided a concrete alternative, evaluate whether the alternative is genuinely better. If so, adopt it. If not, say why; in an `/auto-build` plan, the Captain's page says in one plain sentence that the plan goes ahead against that verdict.
3. If critics contradicted each other, make a judgment call and note the tradeoff
4. Drop nitpicks and any issue that names no concrete input, state, caller or seat; do not answer them with a guard

Present the revised plan clearly:

```
## Revised Plan

{THE_REVISED_PLAN}

### Changes Made
1. {What changed and why, referencing which critic triggered it}
2. ...

### Critiques Acknowledged but Not Adopted
1. {What was raised, why it wasn't adopted}
```

**When a plan file is in use, write the not-adopted findings into the plan file as its LAST section** (the plan opens with the Captain's page, `/auto-build` Step 4), in this shape:

```
## Critic findings not adopted

| Critic | Verdict (the critic's own line) | Top issues | Not adopted, and why |
|---|---|---|---|
| Devil's Advocate | Proceed with fixes | 1. {issue title} 2. {issue title} | {issue}: {the reply} |
| Simplifier | Reconsider approach | 1. {issue title} | (all adopted) |
```

- **One row per file in `<plan>.critics/`.** Name the critic by its perspective, as the file is named.
- **The Verdict cell is the critic's own Verdict line, copied, not summarized.** "Proceed with fixes" stays "Proceed with fixes"; it is never rewritten as "Revise" or "Fine with changes".
- **Top issues are the critic's own titles**, at most three, in its order.
- **The last cell holds every finding you did not adopt, each with its reply**, or `(all adopted)`.
- **When every finding of every critic was adopted**, write instead the exact line:

```
Critic findings not adopted: none
```

The plan gate (`.claude/hooks/plan-premise-gate.mjs`) denies leaving plan mode while `<plan>.critics/` exists and the plan has neither this section naming every critic, with the critic's verdict where it gave one of the three, nor the none line.

### Step 6: Done

After presenting the revised plan, ask:

**"Revised plan above. Want to proceed, run another round of critique, or adjust something?"**

Do NOT automatically start implementing. Wait for the user.

---

## Notes

- **Files written only beside a plan file**: when a plan file is in use, the critics' raw output goes to `<plan>.critics/` and the not-adopted section into the plan file (Step 3b, Step 5). Otherwise critique and revision happen in conversation, not on disk.
- **Fast by default**: 1 agent, no confirmation step, auto-revise.
- **No rounds**: Unlike `/prd-review` and `/design-brief`, critique is single-pass by design. If the user wants another round, they run `/critique` again - the revised plan is now the conversation context.
