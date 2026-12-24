# Intake design, addendum: the two 6:13 PM defects

This amends my earlier report (sections 3, 5, 6 and 8). The peer's automatic-mail function is not in the worktree yet, so its name and signature are assumed.

## 1. Automatic mail: one function, called by Intake

- **Row 2 of the table becomes a call, not a rule set.** Intake calls the peer's seat-side function and keeps no header logic of its own. `operator/control/intake/automated.py` comes off my file list.
- **It runs second, for every sender class.** Order: own-mailbox echo, then automatic, then everything else. An automatic message never reaches the sender-class rows, the attach row or the Reasoner read, so it can never become a workspace request or wake a lead.
- **Verdict:** route `none`, class `automated`, closed `not_a_request`. No turn, no reply, no filing.
- **Where the headers come from is the peer's function's problem, and it must be stated.** The Graph delta carries no headers (`msgraph_client.py:231-234`), so `auto_submitted` is always False on this seat today. That is why the out-of-office got through. The function has to fetch headers per message or it will pass everything.
- **Existing copies to fold into that one function:** `inbound_message._auto_submitted` (`inbound_message.py:141`) and its reader `recovered.py:57`.
- **Extra signals I had listed** (`List-Id`, empty `Return-Path`, `multipart/report`, `mailer-daemon` / `postmaster`) are suggestions for the peer's function, not a second copy in Intake.
- **One case that must not be dropped silently:** a bounce of the Operator's own reply. The firm never got its answer. Intake closes it `not_a_request` with the fact `bounce_of: <sent id>`, and the Hourly Watch flags any bounce that names an Operator send.
- **Failure direction:** if the function cannot read headers, Intake treats the email as written by a person and counts the miss.

## 2. A new conversation that belongs to an open record

This is a new row between "conversation has an open record" (row 5) and "answers something the Operator asked" (row 6). It only runs for a rostered, authenticated sender whose email is in a conversation with no open record.

### Step A: code picks candidates

A candidate is a record that is:

- open and not yet replied (`listed`, `with_operator`, `offered`, `with_workspace`, `returned`, `filed`), and
- from the same sender, or from a sender who is on the new email's To or Cc (a colleague re-sending the ask).

Take the three newest. No candidates means no join and no extra cost.

`listed` must be included: with the non-blocking Reasoner, the first email can still be waiting on its own read when the second lists 40 seconds later.

### Step B: code joins alone on a resend

Join without any read when the sender is the same and either:

- the own-words digest is identical after normalising whitespace and case, or
- the subject is identical after stripping reply and forward prefixes, and the attachment names and sizes match.

### Step C: otherwise one bounded read decides

- It is the same read that classifies the email, not a second one. The form becomes `intake/2`: `{"asks": ..., "act": ..., "joins": 0|1|2|3, "relation": "same|adds|different"}`.
- Material added: each candidate's first email (own words and subject), numbered.
- Code accepts a join only when `joins` names a listed candidate and `relation` is `same` or `adds`.

### What a join does

- The email attaches to record R as a later email, exactly as a same-conversation follow-up does. There is one record, one lead and one reply.
- If R is already with the workspace, the lead sees it through the record's mail count before finishing.
- If R has already replied or closed, there is no join. The email opens a new record with `follows`.

### Failure direction: split, but linked

- `unreached`, `over_limit`, `malformed` or `different` opens the email's own record.
- A false join can swallow a distinct request. A false split costs a second reply. Split is the safer miss.
- When candidates existed but no join was made, the new record carries the fact `related: [R…]`. Both leads can then see the sibling, and the second can close `already_answered` through the Coordinator's existing check.

### Three things the Coordinator must provide for this

1. **A record reachable by more than one conversation.** Today the open-record index is on `requests.conversation_id` alone. A joined email's conversation must also resolve to R, or the next email in that second thread opens a new record. A conversation id on `request_emails`, looked up for open records, would do it.
2. **Which thread gets the one reply.** I recommend the latest email from the requester: its recipients are their most recent intent. It is the reply door's decision.
3. **A `related` fact on the record**, served to the lead at `take`.

### Added bench cases

- Two conversations, same sender, same ask: one record, one reply.
- Two conversations, same sender, different asks: two records, each `related` to the other.
- An out-of-office: no record passed to the workspace, no reply.

### Added risks

- **Same person, same matter, two real asks minutes apart** ("draft the brief", then in a new thread "also send me the MRI"). A read of `adds` joins them. The lead must then answer both in one reply, and the second thread gets nothing unless the reply door handles it.
- **An assistant re-sends an attorney's ask from their own address without the attorney on the email.** Not a candidate, so two records. `related` does not catch it either.
- **The candidate window is unmeasured.** I do not know how far apart real duplicates arrive; the only data point is two replies 40 seconds apart. The design uses "while R is open and not replied", capped at three.

## Not verified

- The peer's function: name, signature, and whether it fetches Graph headers itself.
- Whether the 6:13 PM duplicate pair had identical words (Step B) or needed the read (Step C). I did not read the seat.
