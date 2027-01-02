# The Document Deliverables System

This is what used to be called the job runner. It has six components:
Coordinator, Lead, Worker, Checker, Supervisor and Library.

This is the whole design. If something is not on these pages, it is not built.
No page names a kind of document, a trade, or a client.

A request is one email from a person at the client. Each thing it asks for is a
task of it, with an id and the matter that was named for it. The request comes
from the Operator Agent on the seat, passes through the Coordinator, the Lead,
the Worker and the Checker in that order, and comes back as one reply in the same
conversation, with every document already saved, each on its own task's matter.
A task added once the work is planned sends the request back to the Lead, until
saving begins. Whatever the email asked for that was not made, the reply says so
in the Worker's words, or in the seat's own line for what a ready-made run was to
make, and SMD is told by the seat. The agents read one matter: a
file for a task on another is saved only when a ready-made run made it.

## Where a request comes from, and how it goes back

Two things here are not components of this system.

**The Operator Agent**, on the seat, is part of the Core System. It reads the
client's email and does the smaller tasks itself. Anything that needs work on
the client's files it hands over, whole and unchanged.

**The save and the reply** are plain code (`delivery/`), not an agent. The code
runs in the Coordinator's own process and acts through the seat, so the client
sees one Operator. When the work is done it saves each document once in the
client's system, a later draft as a new version of the file it came from, sends
one reply in the same conversation, and never sends a second.

Between the last save and the reply it lists the matter once more. When a paper
of anyone else's has come in or changed since the Worker last listed it, another
request's saved work included, the Worker reads those papers and puts right what
they make untrue in the reply, once (`delivery/reply.py` `true_now`). The client's system can
list for minutes what a paper was before, so a paper on that list is no news when
all else its row said is the same, it was made before the request was opened and
last changed within seconds of being made, and what the work has of it is what is
there now: the copy that came of `fetch`, whole, or nothing at all. `fetch` writes
each id down before it does anything else (`case-files/asked.txt`), so one that was
asked for and did not come is new. The times say only that the paper was there
before the request and was not saved again since, never that its bytes are the
same: an email can come with other bytes at each download. So a copy is trusted by
its hash alone, and of a paper nobody fetched the work used no contents. The
last-changed time is never held to our clock: some are stamped hours or years
early. A document already
saved stays as it is: when a paper shows it is wrong, the reply says so. An email
that comes during that look is the next request's. A reply somebody sends during
it is the only one: nothing of ours goes, and SMD is told. A look never costs the
client the reply. When the list cannot be had, more than ten papers came, the
Worker's run stops or reaches the cost limit, or its correction is empty, too
long or has a Social Security number in it, the reply goes as it was written, and
`last_look` in the request's record says why. A person who finishes a request
(`document_deliverables/support/hand_finish.py`) has no look: theirs goes as they wrote it.

The reply can carry papers that are already in the matter's file. The Worker
names each one, with its pages, and before the reply is kept the seat says
whether each can go (`delivery/attach.py`). One that cannot goes back to the Worker once,
with the reason. The seat checks them again as it sends, and never sends the
words without the papers.

## 1. Coordinator

Code, not an agent. One record per request. Takes the request from the Operator
Agent, starts the Lead, and passes work from each role to the next in the order
below. Holds the cost limit, which is each request's own; a client's agreed amount
for drafting in a billing cycle (`drafting_cost_limit` in its settings) is kept by
the seat, and is being built. Saves the finished work and sends the reply. If
the request cannot be finished it says so to SMD; it never leaves a request
silent.

It also starts the routines. A routine is a run the seat queues, on a schedule or
for something a person asked for that is done whole by a program the client's
settings name. It has no Lead, Worker or Checker, and no reply from here: the
seat replies if anyone is owed one. It is over when the seat says the run was
delivered or failed. A failed one is not told to SMD from here: the seat has its
ending. Before its program starts, what the Knowledge Base holds for its kind of
work (`work_kind`) is laid in its folder as for a request: the client's rules, and
those and the notes of the one person the seat's own settings have it write to
(`library/<kind>/rules.txt` and `person.txt`). A run to several people or to
nobody named, and a seat too old to say, gives the client's rules alone. What cannot be read is written down
as such and stops nothing. No Checker reads a routine. The litigation list's email
follows them, asked for again on the seat where it is written; its files and the
negotiation watch, made by code alone, do not.

When it ends, and at each look of the Supervisor, the seat is told what each
request's paid runs cost and which step each belonged to; nothing waits for that.

## 2. Lead (lead/lead.md)

Reads the request and the client's file and writes the plan: what is being
asked for, for whom, which Library papers to start from, which of the client's
Standards apply, and what the Worker must gather. Each paper is laid for its own
kind and the person at the client whose paper it is; of one kind in one request, one
person's are made and the others are named as left.

A request that needs papers an earlier open request is still making or changing
waits for that one to end, and is planned from the file as it was left. The Lead
says so (`LEAD: AFTER`); code waits, and only for one that came before.

## 3. Worker (worker/worker.md)

Does the work in the plan: reads the file, starts from the Library paper, and
writes the document. Where the system has a ready-made run for the document, it
starts from that. Some of those runs make the document whole: it is handed back
as the run left it. Before the Checker reads the work, code looks at it as the save
will (`Route.unfit`: a paper with no folder, a file that does not open, a paper the
reply cannot carry, a paragraph plainly dropped from the Library paper it was started from that is
neither in it nor in the note under "Left out"), and it goes back once with the reason. The last of
these never stops the save. The Worker sees the same list first, with `left` (`records_contract/left_out.py`). Fixes what the Checker sends back, and what the save refuses;
a fix the Checker still finds something wrong in is fixed once more, then it is SMD's.

It brings each paper it works on up to every rule laid for it, not only the one asked
about, and the reply says what changed. The person's own changes to the paper stay.
When `fetch` brings a paper we delivered that somebody has changed since, code puts it
beside our own latest copy, kept with the request that saved it, and lists what was changed
(`records_contract/changed_since.py`), so the Worker keeps it. Where it cannot be sure the
change is theirs, nothing is listed.

A detail a rule keeps from the reader of a PDF is hidden with the tool's `redact` and
no other way: the page becomes one picture with the place painted out, as tall as its line.
Once something was hidden in a paper, only that hidden copy can be saved, as a new file, and it
stays hidden in every later run unless it is taken back with a reason, which the Checker is told.
Before work leaves the client for a court or anyone else, it looks at every page, exhibits and
records too, for details about a person that must not reach that reader in full.

## 4. Checker (checker/checker.md)

Asks the same four questions of every piece of work, with proof for every
finding. Sorts findings into wrong and could-be-better. Leaving out something
the reader needs to know or do is wrong. One round.

It writes one line for each rule laid out for the work, for each finished paper: its
id, FOLLOWED, NOT FOLLOWED or DOES NOT APPLY, the paper and where it looked. DOES NOT
APPLY is also for a rule another one wins over, and for one that would change what a
signed, sworn, filed, served or sent paper states when nobody asked for that (the
reply names it if somebody stated it), and where the person's own change departs from one. Code compares the ids laid out
with the ids marked. Ids with fewer lines than papers go back to the Checker once, for
those lines alone; with or without them the reply goes. A stated rule not followed is wrong, a
learned one could be better.

It opens both close-ups of each place hidden in a PDF (as it prints, and what the file holds),
which code lists with its reason: any part of a hidden line still visible is wrong. A place covered
by other means it looks under itself, with the tool's `look`, and it looks at every page of work
that leaves the client for a detail that should have been hidden and was not.

## 5. Supervisor (supervisor/supervisor.md)

Keeps every request moving and tells SMD when one is stuck. It does not judge
the work. It is code with an agent it can ask. Every five minutes the code looks
at each open request and starts a new one's Coordinator. It asks the agent only
when a request has stopped, or once an hour while any is open. The agent
answers restart, tell SMD, or nothing; the code carries that out. A stopped
request is started again once, answer or no answer, unless the agent says to
tell SMD. One that stops a second time goes to SMD.

It watches the routines too, and there code decides alone: a routine that stopped
is started again, and after three starts SMD is told once and the record closed.

While the client has the Operator paused, code decides alone as well: a request
the pause stopped is asked after at every look and goes on when the pause is
over. No agent is started for it, it is never given up on, and SMD is told only
when the seat cannot read whether it is paused. A routine waits by itself.

## 6. Library

The client's own finished examples, which the Worker starts from. It is also
part of the client's Standards (below). Files and settings call it the Document
Library, and today it holds Word documents only.

The papers are kept by kind. The client-wide paper of a kind is the base.
A person's own paper sits on top only where that person has one. A kind is an
entry: a name, a plain description, and its papers. Adding a kind is adding an
entry. The Library keeps itself stocked from the client's system.

## What the system's agents read about how the client wants things

Which kept rules and notes apply is the Knowledge Base's to say, never this
system's: `document_deliverables.tool` asks it one question, the kind of work, the person and the
matter, and lays out the answer (`knowledge_for`,
`operator/workspace_broker/knowledge_for.py`). Any other system asks the same
question and is given the same answer. On a seat from before that verb the same
choice is made here from the seat's files; any other failure is said as unread.

The system's agents read the client's Standards, laid out for the person who signs by `document_deliverables.tool library`:

- **Format:** the client's recorded rules for the document, client-wide first,
  then the person's own (`rules.txt`).
- **Style:** the voice to write in, taken from finished papers and the person's
  own stated preferences (`voice.txt`).
- **Library:** the papers themselves.

SMD's own notes for a kind sit beside them (`smd-notes.txt`). The rules file is
not sorted into Format and Style: a rule about wording is in it too. Every rule
has its id. Rules somebody stated come first. What the Operator learned from
corrections of this person's earlier work comes last, under its own heading, and
the request and every stated rule win over it.

A request adds to them. The Worker hands back each lasting instruction in the
conversation and the rule behind each correction of our work, with the person's
own words. The seat checks the words, reads them a second time, and keeps what
holds up: a stated rule for whom it was stated, a learned one for the person whose
document was corrected. The next work of that kind is laid out with it.
Two things nobody states are noticed too, and are followed only once they show on
a second request: how a person changed a paper we delivered, and something about
how a paper is made that they ask for again. For the first, the Worker names the
lines of the list made at the fetch, and code adds who the Word file says worked
on it, its maker too unless our own copy names the same one: a file that names
anybody but the client's own people, or nobody, teaches nothing. The first ten
things learned on a request are given (`records_contract/changed_since.py`, `workspace_broker/rule_record_stated.py`).

The system's agents also read Relationships for the person who asked: what that
person has told or shown the Operator about how they like to be worked with
(`person.txt`, laid out by `document_deliverables.tool thread` when there is any). The same file
holds the client's rules for how the Operator's emails to everyone there are
written, marked as such: the person's own line wins over one, and no document
follows it, so `rules.txt` never lists it. `person.txt` shapes the reply and the
form of the help. It never gives a fact, and the request, `rules.txt` and the
Library paper win over it. `document_deliverables.tool library` lays the same
about the person a paper is for, when that is somebody else on the client's
roster, in the kind's folder and under their name. A line marked "their own
instruction" (the person stated it, and the seat kept their words for it)
governs what is written to that person: the reply, an update, a paper for them
to read. There it wins over "Tell the reader" and SMD's notes, and the Checker
marks a breach WRONG. What the request asks for, and a fact they have not been
told that changes what they do next, still go in. It says nothing of a paper
written in somebody's name: that is Standards, `rules.txt`, where a rule that
names a matter is laid for requests on that matter alone. The agents judge this
by reading. A seat that keeps no words marks no line. The
notes themselves stay on the seat.

## What is code and what is instructions

Code does five things only: pass work between components, save one copy in the
client's system, send one reply, strip hidden data from a file, stop at the cost
limit. Everything else is the four pages of instructions.

Before it saves, code also asks the system's own two stops: a full Social
Security number in the work or the reply, and what a ready-made run asks of the
work made with it: its measured accuracy, or that its files are handed back
unchanged. What they refuse goes back to the Worker once, then to SMD, and to
SMD at once where the run itself stopped. Work the Worker could not make goes to
SMD at once. What the conversation taught (`rules` in the hand-back) is given to
the seat once the reply has gone, so the reply never waits for it and the verdict
never depends on it. One the seat gave no answer for is asked again once; still none,
and SMD hears of it from the hourly triage.

Code lists and the Checker judges: every paragraph of a Word file left out,
changed or added, beside the ready-made run's file and the client's own copy or,
after a fix, the copy the Checker read (and the client's own too, where that copy was the fetched file itself), with
how many were changed first; what a new document leaves out of its Library paper that the Worker's note still does not
account for; each act the Worker marked done; each paper fetched that has pages with
few words or none and no reading kept; and each total of money the Worker
listed that does not come to its parts or is not found where it is said to be. A check whose last line is not a plain
verdict is asked once more for that line; still none is WRONG. Whether a document is a new paper or a
new version of one is the Worker's word, and the Checker's to judge. The line of
each act that waits for a go-ahead is put under the reply by code.

Whether a rule is followed, gives way to another or must leave a used paper alone is
judged by the Checker; code only reads its marks.

A mistake on a real request is fixed in a page. Code changes only for the five.

## Where the code is

`coordinator/coordinator.py` is the Coordinator and `supervisor.py` the
Supervisor. Notes in the code number them 2 and 6 and say "the eight
components": that is the older count, which also held the Operator and the User
Profile. Each agent's page is in its own folder, and `pages/` holds the links to
them that an agent is told: a shell may open those, not the folders of code.
Every cost limit is in `coordinator/limit`.

In `coordinator/`: `take.py` makes a new request, or a scheduled run, into a record,
and `record.py` keeps it and, as a command, lists where every request stands;
`agents.py` runs one agent, and `asks.py` is what code says to one; `thread.py` lays
out the conversation and counts new mail; `ready_made.py` starts the ready-made runs;
`seat_task.py` carries one queued task of a seat through its program. `finish.py` is
how they reach the client's file, the money and the ready-made runs, and it
readies the work: `matter_file/strip.py` takes hidden data out, `delivery/save.py` saves once and
`delivery/reply.py` replies once or closes a request that needs no reply. What they ask
of the client's system goes through `plumbing/`; `library/reading.py` lays out the
firm's Library and rules, and `library/keeper/` fills it. The agents' one tool is
`tool.py`, and `settings.json` denies them any other way to the seat.
`checker/changes.py` makes the Checker's list, and `worker/worker_cli.py` starts the
agent a measured run asks for. `record.py` here is the old name of the record's
command, which SMD's hourly check still says.

A workspace's `monitor.eight` (ops-machine/workspaces.json) says `standalone`
where new requests are taken; any other word, or none, is off. There is no other
route: off means a new request is not worked on, and SMD is paged once. A request
taken here ends here, even when the switch is turned off meanwhile.

A routine is an entry of the settings' `ready_made` with `routine`, the kind of
run it is for (`coordinator/ready_made.py`). Another scheduled kind is another entry.

A request given to SMD is never ended on the seat: it stays open there, so that
SMD can still save and answer it through the Operator.

One thing is accepted as it is:

- A Worker or a Checker that reads the conversation again moves the mark of what
  has been read. An email that came just before counts as read, though the Lead
  has not seen it. The Worker's page tells it what to do then. This is so of an
  email alone: a task the Lead was not shown always sends the request back.

## What a ready-made run declares

Each is an entry of `eight.ready_made` in `ops-machine/workspaces.json`, read by
`coordinator/ready_made.py`:

- `name`, `describe`: what the Lead reads to choose it. A Word file it makes lies
  in `<name>/<run>/filed/` (`checker/changes.py`).
- `start`: the program, a list of words, run in `operator/` on its own until it
  ends. Exit 0: it did its work.
- `status`, optional: a command that says where it stands. It is asked only when
  nothing is running.
- `accept`, optional: a command that judges what is about to be saved, asked on
  every save and reply, whatever the request is. On its stdin, as JSON: `row` (the
  request as the seat gives it), `result` (the Worker's) and `files` (`path`,
  `name`, `file_id`, `base`; `base` is the client's copy, "" for a new file). Exit
  0: passed, and its last line, if any, is a JSON object the reply's record takes
  as it is. 1: the Worker is to fix what it printed. 3: it is SMD's, for what it
  printed. Anything else, and an exit 1 or 3 with nothing printed, is no judgment:
  it is asked again later, and never passes.
- `share_of_limit`: the part of what is left of the request's cost limit that one
  run is given.
- `work_waits`: true when the work needs what it makes. The next agent is not
  started while it goes on.
- `limit_usd`, `limit_for`, `limit_not_for`, optional: `plumbing/firm.py` `request_limit`.
- `work_kind`: the kind of work (`contracts/work-kinds.yaml`) it does, for the
  report of what a request cost and, for a routine, for the rules it is given.
- `routine`: the kind of scheduled run it is for. The Coordinator alone starts it,
  never an agent, and no request pays for it. Its `status` prints one word, the
  seat's: queued, running, delivered or failed.

Beside them `eight.report` is one command, started when a request ends. In a
command `{python}`, `{repo}`, `{seat_app}`, `{home_root}` and `{row}` are filled
in, and the word `{words}` becomes what the agent gave after `start`. A started
program finds "<row> <run>" in `OPS_SIDE_RUN` and its money in
`worker-runs/<run>.given`, and writes what it spent to `worker-runs/<run>.json` as
`{"total_cost_usd": n}`. One that does not is counted at all it had.

## What makes it this client's

Their Standards, the Library among them, and the client system they keep their
work in. Nothing else.
