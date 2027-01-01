# Reply shapes: medical-chronology-maintainer

The replies this skill may send. All are plain email, no em dashes, no
timing, no task id, and no figure other than the page count the UPDATE offer
line names.

## DELIVER mode: delivered only

The firm hears from the Operator about a chronology ONLY when it is
delivered (the Captain, 2026-10-24). A stopped chronology, held or failed,
sends the firm nothing: no reply, no question, no word that it stopped. SMD
was paged when it stopped and finishes it, and the next message the firm gets
is the delivery. The broker refuses a held chronology its reply.

- **A record that names someone other than the client** never stops a
  chronology and is never asked about: it is left out by rule, and the
  delivered package's Records Reviewed section names the file, saying it
  names a person other than the client, so it was left out of this
  chronology. Never the other person's name, never a date of birth.

## REQUEST mode, when it cannot start

Statements only: what was found, what could not be told, that nothing has
started, and what it needs to start. The firm is asked nothing.

- **No matter named.** "I couldn't tell which matter this chronology is for, so
  it has not started. It needs the matter number to start."
- **Two or more matters fit.** The candidates as prose (number, client,
  status), then "I couldn't tell which of these it is for, so the chronology has
  not started. It needs the matter number to start."
- **No client name on the matter.** "The matter's contacts don't give the
  client's full name, so the chronology has not started. It needs the client's
  first and last name to start."
- **No incident date.** "I found no incident date in <the fields and documents
  read>, so the chronology has not started. It needs the date of the incident to
  start."

## Every reply: what has not started first, then the detail

One reply per request. When something has not started because it needs a fact
from the requester, that statement is the first paragraph and everything else
follows it. Any other reply leads with what was done.

## UPDATE mode, the request reply

- **Who it is for** comes from the delivered chronology when its entry says
  `dob_on_record: true`: then no question about a date of birth and no
  mention of one. Otherwise the RUN's date-of-birth confirmation applies
  as written.
- **The records the requester named** are submitted on the same turn. The
  reply says what was submitted and what was left out and why.
- **Other records the chronology does not cover**, one line after the
  detail, never a question that holds the named records: "Also not yet in
  the chronology: <file name>, <N> pages. They can go in a second update
  if you want them."
- **Records that were on the matter when the chronology was filed:**
  "These files aren't listed among the records the chronology reviewed, so
  the update will check them against it." Never "missed", never "left out".
  Add "There's no charge to your allowance for this." only when the new
  task's `smd_page_credit_pages` is above 0; otherwise no billing sentence.

## ANSWER mode, the requester writes again on a chronology not yet delivered

The task does not move on this turn (no email talks a seat past a hold); the
seat has already paged SMD with the sender's own words. A stopped chronology
is never explained. The reply is one of these, once, and nothing else.

- **An answer about a record** (only where the thread was asked, before
  2026-10-24, whose a record was: no, leave it out; yes, keep it in):
  "Understood. It stays out of the chronology for matter <number>, as you
  say. Nothing else is needed from you; the next message you get about this
  chronology will be the filed one." ("goes into" for yes or keep it; any
  other decision repeated in the sender's own words.)
- **Anything else** (a chase, a question; submitted, running or held): "The
  chronology for matter <number> is under way. Nothing is needed from you;
  the next message you get about it will be the filed one." A delivered
  chronology makes the ask an UPDATE.

Never in an ANSWER reply: what the Operator can or cannot do, or from where;
that the chronology stopped, or why; a mailbox, a tag, an id, a step, a hold,
a release, a task, a setting, a gate or an allowance; who has access or who
must act next; an ask to open, find or read anything in the matter; a time;
SMD as a route.

## Never, about a stopped chronology

- A message to the firm saying it stopped, why, or what is happening to it.
- A question to the firm about whose a record is.
- A request to resubmit, repeat, narrow, split or change the request.
- SMD offered as a route, or the firm told to take it to SMD.
- A gate, a check, a stage, a setting, a code, a limit, a cap, a cost, a
  dollar figure, or anything quoted from the task's reason.
- A promise of a time.
