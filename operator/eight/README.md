# The eight components

This is the whole design. If something is not on these pages, it is not built.
No page names a kind of document, a trade, or a client.

A request is one email from a person at the client. Each thing it asks for is a
task of it, with an id and the matter that was named for it, or, where none was,
the one the agents set for that task alone. The request passes
through the components in this order and comes back as one reply in the same
conversation, with every document already saved, each on its own task's matter.
A task added once the work is planned sends the request back to the Lead, until
saving begins. Whatever the email asked for that was not made, the reply says so
in the Worker's words, or in the seat's own line for what a ready-made run was to
make, and SMD is told by the seat. Each task is read, made and checked on its own
matter, and what is read of one matter is kept apart from every other's.

## 1. The Operator

Reads the client's email. Answers simple questions itself. Anything that needs
work on the client's files it hands over, whole and unchanged. When the work
comes back it saves each document once in the client's system, a later draft as
a new version of the file it came from, sends one reply in the same
conversation, and never sends a second.

The reply can carry papers that are already in the matter's file. The Worker
names each one, with its pages, and the Operator says before the reply is kept
whether each can go (`attach.py`). One that cannot goes back to the Worker once,
with the reason. The Operator checks them again as it sends, and never sends the
words without the papers.

## 2. Hand-off Coordinator

One record per request. Takes the request from the Operator, starts the Lead,
and passes work from each agent to the next in the order below. Holds the cost
limit. Gives the finished work back to the Operator. If the request cannot be
finished it says so to SMD; it never leaves a request silent.

It also starts the routines. A routine is a run the seat queues, on a schedule or
for something a person asked for that is done whole by a program the client's
settings name. It has no Lead, Worker or Checker, and no reply from here: the
seat replies if anyone is owed one. It is over when the seat says the run was
delivered or failed. A failed one is not told to SMD from here: the seat has its
ending.

## 3. Lead (pages/lead.md)

Reads the request and the client's file and writes the plan: what is being
asked for, for whom, which Document Library papers to start from, which
User Profile applies, and what the Worker must gather.

## 4. Worker (pages/worker.md)

Does the work in the plan: reads the file, starts from the Library paper, and
writes the document. Where the system has a ready-made run for the document, it
starts from that. Some of those runs make the document whole: it is handed back
as the run left it. Fixes what the Checker sends back, once, and what the save
refuses, once.

## 5. Checker (pages/checker.md)

Asks the same four questions of every piece of work, with proof for every
finding. Sorts findings into wrong and could-be-better. One round.

## 6. Supervisor (pages/supervisor.md)

Does not judge documents. Looks at every open request on a timer and makes sure
it is moving. Restarts a step that died, and tells SMD about one it cannot move.

It watches the routines too, and there code decides alone: a routine that stopped
is started again, and after three starts SMD is told once and the record closed.

## 7. Document Library

The client's own papers, by kind. The firm-wide paper of a kind is the base.
A person's own paper sits on top only where that person has one. A kind is an
entry: a name, a plain description, and its papers. Adding a kind is adding an
entry. The Library keeps itself stocked from the client's system.

## 8. User Profile

How the client and each person there want things written. Firm-wide
preferences are the base; a person's own sit on top. A preference is added when
someone states one in a request, and from that person's own writing.

## What is code and what is instructions

Code does five things only: pass work between components, save one copy in the
client's system, send one reply, strip hidden data from a file, stop at the cost
limit. Everything else is the four pages of instructions.

Before it saves, code also asks the system's own two stops: a full Social
Security number in the work or the reply, and what a ready-made run asks of the
work made with it: its measured accuracy, or that its files are handed back
unchanged. What they refuse goes back to the Worker once, then to SMD, and to
SMD at once where the run itself stopped. Work the Worker could not make goes to
SMD at once. A lasting preference the signer stated is handed back with the work and, once the reply
has gone, given to the seat, which keeps it only if it is their own sentence.

A mistake on a real request is fixed in a page. Code changes only for the five.

## Where the code is

`coordinator.py` is component 2 and `supervisor.py` component 6. `finish.py` is
how they reach the client's file, the money and the ready-made runs, and it
readies the work: `strip.py` takes hidden data out, `save.py` saves once and
`reply.py` replies once or closes a request that needs no reply. What they ask
of the client's system goes through `plumbing/`. The agents' one tool is
`tool.py`, and `settings.json` denies them any other way to the seat.
`record.py` keeps the record, and as a command lists where every request stands.

A workspace's `monitor.eight` (ops-machine/workspaces.json) says `standalone`
where new requests are taken; any other word, or none, is off. There is no other
route: off means a new request is not worked on, and SMD is paged once. A request
taken here ends here, even when the switch is turned off meanwhile.

A routine is an entry of the settings' `ready_made` with `routine`, the kind of
run it is for (`plumbing/ready_made.py`). Another scheduled kind is another entry.

A request given to SMD is never ended on the seat: it stays open there, so that
SMD can still save and answer it through the Operator.

Two things are accepted as they are:

- A Worker or a Checker that reads the conversation again moves the mark of what
  has been read. An email that came just before counts as read, though the Lead
  has not seen it. The Worker's page tells it what to do then. This is so of an
  email alone: a task the Lead was not shown always sends the request back.
- A lasting preference stated by someone who is not the signer is recorded under
  the name of the person who made the request.

## What makes it this client's

Their Document Library, their User Profiles, and the connection to the system
they keep their work in. Nothing else.
