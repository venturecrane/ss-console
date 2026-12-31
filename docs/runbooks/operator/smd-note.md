# An SMD note: have the Operator tell a firm colleague something

**Status:** current, checked against the code 2026-12-15.

When SMD did something for a firm colleague (filed a document she asked for,
finished a request by hand) and she needs to hear it, the Operator should tell
her: from the Operator mailbox, as a reply in the thread she started, copying
the firm people on her request. A turn an inbound email opened may answer only
its sender, so SMD cannot simply ask the Operator to write to her, and SMD never
writes to the firm in the Operator's place. An SMD note is how: SMD records the
exact words on the seat, and the broker sends them itself, verbatim, once
(`note_send`, since 2026-12-12: no model turn and no wake).

**Two forms.**

- **A reply** answers a colleague in a thread SHE started in the Operator mailbox
  within the last 14 days. Her email is what keeps the note on the right matter.
  Use it whenever such a thread exists.
- **A new email** (2026-10-16) is for when she has no thread here: she asked
  Scott directly, or nobody asked (the "it is live" letter). It goes to ONE
  administrator the seat authors in the smd-note skill's
  `settings.scheduled_recipients` (A&P: Christa only; the firm's 10-07 rule bars
  mailing an attorney who did not ask). With no request email, every number in
  the words is checked against Smokeball instead. See "The new-email form" below.

## Before: the words

1. Write the note in the Operator's voice, as the Operator would say it to her.
   Plain, short, factual. It is sent word for word, followed by
   "Thanks,". The Operator adds nothing and changes nothing.
2. Check every status or date claim against the documents themselves before it
   goes into the note (a matter's file, the filed document, the calendar), never
   from memory or a summary.
3. Every matter number, date and id in the note must appear in her request email
   (its subject or body) or another message the firm sent in that thread, or in
   a document filed with the note (`--filed`, one
   per local copy of each document filed: a `.docx`, or a `.txt`/`.md`). The
   broker refuses the note otherwise: a number the request never names is the
   note most likely to be about the wrong matter. A filed document vouches only
   once it is recorded as filed for a request in this email's thread (that
   request's delivery carries its sha256), so the live run is refused until
   then; a document filed for another matter or request vouches for nothing. One
   you corrected after it was delivered is recorded first ("A corrected
   document", below). Today's and yesterday's dates are exempt.
4. **The Captain approves the exact printed text** (the dry run's output below),
   and names who approved it for `--approved-by`.
   One kind needs no ask (Captain, 2026-12-14): a plain, sourced statement to the
   attorney about their own request, such as why a point was left out of a filed
   document. It asks nothing, and it goes the same turn the document is filed.
   Anything about the engagement itself still needs his approval.

## Run it, from the firm's ops workspace

From the workspace's checkout of this repo, with the task programs on the path
(as `bin/ops-coordinator-run` sets it). Put the words in a file (`note.txt`) so
line breaks survive. The command reaches the seat itself (`--seat-app`).

```bash
# 1. Find her request email's Graph id.
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --recent --match "<surname or matter number>"

# 2. Dry run, BEFORE anything is filed: who it reaches, who is copied, the exact
#    words, the digest. Writes nothing. Every check on the words runs here.
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> <graph_id> --text-file note.txt \
  --approved-by <who> [--filed <local copy of each document filed> ...] --dry-run

# 3. File (and, for a hand filing, record) the documents. Then, with the
#    Captain's approval of the dry run's output:
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> <graph_id> --text-file note.txt \
  --approved-by <who> [--filed <local copy of each document filed> ...] --confirm <digest>
```

**Dry-run the note before filing.** On 2026-12-02 a 2331-character note was
refused at its 2000-character limit only after its documents were filed. The
dry run checks the words (length, every number and date) and runs
before the filing is recorded: a note in the thread of a task SMD filed by hand
prints `FILING NOT RECORDED YET` instead of refusing, and only the live run
waits for that record. A cited document not recorded as filed in this thread
prints `THE LIVE RUN WOULD BE REFUSED NOW` with the reason.

**A corrected document.** When you save a corrected file over one a request
delivered, record it on that request's delivery before the note cites it. Where
several requests delivered the same file, name the latest one, and run it again for the one in
the thread the note answers when that is another. Make the correction from the file as it was saved, in
`~/workrunner/<row id>/staged/filed/`, never from the Worker's own copy: saving strips hidden data, so the two differ:

```bash
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --corrected <row id of the latest request that delivered the file> \
  --file <Smokeball file id>=<local copy of the corrected file> [--file ... ]
```

One call per request. The seat reads each file back from the matter and refuses,
recording nothing, unless it is there exactly as the local copy is, and unless
that request delivered it. It sends nothing. From then the note may cite the
corrected file (a version replaced since, by a correction or a later request's
delivery, no longer counts), and the next request on the matter starts from it. Running it again changes nothing. Do this for
every correction, whether or not a note follows.

The live run must repeat the dry run's digest, which covers the email, the words,
the copy list and the approver: if any of them changed since the dry run, it is
refused and you dry-run again. The broker then records the note
(`NOTE_TASK_RECORDED`, ids and a digest only, never the words) and sends the
recorded words and "Thanks," itself through the verified reply binding (kind
`note_job`), in the same call (`operator/workspace_broker/note_send.py`). It
prints one of:

- `sent (found in Sent Items)` (exit 0);
- `sent (not found in Sent Items; SMD is paged)`: it went, but the send's own
  Sent Items lookup did not find it (`reply_not_in_sent_items`);
- `already sent by an earlier run` (exit 0): nothing was sent now;
- `a send was attempted and its outcome is not known` (exit 1): never resent;
  check Sent Items;
- `nothing was sent; run it again` (exit 1), or `no answer from the seat`
  (exit 1): run it again with the same words and digest. It never sends twice.

**It refuses** (exit 2, nothing recorded): an email that is not a received
Inbox message, a sender the seat may not answer, an email older than 14 days,
empty words, more than 2000 characters, no approver, an identifier
neither the email nor a filed document carries, a filed document not yet
recorded as filed (live run only), a digest that does not match a fresh dry run
(the filed documents are part of it), and the same words already recorded on
the same email.

## The new-email form

Same words rules as above (the Operator's voice, the Captain approves
the exact printed text), plus a **subject** the Captain approves too. Then:

```bash
# Dry run: To, Subject, each matter with the name Smokeball gives it, the plain
# numbers, any dates or case numbers the words state, the words, the digest.
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --to <admin address> --subject "<subject>" \
  --text-file note.txt --approved-by <who> [--plain-number 140 ...] --dry-run

# Live, with the Captain's approval of that output:
python -m document_deliverables.support.note_by_hand --seat-app hermes-<slug> --to <admin address> --subject "<subject>" \
  --text-file note.txt --approved-by <who> [--plain-number 140 ...] --confirm <digest>
```

- **Every three-to-ten-digit number** in the words is looked up as a Smokeball
  matter number. Read each printed matter name: it is how a mistyped number
  shows. A number that is not a matter (a count, a year, an amount) must be
  passed as `--plain-number`, or the note is refused with that hint. Smokeball
  unreachable refuses ("could not look"); it is never read as "no matter".
- **Dates and case numbers** are listed, not checked: nothing on the seat can
  vouch for them without her email. Check them against the documents yourself
  before the Captain approves.
- The live run looks every matter up again; a matter whose name changed since
  the dry run changes the digest and is refused.
- **It refuses** (exit 2): a recipient who is not an administrator or not
  in the skill's `scheduled_recipients`, no subject or a subject over 200
  characters or on two lines, a number neither found nor
  declared plain, a declared number the words do not carry, and the same
  subject and words already recorded for that person.
- It goes as one new email with no copies; the broker sets To and Subject. The
  endings printed are the same as the reply form's. A send Graph refused cannot
  be proven unsent (there is no thread to search), so it stays `unknown` and is
  never resent: check Sent Items.

## After

1. Confirm it in Sent Items: for a reply, the right thread and copy list; for a
   new email, the recipient and subject; the words verbatim either way. Record a
   `crane_verify` with that observation.
2. Record what was promised or delivered in the obligation register:
   `.claude/bin/register deliver` (or `register add`) for the client, citing the sent
   note by sender, date and subject with a short quote from it. The note stays
   in the mailbox; no copy is saved.

## Known gaps

- Request cards and the participant-fence replay do not list note tasks.
- A note is one message. A conversation is not a note: if she answers, her
  reply is an ordinary inbound turn.

Code: `operator/document_deliverables/support/note_by_hand.py` and `seat_notes.py` (the
seat calls); corrections `operator/runners/tasks/tasks/handover_seat.py`
(`correct`) and `operator/workspace_broker/handover_correct.py`; broker
`operator/workspace_broker/note_send.py`, `note_verbs.py`, `note_ledger.py`, `note_identifiers.py`. A workspace task's one fixed question
to the firm goes the same way (`seat_calls.py` `op_ask`). Tests:
`operator/workspace_broker/tests/test_note_send.py`,
`operator/document_deliverables/support/tests/test_note_by_hand.py`.
