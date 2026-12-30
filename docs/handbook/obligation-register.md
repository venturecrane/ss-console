---
title: What We Owe Clients
section: running
order: 20
owner: captain
review_every: 30
last_reviewed: "2026-12-30"
summary: The obligation register - how every piece of work SMD owes a client gets recorded without anyone maintaining a list, how it is read from the terminal, how it gets closed only by a probe of the real system, and what it deliberately cannot see
sources:
  - label: docs/adr/0088-obligation-register.md (the decision)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0088-obligation-register.md
  - label: migrations/0117_client_obligations.sql (the register)
    href: https://github.com/venturecrane/ss-console/blob/main/migrations/0117_client_obligations.sql
  - label: scripts/ci-reconcile-obligations.ts (import, probe, census, escalate)
    href: https://github.com/venturecrane/ss-console/blob/main/scripts/ci-reconcile-obligations.ts
  - label: .claude/bin/register (email capture)
    href: https://github.com/venturecrane/ss-console/blob/main/.claude/bin/register
  - label: src/lib/db/obligations.ts (the reader the reconciler and CLI share)
    href: https://github.com/venturecrane/ss-console/blob/main/src/lib/db/obligations.ts
  - label: .claude/skills/eos/SKILL.md (Check I, where capture happens)
    href: https://github.com/venturecrane/ss-console/blob/main/.claude/skills/eos/SKILL.md
  - label: .claude/skills/sos/SKILL.md (the session-start line)
    href: https://github.com/venturecrane/ss-console/blob/main/.claude/skills/sos/SKILL.md
  - label: scripts/lib/seat-clients.mjs (which seats roll up to which client)
    href: https://github.com/venturecrane/ss-console/blob/main/scripts/lib/seat-clients.mjs
  - label: .claude/hooks/lib/register-close.mjs (what each closing command accepts)
    href: https://github.com/venturecrane/ss-console/blob/main/.claude/hooks/lib/register-close.mjs
  - label: .github/workflows/obligation-reconcile.yml (the nightly run)
    href: https://github.com/venturecrane/ss-console/blob/main/.github/workflows/obligation-reconcile.yml
---

The obligation register is the one list of everything SMD owes a client, kept mostly by machines that read GitHub, the alert store and change requests every night. You never maintain it by hand: you ask an agent to read it to you, you tell an agent when an email promised something, and a few changes to a row are the Captain's alone.

## Who does what with it

| Act | Who |
|---|---|
| Read what we owe (`register list`) | You ask an agent, weekly at least ([The Administrator's Week](/admin/playbook/administrators-week)); every agent session also prints a one-line `[owed]` summary at start (`.claude/bin/sos-brief`) |
| Record a promise made in an email, or that an email promised nothing (`register add`) | The agent session that read the email, before it closes; if you read a client email yourself, tell an agent what was promised |
| Record that a sent email kept a promise (`register deliver`) | The agent session that sent it |
| Record that the next move is the client's or a vendor's (`register await`) | An agent, citing the email that says so |
| Release a promise the client withdrew (`register cancel`), take back a delivery that did not hold (`register reopen`), retire a row that was never an obligation (`register retire`) | The Captain decides; an agent runs the command |
| Certify a row done (`verified`) | Nobody by hand: only the nightly run, by probing the real system |

## The question this answers

"What do we owe Ashton & Price?" - and "what's on our plate?" across every client.

**It is read from a terminal**, by an agent for you, or directly:

```
.claude/bin/register list --client ashton-price
.claude/bin/register list
```

**It says whose move each row is.** The list groups every client's rows three ways: **ours** (SMD owes the next step), **waiting on the client or a vendor** (`awaiting_external`, or a kind that waits on a third party), and **delivered** (sent, certified by the nightly run). The session-start `[owed]` line counts only ours and names the waiting count beside it. Folding them into one number made the line read "50 open" for Ashton & Price on 2026-10-22 when 15 were ours, so the split is the point, not a formatting choice. Which rows count as waiting is the same test the age alarm uses, so the list and the alarms cannot disagree.

There is deliberately no web page. One shipped on 2026-09-17 and was deleted the
same day: the Captain works in terminal sessions and does not open the admin
console to look things up, so a page there would have decayed into a surface
nobody read and nothing checked. The register is queried where the work happens.

Before the register, neither question had an answer. For one client, the work of keeping them served lived in nine different places: a task cleanup promised in three emails, a per-cycle duty recorded in an agent memory file, a vendor consent expiring in March 2027, a delivered chronology whose ledger row still read `failed`, a pending vendor approval visible only as one session's mission line, and four unshipped fixes in GitHub.

The failure that shape produces is already documented in this enterprise. The cadence engine is a reminder queue with no forcing function; it reached **7 of 16 items overdue, one by 134 days**, while reporting itself healthy.

## Where the rows come from

Two routes, and the split matters.

**Derived, every run.** Most obligations already exist somewhere a machine can read. The reconciler imports them each pass:

| Source | Becomes |
| --- | --- |
| GitHub issues labelled `client:<slug>` | a product defect blocking that client |
| Open `fleet_alert_state` conditions | a renewal (an expiring token) or an incident |
| Open `operator_change_requests` | an external dependency |

**Captured, by hand, for emails only.** An obligation stated in an email is prose in a mailbox and no source enumerates it. An agent records it with `.claude/bin/register add`, citing the email's sender, date and subject and a short quote from it.

**The email is the record.** It stays in the mailbox. An agent reads it there, cites it, and never saves a copy, in this repository or the private one (the Captain, 2026-12-30). Rows recorded before then point at a letter file instead; they still list, and are delivered, awaited and cancelled with the same commands.

The reason for that split: an earlier design had agents record everything as a byproduct of their work. Of the six real obligations above, only one arrives by a route that design could see.

## What makes a row trustworthy

**It names its email.** Sender, date sent and subject are required, so anyone with the mailbox can open the one email a row came from. Two emails from one sender under one subject on one day are told apart by adding the time.

**The quote is not checked by code.** The command cannot open the mailbox, so it cannot compare a quote to its email; it refuses only a quote under six words. The words are right because the agent copied them from the email it had open, and the way to test one is to open that email. A row that cites a file at a commit or a GitHub issue instead (`--source`) is different: there the command does open the source, and refuses a quote that is not in it.

**It names no client or matter of the firm.** The person typing the row leaves the name out: quote a sentence without one, and write `[matter]` in its place in the subject. No code checks this either.

**No obligation goes overdue on an invented date.** A quote grounds the *citation*, never the *interpretation* - a well-cited sentence can still be summarized wrongly. So a due date needs its own quote containing that date, and a row without one never reports as overdue. The residual extraction error stays somewhere it gets read deliberately rather than landing in an inbox.

**A recurring duty carries its period.** `--kind recurring` is refused without `--window-start` and `--window-end`, and the refusal says why: a duty that repeats is owed per period, and a row with no period can never be done for this cycle, only aged into an alert. The rule sits in the one write every path uses, so the nightly import is held to it too (no importer creates recurring rows today).

That gate is strict enough that in practice almost nothing carries a date, which is why an undated row raises a different alarm on age alone. See "What a stalled row does now" below.

**Nothing closes itself.** A row reaches `verified` only when a scheduled CI run probed the real surface - the mailbox, the R2 object, the GitHub state, the seat. The database enforces it: the certifying run is a foreign key, so a certification naming a run that never happened is rejected outright.

**Failure parks; it never terminates.** `parked` carries its reason and a resume token and returns to any working state. This is the direct inverse of the medical-chronology ledger, where `failed` had no way out and a task that had actually been delivered stayed stranded in a state saying the opposite.

## How you hear about it

Overdue, unverifiable and capture-gap findings are written into the existing fleet alert store, which already emails `team@smd.services` for any non-cost alert. Nothing new pages you; the register writes to the surface that was already there.

Each run (nightly, `.github/workflows/obligation-reconcile.yml`) also opens or updates one rolling GitHub issue, "Obligation register: overdue or unverifiable work", with its full report.

## The control that watches the watchers

Every other check validates rows that exist. None of them would notice the register quietly going empty - which is exactly how a reminder queue rots.

So each run prints a **coverage census**: how many artifacts each source holds, against how many obligations came from it. A source with artifacts and no obligations raises a capture gap. The run also prints **two** counts - every row, and the non-terminal rows it actually considered - because a single count cannot tell "nothing to do" from "the query is broken."

## What it deliberately cannot see

Stated plainly, because a register that implies full coverage is worse than one with known holes:

- **An obligation created in a phone call.** No artifact, no capture.
- **An email read and acted on without any write.** Nothing signals it happened.
- **The contents of Smokeball.** CI has no Smokeball credential; the seat holds it. Those rows are marked `attested`, meaning we verify a receipt exists and freshness, never the filing itself.

## Who records what we owe

Most rows arrive on their own. The nightly reconciler derives them from GitHub issues, open alert conditions and change requests, because a source a machine can enumerate is a source nobody has to remember.

The exception is prose. An obligation stated in an email exists only in that email, and the only thing that knows about it is the session that read it, for as long as that session lasts. So capture happens at session close: `/eos` Check I lists the emails the session opened, the session names the ones that were a client's, and for each such client it either records what was promised or records that nothing was.

```
# Something was promised:
.claude/bin/register add --client ashton-price --kind deliverable --key <stable-key> \
  --what "<sentence>" \
  --from <sender's address> --sent <YYYY-MM-DD> --subject "<subject>" \
  --quote "<a short sentence from it, word for word>"

# Nothing was promised - record the considered pass:
.claude/bin/register add --kind none --client ashton-price --why "<why nothing is owed>"
```

The second form matters as much as the first. Without it, "we looked and owe nothing" is an absence, and an absence is indistinguishable from never having looked.

Check I also asks the session to move rows an email **handed to the client** to `awaiting_external` (`register await`, below). A consolidated ask is the moment that matters: one email, many rows. A single email to Ashton & Price named 25 register rows as waiting on the firm and no session moved them, so they stayed in the count of what SMD owed until 2026-10-22.

**Check I records; it never blocks.** It is not part of the Ship Gate and never becomes a reason a session cannot close. Client obligations legitimately span sessions - that is what a register is for. A gate there would make every promise a blocker, and within a week people would be inventing reasons to get past it.

**What the check cannot see.** The session's read log records an email opened with the Gmail tools, by id only. An email read in a browser, seen only as a search result, read from a client's workspace or pasted into the prompt leaves no trace, so the check also asks the session itself. A quiet session proves nothing.

**SMD Services is itself a client.** Obligations on our own seats (`ap-staging`, `pilot-smokeball`, `smd-guide`, `smd-office`) roll up to `smd-services`. There is no internal-versus-external split in the register: there is a client list, and we are on it. Identity is the default in `scripts/lib/seat-clients.mjs`, so onboarding a client needs no change there. A new seat of our own, or a client's second seat, says where it rolls up with `client:` in its own `operator/customers/<slug>/seat.yaml`, and `npm run gen:seat-registries` carries that into the rollup.

## How a row closes

A row leaves the list when the nightly run moves it to `verified`. It gets there two ways, depending on where it came from.

**A derived row closes from its source.** When the issue closes, the alert condition clears, or the change request is completed, the run walks the row through `delivered` to `verified` on its own. Nobody marks it. A declined change request is settled differently: nothing was delivered, so the run moves its row to `cancelled`, never to `verified`. Because a closed `client:<slug>` issue is taken as the evidence, close one only when that client can actually do the thing, not when the PR merges.

**A captured row closes from the email that kept it.** When a session sends the email that delivers on a promise, it records the delivery:

```
.claude/bin/register deliver --client ashton-price --key <stable-key> \
  --from <sender's address> --sent <YYYY-MM-DD> --subject "<subject>" \
  --quote "<verbatim from the SENT email>"
```

It refuses an email with no sender, date or subject, a quote under six words, and the email that made the promise. (An older row names a letter file as its promise, so for those the command cannot tell; do not cite the same message twice.) It moves the row to `delivered` and reads the write back. A draft is not a delivery: record it once the email has gone out. It cannot go further: `verified` needs a reconcile run, so the nightly run is still what certifies.

**A captured row is cancelled by the client email that withdrew the ask.** A promise the client releases was never kept, so it does not pass through `delivered`; it goes to `cancelled`, and only on the Captain's word, because the register records that the client said so, it does not decide it:

```
.claude/bin/register cancel --client ashton-price --key <stable-key> \
  --from <sender's address> --sent <YYYY-MM-DD> --subject "<subject>" \
  --quote "<verbatim from the CLIENT's withdrawing email>"
```

Same evidence rules as `deliver`, and the write is read back. The disposition names the client's email, so a later reader can tell "they dropped it" from "we did". Added 2026-09-28, the day a client scratched a request two hours after the scope went out and the row had no way to leave `open` but the age ladder or a hand-written UPDATE.

**A delivery that did not hold is reopened, then settled again.** `cancel` refuses a `delivered` row, because a kept promise cannot be released, and the nightly run would certify it `verified`. When a recorded delivery turns out not to be one (the thing sent was withdrawn, or the client did the work themselves), the Captain takes it back:

```
.claude/bin/register reopen --client <slug> --key <stable-key> \
  --from <sender's address> --sent <YYYY-MM-DD> --subject "<subject>" \
  --quote "<verbatim from the email that shows it did not hold>" --why "<one sentence>"
```

It moves `delivered` to `active` and nothing else: `verified` and `closed` have their own exits, and every working state is already open. Same evidence rules as `cancel`, plus a required reason. It clears the delivery's receipt, so the nightly run reads the row as owed again rather than re-certifying it, and the disposition names the email and the reason. The row is then ordinary owed work: deliver it again, or `cancel` it if the client's email also released the ask. Added 2026-10-13, the day a delivered draft was withdrawn and its row had no way back.

**A row that was never an obligation is retired, not closed.** Some rows turn out to be something other than work owed: a contract term every task already checks before it starts, or a scheduled routine that work-health already grades on every run. Marking those delivered or cancelled would record a fact that is false, so they get their own exit, on the Captain's word:

```
.claude/bin/register retire --client <slug> --key <stable-key> \
  --why "<a sentence: why this was never an obligation>"
```

The row moves to `void`, a terminal state distinct from `delivered` and `cancelled`, from any working state. The reason is required (six words or more, so a label cannot stand in for one), stored on the row as its disposition, read back, and journaled. It works on imported rows too, and a retired imported row stays retired: the nightly import restates a row without ever touching its state, and the run never looks at `void` rows. Added 2026-10-20, when two A&P rows of exactly those two kinds were paging the ops inbox daily.

**A row waiting on someone else says so.** When the next step belongs to the client or a vendor, the row moves to `awaiting_external`, citing the email that says whose move it is:

```
.claude/bin/register await --client <slug> --key <stable-key> \
  --from <sender's address> --sent <YYYY-MM-DD> --subject "<subject>" \
  --quote "<verbatim: whose move it is>"
```

Same evidence rules as `deliver`, except the email that made the promise is allowed, because a promise is often stated with its prerequisites. The row stores the email's reference and the quote. It does not store a delivery receipt, because the nightly run would read a receipt as proof the work was done. `deliver` still works from this state when the work is finally sent.

CI cannot open the mailbox, so this evidence is **attested**, the same class as a Smokeball filing. The receipt the command leaves (the email's sender, date and subject, plus the time it was recorded) is what CI certifies against. It proves an agent said which email kept the promise. It does not prove the email was sent or says what was quoted; the email in the mailbox does.

Until 2026-09-19 neither route existed. Nothing moved any row out of `open`, the run counted derived rows whose source had cleared as "verified this run" while leaving them open, and a promise kept in a sent email stayed on the list forever. `/eos` Check I now asks for deliveries as well as captures.

## What a stalled row does now

Only a dated obligation can go overdue, and a due date is only accepted with its own quote containing that date. In practice almost nothing carries one, which left a gap: an undated row could sit open forever while the nightly run reported the register converged. That is the failure this register was built to replace, reproduced inside it.

So an undated obligation that stays open becomes a finding on age alone - a warning at 30 days, critical at 60 - and that finding counts toward the run's exit code rather than merely raising an alert beside a green report. Thirty days is one billing cycle. The ladder applies only to hand-captured rows; a derived GitHub row is ordinary backlog that other surfaces already show.

It also skips a row that is **waiting on someone else**: any row in `awaiting_external`, and every row of kind `external_dependency`, which waits on a third party by definition. "Open 32 days" about those measures the other party's pace, not ours, and a daily page about it teaches the inbox to be skimmed. A due date still alarms on those rows: a dated promise is ours to chase. Added 2026-10-20, when a review list already marked as waiting on the firm's approval alerted every morning.

## If you change X, update Y

| If you change | Update |
| --- | --- |
| The `kind` vocabulary or the state machine | `migrations/0117`, `src/lib/db/obligations.ts`, and this page's table |
| What a source imports | `scripts/ci-reconcile-obligations.ts` and the source table above |
| The alert conditions | `migrations/0118` CHECK, `src/lib/admin/fleet-alerts.ts`, and "How you hear about it" |
| The grounding rules | `.claude/hooks/lib/register-grounding.mjs` (the email reference, quote and date matching), `.claude/hooks/lib/register.mjs` (capture), and "What makes a row trustworthy" |
| Who captures, and when | `.claude/skills/eos/SKILL.md` Check I, `CLAUDE.md`, "Who does what with it" and "Who records what we owe" above |
| How a row closes, or what counts as delivery evidence | `.claude/hooks/lib/register.mjs` (`deliver`), `.claude/hooks/lib/register-retire.mjs` (`cancel`, `reopen`, `retire`, `await`), `.claude/hooks/lib/register-close.mjs` (which states each command accepts and its evidence checks), `certify` in `scripts/lib/obligation-reconcile/sources.ts` (called by `scripts/ci-reconcile-obligations.ts`), `tests/register-deliver.test.ts`, `tests/register-cancel.test.ts`, `tests/register-reopen.test.ts`, `tests/register-retire-await.test.ts`, and "How a row closes" |
| Which rows the undated age ladder skips | `waitsOnSomeoneElse` in `scripts/lib/obligation-reconcile/verdicts.ts`, `tests/register-retire-await.test.ts`, and "What a stalled row does now" |
| Which seats roll up to which client | `client:` in each seat's `operator/customers/<slug>/seat.yaml`, read through `scripts/lib/seat-clients.mjs`, and "Who records what we owe" above |
| What the session-start line says, or how rows split by whose move | `.claude/hooks/lib/sos-brief.mjs` (`owedLine`), `whoseMove` and the `--json` allowlist in `scripts/lib/register-view.mjs`, `tests/register-cli.test.ts` |
