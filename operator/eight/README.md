# The eight components

This is the whole design. If something is not on these pages, it is not built.
No page names a kind of document, a trade, or a client.

A request is one thing a person at the client asked for by email. It passes
through the components in this order and comes back as a reply in the same
conversation, with any document already saved in the client's system.

## 1. The Operator

Reads the client's email. Answers simple questions itself. Anything that needs
work on the client's files it hands over, whole and unchanged. When the work
comes back it saves each document once in the client's system, sends one reply
in the same conversation, and never sends a second.

## 2. Hand-off Coordinator

One record per request. Takes the request from the Operator, starts the Lead,
and passes work from each agent to the next in the order below. Holds the cost
limit. Gives the finished work back to the Operator. If the request cannot be
finished it says so to SMD; it never leaves a request silent.

## 3. Lead (pages/lead.md)

Reads the request and the client's file and writes the plan: what is being
asked for, for whom, which Document Library papers to start from, which
User Profile applies, and what the Worker must gather.

## 4. Worker (pages/worker.md)

Does the work in the plan: reads the file, starts from the Library paper, and
writes the document. Where the system has a ready-made run for the document, it
starts from that. Fixes what the Checker sends back, once, and what the save
refuses, once.

## 5. Checker (pages/checker.md)

Asks the same four questions of every piece of work, with proof for every
finding. Sorts findings into wrong and could-be-better. One round.

## 6. Supervisor (pages/supervisor.md)

Does not judge documents. Looks at every open request on a timer and makes sure
it is moving. Restarts a step that died, and tells SMD about one it cannot move.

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
Security number in the work or the reply, and the measured accuracy a
ready-made run is held to. What they refuse goes back to the Worker once, then
to SMD. Work the Worker could not make goes to SMD at once. A lasting
preference the signer stated is handed back with the work and, once the reply
has gone, given to the seat, which keeps it only if it is their own sentence.

A mistake on a real request is fixed in a page. Code changes only for the five.

## The two routes

A workspace's `monitor.eight` (ops-machine/workspaces.json) says how a new
request is taken. Absent is off.

- `true`: the agents' one tool is `row_tools`, and everything code does is
  today's (`finish.py`, over `workrunner_adapters/`).
- `standalone`: the conversation, the client's file, the Document Library, the
  User Profile, the cost limit and the ready-made runs are reached through clean
  code of their own (`standalone.py`, over `plumbing/`). The agents' one tool is
  `tool.py`, and `settings.json` denies them any other way to the seat. Saving,
  replying and every other ending are `finish.py`'s, the same as on `true`.

The firm's workspace says `standalone`; the way back is `true`. A request ends on the route it was taken on,
even when the switch is moved or turned off meanwhile: `plumbing/take.py` writes
it down.

A save and reply of the components' own is written (`finish_new.py`, over
`save.py`, `reply.py` and `strip.py`), and no request is sent to it yet: only
its tests and `tests/compare_saved.py` reach it.

Two things are accepted as they are:

- A Worker or a Checker that reads the conversation again moves the mark of what
  has been read, on both routes. An email that came just before counts as read,
  though the Lead has not seen it. The Worker's page tells it what to do then.
- On `standalone`, a lasting preference stated by someone who is not the signer
  is recorded under the name of the person who made the request.

## What makes it this client's

Their Document Library, their User Profiles, and the connection to the system
they keep their work in. Nothing else.
