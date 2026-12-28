# The Managed Service

This document explains what SMD does to set up, run, change and retire a client's Operator, and who does what.

Labels used here, as defined in [INDEX.md](INDEX.md): running for a client today; built, set up per client; configured per engagement. Every capability described is one SMD can set up for a client.

## Onboarding phases

Onboarding has five phases. Each phase ends on proof, not on a calendar date. SMD does not promise a fixed length for any phase.

| Phase   | What happens                                                                                                                                                                                                                                                  | Who                                                      | What closes it                                                 |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- | -------------------------------------------------------------- |
| Prepare | Handoff, identify the principal and the system administrators, prepare the list of what is needed                                                                                                                                                             | An SMD specialist                                        | The client record                                              |
| Explore | A workshop on how the client works today; setting the permission for each kind of action (a kind of action with no permission written is refused); writing down the Operator's job; a register of client systems; assembling and validating the configuration | The client decides, SMD records, a build agent assembles | A validated configuration and a process model the client signs |
| Realize | Build any missing connectors and skills; set up the isolated seat; set the cost limits for queued tasks; rehearse on a practice copy SMD owns, including hostile test cases                                                                                   | A build agent; an SMD principal approves the first start | A rehearsal report with no safety-line violations              |
| Deploy  | Authorize the Operator into each real client system with the client's IT, check each one with a live read, then turn areas on one at a time                                                                                                                   | The client administrator with SMD                        | The client's confirmation on their own work turns each area on |
| Run     | The client corrects the Operator directly. A permission widens only where the client opens it and the check for it passes                                                                                                                                     | Client, Operator and SMD                                 | The audit record                                               |

Billing starts only when SMD states in writing that testing is complete and a client administrator starts the subscription in the Client portal. Nobody at SMD can start it.

## Releases

- A seat is updated through four separately shipped parts: the seat image (built once for all seats), the skills version (applied without a restart), the bundle for queued tasks (sent only to seats that run them), and the configuration.
- Changes build automatically once merged, and a controller rolls them out in rings. There is no fixed release schedule.
- Ring order: the client's seat first, then SMD's own seats and the client's release twin.
- Each seat's release follows the same sequence: check for a hold, preflight, wait if a task is running (never release mid-task), take a storage volume snapshot as a rollback point, release, then verify with the seat's own self-test. A real failure rolls the seat back and halts the rollout.
- Every change passes seven required checks in a merge queue. Changes to the running seat also need a recorded verification.

## Monitoring

| Function                 | How it works                                                                                                                                                                                                                                                                                                                 | Today                      |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| Heartbeat                | Each seat reports every 60 seconds. A seat silent for 300 seconds turns red, and SMD is paged by email to its operations address.                                                                                                                                                                                            | Running for a client today |
| No-answer check          | A request that has had no answer for 30 minutes pages SMD.                                                                                                                                                                                                                                                                   | Running for a client today |
| Hourly work-health check | Reads each seat's task and request records, the Admin portal and mailbox sign-in health. It flags a task that is stuck, held, failed, or delivered only after a person stepped in. A read-only agent investigates and emails only what needs a person. It covers the five kinds of queued task that serve the law-firm pack. | Running for a client today |
| Nightly checks           | Audit chain verification; control probes that plant a violation to prove each control still refuses; checks for tasks left in an unfinished state; scheduled-task watchdog; configuration reconcile; a check for any send without an audit entry; and the obligations reconcile.                                             | Running for a client today |
| Cost watching            | Model usage is collected nightly per seat; anomalies are flagged; the Admin portal shows per-seat usage and what drives it. The client does not see cost.                                                                                                                                                                    | Running for a client today |

## Incidents and backups

- Incidents use a severity ladder. SMD does not publish an uptime percentage and does not offer service credits.
- At the highest severity, the seat is paused and the routines involved are stepped down until the fix is merged and the incident has become a rehearsal case.
- The standard agreement states that the client is notified within 24 hours when its data or access is affected.
- A storage volume snapshot is taken before every release, and the audit record is archived daily.

## Change requests

A client can ask for a change three ways:

- The "Request a change" row in the Client portal. It is emailed to SMD and tracked until acknowledged, resolved or declined.
- An email to the Operator, which sends SMD a request notice.
- An operations request by email, carrying a tag that lapses after seven days.

Who decides:

- An SMD administrator approves fixes to agreed behaviour.
- An SMD principal decides anything that lets a routine act on its own for the first time, changes scope or terms, or adds a new commitment.

## Obligations SMD tracks

SMD keeps one register of everything it owes each client. Most entries are created automatically each night from open work, paging state and change requests. A promise made in a letter is captured with an exact quote that must match the letter. An entry closes as kept only with a recorded check. The register is internal; clients do not have a view of it.

## Offboarding

Decommissioning is one procedure, run first as a dry run and then for real. It removes the machine, storage, workspace, stores, mailbox, monitoring and Admin portal records; builds a signed evidence packet; refuses to run while the register shows anything still owed; and re-checks every layer at the end. It is built, set up per client.

## Who does what

| Activity                                                              | Client administrator | Client staff | SMD administrator | SMD principal                        | The Operator       | Automation                          |
| --------------------------------------------------------------------- | -------------------- | ------------ | ----------------- | ------------------------------------ | ------------------ | ----------------------------------- |
| Set each routine's permission, up to the highest step agreed with SMD | Decides              |              |                   | Signs any raise of that highest step | Enforces           | Records                             |
| Authorize access to client systems                                    | Does it              |              | Guides            |                                      |                    | Checks with a live read             |
| Approve mail sent in a staff member's name                            |                      | That person  |                   |                                      | Sends on approval  | Enforced by the sending service     |
| Start, pay, cancel                                                    | Only they can        |              |                   | Sets terms                           |                    | Billing                             |
| Clear a seat that stopped itself                                      |                      |              | Non-cost stops    | Cost stops                           | Stops itself       |                                     |
| Detect problems                                                       | Reports              | Reports      | Answers pages     |                                      | Reports shortfalls | Pager, hourly check, nightly checks |
| Fix, release, rotate credentials                                      |                      |              | Directs           |                                      |                    | Build agents, by reviewed change    |
