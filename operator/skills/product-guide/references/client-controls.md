# What the Client Sees and Controls

This document explains the Client portal: what it shows, what a client can change, and what it deliberately leaves out.

Labels used here, as defined in [INDEX.md](INDEX.md): running for a client today; built, set up per client; configured per engagement. Every capability described is one SMD can set up for a client.

## What the portal is

The Client portal directs the Operator; it is not a workspace, and it is separate from the Admin portal, which is SMD's own. It has three areas: Direct, Account and Administer. It never shows client business data. It holds no system of record, no copy of the client systems, no workspace, and no approve or send button. Where it refers to a client's own items, it uses opaque references, not their content.

## Roles

People at the client are administrators or staff. Some older grants are for compliance review only; nobody new is given one.

## Managed and client-operated controls

Each area of control is set per seat to one of two modes:

- **Managed**: the client can see it and ask SMD for a change.
- **Client**: an administrator can operate it directly.

The default for every area is managed. A seat's agreement decides which areas, if any, are handed to the client.

## Direct

| Feature                                                                                   | Who                                                       | Today                                                    |
| ----------------------------------------------------------------------------------------- | --------------------------------------------------------- | -------------------------------------------------------- |
| A one-page view of the Operator: its role, duties, access and the people it works with    | Everyone                                                  | Running for a client today                               |
| The Operator's skills and what starts each one                                            | Everyone, read only                                       | Running for a client today                               |
| Set each routine's permission, one of three steps, up to the highest step agreed with SMD | An administrator, where this area is handed to the client | Built, set up per client; handed over to a client's seat |
| Pause and resume the Operator, with a reason required                                     | An administrator, where this area is handed to the client | Running for a client today                               |
| See when the Operator has stopped itself (the safety stop). A person clears it            | An administrator                                          | Running for a client today                               |
| The established voice and output shapes, read only                                        | An administrator                                          | Running for a client today                               |

## Account

| Feature                                                                | Who                                                         | Today                      |
| ---------------------------------------------------------------------- | ----------------------------------------------------------- | -------------------------- |
| Activity, including pauses and permission changes and who made them    | Everyone                                                    | Running for a client today |
| The audit record for one reference, downloadable as a spreadsheet file | An administrator and compliance review                      | Running for a client today |
| A compliance dashboard and retention posture                           | An administrator and compliance review, if the seat opts in | Built, set up per client   |
| Plan and billing, including starting the subscription                  | An administrator                                            | Running for a client today |

## Administer

| Feature                                                                                                                       | Who                                                                       | Today                                                                                     |
| ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Client systems: status, who holds each credential, reconnect, and entering a credential that can be written but not read back | An administrator, where this area is handed to the client                 | Built, set up per client                                                                  |
| Team access: grant, revoke and invite                                                                                         | An administrator, only where this area is explicitly handed to the client | Built, set up per client. Where it is not handed over, SMD manages team access on request |

## Request a change

Anyone with portal access can file a change request from the Client portal. It is emailed to SMD and tracked until it is acknowledged, resolved or declined. Running for a client today.

## What the portal does not show

- **Cost.** It is the one area the client never sees.
- **AI assistant connector grants.** Issuing and revoking these is done by SMD.
- **Evidence packet export.** SMD provides an evidence packet on request. A self-service export from the portal is configured per engagement.
- **The whole memory.** An administrator sees the established voice and output shapes; a view of the whole memory is configured per engagement. See [memory](memory.md).
