# Queued Tasks

This document explains how the Operator handles a task that is too large or too costly for a chat reply: it runs it as a queued task. A task is one piece of work; people often call one a job, and two headings below still do. It covers how a queued task differs from a reply, each step from request to delivery, why a task stops, and what the client is told when one does.

Labels used here, as defined in [INDEX.md](INDEX.md): running for a client today; built, set up per client; configured per engagement. Everything on this page is running for a client today unless a line says otherwise.

## Queued task versus chat reply

A chat reply is the Operator Agent, the part that reads requests and talks with people, answering a message in the conversation. A queued task is handed off to run on its own.

|                   | Chat reply                                                                | Queued task                                                                                                                                                                                                                                                                                                                     |
| ----------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Time              | Must answer within a normal reply's time                                  | Runs unattended, and can take hours                                                                                                                                                                                                                                                                                             |
| Who does the work | The Operator Agent, in the conversation                                   | The Document Deliverables System, in the client's ops workspace, a separate machine that reaches the client's systems only through the seat. Its Coordinator (code) passes the task along and holds the cost limit, its Lead plans, its Worker makes the deliverable, its Checker checks it, and its Supervisor keeps it moving |
| Rule              | Large volumes of work and multi-step work are not allowed in a chat reply | Code passes the work from step to step, saves it and sends the reply. Agents plan it, make it and check it                                                                                                                                                                                                                      |

## Kinds of job

There are 5 kinds of queued task.

All of them serve the law-firm industry pack: a medical chronology, a demand, document drafting, a litigation status report, and watching a negotiation.

Two further kinds of task run without a queue. A note that SMD approves is sent as part of a digest. A staff request for documents from a matter's file, named or by kind, goes to the client's own ops workspace, which sends one reply with the documents attached.

Some queued tasks are routines, which start on a schedule with nobody asking: watching a negotiation, and a litigation status report the client has on a schedule. The Coordinator starts the routine's own program and the Supervisor watches it. It has no Lead, Worker or Checker.

Any other kind of long or costly work a client needs is configured per engagement on the same steps. A separate, more general engine for long-running agent work is also built, set up per client.

## From request to delivery

1. **Hand over.** The Operator Agent hands the request over, whole. The requester, the original message and the request's own words are taken from the email, not supplied by the agent. The Broker first checks that this person may ask for this kind of work, that it is switched on for the client, and that any agreed allowance is not used up. If the answer is no, the requester is told why, or the request goes to SMD. If it is yes, the next thing the requester hears is the finished work.
2. **Plan.** The Lead reads the whole conversation and the client's file, and writes the plan: what is being asked for, for whom, which of the client's own papers to start from, and what the Worker must read. An email that asks for several things has every one of them in the plan.
3. **Make.** The Worker makes the deliverable from the client's file, starting from the client's own paper, and writes the reply.
4. **Check.** The Checker, which did not write the work, checks it against the request, the client's file and the way the client wants it done, with proof for every finding. What is wrong goes back to the Worker once. If it is still wrong, nothing is saved and the request goes to SMD.
5. **Save.** Code looks once more for a new email in the conversation. If there is one, the Lead reads it before anything is saved. Code then removes hidden data from each document and saves it once in the client's system. A new draft of a document already there is saved as a new version of it, never over a change the client has made since.
6. **Read back.** Each saved file is read back from the client's system and compared, by cryptographic fingerprint, with what was made. The reply does not go until they match.
7. **Reply.** Code sends one reply in the same thread, to the person who asked. It says what was made, where it is saved, what was assumed, and anything asked for that was not made.

**The cost limit.** Each request has one cost limit, set by SMD. It is checked before each step starts, and a step is given no more than what is left. At the limit the work stops and SMD is told.

## Why a task stops

The Supervisor looks at every open request. One that stopped is started again once, from the step it stopped at. If it stops a second time, it goes to SMD. A request also goes to SMD when:

- the Checker still finds something wrong after the Worker's one fix
- it reached its cost limit
- the Lead could not tell which matter it is about, or the Worker could not make the document
- the save was refused again after one fix, or could not be finished

A pause is different: while the client has the Operator paused, the request waits, and it goes on by itself when the pause is lifted. There is no tool the Operator Agent can use to stop, resume or accept a queued task.

## What the client hears when a job stops

The requester hears nothing until the work is delivered. SMD is told, finishes the request, and the reply goes out in the same thread.

An hourly health check watches how tasks end and flags runs that failed, were held or stalled. It covers all five kinds of queued task.
