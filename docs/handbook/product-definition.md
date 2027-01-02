---
title: Product Definition
section: product
order: 6
owner: captain
review_every: 90
summary: What the Operator is, how it is built, the words for every part of it, and how it should behave. Everything SMD builds, says and stores aligns to this page.
sources:
  - label: What does not match yet, and the order it is fixed in
    href: docs/plans/product-definition/alignment.md
---

The Captain wrote this page on December 26, 2026, and adopted it as the Product Definition, with additions, on December 27, 2026. It is the shared language for the Operator, and what the whole venture aligns to and builds towards.

## How this page governs

- **It wins.** Each term says how the product should work. Where the code, a setting, a stored name, a document or a decision record says something else, that is what changes, and it is listed in [the alignment list](https://github.com/venturecrane/ss-console/blob/main/docs/plans/product-definition/alignment.md) until it does.
- **It reaches back.** Alignment includes what was built before this page, down to the database. Risk decides the order and the care taken, never whether something is left out.
- **Nothing new is built against it.** New work uses these words and this structure from the start, in the code as well as on the page.
- **History stays as written.** Signed agreements and past entries in the Record are not rewritten; people are shown them in today's words.
- **Only the Captain changes it.** If a word breaks against the real product, say so and suggest a better one.

What each term does in the product today is in the [Glossary](/admin/playbook/glossary).

## What the Operator is

The SMD Operator is an AI employee, positioned like a remote employee. It isn’t specific to law firms, to email or to text.

> It’s a remote employee for your business. You talk to it like a coworker, it learns how you do things, it works in your systems within the limits you set, and it keeps a record of everything it does.

- **The Operator** is short for the SMD Operator. It always means the whole employee, never one part of it. The part that thinks and talks with people is the Operator Agent, always both words.
- **SMD’s part:** SMD trains the Operator, and the client directs its work. When a new kind of request comes in, SMD’s agents help fulfil it, then SMD trains the Operator to do it alone.
- **One product:** every client has the same Operator, set up for them. How it is bought, which features are on and which API key it runs on are settings, never a different product.

## How the Operator is built

The Operator has systems, a system is made of components, and the work happens in workspaces. These are mostly internal names. With clients, say “the Operator”.

- **Workspace:** a place where work is done. There are two today, and there could be more.
  - **Seat workspace:** the client’s own machine, where the Operator deals with people and does smaller tasks. “The seat” for short.
  - **Ops workspace:** the separate machine where deliverables are made. It reaches the client’s systems only through the seat.
- **System:** a set of components that work together to do one kind of work. It can span any number of workspaces. Name a system for what it produces. The Core System is the one exception.
- **Component:** one part with one role. More than one system can use it. Name it for what it does, and keep that name different from the thing it looks after: the Recorder keeps the Record.
- **Agent:** a component that thinks for itself. The rest are plain code or stores.

It is a new system only when the work needs different components. A new kind of document that the same components can make stays in the same system. Making videos would need its own, so that would be a Video Deliverables System.

### The Core System

Every Operator has it, and every request goes through it. It lives in the seat workspace and has one agent, the Operator Agent.

1. **Operator Agent:** the agent that reads requests, thinks, talks with people and does the smaller tasks. It hands the bigger ones to the Coordinator. The Document Deliverables System’s code saves the checked document once and sends the one checked reply. The Operator Agent doesn’t write it again.
2. **Gatekeeper:** checks that each incoming message is genuine and who sent it.
3. **Scheduler:** starts the routines on time.
4. **Knowledge Base:** holds and keeps up to date the handbook, the standards and the memory.
5. **Connectors:** the links to the client’s systems, one for each system.
6. **Broker:** holds credentials and acts on the Operator Agent’s behalf.
7. **Enforcer:** checks permissions before the Operator acts.
8. **Recorder:** writes down everything the Operator did.
9. **Caretaker:** picks up changes to the settings and tells SMD the Operator is healthy.

### The Document Deliverables System

This is what used to be called the job runner. It is added when a client needs documents made, and it does most of its work in the ops workspace.

1. **Coordinator:** takes each request from the Operator Agent, passes it from one role to the next, and holds the cost limit. It is code, not an agent.
2. **Lead:** the agent that works out what is being asked for and writes the plan.
3. **Worker:** the agent that makes the deliverable from that plan.
4. **Checker:** the agent that checks it before it goes out, with proof for anything it calls wrong.
5. **Supervisor:** the agent that keeps every request moving and tells SMD when one is stuck. It doesn’t judge the work.
6. **Library:** the client’s own finished examples, which the Worker starts from. Standards, below, owns it, and this system uses it.

### Which system does the work

A task that makes a deliverable goes to the Document Deliverables System. The Operator Agent does the rest itself.

## The portals

Both sit outside the Operator. They are where people check on it and manage it.

- **Client portal:** where a client sees what they have with SMD, pays for it, and manages their Operator. No client work happens there.
- **Admin portal:** where SMD runs the business and looks after every client’s Operator.

## The six questions

Every part of the Operator answers at least one plain question a business owner would ask. Something can answer two: email is both a communication channel and a client system it has access to. If nobody can say which question a new word answers, the word isn’t clear yet. The machinery sits one level down.

### 1. Access: what can it get into?

- **Client system:** one of the client’s own systems. Always use both words, because “system” alone means one of the Operator’s.
- **Credentials:** what lets the Operator into a client system.
- **Access level:** what those credentials let it see and do in each part of a client system. That system sets and enforces it, so it’s what is possible.
- **Privacy:** who can see the client’s information. No person at SMD reads a client’s files. Only AI agents handle them: the client’s own Operator, and SMD’s agents in a workspace sealed to that client.

### 2. Communication: how do we talk with it?

- **Communication channel:** a way people and the Operator talk, such as email, messaging or phone. Always use both words.
- **Contacts:** the people it talks with.
- **Administrator:** a person at the client who sets permissions and manages who has access.
- **Staff:** the people at the client who ask it for work.

### 3. Knowledge: what does it know?

- **Handbook:** how the work gets done here. It holds house rules and skills.
  - **Skill:** the written steps for one kind of task.
- **Standards:** what good looks like at this client. There is a baseline for the whole client, and a person can have their own.
  - **Format:** the fixed parts, which can be checked.
  - **Style:** the character of the work, which is judged. Voice is style in writing.
  - **Library:** the client’s own finished examples, in any medium.
- **Memory:** what it learns by working here.
  - **Relationships:** knowing the people, such as how they like to work, the words they use and how much help they want.
  - **Experience:** knowing the job from having done it here.

Writing as someone is Style. Writing to someone is a Relationship.

### 4. Authority: what is it allowed to do?

- **Permissions:** what the client allows the Operator to do. Our product sets and enforces them. Access level and permissions must both allow an act, and the tighter one wins.
- **One scale for everything it does:**
  1. **Surfaces it:** tells you about it.
  2. **Prepares it:** gets it ready for you.
  3. **Asks first:** does it once you say yes.
  4. **Handles it:** does it.
- **Unset means no.** If nobody has set a permission, the answer is no.
- **Pause:** stops the Operator. The client or SMD can pause it. It also stops itself when it reaches a cost or safety limit.
- **Hard limits:** what it never does, whatever the permissions say. It never moves money, and licensed and professional judgment stays with the client’s own people.

### 5. Work: what does it do?

- **Job:** everything it is responsible for at a client.
- **Task:** any one piece of work.
- **Deliverable:** the finished product of a task, when there is one.
- **Routine:** a standing task that starts without anyone asking.
- **Request:** one message asking for work. It holds one or more tasks.

### 6. Accountability: how do I know what it did?

- **Record:** everything it did, which it can’t change.
- **Updates:** what it tells you without being asked.

## How it should behave

- **Changes:** a change that affects only the person asking just happens. One that affects everyone is said back to that person first, then done, and is easy to undo.
- **No administrator approval:** the product must not be heavy to administer.
- **Questions go to the right place:** “What do you want?” goes to the person who asked. “I don’t know how” goes to SMD.
- **Clarifying questions:** these are off on purpose, because the Operator asked about everything. The seat should be allowed to ask only once that can be tuned so it isn’t noise for the client.

## Onboarding, day one and offboarding

- **Onboarding:** everything SMD does to get the Operator ready before it starts. This replaces “implementation”.
- **Day one:** its first day in the seat, once onboarding is done. It is effective from that day, like a trained and experienced new hire, and keeps learning from there.
- **Offboarding:** everything SMD does when a client leaves: what is returned to them, and what is erased.

Onboarding is the six questions, asked before it starts:

1. **Work:** what do you want it to do?
2. **Access:** which systems does it need to get into?
3. **Communication:** how will your people talk with it?
4. **Knowledge:** what goes in its handbook, and what are your standards?
5. **Authority:** what can it handle alone, and where should it ask?
6. **Accountability:** what do you want to hear about, and who should hear it?

## Words we’ve retired

| Don’t say                               | Say                                                 |
| --------------------------------------- | --------------------------------------------------- |
| Implementation                          | Onboarding                                          |
| Job runner                              | Document Deliverables System                        |
| User Profile                            | Style or Relationships, whichever is meant          |
| Entitlements, ceilings, exposure        | Permissions                                         |
| Channel, on its own                     | Communication channel                               |
| Connection                              | Client system, credentials or communication channel |
| Job, for one piece of work              | Task                                                |
| System, for the client’s software       | Client system                                       |
| Operator, for only the part at the seat | Operator Agent                                      |
| Admin console | Admin portal |
| Hosted agent, or a self-serve version | The Operator |
| The roles | The Document Deliverables System, or the component by name |
| Persona | The Operator; a second identity is a second Operator |
| Principal | Administrator |
| Lane | Kind of work |
| Work runner | Document Deliverables System |
| Handover | Handed to the Document Deliverables System |
| Finisher | Coordinator |
| Monitor, for the agent | Supervisor |
| Trust ceiling, tier | Permissions, level |
