# What the Operator Is

This document says what the Operator is, what an industry pack is, and gives one short example of a seat at work. It describes what the Operator can do for any client SMD configures it for.

## How to read the labels

The Operator is configured for each client, so a capability in this library is something SMD can set up for a client. Describe it in the present tense, as what the Operator does.

Where a document says how a capability stands for clients today, it uses one of three labels:

- **Running for a client today**: set up and switched on for a paying client.
- **Built, set up per client**: built, and switched on for a client when the engagement calls for it.
- **Configured per engagement**: SMD sets it up, and builds what it needs, when a client's engagement calls for it.

A label answers what is live, what a client has today, or what SMD would set up. A label never means the Operator cannot do it.

## Definition

The Operator is a managed AI worker. A business decides what it does, and SMD Services runs it.

Each client gets one isolated seat. A seat is a dedicated machine of its own, with its own storage volume. It runs an open-source agent runtime (the Operator Agent), wrapped in SMD's own control layer. It connects to the client's own systems, such as the client's email or its system of record. People reach it over communication channels they already use, mainly email.

The Operator has no fixed job. What it does is authored for each engagement across five surfaces:

- **Skills**: the kinds of work it knows how to do.
- **Permissions**: how far it may go, on one scale: Surfaces it, Prepares it, Asks first, Handles it. Unset means no.
- **Voice**: how its written work should read, set per kind of output.
- **Client systems**: which of the client's own software it can reach, through a connector for each.
- **Memory**: what it keeps about the client's work and people.

Anything not authored is refused. If a capability is not switched on for a seat, the Operator cannot use it.

Every tool the Operator calls passes through a check written in code, the Enforcer. It reads the client's written permissions before the tool runs. One audit entry is written per tool call, to an audit record the agent cannot rewrite.

Work that has many steps or costs real effort runs as a queued task, not as a chat reply. A queued task someone asks for has a cost limit, an independent check, and a read-back that proves it was saved in the right place. See [jobs.md](jobs.md).

SMD provisions the seat, releases updates to it, monitors it, and changes it as a managed service. The client directs the work. Where the agreement allows, the client can also change the Operator's permissions and can pause it. The client does this from the Client portal, which never shows the client's business data.

The Operator is an alternative to the next hire. The client's existing systems are things it connects to, not things it replaces.

## A guide, not a vendor

SMD does not sell a client something and leave. This is new ground, and it keeps shifting, so SMD stays in it with the client as it does. A vendor hands over a thing and moves on; a guide stays. Behind SMD is a founder who spent two decades building enterprise software for very large companies, and SMD brings that operational discipline to businesses that never had access to it.

## Build it yourself, or have it built and run

A business can build its own AI agent, and some teams do. The cost is rarely the build. It is keeping it working: wiring it into the tools, watching it, fixing what drifts, and keeping up as the technology changes every month. The Operator is built for the business and run for it. The business gives feedback to a worker instead of taking on a second job operating one.

## Buying the Operator online

One person can buy the Operator online for themselves. It is the same Operator, on its own isolated machine and always on, set up from a short questionnaire, and fenced by the same safety controls as every Operator SMD runs. SMD keeps it alive, updated and watched, and the person reaches it by chat and email.

- It does standing work on its own: a morning digest of what landed and what needs the person, research briefs on a topic it keeps digging into on a schedule, and watching something that changes, such as a feed, a market or a competitor, and reporting when it moves.
- On its own it reads and triages email, researches, writes drafts and notes, and sends the person their own digests and reports.
- Anything bound for someone other than the person comes to them first as a draft.
- It never agrees to or signs anything, never deletes anything it cannot take back, never runs unauthorized code, and never moves money.
- It accepts mail only from senders the person lists, and its actions are recorded in an audit record the person can review.
- The person brings their own model provider key, so model usage bills to their own account under a limit they set.
- It is bought on SMD's site, and cancelled from the portal at any time.

## Industry packs

An industry pack is a starting point for a client in a particular industry. It is used as a head start for onboarding. It is not a separate product, and nothing in the running seat behaves differently because of the pack's label. Every seat is still authored for its own client.

### What a pack holds

A pack is a short declarative description with these parts:

- a name and a version
- compliance boundaries, named in words
- typical personas for the worker
- a list of skills
- suggested connectors (which kinds of client system to connect)
- templates
- test fixtures
- evaluations

### How a pack maps to a seat

- **Skills**: a pack lists skills by name. The skill content itself lives in one shared library that every seat draws from.
- **Connectors**: a pack suggests which client systems to connect. The seat's own configuration decides what is actually connected.
- **Compliance boundaries**: a pack names its boundaries in plain words. These are carried out through the seat's written permissions and the skills' own rules, and the Enforcer can also apply an industry floor that only ever tightens one.
- **Default permissions**: a pack sets none. What the Operator may do on its own is authored separately for each seat.

Skills are flat and shared across every seat, and the pack label is not versioned into the seat.

Besides packs, SMD has two other kinds of preset: role presets (a few standard worker roles) and three seat presets (starting configurations for a new seat).

### Which packs exist

There are 13 industry packs: accounting, dental, home services, insurance, law firm, marketing agency, medical spa, mortgage, property management, real estate, registered investment advisers, title, and veterinary. Each one maps the seat the Operator fills in that industry, the work it takes on, and the line it does not cross, as a starting point SMD shapes with the client. [industry-packs.md](industry-packs.md) gives, for each one, what the Operator takes on and the line it never crosses.

| Pack             | Where it stands for clients today                                                                                                                |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| Law firm         | Running for a client today                                                                                                                       |
| Real estate      | Built, set up per client: a starting preset                                                                                                      |
| The other eleven | Configured per engagement. Each pack lists its skills and shares the general ones; SMD builds its industry-specific skills with the first client |

## A seat at work: one example

One pack is running for a client today, for a law practice. It covers paralegal and coordinator work: routing the inbox, intake, keeping cases moving, deadline tracking, and drafting. It never gives legal judgment, advice or representation. It connects to the practice's case-management system and to a mailbox in the practice's own email tenant. Five kinds of queued task serve that pack, including a medical chronology, a demand and document drafting. Content tied to one case cannot be sent to another case's recipient. Nothing touching deadlines or money is handled on its own, and nothing goes to opposing parties or a court without a person. This is one example. The same model applies to any business.
