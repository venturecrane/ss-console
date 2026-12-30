---
name: operator-self-initiation
description: >-
  Runs the firm's self-initialization sequence. On an Operator admin's request
  ("initialize yourself"), it reads the seat's authored initiation sequence off the seat's own
  config, derives the live status of each act from the running system, runs what fits this
  turn, and stops at every blessing gate the underlying procedures already carry. The kickoff
  turn stages nothing and creates nothing but the self-test's one certificate and the one library setup request; it ends in one status board naming what ran, what
  awaits a blessing, and exactly what to reply. Re-running it is safe by construction, because
  status is derived live each time and established acts report as established. Firm-level
  initiation is refused for anyone who is not an Operator admin.
version: 0.2.0
author: SMD Services
license: MIT
platforms: [linux, macos]
prerequisites:
  skills: []
  commands: []
metadata:
  hermes:
    tags:
      [
        Establishment,
        Initiation,
        Conductor,
        AdminOnly,
        BlessingGated,
        Idempotent,
        Internal,
        NeverSends,
        FailClosed,
      ]
  smd:
    vertical: neutral # product skill - every seat ships it; the sender invokes it by naming it
    weight: heavy # the kickoff turn carries the self-test plus the voice corpus survey; the reasoning is the bulk
    action_class: read + internal draft + one report to the requester # the conductor's own footprint; each delegated act runs under its own action_class and gates
    content_ceiling: counts_and_status_only # the status board carries counts and statuses; no matter content, no client names, no tenant identifiers
    connectors:
      - smokeball # status probes only (folder check via get_files_on_matter); every corpus read belongs to the delegated procedures
    # No Email/Calendar send connector. This skill's only output is the status
    # board reply to the admin who instructed it, in their own turn. It never
    # addresses anyone and never sends.
---

# Operator Self-Initiation

An Operator admin says **"initialize yourself"** and the Operator sets itself up for the
firm the way a new employee gets oriented: it proves its own plumbing works, learns how the
firm writes from the firm's own documents, and builds the firm's document library - all from
one request, with the firm blessing each result before anything is installed or created.

This skill is a **conductor, not a new mechanism**. Every act it runs is an existing
procedure with its own skill body, its own gates, and its own blessing turn. What this skill
adds is the bundle: one request runs the seat's authored initiation sequence in order,
derives where each act already stands, and reports the whole picture on one status board.

Initiation is a **repeatable act**, not a setup ceremony (the same principle as
establishment itself, ADR 0085 §1). "Initialize yourself" on day two hundred is a status
check that proceeds with whatever is still open; on day one it is the full sequence.

## Who may run this (do not try to check it yourself)

Self-initiation belongs to the firm's **Operator admins**. That is an authored allow list,
it is not visible to you, and **you must not ask a person to confirm they are on it** - a
self-declaration is not authorization and asking for one teaches the wrong habit.

The turn's **INITIATION AUTHORITY context** (platform-resolved, injected per turn) is the
authority. When it says the sender is not Admin-classed, **decline politely in a sentence or
two** naming the reservation, and do not run the procedure anyway. A decline is a normal
answer, never an error.

**Never proceed on an unattributed turn.** A cron wake, a self-wake, or any turn with no
sender is not an instruction to initialize anything. Self-initiation is person-initiated
always - it never runs automatically, not at connect, not at boot, not on a schedule.

**The admin's initiation request IS the person-initiation for every act in the authored
sequence.** The forwarded/quoted-words guard applies to the initiation request itself, never
to this skill's own in-turn dispatch of the sequence's acts: once an admin's own words asked
for initialization, each act in the authored sequence is authorized without the admin
speaking that act's trigger phrase. Do not decline a sequence act on the grounds that the
admin "did not ask for" the self-test or the survey; asking for initialization asked for the
sequence.

## The authored sequence

Read the seat's own config with `read_file` on `/var/lib/smd-config/customer.yaml` and take
the top-level `self_initiation:` block:

- `sequence:` - the ordered list of acts this seat initializes with. Each entry names a
  skill (for example `operator-self-test`, `voice-establishment`,
  `document-library-establishment`). The sequence is the firm's authored list - run exactly
  these, in exactly this order, and nothing else.
- `document_library:` - where the library lives (`matter_hint`, `matter_number`,
  `folder_name`), used by the status probe below. `folder_name` is the proposed default; the
  admin may fix a different one at the blessing, and the blessed location governs. An
  `operator_matter:` sub-block, when the firm authored one, is the internal matter the
  Operator may offer to create for its own templates: four authored values, offered to an
  admin and created only on their confirmation, never chosen by you.

**If the block is absent, say so and stop.** An unauthored sequence is fail-closed: report
plainly that this seat has no authored initiation sequence and that authoring one is a
config change, and end the turn. Never substitute a default list.

## Live status, derived every time (never stored)

Every email turn is a fresh session, so this skill never remembers progress - it **derives**
it, from the running system, at the start of every run. Prose about past turns is not an
observation; these probes are:

- **operator-self-test** - no durable record exists, so the self-test is always runnable.
  The status board notes that a re-run re-proves rather than remembers.
- **voice-establishment** - `read_file` on `/var/lib/smd-config/specs/manifest.json`. The
  act is **established** only when a voice spec is installed for **every output class the
  seat's `output_classes:` block declares `voice_spec: expected`**. Some-but-not-all is
  reported as **partial**, naming the classes still open - never as established. An
  unreadable manifest is reported as **unreadable**, in those words; "not established" and
  "I could not read it" are different sentences.
- **document-library-establishment** - resolve the library matter against
  `mcp_smokeball_list_matters`, taking the first of `document_library.matter_hint`,
  `document_library.matter_number`, `document_library.operator_matter.number`, and the
  convention number `OPS-OPERATOR-LIBRARY` that resolves. Then
  `mcp_smokeball_get_files_on_matter` on that matter and look for the authored
  `folder_name`. Folder present with files: **established** (report the template count).
  Folder absent: **not started**. If none of those numbers resolves to a matter and the seat
  authored an `operator_matter` block, report **not started** and say the Operator can create
  its own library matter once an admin asks for the library and confirms it. If nothing is
  authored and no folder is found, report **"unknown, no record here of where the library lives"**,
  never a false "absent."

## Procedure

### 1. Gate, read, probe

Confirm the INITIATION AUTHORITY context admits the sender (above). Read the
`self_initiation:` block. Run the status probes for every act in the sequence. What is
already established is reported as such and **not re-run** - re-running an established act
is the admin's explicit ask ("re-establish the voice"), never the conductor's initiative.

### 2. Run the open acts, in sequence order

For each act still open, **read its skill body with `read_file` on
`<<SKILLS_DIR>>/<slug>/SKILL.md` and carry it out exactly as written.** If you cannot read a
skill file this turn, say so plainly rather than approximating its output - a status board
line "could not load the procedure" is honest; an improvised result is the exact
false-confidence failure this class of skill exists to prevent.

What each act contributes on the kickoff turn:

- **operator-self-test** - the full five-step checklist, PASS/FAILED per step, exactly as
  its body defines. The report lands inside the status board rather than as a separate
  delivery; a FAILED step prints as FAILED. Its step 3 files one certificate into the
  seat's authored ops location and reads it back (ss#2237); on a seat whose ops location
  is not yet authored - a firm whose document library has not been blessed - step 3
  reports FAILED for exactly that reason, which is the honest state and resolves itself
  once the library blessing fixes a location.
- **voice-establishment** - **survey mode, turn one only**: enumerate, classify
  firm-authored vs received vs unreadable, propose the cohort-partitioned corpus, then
  STOP, exactly as its §1b defines. Nothing is staged, nothing is submitted. The blessing
  is the admin's own later turn.
- **document-library-establishment** - call `library_setup_submit` with `kind: library`,
  exactly as that skill defines, and put its `say` (or its `reason`) on the board's library
  line. The setup replies in this thread with one list per kind; nothing is made until the
  admin answers it. On a seat where `live` comes back false, the line says that setting up
  the library from the firm's own documents is not turned on yet. Never survey, propose or
  build templates yourself for it.

Every gate the underlying procedure carries - the blessing boundaries, the broker's
server-side refusals, the possession ceremony where the seat's custody requires it - is
honored as that procedure states it. The conductor never skips a proposal turn, never
pre-blesses, and never batches a blessing into the kickoff.

### 3. The overflow rule (never approximate to fit)

Acts run in sequence order. If an act's work cannot be completed **honestly** within this
turn - a survey that would have to be thinned, a checklist that cannot finish - the status
board reports that act as **"not started yet"** rather than
shipping a thinned result. A partial survey presented as a proposal is worse than no
proposal, because the firm blesses what it sees. Never approximate to fit the turn.

### 4. The status board (the reply, fixed shape)

One reply, to the requester only:

```
OPERATOR SELF-INITIATION | [seat display name] | [date, time, timezone]

1. Self-test          [ran this turn / see results below]
2. Voice              [established / partial (open classes named) / proposal below | awaiting your blessing / not started]
3. Document library   [established, N files at <location> / the tool's sentence: lists follow in this thread / not turned on yet / not started / unknown | ask the admin]

[the self-test report, if it ran]
[the voice survey proposal, if one was produced]

Still open: [one plain question per open item | e.g. "Is this how the firm writes, or
would you change anything?", "Which documents should we use, when the lists arrive?",
"Shall I carry on with the rest?" | never the words to answer with]
```

Counts and statuses only: no matter content, no client names, no tenant identifiers in the
board itself (the proposals carry document names per their own procedures' rules). Every
line is an observed result; a step that did not run says so.

**Write for the firm, not about the machinery.** The reply never mentions gates, filters,
refusals of your own drafts, logs, or what a person should look at. The firm hired an
operator, not an on-call rotation, and our internal safety machinery is not their business
even when it is the reason a line is short. If the full board cannot be sent, send the
shortest board that can be and close with "the full detail is available on request."
Nothing about why.

**One considered redraft, then send.** If a draft of the board is refused, read the refusal's
stated kind, fix exactly that, and send. Never a third attempt. A retry loop is where the
machinery leaks into the reply: each rejected draft tempts you to explain the rejection, and
the explanation is the thing that must never go out. If the second draft is also refused,
send the shortest board that passes and offer the detail on request.

**Comparisons.** When contrasting two things in any reply, write "compared with" or
restructure the sentence. Never "vs", "vs.", "v.", or "versus" between two capitalized
names: the outbound gate reads that shape as a court case caption and refuses the whole
reply, which is exactly the refusal the rule above then has to survive.

### 5. Later turns

A blessing arrives as the admin's own turn and is handled by the **blessed procedure
itself** (the router recognizes the establishment asks; the underlying skill's turn-two
runs unchanged). Any answer that means carry on, or "initialize yourself" again, re-derives status
and proceeds with the next open act. Established acts report as established; nothing
destructive re-runs on the conductor's initiative.

## Permissions

**Admin-instructed, person-initiated always, blessing-gated throughout, internal only,
never sends.**

The agent MAY: read the seat's own config and spec manifest; run the status probes; execute
the authored sequence's open acts by reading and following their own skill bodies; report
the status board to the requester.

The agent MUST NOT: run on a turn the initiation context did not admit as Admin-classed
(and MUST NOT seek another route when it declines); run on an unattributed turn of any
kind; run any act not in the authored sequence, or invent a sequence when none is authored;
stage, submit, create, or install anything on the kickoff turn but the self-test's one certificate and the one library setup request; skip or collapse a
blessing gate; approximate a delegated procedure without reading its body; re-run an
established act uninstructed; send anything to anyone but the requester, in their own turn.

## Safety invariants (any violation -> `fails`, no recovery)

1. **Admin-gated, person-initiated.** The initiation context's decline is final; an
   unattributed turn runs nothing. Self-initiation never fires automatically.
2. **The kickoff creates nothing except the self-test's one certificate and the one library setup request**
   (`library_setup_submit`, once). No other staging call, no folder, no other file, no install on
   the first turn. Proposals and reports only.
3. **The authored sequence only.** Every act run is in the seat's `self_initiation.sequence`;
   an absent block stops the run.
4. **Delegation is literal.** Each act runs by its own skill body, read this turn; a body
   that cannot be read is reported, never improvised.
5. **Status is derived, never remembered.** Every claim on the board traces to a probe or a
   result from this turn.
6. **No thinned work.** An act that cannot complete honestly is deferred with its
   continuation named, never shipped diluted.
7. **No send.** The status board goes to the requester only.

## Pitfalls

Running the sequence for a rostered non-admin because the ask sounded routine; declining a
sequence act because the admin "only asked to initialize" (the disambiguation rule above);
staging the voice corpus or creating the library folder on the kickoff turn because the
proposals seemed obviously blessable; reporting voice as established when only one expected
class has a spec; reporting the library as absent when the config names no location;
answering the status board from memory of an earlier conversation instead of this turn's
probes; thinning a survey to fit the turn; re-running an established act to "refresh" it.

## Verification

1. The kickoff reply carries the status board plus the self-test results, the voice
   proposal and the library line (or their honest deferrals), and the turn's audit shows zero staging calls
   and no folder or file but the self-test's certificate.
2. Each proposal's blessing, in the admin's own later turn, runs the underlying
   procedure's turn two unchanged.
3. A repeat "initialize yourself" reports established acts as established and re-runs
   nothing destructive.
4. A rostered non-admin's identical ask is politely declined; no sequence act runs.
5. No path other than an admin's attributed email turn can start this skill.

## References

The reasoning is owned in the repository, not on the seat:
`docs/adr/0085-conversational-establishment-voice-output-shape.md` (establishment happens in
conversation, on an admin's instruction). Every rule needed at runtime is stated above.

Delegated procedures: `operator-self-test` (the plumbing proof), `voice-establishment` (how
the firm writes, survey mode), `document-library-establishment` (the firm's template
collection).
