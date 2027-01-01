# Reply shapes: litigation-status

Each message the skill may send, and the ones it never sends. All are plain
email, no em dashes, no timing, no figure, no task id, and **no matter fact**:
no matter number, no client or party name, no court date, no flag's content.
The counts and the workbook's file name are the whole of the facts. The list of
cases a staff reassignment would move is written and sent by code, never here.

## REQUEST mode (a reply in the requester's thread)

- **Accepted.** "Received. A fresh litigation status list is being prepared;
  I'll reply in this thread when it's filed."
- **Accepted, the deadlines report.** "Received. The deadlines report and the
  statute report are being prepared; I'll reply in this thread when they're
  filed." Only the reports the email named.
- **Accepted, a request to move cases.** "Received. I'm making the list of what
  would move from Pat Doe and Sam to Dana Roe. It comes to this thread with one
  question, and nothing moves until you say yes." The names as the email gives
  them.
- **A yes to that list.** "The move is underway, for the cases on that list
  alone; I'll reply in this thread when it's done."
- **An answer that changes the list.** "I'm making a new list with that change.
  Nothing has moved."
- **Passed on, `say` is `none`.** Nothing is sent: the answer reaches the
  requester in one reply, with the finished list.
- **Refused by the broker.** The broker's sentence in plain words, then
  "Nothing was queued." Example: "A list for the same cases is already being
  prepared, so nothing new was queued."
- **Not a Named Administrator.** A sentence naming the reservation and who at
  the firm can ask. Nothing is submitted.
- **Attorney or paralegal unclear.** One question: whose cases or files the
  email means.
- **A name the broker cannot place.** Its sentence, which names the firm's
  list: '"Pat" is not a paralegal on the firm's list (the list: ...)'.
- **Asked to schedule it.** The weekday list is switched on by the firm
  through SMD; the one list asked for now is queued as usual.

## DELIVER mode

- **delivered, requested.** A reply in the requester's thread: "The litigation
  status list is filed in the firm's Operator Library, folder Litigation
  Status, as <file name>, with the same list one sheet per case beside it, as
  <per-case file name>, and a printable PDF of every case's court dates, each
  with its source, as <print-out file name>. It covers 64 matters; 7 were re-read because their
  files changed since the last list, and it carries 3 new flags for review.
  Nothing has been sent to anyone outside the firm."
- **delivered, the deadlines report.** A reply in the requester's thread:
  "The deadlines report and the statute report are filed in the firm's
  Operator Library, folder Deadlines, as Litigation deadlines 10-15-26
  (Operator 0000AA).xlsx and Statute report 10-15-26 (Operator 0000AA).xlsx.
  They cover 601 Open and Pending matters, 176 of them in litigation: 42 dates
  in the next 14 days and 55 in the last 14, 88 open tasks due or overdue (74
  overdue), and 37 cases with a statute date ahead and no filing recorded. A
  case can hold filed papers that were never entered as filed, so the statute
  report shows each case's court-named documents to check first. Nothing has
  been sent to anyone outside the firm." Only the counts the wake carries,
  each left out at zero.
- **delivered, a staff reassignment.** A reply in the requester's thread:
  "Done. 41 cases moved from Pat Doe and Sam Roe to Dana Roe, with 109 of their
  open tasks and 212 upcoming calendar events. 2 cases on the list had changed
  since it was made and were left alone. 9 upcoming calendar events not on these
  cases were left as they were. Nothing has been sent to anyone outside the
  firm." Each part only when its line applies.
- **delivered, scheduled.** `reply_bind` with the task id answers mode
  `new_message` with the recipient and the subject set by the broker; one
  `create_draft` to that person with the same counts-only body. The subject
  is the broker's, never written by the skill.
- **failed, held or waiting.** NO message. One `litigation_task_status` call
  (for a failed task it raises SMD's shortfall alert) and the turn ends. The firm hears
  nothing about our own machinery.
- **bind refused.** Nothing to anyone, by any tool. The refusal sentence goes
  in the turn's own output only.

## Never

- A list of cases, a matter number, a client's name or a date in the body.
- A request to resubmit, repeat, narrow, split or change the request; SMD
  offered as a route; a gate, a code, a stage or anything from the record's
  reason; a time.
- A second message, a follow-up, a task or a memo.
- A message to anyone but the person the broker binds.
- Any send tool other than `create_draft` after a bind.
