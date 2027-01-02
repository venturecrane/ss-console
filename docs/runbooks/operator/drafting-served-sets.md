# Discovery responses: the served sets, found or named

> **Most of this is past.** The seat's own drafting run was removed on 2026-12-14 and the code only it used on
> 2027-01-01, the form-set switch and its reads included. The Document Deliverables System makes discovery responses now
> (`operator/document_deliverables/README.md`). What follows says how the seat's run found and held served sets; of its
> tools, `python -m tasks.drafting.served` is still in the tree.

When an attorney asks for responses to discovery, the Operator first finds the
served sets itself (on the seat's own drafting run this was the `find` stage, `drafting/served_find.py`,
removed with that run 2026-12-14),
after preflight and before anything large is paid. It writes the same
`served.json` this runbook's command writes, and a `found-report.json` beside
it in the task directory: every candidate in the matter file and why it was
kept or dropped. **SMD's command is the override**: when a `served.json` is
already in the task directory, the finder does nothing.

## What the finder does

- **Finds candidates by code**, from the first two pages of each file: an
  asking-party line (PROPOUNDING, REQUESTING or DEMANDING PARTY) and a
  RESPONDING PARTY line (one reader for both:
  PARTY or PARTIES, with a colon in any case or with none in a caption's
  capitals, the label broken over two lines, the party on the same line or
  the next; a sentence that opens "Responding Party shall" is no line) and a title from the closed list (form, special or
  specially prepared interrogatories; requests or demands for production or
  inspection; requests for admission), or a page that reads as the Judicial
  Council form (`DISC-001` and "Page N of 8"), which is always form
  interrogatories. Byte copies in a second folder count once (the report
  lists the copies). A set our client propounded is not served on us and is
  dropped. A form set our side propounded is dropped before any read too: a
  file SMD wrote, one in a folder that holds a set our client propounded and
  no set served on us, or one in a folder that names our client's side
  ("Plaintiff Propounded") and not the other side or what came in
  ("Received"). A file with no text whose name reads as discovery is only
  listed; a file SMD wrote (named "DRAFT ...", or in an Operator delivery
  folder) is never counted as one.
- **Recognises response papers** by their title ("RESPONSES TO ..."). One of
  ours with a later listed date answers its served set (same kind, set number
  and asking party), and that set is dropped. The other side's responses to
  our discovery are ignored.
- **Reads each served set once** (at most 12 sets, at most 0.50 USD for the
  stage): kind, set number, both parties, the request count and the date
  served. Code checks every value against the paper: the kind against the
  title, each party on the page, the set number on a SET line, the responding
  party our client, the date on the page, and the requests cut from the file
  numbering one unbroken run of the count, 1 to the count or, for a later set
  that continues an earlier set's numbering, on from its first number (Set Two
  numbered 26 to 50 after Set One's 1 to 25) (labelled "REQUEST FOR PRODUCTION NO. 3:" or a bare
  "3." under the section heading; under a heading the title list does not
  know, such as "DOCUMENT PRODUCTION", the one "1." from which every numbered
  line to the end is one unbroken run, so numbered definitions above it are
  never read as requests; blank "RESPONSE:" lines are removed; pleading
  paper's margin line numbers, printed in front of each line, are removed
  from every page before any of this is read). A form
  set carries no request text: its `source` names the file, and its parties
  come from the form's text or the matter record (the report says which). A
  served form's text layer is usually the printed blank form, its fill-ins and
  checks drawn, so the read may return no set number, count or parties. Then
  the count is the free pixel read's checked boxes, the set number is the file
  name's ("Set Two"), or 1 for the matter's only form set when no form response
  or draft is on file (the one draft's number when one is), and our client is
  the answering party when the record names exactly one. The asking party is
  the one the text sets served with it name (a set that shares a served or
  listed date with the form, or whose proof of service lists form
  interrogatories), else the task's caption record, else the read's value
  marked for SMD to confirm. Sets served with it that name different parties,
  or one the caption record does not name, stop `served_ambiguous`, as does
  anything else no source settles. One exception: a form whose checks no read
  can count (the pixel read cannot read them and the read gave no count) is
  held for SMD, marked `smd` with no `request_count`, and the task drafts the
  other sets; the reply lists the form set as being prepared by us, SMD is
  paged `served_owed`, and `found-report.json` gives the reason under
  `held_for_smd`. Only a task with no other set to draft still stops.
- **Narrows to the request**: "responses to the special interrogatories"
  plans only those; otherwise every unanswered set. Only a sentence that asks
  for responses to be drafted narrows; a kind named in passing, or in a
  sentence about numbered requests ("Requests 5 and 8 of the Response to
  Request for Production"), does not.
- **Who drafts**: special interrogatories and requests for production, the
  Operator; form interrogatories, requests for admission and anything else,
  SMD (reported to the attorney as "being prepared by us").

## What the finder settles from the paper itself

Since 2026-12-03 the finder no longer holds a paper where the paper itself
decides the answer (`served_find.py`, item 6):

- a party the read names that is not on the paper: the paper's own
  PROPOUNDING / REQUESTING / RESPONDING line. The RESPONDING line is read
  against the matter record, never split by name grammar (`party_lines.py`):
  each of our clients and each other-side party in the task's caption record is
  found in the line (a middle initial, surname first, ", JR.", a corporate
  suffix; an initial for a given name, never a surname, and only when the
  caption record names the other side), and every word left must be a role
  word (cross-complainant, intervenor, real party in interest) or a
  description ("a minor", "an individual", "inclusive", a guardian ad litem and
  the guardian's name, dba, successor in interest, trustee of, aka, sued as).
  A name inside a longer record party's name is that party's. Our clients only:
  ours. Our client beside anyone else: held, whatever the read says. Only the
  record's other side: not ours. Anything else, or a line ending on "and":
  held for SMD. `served.json`'s own check of an Operator set's responding
  party is the same test. A line broken over two lines is read whole, never
  into the next label line. A set number on no SET line: the one number the paper prints on
  its first pages; a date served it does not print: dropped, the listed date
  stands in. `found-report.json` keeps what the read said under `read_said`;
- a read not in its closed shape: asked once more. A set number or count the
  read leaves empty or gives as a word is not a failed read: the set number is
  the one the paper prints on its first pages (two printed: held), the count is
  the paper's own numbering as below;
- a request count from a read that saw only part of a long paper, or that gave
  none: the paper's own unbroken numbering, when the read counted fewer (never
  more: a read counting more may have seen a page the file lacks), every page
  has text and a "Dated" line or proof of service follows the last request
  with no request after it (`count_from_text` in the report);
- copies before any read: two papers fold into one only when code reads the
  same responding party on both. The other side serves one set word for word
  on each party it sues; a paper whose responding party code cannot read (a
  form prints none) is never a copy, so both are read, and two forms with the
  same checked boxes for one responding party are then one set;
- two papers under one label: the same requests word for word to the same
  responding party are one set (the other is a `copy`). Sets to two different
  responding parties never share a label: co-plaintiffs who are both our
  clients get two drafts, each titled and filed with its responding party; else the one paper with a proof of service, served no
  earlier than the other, is the set and the other is held for review;
- a scanned discovery paper: its pages are transcribed before the read (the
  transcription stage's own pages, never paid twice; at most 60 pages), then
  read like any other. A scan that still reads as nothing stays held.

## When the finder stops

Each is a failed task before any large spend, resumable once SMD writes
`served.json` with the command below. The attorney has the acknowledgment and
hears nothing more. Read `found-report.json` in the task directory first.

| Code                 | What it means                                                                                                                                                                                                                                             | What staff do                                                                                   |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `served_none`        | No served set in the matter file (or every one is answered, none of the kinds asked, or every set's printed RESPONDING line names only parties the caption record puts on the other side; a missing, unclear or unrecorded line stays `served_ambiguous`) | Check the file. Name the sets with `write` and resume, or tell the attorney through an SMD note |
| `served_scan`        | Nothing read as text, and a discovery file in a discovery folder is a scan its transcription did not make readable                                                                                                                                        | Read the scan, name the set with `write` and resume, or draft by hand                           |
| `served_ambiguous`   | Two different sets of one label that no proof of service settles; a value the paper does not settle; an unpaired response                                                                                                                                 | Decide from the papers, name the sets with `write`, resume                                      |
| `served_unnumbered`  | The requests do not number one unbroken run of the count, and the paper's own run does not provably end                                                                                                                                                   | Put the requests in a text file numbered as served, `write`, resume                             |
| `served_many`        | More than 12 served sets, or the stage would pass its 0.50 USD cap                                                                                                                                                                                        | Name the sets with `write`, resume                                                              |
| `served_prior_draft` | An Operator draft of a set still owed is already on the matter                                                                                                                                                                                            | It is a revision: draft the change by hand                                                      |
| `served_amended`     | The request asks for amended, further or supplemental responses (whether or not a served response is on file)                                                                                                                                             | Draft the amended responses by hand                                                             |
| `served_other_set`   | A served set of a kind outside the list                                                                                                                                                                                                                   | Record it as type `other`, drafted by `smd`, with `write`; resume                               |

## A served form interrogatory set

Form sets were SMD's until the one switch, `FORM_SETS_BY_OPERATOR`, was
turned on (2026-11-24). It was deleted with the rest of that code on 2027-01-01. With it on, the finder marked a found form set
`operator`, and the same `find` stage read its checked boxes three ways (two model reads and the
pixel read; that stage's code was deleted on 2027-01-01), writing `form`, `form_revision` and
`checked` into `served.json` and every read into `form-read.json`, one record
per set under `sets`, keyed by the set's index. Every form set is read first.
Then each one whose read stopped `form_incomplete` (its file missing too) or
`form_unconfirmed` is held for SMD when the task still has another set to
draft: marked `smd` in `served.json`, its record in `form-read.json` keeping
its reads and why under `held_for_smd`, and the task drafts the rest; the
reply lists it as being prepared by us. Otherwise the first stop below is a
failed task before the transcription is paid, resumable; the attorney hears
nothing more.

| Code               | What it means                                                                                       | What staff do                                                                        |
| ------------------ | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `form_incomplete`  | The served form lacks one of its eight pages, or its file is not on disk                            | Find the whole form and resume, or draft the set by hand                             |
| `form_unconfirmed` | The reads disagree, an addition is attached, the revision is not carried, or the count does not fit | Read `form-read.json`, confirm the boxes with the form keys and `write`, then resume |
| `policy_missing`   | The firm authored no form-response policy, or its shell lacks the body slot                         | Author `form_responses` in `drafting-firm.yaml`, then resume                         |
| `rule_unplaced`    | A frozen wording rule the policy neither applies to form sets nor excludes                          | Place it in `form_responses.rules`, then resume                                      |

One more stop runs for every response task, beside these: `rule_uncoded`. The
firm file's optional `rules_without_code` list names recorded rules no code
applies yet, each with the set types it rides on
(`[{rule_id, set_types: [...]}]`). When a set the task would draft is of a
listed type and the listed rule is frozen for this task, the whole task fails
before anything is paid, the firm hears nothing more, and `smd-needs.json`
carries the frozen rules: draft the request by hand. A listed rule the task did
not freeze stops nothing. Remove a rule's entry once code applies it, or mark
it `coded_by: exhibits_build` when the exhibit build applies it: the entry
must list `set_types: [requests_for_production]` and nothing else, then stops
nothing while `response_scope.exhibits.build: true`, and stops tasks again if
that switch is turned off.

## The exhibit PDFs (`response_scope.exhibits.build: true`)

With the switch on, a task that drafts responses to requests for production
also builds the exhibit PDFs and files them beside the responses, role
`exhibit` in the upload manifest, each read back like the responses. Before
anything is paid the task reads every page placed in an exhibit at $0 and
prices one picture read for each page with no text and one whose-page look
for each page code cannot tie to anyone (`exhibits-price.json`, and an
`exhibits` line in `response-estimate.json`). A blank scanned page is found
from its ink at $0. After the picture reads, the looks they add are priced
and checked against the cap before any look is paid. After transcription,
before any response is drafted, it makes those readings,
decides every page by code and builds and checks each exhibit
(`exhibits-built.json`, the PDFs under `data/exhibits/`). The price is checked
against the cap before the readings start; while they run, the task's own spend
cap is the only guard. The firm's reply names the files filed and nothing more
about the exhibits: what was left out, kept for review or found to be another
person's is in `exhibits-built.json` for SMD.

A task that builds exhibits runs under the firm's exhibit task cap,
`response_scope.exhibits.job_cap_usd` (a number of USD, at least
`budget.per_job_cap_usd` and at most `budget.monthly_budget_usd`), in place of `budget.per_job_cap_usd`. It is the
whole task's cap: the responses' own spend counts inside it, it is never added
on top. It applies only once the exhibits are priced in at scope; the task
records it in `exhibits-price.json` (`job_cap_usd`) and every later process of
the task reads it back, so a restart or a release pause keeps it. A task with no
exhibits to build, or whose exhibits were held at the price, keeps the
ordinary cap. Exhibits held later, during the readings, keep the exhibit cap
for the rest of the task: what the readings spent is inside it, so the
responses may then run past the ordinary cap; a cap SMD set for the task (`cap_cents`) is never raised by it.
Absent, every task runs under `budget.per_job_cap_usd`.

Every page is kept unless a narrow rule leaves it out. Code leaves a page out
when its own words or bytes say it is not a record: a fax cover title, an
e-signature or authorization title, a page that says it is intentionally
blank, a word-index heading, a recorded statement (a document whose typed
question-and-answer pages are most of its pages; a scanned page in it keeps
its own kind unless its read text is question and answer), a whole second copy of a
file. Letters, the firm's own paper, request letters, settlement statements,
liens, bills and invoices billed to the firm (a lien provider bills the firm
for the client's care) and question-and-answer pages inside a record are kept
and named for the attorney's review, never left out. Every page code would
keep whose person code has not settled, whatever kind it was given, goes to a
whose-page look; another person's page is left out and named.

A records vendor's own paper (its order sheet, its word-index pages) is left
out only by the firm's page rules, `response_scope.exhibits.pages`, because
the vendor's wording is not carried in code. The list is empty by default and
each rule has one closed shape (`tasks/drafting/exhibit_firm_pages.py`):
`{class, lines, phrase}`, `{class, lines, title_line}`,
`{class, lines, labels_all: [...]}` or `{class, lines, line_pattern, count}`,
with `class` one of `cover`, `authorization`, `vendor_index`, `blank`,
`vendor_invoice` (a records vendor's own invoice, named by the vendor's
printed name and the word invoice). Copy the wording from the vendor's printed page; never put a line
in a rule that names a person or a matter. A rule outside these shapes is a
config error that stops every drafting task for the firm: run the
provisioning validator, `python -m tasks.drafting.firm <drafting inputs dir>`,
and see it print OK before uploading the firm file. Pages a firm rule leaves out count
toward the hold below, so a rule that matches too widely (a vendor name printed
on every page it delivers) holds the set for SMD instead of emptying a client
document.

Turn it on, and take it off, in this order:

1. Author the firm's new settings (`build`, `pages`, `coded_by`, `job_cap_usd`) only after
   the seat reports the release that contains this code.
2. Before any revert of the code, take those settings off first.

Why: older code refuses keys it does not know, so every drafting task would
fail as a config error.

When the exhibits cannot be completed (no exhibit price because the task was
scoped before the switch was on, over the cap before spend or before the
looks, a placed file
not pulled or that does not open, a page read or look that did not come back,
an exhibit losing more than half of the pages of the client's documents in it
to readings, a matter with more than one client, a file over the upload size,
the check failing) the task still files the responses, with no exhibits and no Index of
Exhibits, and ends delivered with `exhibit_hold: <why>`. The firm is told
nothing of the exhibits; work health lists it for SMD.
The plan and page map are kept as `exhibits.held.json` and
`exhibit_pages.held.json`. Finish the exhibits by hand from them, or rerun
`python -m tasks.drafting.exhibits <data dir> --firm <drafting-firm.yaml>` on
the saved data directory to see the code's decisions.

An exhibit is delivered or never cited. A response that names an exhibit with
no document in it (every page of its documents left out, or a letter the
firm's table does not have) is an audit finding the repairs must clear, else
the set holds (`audit_unrepaired`). One that still reaches the gate stops the
task before anything is filed (`exhibit_missing`). Fix the response by hand and
file it with the built exhibits.

Any reply to a delivery that filed exhibits is held for SMD
(`prior_exhibits_by_smd`, an owed item; the firm hears nothing until it is done)
(the seat's exhibit change step, `drafting/exhibit_change.py`, went with the seat's drafting run, 2026-12-14): make the change
to the responses, the exhibits and the Index by hand. On a seat whose firm's
workspace takes the class's revisions (the seat closes
`document-drafter.revise_<class>` with `taken_by: workrunner`,
`workspace_broker/work_kind_takers.py`), the reply is instead queued as a revision
for the workspace, with the filed exhibits and the Index beside the sets by
file id and role (`revise.files`); so is a reply on more filed sets than the
old runner revises at once (`prior_several_drafts` elsewhere).

A change asked in a NEW email (not a reply in a delivery's thread) revises the
one request whose filed documents the email names: the kind of set and its
number ("form interrogatories, set two", "2nd set"), read from the part of the
email before what the change rests on ("based on the amended RFA responses").
When the matter's deliveries came in several requests and the email names
none, or several alike, it is held for SMD (`prior_which_delivery`, an owed
item; the firm hears nothing until it is done). It is never drafted afresh:
make the change to the filed document by hand, or ask the attorney to reply
in that delivery's thread, which revises it in place.

A change that names kinds of paper ("correct all RFP, RFA and SROG", or "all
the discovery") reaches every filed paper of those kinds on the matter, each by
its file id, whichever request filed it and in whichever thread, SMD's hand
deliveries included. They are added to the thread's own documents; a change
that names no kind revises the thread's delivery as before.

A delivered form set's answers are kept in the kind's store,
`<run dir>/drafting-form-answers/<task_id>.json`, so a change request revises
them. A delivered response task's served sets (the requests as served) and what
each was filed as are kept in the same record, so a change request in the
thread revises every filed response, each pinned to the request numbers served.
They are text from the matter file. Remove a task's or a
matter's with `python -m tasks.drafting.forms.saved purge --job <id>` or
`--matter <id>`.

## SMD names the sets by hand

Until the finder ran, the Operator drafted only the sets SMD named. The command
below is still how SMD names or corrects them.

The page says what to do next. The task directory holds `smd-needs.json`: why
the task stopped, the shape of the file to write, and the firm's wording rules
frozen for this task, so a set SMD drafts by hand follows the same rules.

**What SMD decides for each served set.**

- Its kind, from a closed list: `special_interrogatories`,
  `requests_for_production`, `form_interrogatories`, `requests_for_admission`.
  A kind outside the list is recorded as `other` with its `label` (the kind as
  the papers name it, for example "Demands for Inspection of Land"), drafted by
  `smd`, so the attorney's reply still names it.
- Its set number, the party that served it, our client as the set names it
  (it must be one of our client's names in the task's record), and how many
  requests it carries.
- The requests, word for word, in a text file beside the served-sets file.
  Each request starts its own line with its label and number ("SPECIAL
  INTERROGATORY NO. 3:"); the numbers must run 1 to the count, in order. A set
  that continues an earlier set's numbering (Set Two numbered 26 to 50) runs
  from its first number instead; add `"first_number": 26` to name it (without
  it, the run's own first number is taken).
- Who drafts it: `operator` or `smd`. A form interrogatory set is `smd` for
  now. At least one set must be `operator`.

## Run it, as root on the seat

The command needs no environment from the shell: like `deliver_by_smd`, it
reads the broker socket and the run dir from the running task daemon's
environment, by name only. Copy the file and the request text files onto the
seat first (`/tmp/served/`).

```bash
J='env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.served'
# 1. A file in the right shape, to fill in.
fly ssh console -a hermes-<slug> --pty=false -C "$J template <task_id>"
# 2. Fill it in; put each set's requests in a file beside it (request_text_path).
#    Check every count and party against the served papers themselves.
# 3. Validate and write it into the task. It prints each set, its count and who drafts it.
fly ssh console -a hermes-<slug> --pty=false -C "$J write <task_id> --from /tmp/served/served.json"
# 4. Resume the task.
fly ssh console -a hermes-<slug> --pty=false -C "$J resume <task_id> --why 'named the served sets'"
# Any time: what the task holds and why it stopped.
fly ssh console -a hermes-<slug> --pty=false -C "$J show <task_id>"
```

`write`, `replan` and `resume` refuse a task that is not a discovery response
task, or one that is running or delivered. `write` refuses a file outside the
shape and says why; nothing is written then. It writes the requests into the
task's own file, so the text files can be deleted afterwards.

**A file that was wrong.** Once a task has planned from a file, that plan
stands. While no document has been composed, replace it:

```bash
fly ssh console -a hermes-<slug> --pty=false -C "$J replan <task_id> --from /tmp/served/served.json --by <who> --why '<what was wrong>'"
fly ssh console -a hermes-<slug> --pty=false -C "$J resume <task_id> --why '<what was wrong>'"
```

It records who and why in the task's `data/served-replans.jsonl`. After a
document has been composed it refuses; draft the change by hand.

## What happens next

The task drafts one document per `operator` set, each with that set's requests
word for word, and checks in code before anything is filed that each document
restates every request as served, answers each once, numbered as served (1 to
the set's count, or 26 to 50 for a set continuing an earlier one), in order. A document that does not is held for SMD (`review_held`).
The firm's reply lists every served set: the ones filed, by document name, and
the others as "being prepared by us". SMD is paged `served_owed` for those, and
the hourly work-health triage lists each until it is filed and the attorney is
told: record it with `deliver_by_smd --set`, send him the line it prints as an
SMD note, then mark it with `--told` (`operator/drafting-deliver-by-smd.md`).

## The other stops before spend

- `served_other_set`: a kind outside the list was in the file. Record it as
  type `other` with its `label`, drafted by `smd`, with `write`, and resume.
- `served_invalid`: the file was outside the shape. Fix it with `write` and
  resume, or draft everything by hand.

A propounded set (discovery to the other side) has no stop before spend: it
plans after its transcription and caption, as it always has. "To the defense"
means every defendant on the court's caption; when our client is a defendant
there, the task ends `party_unknown` for SMD (name the parties in `parties.json`
in the task directory and resume, or draft by hand). A request naming no kind
of set drafts the firm's default sets when the firm authored them
(`discovery_defaults`). Else, when it asks to propound new discovery in so
many words ("sets of discovery", "discovery requests", "prepare discovery to
the district"), it drafts the standard package (special interrogatories,
requests for admission, requests for production) to each party it names, or,
when the asking clause says "also" or "as well", the kinds the same
requester's newest set task on the matter in the last 30 days planned. The
attorney notes say which in one line (`set_package.py`). A request that speaks
of a redo, a revision, responses, answers, a supplement, an amendment, "a
set", a deposition, a subpoena or an inspection is never a package, and any
other request naming no kind drafts the one set it describes, as before. A
short reference to a party ("to the middle school", "upon the district")
names the caption party whose last words it is, only where the phrase ends
there and exactly one party ends so (`party_tail.py`); "the district
attorney" or "the school district's counsel" names no one, and two or none
end `party_unknown` for SMD. A `request_incomplete` hold is SMD's: the
attorney is never sent its question.
