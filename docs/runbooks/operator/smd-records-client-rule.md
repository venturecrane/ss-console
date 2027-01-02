# A firm rule the client asked for in writing: SMD records it

**Status:** current, checked against the code 2026-12-15.

When an attorney writes a standing rule in an email to the Operator ("This
should be a firm rule") and the Operator did not record it (it refused on reach,
or the rule was handed to SMD as `rule_needs_person` in the owed list), SMD
records it from the seat. The attorney is not asked to confirm it again: his own
email is the confirmation. The rule goes in through the same path a confirmed
"yes" takes, and nobody is written to about it. He judges the next document.

**A rule stated in an email.** A rule anyone on the client's staff
(`scope.inbound_allow_from`) writes in an email about the client's documents or what is saved with them, or about how the Operator writes its own
emails to everyone there, is recorded by the seat itself in that
turn, from their own words, through these same checks and this same install path
(`core/knowledge_base/rule_record_stated.py`, the agent's `rule_record_stated` verb;
its audit row is `RULE_RECORDED_BY_SMD` with `automatic: true`, recorded by
`operator:stated-in-revision`). The Operator Agent reads what they
mean and declares it: which kinds of document, and whose. Code checks only that it
is allowed (`core/knowledge_base/rule_reach_said.py`): each kind is one the rules are kept
for, and with none declared the rule is for the one kind of all the work in the thread. A kind not on that list (a
complaint) is recorded under one fixed value, `named_in_the_rule`: the rule's own words must name its documents, and
the agents that make and check a document read it for every request and judge. A rule about the
Operator's emails ("when you email us, ...") is kept in the same store under one fixed value, `operator_emails`, for
everyone and with no document kind, attorney or reader beside it: every email reply to the client's people follows it
and no document does. The same words may be a rule for documents and another for the
emails, each taken back on its own. How one person wants the emails to them alone is that person's preference, not a rule, and wins
in those emails. A rule for one
attorney's own documents comes from that attorney or an administrator, and the
roster must have them as a signing attorney. Before anything is recorded a model
reads the words alone, beside the whole email
(`hermes-smd-overlay/shared/rule_reading.py`): only words that say by themselves
what the person asked, for the documents declared, are recorded. When a heading, an
exception or an earlier sentence is missing the agent is told once which lines to add. Once it is installed the
person is told so in one sentence that quotes them and says what it covers, so a
wrong reading is seen and taken back, on the seat's reply or, when the
email also asked for work, on the one reply that work gets
(`core/knowledge_base/rule_said.py`). A task already running for the request reads the
rule before it drafts (`runners/tasks/tasks/firm_wording.refresh`).

They take it back the same way, in any words and any email
(`core/knowledge_base/rule_undo.py`): their own rules, or anyone's for an
administrator. The person is told once it is gone.

SMD gets the rest, and the person is promised nothing. When the words
did not say the rule by themselves or could not be read, the reply says it was not set
up as a standing rule; for a one-time ask it says nothing about rules:

- `rule_stated`: a rule the seat leaves to SMD (not about how a document is written, what is
  saved with it, its name or its folder, nor how the Operator's emails are written, no single kind, not theirs to state), one the reading did not find to be
  a rule or whose words still did not say it by themselves, and the same words again
  after a later rule for the same documents. Read the email and record it here.
- `rule_stated_unrecorded`, which pages: the write or the reading failed, or a rule was to be
  undone and was not (its detail says which, and why). Record or undo it by hand;
  a rule stated by an administrator before this was built is one the seat cannot
  remove itself. Its third use: the sentence could not go on the one reply, because
  the reply went to someone else or the rule store could not be read then. Check
  the rule, send nothing and close it. The owed item for a rule not recorded closes when the rule installs.

**The rule is his words.** The text you record must appear verbatim in the email
(spacing, case and curly quotes do not matter). You may drop a closing "this
should be a firm rule" and anything around the rule; you may not reword it. When
the rule needs other words of the email to be understood (the heading over its
list, a line after the list, the sentence "this" points to), give each as its own
piece, in the order they stand: `--text` or `--text-file` once for each. They are
joined in that order. Read the dry run's text as someone who never saw the email.

**What the broker checks, against the mailbox itself:** the sender is on the
seat's roster (`scope.inbound_allow_from`); the email is a received message in
the Operator's Inbox from that sender; the audit log recorded it arriving; and the rule's text is
in what he wrote: the part of the email that is his, cut at the first line
where someone else's words begin (a `---- Forwarded` line, `From:`, `On ...
wrote:`, `Original Message`, an underscore rule, or a `>` quote line), with any
quoted block dropped. So a rule he turned down in a reply quoting the
Operator's read-back is refused. Any miss is a refusal and nothing is written.

**Find the email's Graph id** (the request index lists the seat's recent mail):

```bash
# from the firm's ops workspace
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --recent --match "<surname or subject word>"
```

**Write each rule to a file** (keeps apostrophes out of the shell): `rule.txt`
holds the rule exactly as he wrote it, one sentence or a few.

**Dry run, then record, as root on the seat:**

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_record --sender <attorney address> --message-id <graph id> \
  --text-file rule.txt --doc-kinds discovery_response \
  --by scott@smd.services --reason "<why SMD records it>" --dry-run
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_record --sender <attorney address> --message-id <graph id> \
  --text-file rule.txt --doc-kinds discovery_response \
  --by scott@smd.services --reason "<why SMD records it>" --confirm <digest>
```

`--output-class` defaults to `work_product` and `--property` to `voice` (use
`format` for a layout rule). `--doc-kinds` is one or more of the wording store's
kinds, comma separated, or `named_in_the_rule` when his words name a kind not on
that list (the text you record must then hold those words),
or `operator_emails` alone, with `voice` (anything beside it is refused), for how the Operator writes its emails to everyone there; `--attorney "<name>"` limits the rule to his documents.
The dry run prints the rule, the subject, the email it cites and a digest, and
writes nothing. The live run must repeat that digest. It prints the new rule's
id and its install run. One rule per run: five rules are five dry runs and five
records.

**Then probe it** (a minute or two after, once the intake has run):

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_record --probe <rule id>
```

`installed_at` set and `in_wording_store: true` mean the drafting tasks read it
from the next document. `install_failed` names a failed install; it is also
recorded as owed to SMD, so the hourly triage lists it.

**Once only.** The same words for that attorney under the same subject (document
kinds in any order), already installed, answer with the existing rule and write
nothing. The same words committed and not yet installed, or whose install
failed, are refused naming the run: probe it, or fix the failure. The same
words under a different subject are refused: decide which is right first. No
rule waits for anyone, so there is no open proposal to end first.

**The record.** One `RULE_RECORDED_BY_SMD` audit row: the rule and run ids, who
recorded it, who asked, the email's ids, and the rule's digest; never its words
or the reason. The proposal and commit rows name SMD as the actor, so the firm's
activity feed hides them and shows one line, "SMD recorded a firm rule from an
attorney's email", never that the rule was read back or confirmed. The installed rule names the attorney as
who asked and the SMD address as who applied it (the intake requires no roster
match for that field).

Exit status 0 is recorded (or a clean dry run, or already recorded), 2 is
refused, 3 is the broker unreachable. Only root can run it: the agent and the
gateway are refused by the broker. Graph seats only (the email is read from the
mailbox).

Code: `operator/core/knowledge_base/rule_record_verbs.py` (the two verbs) and
`operator/core/knowledge_base/rule_record.py` (the command). Tests:
`operator/workspace_broker/tests/test_rule_record_by_smd.py` and
`tests/activity-language.test.ts`.

## A rule stored twice: SMD retires the duplicate

When the store holds the same rule twice, SMD takes the duplicate out.
A new record replaces only the same person's same words. Reach alone never proves two rules the same,
so the broker and the root intake both require one proof from the stored words:
the two rules say the same words once spacing and case are ignored
(`same_words`). A rule that repeats another and adds a sentence that only seems
to point back ("This applies to every response we serve") is refused too: no
word list can tell that sentence from a new instruction ("Please send us each
draft"). Such a rule is for the firm to state again, not for SMD to retire.

Name the rule that stays with `--duplicate-of`. It must be installed under the
same property and reach every document the duplicate did: the same document
kinds or more, every set type the duplicate named or none, and no narrower
attorney or reader. When the firm's drafting file stops tasks for the duplicate
(`rules_without_code`, under its id or an id it replaced), the survivor must be
listed there for at least the same set types first. Root reads that file, so
run the command as root. Find both ids in the firm's rule list or with
`rule_record --probe`.

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_retire <duplicate id> --duplicate-of <surviving id> \
  --by scott@smd.services --reason "<why it is a duplicate>"
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_retire <duplicate id> --duplicate-of <surviving id> \
  --by scott@smd.services --reason "<why it is a duplicate>" --confirm --expect <fingerprint>
```

Without `--confirm` it is a dry run: both rules' reach, the match, and the
duplicate's fingerprint, with nothing written. `--confirm` needs `--expect`
naming that fingerprint, so a mistyped id is never retired blind. The broker
checks everything again and queues the retire; the root intake checks it once
more on the vault's own copy and on the drafting file, removes the duplicate,
and the seat's store converges the way it does when a rule is recorded.

The seat's own sweep reads the result back. When it sees the store without the
duplicate and still with the survivor, it writes one `RULE_RETIRED_BY_SMD`
audit row and marks the duplicate's own record replaced, so no later record
finds it as a duplicate. A retire the intake rejected leaves no row. While the
intake's answer is pending, an error or not yet written, the retire stays
waiting until the store shows it. After two hours it is settled with no row and
logged as an error for the hourly triage, and both rules may be retired again.
To see where one stands:

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_retire <duplicate id> --duplicate-of <surviving id> --probe --run <run id>
```

`retired: true` means the store no longer carries the duplicate and still
carries the survivor. A task already running keeps the rules it started with
(each task freezes them when it starts); the next task reads the store without
the duplicate.

Tasks rank the firm's rules by when each was said. When the duplicate is the
newer copy, the survivor takes the duplicate's date and its place in the list
(the dry run says so: `survivor_takes_date: true`), so a different rule the
firm stated between the two copies never outranks what the firm said last. A
rule whose date cannot be read refuses the retire. A retry of a retire already
done writes nothing, so the vault's recovery copy still holds the spec from
before the retire.

Refused, with nothing written: an unknown id, a survivor missing or under
another property, a survivor that reaches fewer documents, two rules that say
different things, a missing or wrong fingerprint, a task stop the survivor would
not keep, a retire naming either rule still waiting (including a second retire
of the same rule), the same id twice, or any caller but root. The audit row
records the two ids, the match, the property, the run, who retired it and the
reason. Write `--reason` as if the firm reads it, because it does: the reason
goes into the firm's audit export. Keep it to SMD's own plain words about why
the two are one rule, and never put the firm's rule text in it. The firm's
activity feed does not show the row: the rule the firm stated stays, so
nothing the firm sees changed.

Code: `operator/core/knowledge_base/rule_retire_verbs.py`,
`operator/core/knowledge_base/rule_retire_match.py`,
`operator/core/knowledge_base/rule_retire.py` and
`operator/hermes-smd-overlay/establish_intake/retire.py`. Tests:
`operator/workspace_broker/tests/test_rule_retire_by_smd.py` (end to end on the
real intake and applier),
`operator/hermes-smd-overlay/tests/test_establish_intake_retire.py`, and
`tests/activity-language.test.ts` (kept off the firm's feed).

## SMD's own working notes for a firm

A working note is SMD's correction for the firm's next request: what a delivered
document missed that the firm has not said as a rule. It is SMD's words, never
the firm's. It ranks below the request, the firm's recorded rules and its
finished examples, and it is never quoted to the firm or called its rule. When
the firm states the point itself, record it as a rule (above) and remove the
note.

The notes live on the firm's seat and nowhere else, as root's own files in
`/opt/data/.smd-root/working-notes/`: `all.txt` for every kind of document and
`<kind>.txt` for one kind (`<kind>.<variant>.txt` for one variant), up to 4000
bytes each. Every `row_tools library` call reads them afresh and lays them
beside the firm's rules as `smd-notes.txt`, so a change reaches the next request
with no merge and no restart. A new firm starts with none.

From the firm's ops workspace, write the note's whole new text to a file (it
replaces the old one), then:

```bash
cd ~/dev/ss-console/operator
export PYTHONPATH=$PWD:$PWD/runners/tasks
runners/tasks/.venv/bin/python -m document_deliverables.support.working_notes --seat-app hermes-<slug> --kind <kind> --text-file ~/note.txt --dry-run
runners/tasks/.venv/bin/python -m document_deliverables.support.working_notes --seat-app hermes-<slug> --kind <kind> --text-file ~/note.txt --confirm <digest>
```

`--all` in place of `--kind` is the note for every kind; `--remove` in place of
`--text-file` takes a note away, with the same dry run and digest. Use the kind's
name as `row_tools library` gives it: a misspelled one is stored and never read,
so read the file name the dry run prints. A digest is good for one seat and is
refused once the note on it has changed. The command prints fingerprints, bytes and lines, never the
note's words, and deletes `~/note.txt` once the note is on the seat.

`SMD NOTES LEFT OUT` in the library's lines says why a note was not read. Too long:
put a shorter one. Could not be read: the seat did not answer that once, and the
next library call asks again. Not root's own: the command refuses it too, since
something other than root put it there; find out what before anything else. A Checker's line
that begins `NOTE DISAGREES` means a note is against the request, a rule or an
example: correct or remove it. That line is kept in the request's record on the
workspace (`~ops/state/monitor/eight/<row>/state.json`) and is sent to nobody: read it there
when reviewing a request.

Code: `operator/document_deliverables/support/working_notes.py`. Tests:
`operator/document_deliverables/support/tests/test_working_notes.py`.
