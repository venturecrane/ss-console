# Client Systems and Communication Channels

This document explains how the Operator connects to a client's systems and how people reach it. A client system is software the client runs, and a connector links the Operator to one. A communication channel is a way people and the Operator talk. Email is both.

Labels used here, as defined in [INDEX.md](INDEX.md): running for a client today; built, set up per client; configured per engagement. Every capability described is one SMD can set up for a client.

## How a connector is built

There are four ways a connector can be provided:

| Pattern                | What it is                                                                                                                                                                                                                                         | Today                                     |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| Standard tool server   | A connector that speaks a common open protocol for AI tools. It can be the vendor's official server, a vetted community server, or one SMD writes. SMD-written servers ship in the shared seat image and stay inert until a seat is bound to them. | Running for a client today; the main path |
| Built into the runtime | Capabilities the agent runtime provides natively. Today that is web search and web page reading.                                                                                                                                                   | Web search running for a client today     |
| SMD-maintained adapter | A custom adapter for work that is not tool calls.                                                                                                                                                                                                  | Configured per engagement                 |
| Stand-in               | An inert placeholder used for templates and testing.                                                                                                                                                                                               | Inert by design                           |

When a new client system is needed, SMD looks in this order: the vendor's official server, then a vetted community server, then a server SMD writes.

Every tool a connector offers is classified into a kind of action before it can be used, so the same permission rules apply to every client system. See [the permission model](permission-model.md).

## Connections by client system type

| Client system type                              | What the connector does                                                                                                                                       | Tools and kinds                                                   | Today                      |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- | -------------------------- |
| Email in the client's own Microsoft 365 tenant  | Reads and drafts in one pinned mailbox. Sending runs through a separate, locked-down path. No delete tool.                                                    | 8 tools: 5 read, 1 internal write, 2 send                         | Running for a client today |
| Industry system of record (practice management) | Reads and updates matters, contacts and documents in an industry system of record. It never moves money: money movement and trust-account writes are refused. | 69 tools: 39 read, 25 internal write, 3 commitment, 2 destructive | Running for a client today |
| Web analytics                                   | Reads site analytics.                                                                                                                                         | 4 read tools                                                      | Built, set up per client   |
| The client's own website                        | Reads pages and drafts or updates content.                                                                                                                    | 8 tools: 5 read, 3 internal write                                 | Built, set up per client   |
| Public video feed                               | Reads a public video feed.                                                                                                                                    | 2 read tools                                                      | Built, set up per client   |
| SMD-hosted mailbox                              | A dedicated inbox SMD provides for the seat. Its send and admin tools are excluded; sending runs through SMD's controlled path.                               | 26 classified tools                                               | Built, set up per client   |
| Google Workspace (managed through SMD)          | Mail, calendar and files served through SMD's own controlled tools rather than a separate connector.                                                          | 18 classified tools                                               | Built, set up per client   |
| Second practice-management option               | A community-built server for another industry system of record.                                                                                               | Registered                                                        | Built, set up per client   |

The SMD-written connectors together hold 93 tools. Any other client system is connected the same way, in the order above: the vendor's official server, a vetted community server, or one SMD writes. That is configured per engagement.

## Email channels

| Communication channel                                                      | How it works                                                                                                                                   | Today                      |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| Hosted per-seat inbox                                                      | A signed notification brings each email in; SMD's controlled path sends replies.                                                               | Built, set up per client   |
| A mailbox in the client's own Microsoft 365 tenant                         | Two separate app registrations: a read app with no send permission for the agent, and a send app whose send credentials only the Broker holds. | Running for a client today |
| A mailbox in the client's own Google Workspace; generic IMAP and SMTP mail | SMD sets up the mailbox through the same separated read and send paths.                                                                        | Configured per engagement  |
| Sending as a staff member on approval                                      | The Operator proposes; the named staff member approves by replying; the controlled path sends from that person's address.                      | Running for a client today |

## Other channels

| Communication channel                                     | How it works                                                                                                                                                                                                     | Today                      |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| AI assistant connector                                    | Lets a client's staff reach the Operator from their own AI chat assistant. Each person logs in; each request checks a grant that can be revoked and always expires; all traffic passes through the Admin portal. | Built, set up per client   |
| Chat                                                      | A messaging-app bot with a mandatory allow-list of who may talk to it.                                                                                                                                           | Built, set up per client   |
| Voice notes in                                            | Transcription of voice notes from listed senders.                                                                                                                                                                | Built, set up per client   |
| System events in                                          | Client systems can notify the Operator of events, routed through the Gatekeeper, which checks each one is genuine.                                                                                               | Running for a client today |
| Texting, team chat platforms, phone calls, spoken replies | SMD sets up the communication channel a client wants. It comes in through the Gatekeeper too, so every rule below applies to it.                                                                                 | Configured per engagement  |

## When a client system cannot be reached

When the Operator loses its link to a client system, the Operator stops the action that needs it rather than work from stale data, and resumes when the link is back. SMD's monitoring tracks failures for each connector, so one that stays down reaches SMD.

## Rules that apply to every communication channel

A communication channel is only a pipe. Whatever comes in, on any of them, passes the same checks: where it came from, fencing of untrusted content, marking the turn as tainted when content is untrusted, classifying the sender against the client's list of people, and recipient-aware permissions on any reply. An unknown sender's content is fenced: no reply, and no send, commitment or delete on that turn.
