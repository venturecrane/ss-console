# A firm rule the client asked for in writing: SMD records it

When an attorney writes a standing rule in an email to the Operator ("This
should be a firm rule") and the Operator did not record it (it refused on reach,
or the rule was handed to SMD as `rule_needs_person` in the owed list), SMD
records it from the seat. The attorney is not asked to confirm it again: his own
email is the confirmation. The rule goes in through the same path a confirmed
"yes" takes, and nobody is written to about it. He judges the next document.

**The rule is his words.** The text you record must appear verbatim in the email
(spacing, case and curly quotes do not matter), and must say at least 20
characters beyond "this should be a firm rule". You may drop that closing line
and anything around the rule; you may not reword it.

**What the broker checks, against the mailbox itself:** the sender is on the
seat's roster (`scope.inbound_allow_from`); the email is a received message in
the Operator's Inbox from that sender, and not a forward (an `FW:` or `Fwd:`
subject is refused); the audit log recorded it arriving; and the rule's text is
in what he wrote: the part of the email that is his, cut at the first line
where someone else's words begin (a `---- Forwarded` line, `From:`, `On ...
wrote:`, `Original Message`, an underscore rule, or a `>` quote line), with any
quoted block dropped. So a rule he turned down in a reply quoting the
Operator's read-back is refused. Any miss is a refusal and nothing is written.

**Find the email's Graph id** (the request index lists the seat's recent mail):

```bash
/opt/jobs/.venv/bin/python -m jobs.note_by_smd --recent --match "<surname or subject word>"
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
kinds, comma separated; `--attorney "<name>"` limits the rule to his documents.

The seat sorts every rule into its kind, how a job applies it, from his words,
and a rule is `none` unless code finds what applies it. A rule asking a job to
make, attach, include, add, enclose, prepare, append, serve, insert or carry
something (a privilege log, an index, a chart, a cover letter, a proof of
service) is `none`, or `exhibits` when that thing is only exhibits, whatever
else it says. A thing merely named ("the signature block should read...") asks
for nothing. `layout` is a `format` rule the layout compiler reads whole;
`word_search` one quoting a passage to strike, replace or never use; `written`
anything else. `--kind` is optional: it may choose `judgment` (a call weighed
case by case) over `written`, or say `none`, and is never stored where his words
do not bear it. The dry run prints the kind it will store and one line saying
what that does. A discovery-response job planning a set a `none` rule covers
stops before any spend, as does one an `exhibits` rule covers, except requests
for production while the firm's exhibit build is on; nothing else stops, and
memos, briefs and demands never stop on a rule's kind. A `coded_by:
exhibits_build` entry never lifts a rule stored as `none`.

Nobody keeps the list of rules waiting on code. Once a rule stored as `none` or
`exhibits` installs, the seat lists it for SMD (`rule_uncoded`, in the hourly
work-health email) once, its line saying where a job stops for it. To let such a
job draft after code can apply the rule, add an entry to the firm file's
`rules_without_code` with `kind:` (for example `kind: written`) on the set types
it lists, then close the item in
`work-health-closed.yaml`.
The dry run prints the rule, the subject, the email it cites and a digest, and
writes nothing. The live run must repeat that digest. It prints the new rule's
id and its install run. One rule per run: five rules are five dry runs and five
records.

**Then probe it** (a minute or two after, once the intake has run):

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.rule_record --probe <rule id>
```

`installed_at` set and `in_wording_store: true` mean the drafting lanes read it
from the next document. `install_failed` names a failed install; it is also
recorded as owed to SMD, so the hourly triage lists it.

**Once only.** The same words for that attorney under the same subject (document
kinds in any order), already installed, answer with the existing rule and write
nothing. The same words committed and not yet installed, or whose install
failed, are refused naming the run: probe it, or fix the failure. The same
words under a different subject are refused: decide which is right first. An
open, unconfirmed proposal of the same words under the same subject is the row
that gets committed; one under another subject, or waiting on an administrator,
is refused untouched, and you end it with `workspace_broker.rule_close` first.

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

Code: `operator/workspace_broker/rule_record_verbs.py` (the two verbs) and
`operator/workspace_broker/rule_record.py` (the command). Tests:
`operator/workspace_broker/tests/test_rule_record_by_smd.py` and
`tests/activity-language.test.ts`.

## A rule stored twice: SMD retires the duplicate

When the store holds the same rule twice, SMD takes the duplicate out.
`rule_close` cannot (it refuses a committed rule), and a new record replaces
only the same person's same words. Reach alone never proves two rules the same,
so the broker and the root intake both require one proof from the stored words:
the two rules say the same words once spacing and case are ignored
(`same_words`). A rule that repeats another and adds a sentence that only seems
to point back ("This applies to every response we serve") is refused too: no
word list can tell that sentence from a new instruction ("Please send us each
draft"). Such a rule is for the firm to state again, not for SMD to retire.

Name the rule that stays with `--duplicate-of`. It must be installed under the
same property and reach every document the duplicate did: the same document
kinds or more, every set type the duplicate named or none, and no narrower
attorney or reader. When the firm's drafting file stops jobs for the duplicate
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
carries the survivor. A job already running keeps the rules it started with
(each job freezes them when it starts); the next job reads the store without
the duplicate.

Jobs rank the firm's rules by when each was said. When the duplicate is the
newer copy, the survivor takes the duplicate's date and its place in the list
(the dry run says so: `survivor_takes_date: true`), so a different rule the
firm stated between the two copies never outranks what the firm said last. A
rule whose date cannot be read refuses the retire. A retry of a retire already
done writes nothing, so the vault's recovery copy still holds the spec from
before the retire.

Refused, with nothing written: an unknown id, a survivor missing or under
another property, a survivor that reaches fewer documents, two rules that say
different things, a missing or wrong fingerprint, a job stop the survivor would
not keep, a retire naming either rule still waiting (including a second retire
of the same rule), the same id twice, or any caller but root. The audit row
records the two ids, the match, the property, the run, who retired it and the
reason. Write `--reason` as if the firm reads it, because it does: the reason
goes into the firm's audit export. Keep it to SMD's own plain words about why
the two are one rule, and never put the firm's rule text in it. The firm's
activity feed does not show the row: the rule the firm stated stays, so
nothing the firm sees changed.

Code: `operator/workspace_broker/rule_retire_verbs.py`,
`operator/workspace_broker/rule_retire_match.py`,
`operator/workspace_broker/rule_retire.py` and
`operator/hermes-smd-overlay/establish_intake/retire.py`. Tests:
`operator/workspace_broker/tests/test_rule_retire_by_smd.py` (end to end on the
real intake and applier),
`operator/hermes-smd-overlay/tests/test_establish_intake_retire.py`, and
`tests/activity-language.test.ts` (kept off the firm's feed).
