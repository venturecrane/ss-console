---
title: Connectors & Communication Channels
section: engineering
order: 4
owner: engineering
review_every: 90
summary: How the Operator reaches a client's systems (connectors) and how people reach the Operator (communication channels) - and why both sides treat the channel as a dumb pipe
sources:
  - label: ADR 0020 - Connector Strategy (MCP-first; Composio dropped)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0020-connector-strategy.md
  - label: ADR 0021 - Leverage Hermes Native Primitives
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0021-leverage-hermes-native-primitives.md
  - label: ADR 0045 - Mediated Connector Capability Broker
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0045-mediated-connector-capability-broker.md
  - label: ADR 0053 - Author-built MCP connectors, per-customer installed
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0053-author-built-mcp-connectors-per-customer-installed.md
  - label: ADR 0057 - Operator Claude-connector access model
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0057-operator-claude-connector-access-model.md
  - label: ADR 0106 - Invite-code enrollment for guide seats
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0106-invite-code-enrollment-for-guide-seats.md
  - label: ADR 0078 - Client-custody email channel
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0078-client-custody-email-channel.md
  - label: ADR 0092 - Calendar and documents for hosted agents
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0092-calendar-and-documents-platform-model.md
  - label: ADR 0070 - Web search as a shared connector (native cut)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0070-web-search-shared-connector-divergent-defaults.md
  - label: Connector backend materializer contract
    href: https://github.com/venturecrane/ss-console/blob/main/operator/contracts/connector-backend-materializers.json
  - label: operator/README.md - connector code location
    href: https://github.com/venturecrane/ss-console/blob/main/operator/README.md
  - label: operator/connectors/README.md - the author-built connector contract
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/README.md
  - label: msgraph-mail manifest
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/msgraph-mail/manifest.toml
  - label: msgraph-mail staff_mailbox_rule.py (the staff-read rule)
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/msgraph-mail/msgraph_mail_connector/staff_mailbox_rule.py
  - label: Smokeball manifest
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/smokeball/manifest.toml
  - label: wordpress manifest
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/wordpress/manifest.toml
  - label: youtube-public manifest
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/youtube-public/manifest.toml
  - label: ga4 manifest
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/ga4/manifest.toml
  - label: Smokeball letter_tools.py (the scanned-post pipeline)
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/smokeball/smokeball_connector/letter_tools.py
  - label: Smokeball letterhead.py
    href: https://github.com/venturecrane/ss-console/blob/main/operator/connectors/smokeball/smokeball_connector/letterhead.py
last_reviewed: "2026-10-21"
---

This page explains how the Operator reaches a client's systems (email, practice management, calendars) and how people reach the Operator (email, Telegram, voice notes, the Claude connector), with a generated list of every connector tool. An administrator needs it when an agent's report about a connector, a communication channel or a tool sends you here.

## Two sides of the same boundary

The Operator sits between a customer's systems and the people who work with it. Reaching the customer's systems is the **connector** problem: email, calendar, practice-management, accounting, payments, document storage. Reaching the Operator is the **communication channel** problem: how a human (or an inbound event) gets a request to the worker.

Both sides follow one rule that is easy to get wrong: **a communication channel is a dumb pipe; the worker holds the intelligence.** The same worker - same memory, same skills, same permissions, same governance - answers whether you reach it by email, by text, by voice, or by a conversational MCP client. There is no per-channel brain. The only way to break a channel is to narrow what the worker can do when a request arrives through it. See `/admin/playbook/operator-platform` for what the worker is and `/admin/playbook/autonomy-governance` for how its actions are bounded.

## Connector strategy: MCP-first

Connectors are governed by [ADR 0020](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0020-connector-strategy.md), locked 2026-05-24. Every system the Operator touches resolves at runtime through one of four backend patterns, distinguished by the `customer.yaml.connectors{}.backend:` prefix (the validator's `ACCEPTED_BACKEND_PREFIXES` in `src/lib/operator/customer-yaml/types.ts`):

- **`mcp:<server>`** - a Model Context Protocol server, vendor-official or vetted community. The MCP server boots as a child process of Hermes from the per-profile config; **there is no in-tree code** for an `mcp:` binding. Examples: M365 Mail/Calendar/Teams, QuickBooks (Intuit, 144 tools), Xero, Stripe, HubSpot, Salesforce, Slack, CourtListener, Clio (`oktopeak/clio-mcp`), Twilio.
- **`build:<vendor>`** - a Python adapter we maintain, reserved by ADR 0020 for a vendor with no acceptable MCP. No `build:` adapter exists today: the pre-realignment adapter directories are gone from `operator/connectors/`, and when we did have to write a connector ourselves, [ADR 0053](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0053-author-built-mcp-connectors-per-customer-installed.md) made it an MCP server rather than a `build:` adapter (next section).
- **`synthetic:<name>`** - a demo or substrate stand-in (for example `no_pm`, for a firm with no real practice-management system). It has no live connector and surfaces no real tools; it is inert by design and acceptable only in templates and demo seats (`operator/contracts/connector-backend-materializers.json`).
- **`native:<provider>`** - a capability Hermes ships natively, bound through the same `connectors{}` block. Today this is web search: `native:brave-free` makes the overlay set Hermes' `web.search_backend`, and the agent calls the native `web_search` tool, classified READ ([ADR 0070](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0070-web-search-shared-connector-divergent-defaults.md), 2026-07-08 amendment).

The decision order for a new binding is: vendor-direct MCP first, then a vetted community MCP (subject to a code-review acceptance checklist in ADR 0020), then one we author ourselves only when neither exists. The per-vendor decision table in ADR 0020 records the reasoned choice for each vendor we expect to wire.

### Author-built connectors: MCP servers we write

When no acceptable MCP exists, we write one. [ADR 0053](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0053-author-built-mcp-connectors-per-customer-installed.md) (accepted 2026-06-22, extends ADR 0020) settles the shape: the connector is a Python stdio **MCP server** in `operator/connectors/<name>/`, baked into the image in its own venv installed from hash-pinned requirements (`operator/templates/Dockerfile`), and **inert until a customer binds it** with `backend: mcp:<name>`. An unbound connector is never launched, surfaces no tools, and receives no secrets. The connector's code lives in ss-console, not the overlay; the overlay carries only its registration (one `McpConnectorSpec`) and the classification of its tools. The declarative contract (package, `manifest.toml`, conformance test, overlay registration, binding) is in [operator/connectors/README.md](https://github.com/venturecrane/ss-console/blob/main/operator/connectors/README.md).

Every tool is classified twice on purpose: the manifest's `tool_classes` table is the conformance oracle, and the overlay's `shared/action_classes.py` is the enforced authority. A tool that is in one and not the other fails conformance or fails closed at boot, so a new tool is classified in both places and reviewed in one pull request (the overlay is a directory of this repo since ADR 0095).

Five vendor connectors live here today, plus a synthetic self-test (`_reference`) that proves every rail, including refusal of an unclassified tool:

- **`mcp:smokeball`** - the law vertical's practice-management system of record, and the first author-built connector. Matters, contacts, tasks, events, documents, memos, and billing reads; task, event, folder, and document writes; `create_matter` as a commitment and `delete_file` as destructive. The manifest's default auth is `client_credentials`; a firm-delegated seat selects `authorization_code` in its `customer.yaml`, and that consent lands on the customer's Machine ([ADR 0054](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0054-machine-hosted-oauth-callback.md)), never on shared infrastructure.
- **`mcp:msgraph-mail`** - Microsoft Graph mail, app-only, and the first provider adapter behind the client-custody email seam of [ADR 0078](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0078-client-custody-email-channel.md): the Operator's mailbox lives on the firm's own mail system. Every write and send is pinned in code to the one Operator mailbox named in `MSGRAPH_MAILBOX` and takes no mailbox argument; tenant-side, an Exchange `ApplicationAccessPolicy` restricts the app to that mailbox as well. There is deliberately no delete tool.
- **`mcp:wordpress`** (capability `Website`) - a marketing seat's view of the firm's own WordPress site. It signs in as one user the firm issues, a Contributor, with an Application Password over HTTPS, so WordPress itself refuses to publish anything it writes. It reads posts, categories, tags and the media library, uploads images (with alt text and caption), and creates or revises posts **only in pending status** for a person at the firm to review and publish: there is no publish tool, no tool takes a status, a reply in any other status is reported as an error, and a revision is refused unless the post is still pending or draft and was written by the same user. Every post write first passes the California attorney-advertising gate; a BLOCK, a gate that cannot run, or a missing gate refuses the write. Seat stanza: `site_url` (https only, checked by both validators), `username`, and the password in `WORDPRESS_APP_PASSWORD__<CUSTOMER_ID>`. Its reads do not seed identifier provenance, because they also return the Operator's own pending drafts.
- **`mcp:youtube-public`** (capability `VideoChannel`) - a public channel's recent uploads from YouTube's public feed, and one video's public record. No credential and no write. Both reads are fenced as inbound content: the channel id is an argument, so the titles and descriptions can be anyone's.
- **`mcp:ga4`** (capability `Analytics`) - read-only Google Analytics 4 reports for the firm's own property (a general report plus top pages, traffic sources and month over month). It reads as an analytics-only service account the firm grants Viewer; the seat stanza names `property_id`. Provisioning refuses to stage the domain-wide-delegation key here, because this key sits in the connector's configuration on the seat.

#### Reading a staff member's mailbox

A firm can let the Operator **read** a named staff member's mailbox, so it can find a letter that person received without their forwarding it. The two tools, `list_staff_messages` and `read_staff_message`, are the only msgraph-mail tools that take a mailbox, and they refuse, before any Graph call, every address not listed in the seat's `customer.yaml` `staff_mailbox_reads` block. A missing, empty, or malformed block refuses everything. A person on `scope.staff_send_as` is refused even when listed, because their inbox holds the approve links for drafts sent in their name. Fetching a whole email from a staff mailbox to file it (`mail_spool_message`) runs the same rule: one file, `staff_mailbox_rule.py`, kept byte-identical in the connector and the overlay, with a test on each side that fails when they differ. The firm must also add the mailbox to the read app's `ApplicationAccessPolicy` scope group; either one missing and the read fails. Nothing can send, draft, move, or delete in a staff mailbox. The permission is the firm's to give, so each address is authored in a reviewed change, never inferred.

A rostered sender can also ask the Operator to **file an email on a matter**: it spools the message as an `.eml`, resolves the matter from the sender's own words only (never from words inside the email), files it with `file_attachment_to_matter`, and replies once saying where it went. A paper already on that matter, byte for byte, is not uploaded again: the reply says which file and folder it is in (`paper_on_file.py`, shared with the page-range and vendor-invoice filings). One that cannot be placed is reported with its own reason: several matters fit, none fits, its facts disagree, one fact only, or the lookup failed (`unplaced.py`). Smokeball's Emails tab cannot be written from outside its desktop app, so the filed `.eml` in Documents is the filed copy.

Sending *as* a staff member is a different act with its own decision: [ADR 0089](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0089-staff-send-as-on-approval.md) routes it through the workspace broker and allows it only on that staff member's emailed approval of the exact draft. See `/admin/playbook/autonomy-governance`.

#### The scanned daily post

Firms scan the day's post as **one PDF holding several letters for several matters** and email it in. Filing it whole would put one client's letter on another client's matter, which the filing turn cannot undo (`delete_file` is destructive and taint-gated). So the Smokeball connector reads and files it by page (`letter_tools.py`, `letter_pages.py`):

- `read_attachment_pages` returns page-marked text, deciding per page whether the page needs transcription, so a letter is a checkable **range of page numbers** rather than a span of prose.
- `file_attachment_pages_to_matter` cuts one range out and files it as its own document. It refuses without a live resolution token for that exact matter, and refuses a page the process already filed from the same bundle. After a restart, the matter's own files answer instead: the same pages come back `already_on_file`.
- The `combined-post-intake` skill holds the fail-closed hinge: if the pages cannot be partitioned into letters contiguously and completely, **nothing** from the bundle is filed. A letter it cannot place comes back named with a candidate matter, and the sender's reply naming the matter is what files it.

#### The firm's letterhead

A letter or demand letter carries the firm's letterhead from the firm's own Word template, untouched; the model never types it, so it never meets the content gate that would refuse its street number and phone digits. With no template of the kind at all, nothing is made: no document is laid out on SMD's starter (2026-12-03). A library template the Operator once filed from the starter is SMD's file, not the firm's, and the tools refuse it the same way (`library_pick.is_starter`); a letter then comes from the firm's own letters, and until a firm has one SMD makes it by hand.

#### The firm's own form letters

Some letters a firm makes from its own forms, word for word, and only the merged values change: the 1st and 3rd party representation letters are the first (A&P, 2026-10-05). `render_firm_form_letter` (`form_letters.py`, `form_docx.py`) opens the firm's form from its Document Library by the name authored in `self_initiation.document_library.templates`, reads every value from the matter (roles, insurer and adjuster contacts, layouts, the responsible staff member as the `form_letters.signers` block writes them), fills the form's `{{field}}` placeholders, and files the letter on the matter. Every package part except the body is copied byte for byte. A fact the record does not hold prints visibly as `[Not in the file: what]`; a form that does not resolve refuses and nothing is filed. Smokeball serves filled letters but not its task forms, so the forms are rebuilt from the firm's filled letters by `operator/connectors/smokeball/tools/build_rep_letter_forms.py`; the spec naming each letter's merged values is client data and lives with the letters, outside this repo. `add_medicals_provider` (`medicals_provider.py`) is its companion for the same request: a treating facility linked on the Medicals tab with a description and no money field, asked about rather than guessed when the contacts hold several possible records. The same tool makes the firm's health-insurer notice (`health_blue_shield`, signed by the matter's assisting staff with `form_letters.preparer_title`); its member ID is read off the client's insurance card, a photograph, through `read_document` (photos go to the same one-call vision transcription as a scanned page) and accepted only when `cited_facts.py` finds it beside its label on that card. `render_sr1` (`sr1_form.py`) prefills the state's fillable DMV SR1 from the matter and from values cited off the client's license and estimate the same way, and files it for the client to complete and sign; its result names the boxes filled, never their values. `render_sr19` (`sr19_form.py`) does the same for the state SR 19C (the other driver's insurance information), with the firm's name and address from `form_letters.firm`, and the requester's own name and the certification left for whoever signs. The firm's toolbar fax cover sheets (`dec_page_fax`, `med_pay_fax`) are `render_firm_form_letter` forms read the same way: carrier and fax from the insurer or adjuster contact, the page count left for the sender, who attaches the pages. The firm's wage loss letter (`wage_loss`) is one too, addressed to the employer on the client's role, or to the employer the sender names when the matter has none, and never made without one. The med pay ledger request is the firm's email, not a form: `med_pay_ledger_email` returns its To, subject and body for the sender to send from their own mailbox, and files nothing. The police report request (`police_request.py`) picks the firm's city police or Highway Patrol letter by agency: the agency comes from the sender's words or the crash card, matched against `form_letters.police_agencies` (authored from the firm's own letters and the agencies' own emails, one current way to reach each), never chosen freely; crash card values are accepted only after their own label on the same line. `render_funding_case_eval` (`funding_case_eval.py`) prefills a funder's case evaluation / cash advance application (the firm's copy, class `funding_case_eval`) with the attorney, firm block (`firm_identity`), paralegal, client contact block, date of loss, both carriers and up to four Medicals providers; it never writes the Social Security number, a medical total, a judgment answer or a signature, reports as filled only the boxes it reads back off the output, and refuses a library copy missing any box it fills. The `file-work-requests` skill runs all of them on a rostered sender's emailed ask.

#### Workbooks

`add_workbook` (`workbook_tools.py`, #2923) lets the Operator hand the firm a spreadsheet, such as a costs-and-advances workbook, filed on a matter. The model supplies rows as structured data; tool code does the encoding, the cell typing and the arithmetic, because a workbook is binary and model-written base64 corrupts silently. It is an internal write, like `add_file`, and its cells pass the identifier scan before anything is filed.

#### Deleting calendar events

Deleting events is an act an administrator confirms (#2944). `prepare_event_deletion` reads each matter's live calendar and returns a manifest of at most 50 events as the vendor holds them; `delete_events` takes that manifest and is destructive. On a seat that authors `destructive: confirm`, the overlay withholds it, the broker renders the manifest as one act line, and only an administrator's emailed yes replays it into the tool, which re-reads every entry and deletes it only if it is still on its matter with the same subject, date and matter number. Every other destructive tool at `confirm` still refuses.

### The connector inventory

Generated from `operator/connectors/*/manifest.toml` and each package's `*_tools.py` modules. A change that adds, removes, or reclassifies a tool, or adds a tools module, fails `tests/handbook-integrity.test.ts` until this block is regenerated, which puts the author on this page in the same PR.

<!-- BEGIN GENERATED: connector inventory. Regenerate with `npm run handbook:connectors -- --write`; tests/handbook-integrity.test.ts fails while it is stale. -->

**`mcp:reference`** (`operator/connectors/_reference/`): capability `Reference`, manifest auth default `static`, 2 tools.

- internal_write: `record`
- read: `echo`
- tool modules: none (tools register in server.py)

**`mcp:ga4`** (`operator/connectors/ga4/`): capability `Analytics`, manifest auth default `client_credentials`, 4 tools.

- read: `run_report`, `top_pages`, `traffic_sources`, `month_over_month`
- tool modules: none (tools register in server.py)

**`mcp:msgraph-mail`** (`operator/connectors/msgraph-mail/`): capability `Email`, manifest auth default `client_credentials`, 8 tools.

- external_send: `send_message`, `reply_message`
- internal_write: `create_draft`
- read: `list_messages`, `read_message`, `poll_delta`, `list_staff_messages`, `read_staff_message`
- tool modules: none (tools register in server.py)

**`mcp:smokeball`** (`operator/connectors/smokeball/`): capability `PracticeManagement`, manifest auth default `client_credentials`, 69 tools.

- commitment: `create_matter`, `create_webhook_subscription`, `place_records_order`
- destructive: `delete_file`, `delete_events`
- internal_write: `create_task`, `update_task`, `create_event`, `update_event`, `create_event_reminder`, `create_folder`, `copy_files_to_folder`, `move_files_to_folder`, `add_file`, `file_attachment_to_matter`, `render_docx_template`, `render_docx_draft`, `stage_vendor_invoice`, `file_attachment_pages_to_matter`, `add_medicals_row`, `add_medicals_provider`, `render_firm_form_letter`, `add_workbook`, `create_memo`, `update_memo`, `render_sr1`, `render_sr19`, `render_funding_case_eval`, `add_negotiation_rows`, `record_post_batch`
- read: `auth_status`, `list_matters`, `get_matter`, `list_matter_types`, `get_stage_sets`, `get_stage_to_matter_mappings`, `get_contacts`, `get_contact`, `get_contact_relations`, `list_tasks`, `get_task`, `list_events`, `search_staff`, `get_staff`, `get_roles_on_matter`, `get_relationships_on_matter`, `get_files_on_matter`, `get_file`, `find_files_on_matter`, `get_download_url`, `read_document`, `list_folders`, `prepare_event_deletion`, `get_memos_on_matter`, `get_bank_accounts`, `get_matter_balances`, `get_matter_billing_config`, `get_fees`, `get_expenses`, `read_attachment_text`, `resolve_invoice_matter`, `resolve_matter_by_id`, `read_attachment_pages`, `get_webhook_subscriptions`, `get_event_types`, `prepare_records_order`, `records_orders_for_matter`, `get_matter_layouts`, `get_post_list`
- tool modules: `smokeball_connector/attachment_tools.py`, `smokeball_connector/layout_tools.py`, `smokeball_connector/letter_tools.py`, `smokeball_connector/medicals_tools.py`, `smokeball_connector/memo_tools.py`, `smokeball_connector/page_finder_tools.py`, `smokeball_connector/records_order_tools.py`, `smokeball_connector/vendor_invoice_tools.py`, `smokeball_connector/workbook_tools.py`

**`mcp:wordpress`** (`operator/connectors/wordpress/`): capability `Website`, manifest auth default `static`, 8 tools.

- internal_write: `upload_media`, `create_pending_post`, `update_pending_post`
- read: `list_posts`, `get_post`, `list_categories`, `list_tags`, `list_media`
- tool modules: none (tools register in server.py)

**`mcp:youtube-public`** (`operator/connectors/youtube-public/`): capability `VideoChannel`, manifest auth default `static`, 2 tools.

- read: `list_channel_videos`, `get_video`
- tool modules: none (tools register in server.py)

<!-- END GENERATED: connector inventory -->

### Composio is dropped

An earlier revision of ADR 0020 reserved a fourth `composio:<connector>` backend as a long-tail fallback. As of the 2026-05-30 revision it is **removed entirely**. Brokering credentials through a shared-key third party added tenancy risk, an extra API surface, and a party in the trust chain visible to compliance-audited customers, all without commensurate benefit. We connect to MCPs directly. A long-tail vendor with no acceptable MCP was to get a `build:` adapter under that revision; since ADR 0053 we write our own MCP server instead (above). The `composio:` prefix fails validation, because `ACCEPTED_BACKEND_PREFIXES` holds only `mcp:`, `build:`, `synthetic:` and `native:`.

### What is wired today vs. planned

Two prefixes have a runtime materializer today. At boot, the overlay's `translate._materialize_mcp_servers` writes the `mcp_servers.*` entries into the per-profile Hermes config, and `translate._materialize_web_search` maps a `native:` binding to Hermes' web-search backend (`operator/contracts/connector-backend-materializers.json`). A `build:` binding is materialized only for an adapter that has an implementation under `operator/connectors/`, and none does today; `synthetic:` is inert, so a `synthetic:no_pm` binding surfaces zero PM tools at runtime. These are built demand-pull through the first vertical per ADR 0038. A binding in `customer.yaml` is aspirational until the runtime actually materializes it.

This status is enforced, not remembered: `tests/operator-connector-materializer.test.ts` fails if the validator accepts a prefix the materializer contract does not classify, derives the set of materialized `build:` adapters from the implementations actually present, and refuses any real seat whose capability's sole backend would boot with zero tools.

### Google is a special case: the broker, not a connector

Google Workspace (Gmail, Calendar, Drive, Docs, Sheets) was originally wired as `build:google-*` CLI adapters. Those were **superseded 2026-06-17 by [ADR 0045](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0045-mediated-connector-capability-broker.md)**, the Mediated Connector Capability Broker. Google now runs through a **Workspace broker**: a separate process holds the domain-wide-delegation service-account credential and exposes governed `workspace_*` tools. The agent never holds the Google credential, and there is no connector CLI for it to shell to. Google is therefore **not** a `connectors[]` entry - it is declared by `customer.yaml.google_auth:` and served by the broker. The broker is the authorization boundary for every Google operation; see `/admin/playbook/autonomy-governance` for how that boundary enforces permissions.

**Personal and household seats do not use the Google broker by default.** Domain-wide delegation cannot be scoped to one user, so it is never used for consumer seats, and SMD runs no central verified Google OAuth app (Captain ruling, 2026-07-06). Under [ADR 0092](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0092-calendar-and-documents-platform-model.md) (2026-10-17) such a seat owns its calendar and sends standard calendar invites from its AgentMail address, so events land in each person's own Google, Apple or Outlook calendar with no setup; it holds its documents and shares them by link or attachment. A customer who later wants the agent working directly in their Google account connects it through their own GCP OAuth client, set up with the agent's guidance through the Hermes `google-workspace` skill, and the token goes to the broker, never to the agent.

## Leverage Hermes native primitives

[ADR 0021](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0021-leverage-hermes-native-primitives.md) records the decision to use what Hermes already ships rather than reinvent it. Five native primitives matter to connectors and communication channels:

- **`execute_code`** - a Python child process with RPC tool access. Batch-loop skills (inbox triage, hours reconciliation, status assembly) that would otherwise make 10 to 100 tool calls in the conversation context collapse into a single inference call. It is classed `CODE_EXECUTION`, which is fail-closed unless a seat authors it and refused on a tainted turn (`/admin/playbook/autonomy-governance`); no seat in `operator/customers/` authors a `code_execution` permission today, so on the live seats this path is shut and the overlay reaches such work through mediated tools instead.
- **No-agent cron (`{"wakeAgent": false}`)** - a cron pre-run script can do arithmetic-only polling and skip waking the LLM when nothing changed, costing zero model tokens on quiet days. The pre-run script must emit an audit row on every run (including the silent path), or the optimization is indistinguishable from "the script silently broke."
- **`delegate_task`** - spawns up to three concurrent isolated subagents with restricted toolsets, returning only summaries to the parent. Compound research workflows parallelize their sub-tasks this way.
- **Skill bundles** - compose multiple skills under one slash command, declared in `customer.yaml`.
- **Webhook gateway (`pre_gateway_dispatch`)** - routes inbound system events (a matter created, a mailbox change) to skill invocations, so known event sources do not need polling.

The point of ADR 0021 is restraint: no new architectural primitives, no modifications to Hermes core. Every change maps to a documented Hermes capability.

## Communication channels: how people reach the Operator

A communication channel carries a message in and a message out. It holds none of the worker's intelligence. The communication channels the Operator supports:

- **Email** - each seat has its own mailbox. Most seats use a per-seat AgentMail inbox, whose inbound arrives as a signed webhook routed through the overlay's webhook router to the worker; a client-custody seat instead uses a mailbox on the firm's own mail system through `mcp:msgraph-mail` (ADR 0078). The Operator replies only to senders on the seat's authored roster, `scope.inbound_allow_from` (exact addresses or `@domain` grants, ADR 0055); empty or absent is fail-closed to drafts only (`docs/specs/operator/customer-yaml-schema.md`). A guide seat or SMD's demo seat that authors `sender_enrollment: {enabled: true}` also answers people who joined with an invite code SMD issued: an unlisted sender who emails a valid code is checked in code before any model sees the message, recorded as an enrolled sender with exactly a listed person's standing, and sent a fixed welcome; a wrong, used or expired code gets no reply (ADR 0106, `operator/workspace_broker/sender_enrollment.py`). An administrator gets a code for a named person by emailing the guide "I need a code for <name>". Only a guide seat or the demo seat can switch this on. Inbound content is untrusted and taint-marks the turn (see `/admin/playbook/autonomy-governance`).
- **Gmail push is not a communication channel.** A Gmail `users.watch()` rebuild as a broker operation (#1444) was closed 2026-07-13 as superseded by the AgentMail posture; there is no Gmail push path today.
- **Telegram** - a per-seat bot, authored in `customer.yaml` under `telegram:` with a mandatory `allow_from` list of Telegram user ids; the bot token is a Fly secret, never in the file (`operator/customers/_template/presets/self-serve/customer.yaml`).
- **Voice notes** - an audio attachment from a rostered sender is transcribed to text by the overlay's `hermes-smd-voice-notes` plugin (`voice_note_transcribe`) through the seat's speech-to-text provider, refusing any other sender before touching the bytes. A firm's writing voice is a drafting concern, not a communication channel: it is an authored spec per output class (ADR 0083), and the sample-transform plugin that once reshaped drafts was removed on 2026-11-07. There is no speech-synthesis communication channel.
- **Conversational MCP** - a communication channel (the Claude custom connector) supporting multi-turn conversation. This is the "just talk to it" front door: one verb, the worker on the other end. Access follows the ADR 0057 model: Clerk per-user OAuth proves who is talking, but authorization is a row in the `mcp_issued_grants` table, read live on every request - the instant kill switch. An explicit revoke cuts access on the next call, and every grant carries a bounded `expires_at` (there is no forever grant). Who may connect is authored per firm in `customer.yaml` (`allowlist` by default, or verified firm-domain JIT under `open`). The §4 screening-attestation gate was ripped out by the 2026-06-29 amendment: access fails closed on authorization, never on paperwork. Per the 2026-07-02 console-sole amendment, the Machine's direct public `/mcp` door is closed (410 Gone); every Claude request flows through the console's `ask_operator` sync-proxy, which checks the grant per request and forwards the turn to the Machine's authenticated `/mcp/turn` endpoint. The authored permissions still govern what the worker will do once a caller is through.

### The managed-mailbox capability

Beyond reaching the Operator's own mailbox, the Operator can **manage a person's mailbox** - read, triage, and draft against a human's inbox - through a per-operation delegation subject. The broker is the authorization boundary: it validates the requested subject and sender against the mailboxes the engagement authored in `customer.yaml.google_auth.managed_mailboxes` before any operation runs. This is the same broker that serves Google generally (ADR 0045); the managed-mailbox path is one set of governed `workspace_*` operations on top of it.

No seat uses this path today. No seat in `operator/customers/` authors `google_auth` (the last one that did, `smd-staging`, declared no `managed_mailboxes` and was decommissioned 2026-11-11). The path is built in source (ADR 0045) and has no live consumer to observe end to end; the first seat that authors a managed mailbox is where it gets proven.

### Getting a guide-seat invite code for someone

This is for the administrators of a guide seat (its `scope.admins` addresses) that authors `sender_enrollment: {enabled: true}` (ADR 0106). The representatives' library no longer describes it, because the guide never tells a person who is not an administrator that it can make a code.

1. Email the guide from your own administrator address: "I need a code for" followed by the person's name, written plainly on one line, with no links or addresses. Ask in a new email of your own, not in a thread that forwards or quotes someone else's message: a turn that read outside content is refused.
2. The code comes back to you in that same email thread, from the platform, never from the model. It is not shown in chat and is kept nowhere else (only a salted fingerprint of it). The guide replies in one line that it is in your inbox. A code works for 14 days and one person unless you ask for other numbers in the request (1 to 90 days, 1 to 100 people).
3. Give the code to that person only. When they email the guide with it, the welcome greets them by the name you gave, and the guide uses that name from then on.

Anyone else who asks for a code, or asks who makes them, gets one fixed sentence decided in code, not by the model: "Access to the guide comes from SMD Services, at team@smd.services." It does not say the seat makes codes or anything about the asker's role. A request in chat gets the same sentence, because no chat id on a guide seat is mapped to an administrator (`operator/hermes-smd-overlay/plugins/hermes-smd-enrollment/__init__.py`). A code is stopped with `revoke`, and a connected person removed with `remove`, in `operator/workspace_broker/sender_enrollment_cli.py` on the seat, run as root. `remove` also purges what that person kept on the seat (their notes and leads in a store walled per person, and the rows the seat keys to their address), then reads the volume back and exits nonzero if anything of theirs is still there. `purge <address>` clears data an address left behind after it was removed, and `purge --probe <address>` checks without changing anything. `orphans` lists the walled-store directories that belong to nobody listed, by count and slug, never their content.

### A champion code

A champion is a person inside a client business who carries the case for the Operator to the people who decide there. On a guide seat, an administrator gets a champion code by writing "champion code for" followed by the person's name, as given, in their own request ("I need a champion code for Dana Reyes"). Code reads that phrase from the administrator's own words in that email, never the subject, quoted history or the model, and only for the person the code is for; anything else is a representative code. The broker reads the email again before it labels the code `champion`. The code email and the guide's one-line confirmation say "champion code"; every other code is a "representative code". The demo seat issues representative codes only. The `SENDER_ENROLLMENT_CODE_ISSUED` row carries the label, and SMD's notice when the person connects names it.

A champion gets product answers only, and everything for representatives is held back by code (`operator/hermes-smd-overlay/shared/champion.py`):

- They get their own welcome. It says what the guide answers for them and asks for the first question in a reply. No progress record or library-change mark is made for them.
- A reply to a champion is held when it carries a practice, drill, lesson or quiz, or cites a library document or heading that is not open to champions. The champion then gets one fixed sentence: "That is not available on this guide; for anything else, ask SMD Services at team@smd.services." A document is open to champions only when the Audience column of the library index (`operator/skills/product-guide/references/INDEX.md`) names `champion`; an index without that column opens nothing to them. The hold shows on the work-health email, reason `champion_wall`.
- During a champion's turn, the seat reads only the product guide's own instructions and the documents open to champions, and the training, reminder and record-store tools answer them with the same sentence.
- They get no daily digest, no library-change email, and no line in the weekly progress report, and at most 20 emails a day are answered, whatever the seat's own limit.

A champion is removed like anyone else, with `remove`, and `purge --probe` proves it.

### What a guide seat's people are told when something stops their email

Three seat keys decide it, each off unless the seat's `customer.yaml` authors it, and each sends fixed words from code, never a model's (ADR 0106, second amendment of 2026-11-10).

- `send_policy.reply.held_notice: true`: when a turn ends with its reply held by the seat's checks, the sender gets one line in their thread, "We could not answer this message. Please send it again." A held draft is redrafted at most `send_policy.reply.max_redrafts` times (default 2). The hold is still on SMD's hourly work-health email.
- `sender_enrollment.daily_limit: N` (only where enrollment is accepted, a guide seat or the demo seat): a listed sender who is not an administrator gets at most N emails a day answered. The next one is not run, and they get one notice that day, "You have reached today's limit of messages to this address. Please write again tomorrow." Later ones that day get nothing. Each shows on the work-health email as a held reply, reason `sender_daily_limit`. The seat-wide inbound limit is unchanged.
- `escalation.request_card_text: false`: the request cards SMD ops receives say who wrote and what happened, never the words of the request or the reply. The console withholds the words for such a seat even if an older seat image still sends them.

### Representative training and the weekly progress report

A guide seat that enables the `rep-training` skill and authors the `rep-progress` record store (walled per person, `partition: sender`, written only by code, `managed: true`) also trains the people it answers (ss-console #3946). When someone connects with a code, the seat creates their progress record and sends a fixed welcome in the guide's own voice that lists what they can try, starting training among them (`_TRAINING_WELCOME_BODY` in `operator/hermes-smd-overlay/shared/sender_enrollment.py`, the Captain's text of 2026-11-10). The welcome no longer carries a privacy paragraph. Who sees what is unchanged: SMD's administrators see each person's progress and readiness; a person's notes and leads are walled per person, shown to no other representative and in no report; SMD runs the service, and its staff can reach stored data when fixing a fault. A representative works through lessons in order, an open-book quiz, a tone check of their own draft and a mock pitch; the seat records ids and counts only, never what they wrote, and decides readiness itself from four facts: every lesson complete, the quiz passed, one whole mock pitch answered, and no misses on the latest tone check (`operator/hermes-smd-overlay/shared/training.py`). A material check (`material_check`) runs the same tone rules over a draft a person pastes or forwards, theirs or someone else's, and records nothing, so checking a rough draft never moves anyone's readiness; code decides what it reads (their own words, plus the forwarded part only when the email is a forward), it never reads an attachment, and its result says how many characters it checked and whether forwarded text was included (`operator/hermes-smd-overlay/shared/material_check.py`; the body is held in memory only, for the last 64 messages, by `shared/inbound_bodies.py`). Once a week the seat's administrators receive one email with each person's progress and readiness, rendered by code from the progress store alone, so notes and leads never reach it (`operator/hermes-smd-overlay/shared/training_report.py`). Removing a person also removes their progress record and any report entry that names them.

## Why the dumb-pipe rule is load-bearing

If communication channels held intelligence, every new front door would mean re-implementing memory, permissions, and governance, and the front doors would drift apart. Keeping the worker as the single seat of intelligence means a capability authored once is reachable through every pipe, and a permission set once binds every pipe. The connector side mirrors this: the boundary that matters is per-customer credential isolation (per-customer OAuth or API keys, the broker for Google), not which backend pattern a vendor happens to use. Both sides push all the judgment into the worker and keep the edges dumb on purpose.
