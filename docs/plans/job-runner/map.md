# The Operator finishes a firm's request: the map

One page. Approved by the Captain 2026-12-01. Each piece is designed only when the one before it is running. Change this page when it proves wrong; do not write a new plan for the same goal.

## The objective, in the Captain's words

The firm emails a request in its own words and gets the right finished document back, done the firm's way, with nobody at SMD involved. The Operator does everything it can. When it cannot finish, the ops workspace helps, and the job is delivered, automatically. That holds for every kind of job, not only drafting. A feedback loop captures what failed and continuously fixes it.

## The whole, as one loop

1. **The Operator works the request** by two standards: every rule the firm has stated, applied every time, and the firm's own finished documents of that kind.
2. **When it is stuck, the ops workspace helps.** The Operator hands over the specific thing it cannot do; the workspace works that out and hands it back; the Operator finishes and delivers. The Operator stays the one doing the job.
3. **Every miss is captured by code:** where a job stopped, what help it needed, and what the firm corrected afterwards. A revision request counts as a miss.
4. **Every miss is fixed, continuously:** each becomes a test case and a fix, so the same miss cannot happen twice. Over time the Operator does more alone and the workspace is needed less.

Rules, the test set, layout and revisions are not separate projects. They are what flows around the loop.

## The pieces

A piece is the whole loop for one kind of job, end to end. The first piece builds the loop thin; each later piece widens it to another kind.

| #   | Piece                                                                  | Once it exists, a real request can...                                                                                                                                                                     | State        |
| --- | ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| 0   | Known faults cleared                                                   | get a first draft when the firm has a rule on file; name a party by its short name; get a proof of service with no blank; have the right chronology updated; get records sent without a hold              | partly built |
| 0a  | A running job does not hold up a release                               | have a request already being worked still finished when new code goes out, so a fix can be released at any hour                                                                                           | not started  |
| 1   | The loop, thin: first-draft discovery response                         | be answered by the Operator using the firm's rules and finished documents; get help from the workspace when the Operator is stuck; be delivered with nobody at SMD; and leave its miss captured and fixed | in progress  |
| 2   | The loop for revisions                                                 | ask for a change to a delivered document and get that change by the same loop                                                                                                                             | not started  |
| 3   | The loop for propounded sets and exhibits                              | the same, for those kinds                                                                                                                                                                                 | not started  |
| 4   | The loop for chronology and its updates                                | the same                                                                                                                                                                                                  | not started  |
| 5   | The loop for records, demand, case file, litigation, negotiation, note | the same, each kind in order of how often firms ask                                                                                                                                                       | not started  |
| 6   | Kinds of document the Operator cannot produce yet                      | ask for a new kind and have it enter the same loop, most-requested first                                                                                                                                  | not started  |

Today a release waits for a seat's running job to finish and does not kill it, so a job that runs for hours holds every fix back for hours, and while a release waits the seat starts no new job. The loop's last step, fixing every miss continuously, depends on being able to release. Chronology, drafting, records and case file already save their progress and resume after a restart; demand, negotiation and litigation do not yet. Before this piece is built it needs a rehearsed restart in the middle of a chronology, a rule for a job that began on old code and resumes on new code, and a time limit so a stuck job cannot hold releases forever.

## Inside piece 1 (changed 2026-12-01 after its design and critique)

The first design tied applying a rule to shipping code and decided each rule again on every job. The Captain asked for a rule to take effect at once, and the critic found the same fault from the code. Piece 1 is now five steps, each designed only after the one before it has run.

| Step | What it is                                                                                                                                                                                              | State               |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------- |
| 1    | One release: a first draft can read the firm's rules; the two rules promised on 2026-12-01 are applied by code; a set carrying a rule nothing can apply stops before any spend and SMD finishes it      | live 2026-12-02     |
| 2    | Rule intake: a rule is recorded the moment the firm states it and sorted once into a closed class stored with the rule; the stating request takes its own rules; the seventeen waiting rules go through | designed in outline |
| 3    | Word rules ("never say X") are checked by code                                                                                                                                                          | not started         |
| 4    | The ops workspace applies a rule we have no code for to the finished file; code proves no word changed; the Operator files; the miss becomes the fix that writes permanent code                         | not started         |
| 5    | A second check on wording that needs judgment, only after its error is measured on real answers                                                                                                         | not started         |

Step 1 went live on the client seat on 2026-12-02 with the firm's settings switched on. The firm named no measure for the subpart indent, so half an inch was chosen, the only value two of its own finished documents share. A fourth rule recorded with the two promised ones, lead-in phrases for form interrogatory responses, is a word rule and belongs to step 3.

What the automatic hand-off's rehearsals showed, read on 2026-12-02 before step 4 is designed (eight runs on 22 real hand-finished documents and 22 real wrong attempts). It accepted between 7 and 15 of the 22 wrong attempts, so it cannot yet tell a wrong revision from a right one. It takes only documents with headed sections, and 21 of the 22 real documents have none. Of 17 revisions that did not finish in 30 days, 9 were stopped by SMD by hand, which it never takes. Its walls, its proof that no other word changed, and the Operator doing the filing are sound. It stays switched off on the ops machine until it passes a no-cost rehearsal on the kinds it is switched on for. Step 4 starts from the 22 wrong attempts: what tells wrong from right comes first.

What the night of 2026-12-02 settled about rules, read from the seat and the code.

- Every rule the firm had stated is recorded. The count of "seventeen waiting" was wrong: they were open reminders, and recording a rule did not close its reminder. That is fixed and live: a rule seen installed closes its own reminder, one per rule, and a rule that is in the store is never reported as failed.
- The Operator does not yet record a rule by itself. The parts a model would supply (which sentence is the rule, which kind of document it covers) cannot be proven before a real request, and a wrong recording changes every later document. It is designed and its critique is done; it is built behind a switch as the next rule step.
- The next rule step, in this order: store the kind of document set with each rule; let a narrower restatement replace a wider rule (today both stay and the wider one still applies); refuse a rule that cannot stand alone; then the switch that lets the Operator record. Dates the firm reads are shown in the firm's own time, not UTC.
- The seat accepts 50 rules of each type for a firm and refuses the next one. This firm's largest type holds 33. A firm that keeps stating rules reaches the limit, so the step above also needs an answer for it.

What the night settled about releasing while a job runs (piece 0a).

- Built: a release that changes only the job-running code asks a running drafting job or chronology to pause at a safe point, where its paid work is saved; the job resumes after the restart. Nothing is killed, and a document being filed or sent finishes first.
- A job pauses only when the release leaves that kind of job's own code unchanged.
- A release that replaces the whole seat image still waits, because drafting uses a checker and a converter that live in the image. In November about a third of releases changed only the job-running code. Counting the image-side pieces a job uses is the next step on this piece, and it is what lets most releases stop waiting.
- Records and case file jobs do not pause yet: a pause would make them pay again for work they had not saved.

After step 1 one real first draft runs. Its rule read is the first that has ever existed, and steps 2 to 5 are designed from it.

Two calls are the Captain's before steps 2 and 4: recording a rule without a confirmation question, with one line in the attorney's notes; and letting the workspace's helper edit a document file.

## Where each part of the loop stands today

| Part                                 | Today                                                                                                                      |
| ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------- |
| Works by the firm's rules and finals | Rules are recorded; some are applied by no code. The document check measures the paper, not the firm's finished documents. |
| Workspace helps when stuck           | Done by hand. The automatic hand-off is kept and switched off until it passes a rehearsal.                                 |
| Misses captured                      | Partly: the hourly check writes fix reports; the job record a seat posts drops the reason a job stopped.                   |
| Misses fixed continuously            | No. Fix reports pile up; nothing turns a miss into a test case.                                                            |

## Not on this map

New measuring tools or dashboards. Anything for a kind of request no client has made.

## Open question for the Captain, before the test cases are kept

Keeping past requests and the firm's finished documents in the client's ops workspace as standing test cases: whether that is within what the firm was told about how long we keep their material is his call.
