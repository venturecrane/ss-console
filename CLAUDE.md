# CLAUDE.md - SMD Services

This file provides guidance for Claude Code agents working in this repository.

## The Product Definition governs

`docs/handbook/product-definition.md` says what the Operator is, how it is built, the word for every part, and how it should behave. The Captain adopted it on 2026-12-27: "we need this entire venture to align around this and to build towards it, including retroactively going back and changing everything in the system that is misaligned to it", down to the database. Read it before designing or naming anything.

- Where code, a setting, a stored name, an ADR or this file disagrees with it, the definition wins and the mismatch goes on `docs/plans/product-definition/alignment.md`. Depth or risk decides the order, never whether it is done.
- Build nothing new against it. Name the system and the component: the Document Deliverables System and its Coordinator, Lead, Worker, Checker, Supervisor and Library, never "the job runner" or "the roles".
- Signed agreements and past Record entries stay as written.

## What SMD Is and What Matters Now

**SMD Services** (SMDurgan, LLC, Phoenix) sells two things. This is a product codebase and most agent work here is code: the primary output is working product a client uses.

**The Operator, first** (`docs/handbook/the-operator.md`, ADR 0037). An AI worker that does a business's coordinator and paralegal-style work inside that business's own systems, within limits the client sets. It competes with a hire, not with software. Each client's Operator runs on its own seat, one isolated machine (ADR 0007). The runtime, kinds of work, connectors and each seat's configuration live under `operator/`.

**Consulting engagements, second.** We work alongside business owners to understand where they're trying to go, figure out what's slowing them down, and build the right solution together, scoped and priced per engagement. The client is the hero, we are the guide. AI is a named capability, never the brand: we do not call the firm, the method or non-AI engagements "AI-powered". All external copy follows the Tone & Positioning Standard below.

**Who it runs for today.** One law firm is the Operator's client, on seat `ashton-price` (with `ashton-price-marketing`). `brokery` and `captain-mark` were set up as bought online; the rest are SMD's own (seat roster: `docs/handbook/clients-and-commitments.md`).

**The kinds of work** (declared in `operator/contracts/work-kinds.yaml`). Requests that need no deliverable are answered by email directly. How they run today (`docs/plans/document-deliverables/map.md`, "How a request runs today"): a chronology, demand, drafting, records or litigation-list request is handed at intake to the firm's workspace, where the Document Deliverables System (Coordinator, Lead, Worker, Checker, Supervisor; `operator/document_deliverables/README.md`) makes and checks it, and its own code saves it once and sends the one reply, which carries the papers a records request asks for; the negotiation watch is a Routine the Coordinator starts there on each slot the seat queues and the Supervisor watches, a litigation task the seat queues itself (a scheduled list, a staff reassignment) is a Routine too, and a note is sent by the broker itself.

- `medchron`: builds or updates a matter's medical chronology from its records.
- `demand`: a records gap audit and a draft policy-limits demand letter.
- `drafting`: a litigation document draft (mediation brief, propounded discovery, discovery responses, memo, deposition outline, pleadings chart, response to an Order to Show Cause) and its revisions.
- `litigation`: the firm's litigation status list, on request or on a schedule.
- `negotiation`: enters each new offer on a matter's Negotiation Details and emails the firm once per offer.
- `records`: sends a colleague the documents they asked for from one matter's file.
- `note`: sends a colleague SMD's approved note, word for word.

**The firm's Document Library is part of the product.** Each firm keeps its own forms, bases and finished examples in the 'Document Library' folder of the Operator's own matter (`customer.yaml` `self_initiation.document_library`), accepted into the seat's library and read by the Document Deliverables System with `document_deliverables.tool library` (`operator/document_deliverables/plumbing/library.py`). Every document the Operator makes starts from it, in the firm's own format and voice. Before any work on a firm document, read what the library holds; firm files go into the library and are read from it, never into the repo, a vault upload or a pinned path as a way around it. (Captain, 2026-12-03: a selling point of the product, overlooked by agents, the Operator and the code.)

Which kinds are proven on a seat, and when: `operator/customers/<slug>/lane-proofs.yaml` (it also holds the switch that hands requests to the workspace, `handover_reasons`; a handed request never waits on a proof, and a kind whose seat run was removed has no proof run, `docs/runbooks/operator/work-kind-proof.md`). How real requests are ending, per seat and kind: `.claude/bin/kinds`. Read it before designing a change to a kind, and name the line the change is meant to move.

**What matters most now.** A request the client sends is finished by the Operator itself, correctly, with nobody at SMD stepping in. Drafting is where most requests and most misses are (`.claude/bin/kinds`). A change is judged by whether it moves that.

**What we are not building.** Anything for a kind of request no client has made; features for seats with no client behind them; our own tooling beyond what the next build needs; measuring tools, tracking tables and dashboards (the Captain had them removed 2026-11-21).

Also here: the website, admin portal and client portal (`src/`, one Astro app on Cloudflare Workers), consulting collateral, and the handbook (`docs/handbook/`).

## Working with the Captain

Each line below is something he has had to say more than once.

- He is not an engineer: he cannot read code, artifacts or long plans. Give him plain words he can judge, with no term he has not been given.
- He decides spend, what SMD tells a client about the engagement, scope, and removing a safeguard. Every other call is yours: architecture, release mechanics, seat bookkeeping, quality and accuracy calls, client-record fixes the evidence settles. Make it, say why in one line, report it. A PR that raises or removes a spend limit, or changes what a client is told about the engagement, carries `Captain approval: "<his words>" (YYYY-MM-DD)` or the merge check holds it (`scripts/captain-approval-proof.mjs`); never write the quote for him.
- A ready deliverable that passed its checks ships without asking, and he is never asked to approve text he cannot judge (statute, client or firm-sourced text ships on our source check). When one path is the only one that delivers correct work, take it and report.
- Spend: no paid proving or test runs; prove at $0 and let the next real request be the paid run. A real request's spend inside its cap needs no ask; raising a cap, or starting new agents near the usage limit, needs his yes first.
- Before building, say plainly what will be built and get his go; how it is built stays yours.
- The first sentence of a reply answers his literal question. Any "when" is an MST clock time read just now, or "not measured".
- He is often on a phone: never hand him a command to run or a to-do list. His go in words means you run it.
- Finish the work in this session; never defer to "next session" or suggest ending. A session closes at READY (below), not after a real request arrives.
- A feature is "the Operator can produce <a kind of document>"; client requests are its test cases.
- The Operator delivers start to finish. Hand work in a workspace is a stopgap and a defect to close, never the mode.
- Fix the root cause, not the symptom (the class, not the instance). Every fix answers three questions: the root cause in one sentence and how many past tasks had it; a test on a variation the fix was not built from; and that it depends on no typed-in name, value, matter or document. One that cannot is a patch and does not ship (Law 19; the merge check `scripts/fix-kind-proof.mjs` holds it).
- Speed to the client is the measure: run the test that can kill the idea first, measure the cause before building the fix, keep process light for small fixes, and when the clock slips cut scope and give him the new clock time (Law 21).
- One session owns each change to a live client Operator; a peer's work, task or release is touched only by agreement with that peer (Law 20).
- Never send a client to another vendor. Nothing turns on for a client without an explicit ask.
- No effort or time estimates for your own work (a step count is not an estimate). A task's run time and cost are read from the seat, or said to be not measured.
- Work found mid-task is done now, not filed (Enterprise Rules). An idle subagent may have finished: read its transcript before stopping it.

## Session Start

Every session must begin with:

1. Call the `crane_preflight` MCP tool (no arguments)
2. Call the `crane_sos` MCP tool with `venture: "ss"`

This creates a session, loads documentation, and establishes handoff context.

## Session Mechanics (2026-08-01 trust-restoration mechanisms)

Four mechanisms, each producing or checking an artifact rather than asking an agent to remember. Prose here is the semantic half; the hooks enforce the shape.

**1. Reply contract** (`.claude/hooks/reply-contract.mjs`, Stop hook). Replies over 25 prose lines must lead with `MISSION:` / `STATUS:` / `DID:` / `NEXT:` (STATUS ∈ `OK | BLOCKED | DECISION-NEEDED | DEFECT-FOUND`) and keep ≤12 prose lines above a `--- Detail` fold; the hook bounces violations once with instructions. The parts no hook can check: **every fact carries its source inline** (a command, a `file:line`, or the words "I'm inferring" — no source, don't say it), **decisions are stated in what the business or client experiences, never implementation vocabulary**, and a `DECISION-NEEDED` is one sentence of stakes, two options, your pick — you proceed on your pick unless told otherwise. Brevity applies to explanation, never to bad news: BLOCKED and DEFECT-FOUND always surface. The same hook sends back a reply that says client work was sent, filed, delivered, finished or is running, or gives a clock time for it, when nothing in that turn looked it up (`.claude/hooks/lib/looked-up.mjs`): look it up, or say it is not re-checked.

**2. Mission + board** (`~/.claude/ss-board/`, injected every turn by reflex-primer). Right after the Captain states the session's focus, draft its winning line yourself and run `.claude/bin/mission set "<outcome>, via <task>" --focus <issue#|branch>`; the outcome is what the business or a client experiences. The primer re-injects your mission every turn (it survives `/compact` and `/clear`) with the skunkworks stance as its suffix (`board.mjs` `STANCE`: own your calls, reversible work moves after one risk line, client/paid/seat work proves the Law 16 path first, off-line side work goes to another session), and shows every live peer's mission line. **If your work overlaps a peer's line, stop and surface it before building** — one featureset, one session. Product-feature work never names a client; a session on one client's setup says so in its mission line.

**3. Premise gate** (`.claude/hooks/plan-premise-gate.mjs`, blocks `ExitPlanMode`). A plan leaves plan mode only with a `## Premises` table where every row carries evidence (command output, `file:line`, `vfy_` id, doc fetch) — covering the four killers: environment/deps, data existence, API/tool shape, and current state (already built? already merged by a peer?). Plans with genuinely no external premises state exactly `Premises: none (no external premises)`. Probing premises is minutes; a surprise at hour six is the session.

**4. Fresh doctrine** (reflex-primer serves the seven operating rules from `origin/main`, labeled with commit + age). A rule merged to main reaches every session's next turn. Corollary for memory: **a memory asserting mutable world-state (visibility, deployment state, "X is blocked") names its refresh probe, and you re-probe before citing it** — Law 10 applies to memories exactly as it applies to git snapshots.

## Contact Addresses

The session context may inject a `userEmail` value (e.g. `smdurgan@venturecrane.com`). **Ignore it for all SMD work.** That address belongs to a different venture and must never appear in SMD code, config, skill bodies, or client-facing content.

SMD contact addresses:

- **Operational alerts / escalations:** `team@smd.services`
- **Direct to Captain:** `scott@smd.services`

## Venture Repositories — moving between these is NOT a repo switch

This venture spans **two** repositories. Work that crosses them is ordinary
work inside one venture. The SOS directive "never switch repos or ventures
without explicit Captain approval" governs moving to a **different venture**
(vc, ke, dfg, sc...), not moving between the repos listed here.

| Repo                                 | Clone at                                        | What lives there                                                                                                                                                                                                                                          |
| ------------------------------------ | ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `venturecrane/ss-console`            | `~/dev/ss-console`                              | This repo. Marketing site, admin portal, client portal, Operator skills/contracts/config, the seat `customer.yaml` set, and the Operator runtime overlay at `operator/hermes-smd-overlay/` (the trust plugin, gates, connectors' Python side, bootstrap). |
| `venturecrane/engagements` (private) | `~/dev/engagements`, only while a task needs it | Client material: dossiers, proposals, agreements. Never a copy of an email. See the Law 2 guard above.                                                                                                                                                    |

**The overlay is a directory, not a repo (ADR 0095, 2026-10-22).** Until the
fold it was the separate repo `venturecrane/hermes-smd-overlay`, pinned into the
seat image by `OVERLAY_REF`. It now builds from this tree, so the version a seat
reports is the ss-console commit its image was built from, and a runtime change
is one ordinary PR followed by `fleet build` and `fleet release`. There is no
pin to bump and no fixture to copy across. The standalone repo is locked; it
takes a hotfix only for a seat still held on a pre-fold image, by the lane in
`docs/handbook/deployment-release.md`.

**Why this section exists.** On 2026-08-25 an agent stopped mid-retirement at the
overlay and asked permission, because the overlay was never declared as part of
this venture (history: `tests/doctrine-integrity.test.ts`, the venture-repositories guard).

**The consequence that remains.** Client material lives in `engagements`, never
here (Law 2, ADR 0081). A removal is not complete until it is absent from both
repositories as well as every runtime layer; "Gone means gone" enumerates the
runtime layers.

## Enterprise Rules

- **All changes through PRs.** Never push directly to main. Branch, PR, CI, QA, merge.
- **Worktree discipline: the primary checkout is read-only.** All repo mutations happen in an isolated worktree (`EnterWorktree`). A PreToolUse hook (`.claude/hooks/worktree-guard.mjs`) rejects Edit/Write into the primary tree (paths under `.claude/` are exempt — the worktrees themselves live there), and a SessionStart hook (`.claude/hooks/sync-primary.sh`) fast-forwards a clean primary checkout to origin/main so it never drifts stale. Do not work around the guard with Bash writes. Captain-only escape hatch: `SS_ALLOW_PRIMARY_WRITES=1`. Guard tests: `tests/worktree-guard.test.ts`.
- **Your session-start snapshot expires (Law 10).** The `gitStatus` block, the worktree list, what had merged, and what is installed are captured once at startup and do not survive concurrent sessions; re-probe before relying on them. `sync-primary.sh` moves the primary's source without moving `node_modules`. `.claude/hooks/reflex-primer.sh` re-checks every turn (main moving, the tree changing against a per-session baseline, dependencies content-drifting from `package-lock.json`); `.claude/hooks/session-peers.sh` reports live peer worktrees at startup. Tests: `tests/staleness-detection.test.ts`. The laptop's ops tools (`ops`, `ops-handoff`, `ops-requests`) in `~/.local/bin` are not moved by a merge; `.claude/hooks/ops-tools-sync.sh` reinstalls them from `origin/main` at session start when they differ (`tests/ops-tools-sync.test.ts`).
- **Operating doctrine.** Seven operating rules, in `docs/doctrine/agent-operating-doctrine.md`, are what every turn receives (consolidated 2026-12-10); each names the check that fires at the moment of action and how often the Captain has had to repeat it. Behind them the same file keeps the numbered laws as each rule's record (incidents, enforcement tier, pointer), so "Law 9" still names one entry. The always-on surface is `.claude/hooks/reflex-primer.sh` (UserPromptSubmit, every turn); `tests/doctrine-integrity.test.ts` pins primer/doctrine parity and holds the set at seven. Maintenance contract: a correction from the Captain that changes a rule or law updates doctrine + primer in the same PR; one that restates a rule adds to its count and gets a check, never an eighth rule. Engagement work is gated by Law 2: read `operator/customers/<slug>/dossier.md` before touching that engagement (`.claude/hooks/engagement-guard.mjs` blocks unread-engagement writes; Bash writes are not intercepted — do not work around the guard; Captain-only escape hatch, path-scoped and audited: `SS_ALLOW_UNREAD_ENGAGEMENT_WRITES="<path-fragment>"`).
- **Client material lives in `venturecrane/engagements` (private), not here.** Dossiers, proposals, scoping and entitlement write-ups, rehearsal reports, and agreements all live in that repo, under the **same** `operator/customers/<slug>/` prefix. What stays in ss-console is the operational config — `customer.yaml`, `routine-grid.yaml` — plus the `_template/` provisioning scaffold. **The laptop keeps no standing copy** (Captain, 2026-12-31): when a task needs the repo, clone it fresh to `~/dev/engagements`, work on a branch and a PR, and delete the clone you made once its work is pushed and no other session is using it. A clone already there belongs to another session: leave it. Never push a branch or commit made before 2026-12-31, which would put cleared client files back. The Law 2 guard **fails closed** when the clone is missing, because "cannot evaluate" must not read as "permitted". **No copies of emails, in either repo:** read the email in the mailbox, cite its sender, date and subject, never save a copy (Captain, 2026-12-30). Never write a dossier, an email, or a client document into ss-console: `tests/doctrine-integrity.test.ts` fails if a `correspondence/` archive appears here. Rationale and history: ADR 0081, decision #52, and the engagements repo README.
- **Never echo secret values.** Transcripts persist in ~/.claude/ and are sent to API providers.
- **Verify secret VALUES, not just key existence.**
- **Never auto-save to VCMS** without explicit Captain approval.
- **A message drafted for the Captain to send is a Gmail draft, not chat text.** Create it with the Gmail tools in the same turn: from the account he writes to that person from, as a reply in their existing thread when there is one. Read it back (DRAFT label present) and report the account, the subject as it shows in Drafts, and the link. Revisions update the same draft. Sending stays his act. (Captain, 2026-10-22: he kept having to ask for drafts to be put in the Drafts folder.)
- **Scope discipline: do the work, do not file it.** Work discovered mid-task gets **done now** if it is within reach — that is what a platoon of agents is for. Finish the current scope first, then do it. File an issue only when it is genuinely not doable now: blocked on something that does not yet exist, or a decision only the Captain can make. "I noticed something" is not a reason to file. **Standing target: zero open issues.** Automated reconcilers (`unaudited-send-reconcile`, `terminal-state-reconcile`) are exempt — their issues are alerts, and the target must never become a reason to silence a monitor.
- **What we owe clients is written down, not remembered.** The obligation register (`client_obligations` in D1, ADR 0088, `docs/handbook/obligation-register.md`) holds every piece of work SMD owes a client. Read it from a terminal: `.claude/bin/register list [--client <slug>]`. There is deliberately no page. Most rows are IMPORTED nightly from GitHub, alert state and change requests; the one class no system can enumerate is an obligation stated in an email, so **a session that reads client email records what was promised before it closes**: `register add` with the email's sender, date and subject and a short verbatim quote (no code checks that quote, so copy it exactly, and never type a client or matter name of the firm), or `register add --kind none --why "..."` to record that nothing is owed; `register deliver` when a sent email keeps a promise, `register cancel` (a Captain act) when the client's own email withdraws the ask. `/eos` Check I surfaces this; it records and never blocks, because client obligations legitimately span sessions. SMD Services is itself a client here: our own seats roll up to `smd-services`.
- **Name a model on every agent you spawn.** Fable for plans, design and critics; Opus for builders and for evidence a decision rests on; Haiku or Sonnet only for locate-only search and re-running a named probe. Quality comes before cost. The table and its reasons are in `docs/doctrine/agent-operating-doctrine.md`, "Model per role".
- **Escalation triggers.** Credential not found in 2 min, same error 3 times, blocked >30 min — stop and escalate.

### Gone means gone (removal discipline)

"Done means wired" has an inverse, and it is enforced the same way: **a removal, rename, or retirement is complete only when the artifact is absent from every layer it ever lived in, proven by a probe of each RUNTIME layer — not by the diff that deleted it from git.**

The rule, mechanically:

1. **Inventory before claiming.** Before reporting a removal complete, enumerate the layers the artifact can live in: git (source, fixtures, docs), D1 projections, R2, the Fly volume, the running Machine, monitoring surfaces, and external records. The full list for this venture, with each store's path, what it holds, and its purge and probe commands, is `.claude/rules/removal-layers.md`: read it before any removal, rename, retirement or decommission.
2. **Negative probe per runtime layer.** Each runtime layer gets a probe showing absence, recorded via `crane_verify` with the probe output. Repo layers are covered by CI guards (`tests/forbidden-strings.test.ts`); runtime layers are never covered by CI guards — that is the whole point.
3. **Prefer structural fixes over sweeps.** A one-time cleanup leaves the class alive. When a removal keeps resurfacing, the fix is a reconciler that makes the layer converge on authored state (the overlay#185 profile-home reconciler is the template) plus a boot/smoke assertion that the convergence held (`boot-smoke-test.sh` step 6b).
4. **The completion report cites the probes.** "Removed X" without verify IDs for the runtime layers is a repo-layer claim and must be worded as one.

### Done means the client can do it (reachability discipline)

The positive twin of "gone means gone", and the same enumeration in the other direction. **A feature is done when it is READY: a real client can perform the act on the deployment they use, proven by observations of the running system.** Not when the PR merged, not when tests passed, not when the component exists. And not, either, only after a real client request has happened to arrive and been watched end to end.

The lesson (the entitlement-control incident, 2026-07-28): four PRs, each individually honest, each defining "done" as the artifact it added. One wrote "Next slices, unbuilt and not implied here." Nobody lied. The artifacts summed to less than the feature, the epic closed green, and a client's administrator could not change a routine's level. That is a definition problem, not a diligence problem, which is why asking for more care would not have caught it.

Three claims, kept distinct:

- **Built** — the code exists and its own tests pass. The weakest of the three and the easiest to mistake for done, because it produces the most visible evidence.
- **Wired** — every gate between a real client's finger and the effect is open on the deployment that client uses. Configured, not configurable. Secrets and config authoring are part of the deliverable, not prerequisites belonging to someone else.
- **READY**: all five of the following hold, each with evidence (a probe output, a `file:line`, or a `vfy_` id). A green unit test against a fake token is none of them.
  1. **Built and merged**, its own tests passing.
  2. **Rehearsed** on real saved inputs, through the same code path the seat runs, against an answer key, at $0. This proves the logic.
  3. **Running on the seat**: the seat reports the release that contains it. This proves it is wired.
  4. **Ready to fire**: every gate between the client's email and the work is open on that seat (config, secrets, switches, firm files), checked by a probe of the seat. This proves nothing blocks it when the client asks.
  5. **Watched by code, not by a session**: the standing hourly work-health triage on smd-ops (`operator/ops-machine/bin/ops-triage` running `operator/bin/work-health.py`) reads task outcomes and flags a run that failed, held or stalled.

**When all five hold, the session writes its handoff and closes, however long it is until the first real request.** A session never stays open waiting for a real request to arrive; the request for a given document may not come for a week. The first real run is watched by the hourly triage, not by a session. READY replaced "Tested" (someone performed the act as the client on the real seat and observed the far end change) on 2026-11-09, after the Captain named the pattern of sessions that would not close until they had monitored a real request from end to end: "We're not gonna leave sessions open monitoring for a week."

**Run `/wired` before planning any work whose effect is observable outside this repo** (a client, the Captain on a live surface, an Operator seat, a prospect on a marketing page). It produces the contract: the act as a sentence, the terminal seam, the gate chain enumerated backwards from that seam, and a feasibility probe that escalates unclosable gates **before** the closable ones get built. Then plan against the contract, then `/critique`. Internal refactors, tests, and docs skip it.

**Run `/auto-build` for any change on a client surface, whether or not the Captain typed it.** `.claude/bin/tier <paths>` decides how much of it the change gets, from the files it touches: `none` is an ordinary PR, `fix` gets the replay and the bug review, `capability` gets the whole process, starting with a dedicated design pass. Where designs have missed, with the counts, is in `docs/doctrine/agent-operating-doctrine.md`, "Where designs miss".

**Enforcement.** Law 9 in `docs/doctrine/agent-operating-doctrine.md` (primer tier, always on). Merge gate is `.github/workflows/runtime-ac-proof.yml`: an AC tagged `(runtime)` cannot be marked `met` without a `crane_verify` ID in the PR's Evidence column, and one not met must be `deferred` with `owner: <who>; enforce_by: YYYY-MM-DD` in its row ("not met" and "pending" fail). That gate exists because `tick-acs-on-merge` ticks whatever the merging PR declares about itself and `unmet-ac-on-close` skips PR-driven closes, so without it the system certifies the author's own definition of done.

### No fabricated client-facing content

Any information displayed to a client (timelines, schedules, deliverables, pricing, deposit terms, guarantees, consultant names, dates, scope language, post-signing promises, first-person sentences about future business behavior) MUST come from data authored for that specific engagement. That means database columns populated by a human-reviewed admin flow, CMS content, or source files explicitly reviewed by Captain.

**Two violation patterns are prohibited:**

- **Pattern A (committed template sentences that imply uncontracted commitments).** Hardcoded sentences in source, even ones that interpolate authored values, that promise specific business behavior the engagement has not contracted. Real examples from the 2026-04-15 audit:
  - `'We'll reach out to schedule kickoff.'` (`src/lib/portal/states.ts:138`)
  - `'Work begins within two weeks of signing.'` (`src/pages/portal/quotes/[id].astro:72`, file since removed)
  - `'Replies within 1 business day.'` (`src/components/portal/ConsultantBlock.astro:136` — file since removed)
  - `'A 2-week stabilization period follows the final handoff.'` (`src/lib/pdf/sow-template.tsx:529`)

- **Pattern B (runtime fabrication from non-authoritative fields).** Values rendered from sources never authored as client-facing content: placeholder defaults, parsed or derived text, brief-borrowed copy. Real examples from the audit:
  - The 3-week schedule constant (`'We shadow and observe.'` / `'We redesign together.'` / `'Training and handoff.'`) at `src/pages/portal/quotes/[id].astro:79-83` (file since removed), stripped by hotfix #378
  - `overview: 'Operations cleanup engagement as discussed during assessment.'` injected into every SOW PDF at `src/pages/api/admin/quotes/[id].ts:110`
  - `contactName: primaryContact?.name ?? 'Business Owner'` at `src/pages/api/admin/quotes/[id].ts:101` (a SOW signed as "Business Owner" is a compliance risk)

**If authored data is missing:** render nothing or an explicit "TBD in SOW" marker. See `docs/style/empty-state-pattern.md`. Never invent plausible content.

**Visual + component patterns:** see `docs/style/UI-PATTERNS.md`. The settled look and feel, plus eight rules covering status display, redundancy, button hierarchy, heading skip, typography scale, spacing rhythm, shared primitives and the portal register — authored to raise UI quality to professional level. Same enforcement shape as empty-state-pattern: narrow, cited to NN/g / Material 3 / WCAG 2.2, anti-patterns with file paths, merge gate per shipped rule. Checked by the `ui-drift-audit` skill (run by `.github/workflows/ui-drift-audit.yml`), which writes no file to the repo: it posts its counts and any threshold breach as a sticky PR comment and uploads `audit.json` as a workflow artifact. The dated hand-run audits are in `.design/audits/`.

**Enforcement.** Violations are P0. Merge gate is `.github/workflows/scope-deferred-todo.yml` (blocks TODO-deferred ACs without the `scope-deferred` label). Issue-close gate is `.github/workflows/unmet-ac-on-close.yml` (reopens issues closed with unchecked ACs).

**Fabrication and drift guardrails.** Pattern A/B is not the full policy. The repo also blocks three adjacent failure modes:

- Shipped user-facing copy must not pick up banned style markers or placeholder copy. No em dashes. No "coming soon" on prospect or client surfaces.
- Enrichment prompts must stay extractive and evidence-bound. They must not ask for management style, personality, communication preferences, likely objections, or other private-condition inference.
- Shared product flows must stay shared once canonicalized. If `/book` and `/get-started` drift back into duplicate intake implementations, that is a regression.

**Tests linked to this policy**

- `tests/forbidden-strings.test.ts` - historical Pattern A/B phrases, user-facing style-marker checks, and portal registry guardrails
- `tests/intake-questionnaire.test.ts` - shared-surface regression coverage for the canonical intake questionnaire

## Tone & Positioning Standard

**These rules apply to ALL external-facing content: website copy, outreach, proposals, collateral, and any client-facing language. They also apply to internal content that may inform external copy (e.g., one-liners, scripts).**

### 1. Objectives over problems

Frame engagements around understanding business objectives, not just diagnosing problems. Recognizing a problem is a start, but without knowing the objective — what the business is trying to achieve — we can't truly solve it. The owner often knows the pain but hasn't articulated the goal. Part of our value is helping them discover the real objective through conversation. Don't give them a faster horse.

- **Do:** "We start by understanding where you're trying to go, then figure out what's in the way."
- **Don't:** "We diagnose your top problems and fix them."

### 2. Collaborative, not diagnostic

We are a peer working alongside the owner, not an expert arriving to audit them. The owner has the vision. We have operational experience. We figure it out together.

- **Do:** "We work alongside you," "Let's figure out what needs to change," "together"
- **Don't:** "We audit your operations," "We tell you what to fix," "We come in and pick the things that matter"

### 3. No fixed timeframes in external content

Timeframes are scoped per engagement, just like pricing. Do not publish specific durations for any phase of the engagement — the call, implementation, training, or support. Internally, use timeframes for planning, but never commit them in client-facing content.

- **Do:** "We start with a conversation," "Hands-on training with your team"
- **Don't:** "1-hour call," "10-day sprint," "60-minute training," "2-week support window"

**Applies to marketing content only.** This rule does not apply to signed contractual documents (SOW PDFs, invoices, countersigned agreements). A signed SOW is a contract where specific timeframes are the product of the conversation, not marketing copy. Timeframes in signed documents stay as authored.

### 4. No published dollar amounts

No dollar amounts appear on the website or in marketing materials. The client sees a project price in their proposal — never on a public page.

### 5. "Solution" not "systems" in marketing contexts

"Systems" sounds scary to business owners — it implies software and one more thing to learn. Not all solutions are software; sometimes it's a better process, a clearer role, or a simpler workflow. Use "solution" in positioning contexts. "System" is fine when referring to a specific literal tool (e.g., "data migration and system setup").

- **Do:** "Build the right solution," "the right solution to get you there"
- **Don't:** "Build better systems," "Your systems should keep up"

### 6. Voice standard (from Decision #20)

Always "we" / "our team." Never "I" / "the consultant." See Decision Stack #20 for full details.

**Practitioner-firm exception (added 2026-05-03):** §07 "Who We Are" on the marketing home page is the one place where Scott speaks in first person. SMD is positioned as a practitioner firm — like a lawyer's office, a doctor's practice, or a craftsman's shop — where the founder _is_ the firm and there is a real team behind him. In that model, forced "we" voice in the founder bio reads insincere; first person is the only sincere voice. About speaks as Scott; every other section ships in firm-level "we" voice. The voice-standard test in `tests/landing-page.test.ts` excludes `About.astro` for this reason. Do not rewrite About to "we" voice without Captain explicitly reversing this call.

**Identity-marker rule (added 2026-05-03):** Words that describe an aspirational self-quality (Captain's examples: "magic," "artist," "creative") must SHAPE the voice without being STATED on the page. Stating them reads as overclaim or self-flattery. Convey wonder via concrete language and what the work does, not by calling it magic. Convey creativity by showing it, not by calling it artistry. The rule applies to all marketing surfaces, not just About.

### 7. No claim to know the prospect's business

We do not write copy that implies pre-knowledge of a specific prospect's business. We are collaborators who learn the situation through conversation, not diagnosticians who arrive with answers. This rule covers both first-person ("I know what's wrong with your business") and implied ("This is what your business needs"). See `feedback_no_pretend_to_know_business.md`.

---

## The Business Model and Domain Context

The problem framework, the six-category delivery taxonomy, pain clusters by vertical, engagement phases, the pricing ladder, the assessment-call thesis, the pre-launch priority checklist, and the buyer / competition / referral context live in `.claude/rules/venture-model.md`. It loads automatically when a session touches marketing pages, components, the handbook, ADRs, or vertical packs; for content, collateral, scoping, or pricing work that touches none of those paths, read it first.

One rule from it applies everywhere: the six-category list is the **delivery taxonomy** and the marketing source of truth ([ADR 0001](docs/adr/0001-taxonomy-two-layer-model.md)); the five-category schema in `src/portal/assessments/extraction-schema.ts` is the **client-assessment extraction taxonomy**, a different layer. Agents editing either side must not silently change the other.

## The Web App

One Astro app on Cloudflare Workers (`ss-web`) serves `smd.services` (marketing), `admin.smd.services` and `portal.smd.services`, routed by `src/middleware.ts`. Routing, env vars, local subdomain testing and the design-system catalog to load before UI work: `.claude/rules/web-app.md` (loads for `src/**`).

## Local Dev

MCP servers are registered at **user scope**, never in this repo's `.mcp.json`. A server declared in the primary checkout's `.mcp.json` is killed by Claude Code when a session that moved into a worktree runs `/clear` ("declared under a previous workspace root"), and nothing restarts it; that is how sessions lost crane and Sentry mid-day. `crane ss` registers crane at user scope itself (crane-console #1316) and strips it from `.mcp.json`. Register Sentry once, so agents can read `smd-operator` issues directly (remote server, OAuth 2.1 + PKCE, no token to vault; the first call opens a browser consent):

```bash
claude mcp add --transport http -s user sentry https://mcp.sentry.dev/mcp/smdurgan-llc
```

Build layout, deploy, and secret rotation are documented in `wrangler.toml`, `docs/handbook/deployment-release.md`, and `docs/handbook/secrets-access.md`.

## Instruction Modules

Fetch the relevant module when working in that domain.

| Module                | Key Rule                                                                                                                                | Fetch for details                                                         |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| `coding-standards.md` | Parse external inputs (never cast); no floating Promises; no module-level state in Workers; 500/75/15 file/function/complexity ceilings | Portable TypeScript directives, agent-context arithmetic, per-stack notes |
| `secrets.md`          | Verify secret VALUES, not just key existence                                                                                            | Infisical, vault, API keys                                                |
| `content-policy.md`   | Never auto-save to VCMS; agents ARE the voice                                                                                           | VCMS tags, storage rules, editorial, style                                |
| `team-workflow.md`    | All changes through PRs; never push to main                                                                                             | Full workflow, escalation triggers                                        |
| `guardrails.md`       | The full guardrail set the SOS Directives block summarizes                                                                              | Complete guardrails, rationale                                            |
| `operating-ethos.md`  | Mission first; confidence, not anxiety; no corporate theater                                                                            | Full operating ethos                                                      |
| `tooling.md`          | The toolkit catalog (MCP, fleet, subagents, browser)                                                                                    | Tool selection, capabilities                                              |
| `session-reflexes.md` | Name the source before any factual claim                                                                                                | The four reflexes, redirect decoding                                      |

Fetch with: `crane_doc('global', '<module>')`

## Operator Context (moved to operator/CLAUDE.md)

The Operator Thesis (ADR 0037), the locked Operator architecture, and the
ADR load-lists live in `operator/CLAUDE.md`, which auto-loads whenever a
session works with files under `operator/`. For Operator strategy work that
touches no operator/ file, read `operator/CLAUDE.md` first — the thesis is
to be built upon, not re-derived.

## Skills Authored Here

Captain-side slash commands are authored under `docs/skills/<name>/SKILL.md` and installed with `bash scripts/install-captain-skills.sh`; SMD's own forks (`/sos`, `/eos`, `/code-review`, `/wired`, `/critique`, `/auto-build`, `/sprawl-audit`) live in `.claude/skills/` and are covered by `tests/smd-session-skills.test.ts`. Never put a fork in `.claude/commands/`: crane overwrites that directory on every launch. Fork history and what each skill does: `.claude/rules/skills-history.md`.
Every decision point a skill reaches arrives as prose the Captain can judge (counts, exclusions and their reasons, money, a recommendation, one question), because he cannot see the artifacts a run produces.
Never raise a number in `scripts/sprawl/*-baseline.json` to pass `tests/sprawl-ratchet.test.ts` or `tests/text-pin-ratchet.test.ts`: give the value one home.

## Venture Handbook

The franchise operations manual lives in `docs/handbook/` and renders in the admin portal at `admin.smd.services/admin/playbook`. It is the E-Myth handoff manual, written for a new administrator who runs the business and is not an engineer: Running SMD, The Business and The Product for that reader, an Engineering Appendix reached by link, and a private companion (`venturecrane/engagements:admin/`) for accounts, entity, insurance and client terms. Source of truth is the markdown in `docs/handbook/` (rendered by `src/content.config.ts` + `src/pages/admin/playbook/`).

**Maintenance contract:** when a change to the venture changes what a handbook page says, update that page in the same PR. The docs live next to the code so each page is edited in the same breath as the thing it documents. See `docs/handbook/README.md` for the page map and the "if you change X, update Y" table.

**Enforcement:** `tests/handbook-integrity.test.ts` runs in `npm run verify` and CI and blocks merge on a malformed or stale page; `npm run handbook:drift` reports pages whose sources changed after `last_reviewed`. Set `last_reviewed` only after reading a page against its sources. Detail: `docs/handbook/README.md`.

## Key Reference

- **Decision Stack:** `docs/adr/decision-stack.md` (38 active decisions across 6 layers, numbered through #56 (3 superseded: #2, #12, #43) — buy box, scope, pricing, assessment, distribution, delivery. Source of truth for all collateral and processes. The count here is pinned to the headings in that file by `tests/docs-facts.test.ts`; update both or the test fails.)
- **Operator ADRs:** `docs/adr/0004-*.md` onward; `docs/adr/index.md` is the range and `tests/adr-integrity.test.ts` keeps it complete. Always cite the ADR number when referencing an architectural decision. The Operator Thesis (ADR 0037) is the positioning frame the rest hang from.
- **Package 2 Deep Dive:** `~/Desktop/services-package-2-deep-dive.md` (full problem analysis, delivery model, positioning)
- `docs/` — Venture documentation as it develops

---

_Update this file as the venture evolves. This is the primary context for AI agents._
