---
title: Client Ops Workspaces
section: running
order: 24
owner: captain
review_every: 30
last_reviewed: "2026-12-15"
summary: Where client documents live (one Fly workspace per client, never a laptop), how to open one with a single command, how work is handed over from a laptop, what each workspace can reach, how long documents are kept, and smd-ops, SMD's own machine.
sources:
  - label: operator/ops-machine/workspaces.json - the list of client workspaces
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/workspaces.json
  - label: operator/ops-machine/bin/ops-workspace - create, update, resize, status, destroy
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-workspace
  - label: operator/ops-machine/bin/ops-workspace-size - a workspace's authored size, its check and fix
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-workspace-size
  - label: operator/ops-machine/laptop/client-data-guard.mjs - the laptop tripwire
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/laptop/client-data-guard.mjs
  - label: operator/ops-machine/bin/ops-sweep - retention and health, run daily
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-sweep
  - label: .github/workflows/ops-workspace-sweep.yml - the daily sweep
    href: https://github.com/venturecrane/ss-console/blob/main/.github/workflows/ops-workspace-sweep.yml
  - label: operator/ops-machine/bin/ops-workspace-tidy - the daily tidy of transcripts and finished checkouts
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-workspace-tidy
  - label: operator/bin/lib/work_health_workspace_disk.py - the hourly disk check of each workspace
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/lib/work_health_workspace_disk.py
  - label: operator/ops-machine/laptop-offboard.py - removing verified copies from a laptop
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/laptop-offboard.py
  - label: operator/ops-machine/TRIAGE.md - the smd-ops triage agent's standing orders
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/TRIAGE.md
  - label: operator/ops-machine/bin/ops-triage - the hourly triage run
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-triage
  - label: operator/ops-machine/crontab - smd-ops's schedule
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/crontab
  - label: operator/ops-machine/bin/ops-idle-stop - the idle stop
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-idle-stop
  - label: operator/ops-machine/bin/ops-reap-tasks - closes finished handoff sessions
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-reap-tasks
  - label: operator/ops-machine/bin/ops-task-nudge - tells a stopped task session to carry on
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-task-nudge
  - label: operator/ops-machine/crontab-workspace - a client workspace's schedule
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/crontab-workspace
  - label: operator/ops-machine/bin/claude - the shim that picks the Claude account
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/claude
  - label: operator/ops-machine/bin/ops-claude-failover - moves a limit-stuck session to the other account
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-claude-failover
  - label: operator/ops-machine/bin/ops-claude-accounts - which account is exhausted, until when
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-claude-accounts
---

A client's documents (matter files, medical records, and everything made from them) are opened only on that client's own locked-down machine in the cloud, its ops workspace, never on a laptop. This page says what a workspace is, who opens one and how, how long documents are kept, and what `smd-ops`, SMD's own operations machine, does.

Who acts: **an agent** creates, updates, sweeps and destroys workspaces and moves files off laptops; **the Captain** opens a workspace and works in it, because today a hand-work session there runs on the Captain's own Claude plans ([Continuity](/admin/playbook/continuity)); **you** need only know the rule, notice when a healthchecks.io notice names an `ops-<slug>` workspace or `smd-ops-triage`, and ask an agent to restore it.

## The line

Client documents are opened only in that client's ops workspace, never on a laptop (Captain, 2026-10-17). Client documents means a client's matter files and medical records, the chronologies, demands and reviews made from them, and the manual work done on them before the Operator can do that kind of work.

Everything else stays on the laptops: product development, seat work, rebuilds, deploys, proofs, letters and the engagement record (the `engagements` repo). None of that needs a client's files.

Why: by 2026-10-16 the laptops held 81 GB of chronology data, proof runs and client deliverables on mac23 and 7 GB on m16, accumulated by agents running the tools there. The A&P data terms describe matter content as read in memory during a task and not retained by SMD.

## One workspace per client

Each client with document work has its own Fly app, `ops-<slug>` (A&P: `ops-ashton-price`), listed in `operator/ops-machine/workspaces.json`. Each workspace:

- holds only that client's documents, on its own encrypted volume (`/home/ops`, client work under `~/work`);
- reaches only that client's seat: its Fly token is a deploy token for `hermes-<slug>` alone, and its selftest proves another app refuses it;
- runs everything code starts (the Document Deliverables System, scripts, every tool) on that client's own Anthropic key, billed to that client (the Captain, 2026-12-11: "yes, move the workspace to API billing"; Anthropic's consumer terms allow automated use of a subscription only through an API key);
- runs hand work, meaning a Claude session opened with `ops <client>` or by `ops-handoff`, on the Captain's Claude plans, moving to the next plan at a usage limit (the Captain, 2026-12-13; "The Claude accounts" below);
- has no Infisical identity, so nothing else in the vault is reachable from it;
- stops itself after an hour idle, and costs nothing while stopped. Idle means no keystroke in an attached terminal, no output in any window, nothing running for that hour, and no firm request open for the Document Deliverables System. The workspace's own checks every few minutes do not count as something running: from 2026-12-16 to 2026-12-23 they did, and it never stopped. A terminal left open on a laptop does not count: until 2026-11-20 it did, and the A&P workspace billed around the clock for four weeks because a laptop stayed attached. A window that printed in the last hour does count, so a Claude session that is working is never stopped; one waiting at its prompt is idle, and its conversation resumes on the next `ops`. When tmux is running but does not answer, the Machine stays up. Each run's reason is one line in `~/logs/idle-stop.log`.
- tells a handed-off task's session on the client's key that has stopped at its prompt before writing its outbox file to carry on, and reports one on a plan account as stalled (below, "When a task session stops");
- closes a handed-off task's session once it has written its outbox file and its window has been quiet for 2 hours (30 minutes when memory runs low), attached or not, so finished sessions do not pile up. A task that has not reported is never closed.

An agent runs `bin/ops-workspace create <slug>` from a laptop signed in to the Captain's Fly, Infisical and GitHub accounts (the slug must first be added to `workspaces.json` in a reviewed change): app, volume, secrets, image, health check. `update` rebuilds the image and re-mints its tokens, then puts the Machine at the size authored for it in `workspaces.json` (`vm_size` and `memory_mb`; A&P: 8 shared CPUs and 16 GB, down from 8 performance CPUs on 2026-12-02, when its ~$250 a month was found on the bill) and reads it back; `resize` does only that, with no rebuild. The size lives nowhere else: `fly.toml` carries none, so a deploy keeps the Machine's size, and both commands refuse a workspace with no size rather than guess one. Until 2026-11-24 `fly.toml` carried smd-ops's size (2 shared CPUs, 4 GB), and because Fly applies a deploy's size to a new Machine only, an update that afternoon put A&P back at that size for hours of hand drafting. Every hour the triage on `smd-ops` compares each workspace Machine's size with `workspaces.json` (`bin/ops-workspace-size check`, read-only) and emails team@ once when one differs or cannot be read, or has been up more than 24 hours straight (its idle stop is not working: from 2026-10-22 to 2026-12-01 the A&P workspace never stopped and the bill was the first to say so); the daily sweep runs the same check and fails its healthchecks.io check on a wrong size. `status` shows its state, size and selftest; `destroy` deletes it and everything on it. Decommissioning a client destroys its workspace with its seat.

## Opening one, and handing work over

On a laptop the Captain types one command: `ops ap` (or `ops` to list the workspaces). It starts the workspace if it is stopped and puts him in its Claude session. It runs on the Captain's own logins, so today no one else can open one; giving an administrator their own logins is the decided remedy on [Continuity](/admin/playbook/continuity).

When a laptop agent gets a request that would pull client documents, it does not start it. It runs `ops-handoff <client> "<task>"`. The task opens on its own in a window on the workspace and the Captain has nothing to do. The command then reads the workspace's process list for the session it started: it reports the handoff only when that session is running, and otherwise exits with `HANDOFF NOT RUNNING`, which means nothing is working on the task and nobody should wait for a result. Every laptop session carries the rule (Law 15 in the operating doctrine), and a user-level hook (`client-data-guard.mjs`) stops the common commands and prints the same instruction.

The outcome comes back the same way. A handed-over task's session writes what it did and found to `~/outbox/` on the workspace (the verdict, never document content), and the laptop session reads it with `ops-handoff <client> --results`, so the Captain does not copy results between windows.

One question is asked every day and has its own command: `ops-requests <client> [YYYY-MM-DD]` prints what the client asked its Operator that day (who, the subject, what was asked, what the Operator replied), every task created or updated that day with its state, and a `READ CHECK` line with the index's total rows and newest row, so a day with no requests cannot be mistaken for a read that failed. It reads the seat's request index through the workspace and answers in seconds; a failed read ends with `REQUEST CHECK FAILED` and a non-zero exit. It replaced handing that question to a workspace session as a free-text task (2026-11-10).

The laptop runs installed copies of these tools (`~/.local/bin`), not the files in the repository, so a merged fix does not reach a laptop by merging. A session-start hook (`.claude/hooks/ops-tools-sync.sh`) compares the installed copies with `origin/main` at the start of every session and reinstalls when they differ, saying so in one line. `install.sh --check` holds the list of installed files and is what the hook runs.

While the task is in progress, the laptop agent talks to the workspace session itself, never through the Captain: `ops-handoff <client> --say <session> "<message>"` types the message into that session's window, as if the Captain had typed it, and reads it back off the screen before reporting it delivered. Each handed-over task runs as its own workspace session named `ops-<slug>-<id>` (a plain `ops` session is `ops-<slug>`), and `ops-handoff` prints that name. The workspace answers by appending to its outbox file, which the laptop reads with `--results`. Until 2026-10-27 this link was Remote Control with SendMessage; it never reached a workspace session (two sends to a live one bounced as unreachable), and the Captain was asked to relay by hand, which is the work this link exists to remove. A workspace session cannot message a laptop session at all. The link carries instructions and verdicts only; record text, names and amounts stay on the workspace, and `--say` returns only whether the message landed, never the screen.

A handoff to a workspace that already has a session running opens at once, in a new window of it (tmux window `task`), so the Captain switches windows rather than re-running `ops`. Before 2026-10-22 a second handoff sat in the inbox until the next `ops`, because a running session never rereads it.

Each handoff is its own file (`~/inbox/pending-<stamp>-<pid>.md`) and gets its own window and session, so two laptop sessions handing over at once never share one. On 2026-10-22 they did: every handoff appended to a single `pending.md`, and the session started for the Curtis chronology hold also received an already-finished facilities write, which had to be stopped by hand before it entered duplicate providers. A session claims its file by moving it, so a window opened by the handoff and a later `ops` attach cannot both take the same task.

Claude on a workspace always runs through the shim `/opt/ops/bin/claude`, which decides what Claude runs on. On a client workspace that is the client's own key for everything except hand work. Hand work is a session `bin/ops-start` opens: it carries a marker (`OPS_HAND_WORK=1`) that nothing else sets, and the shim honours it only for an interactive session, at a real terminal, in a tmux window, not started from inside another Claude. A script, `claude -p`, or a `claude` started by a tool inside a hand-work session runs on the key, marker or not; so does a `claude` typed by hand in the shell left after a session ends (open a new one with `ops <client>`). On the key, the shim gives Claude the key, removes every Claude account token, and records in Claude's own settings that the key is approved, because an unapproved key in a live session makes Claude ask whether to use it and, by default, fall back to a stored Claude login. If it cannot record that, it does not start the session. A client workspace that has lost its key (its `OPS_TOOL_ANTHROPIC_API_KEY` secret unset) fails closed for everything but hand work: its boot log says so loudly, the shim refuses to start Claude, tasks still waiting on the seat wait on SMD ("[SMD Ops] Finisher waiting on SMD", code `workrunner_no_client_key`), and the selftest fails, whatever account tokens the Machine still holds. Nothing code starts ever falls back to the Captain's plans. Set the secret again and restart. Before 2026-12-11 the shim kept the key away from Claude and ran everything on the Captain's login; on 2026-10-19 Claude's own auto-updater put a copy into `~/.npm-global`, ahead of the shim on PATH, and a session ran past the shim. The shim now turns the updater off, the last line of `.bashrc` puts the shim first on every boot, and the selftest fails if `claude` resolves anywhere else. A copy of an image script left in `~/bin` shadows it the same way, because `ss-env` puts `~/bin` first: on 2026-11-09 `smd-ops` ran a 2026-10-16 copy of the shim from there and missed the account switch. Every boot now points each such copy at the image's (`bin/ops-home-bin-sync`), and the selftest fails if one comes back. A `~/bin` script with no image counterpart is left alone.

The first time on a new workspace, `ops` walks the Captain through his GitHub sign-in, then sets up the repos and tools.

### When a task session stops

A message typed into a task session is a new turn for it: the session answers, ends its turn and waits at its prompt, and nothing in the message tells it to go back to the task. On 2026-11-24 one session on the A&P workspace did this twice on one matter, and about 75 minutes passed on an attorney's last open request before anyone noticed. Two things now keep a task session working until it writes its outcome:

- **`--say` tells it.** When the session is a handed-over task and its outbox file does not exist yet, the message ends with one fixed line: "When you have answered this, carry on with your task from where you left it, without stopping, until you write its outcome." A task that has already written its outbox file (its result, or a hold on a question), and a plain `ops` session, get the message alone.
- **The workspace watches for a stop.** Every 5 minutes `bin/ops-task-nudge`, on the workspace's own schedule (`crontab-workspace`), looks at each task window. One whose task has no outbox file, whose Claude is running, and whose window has printed nothing for 10 minutes (Claude waiting at its prompt prints nothing; a working Claude keeps redrawing its screen, the same clock the idle stop reads) is typed one line: "Continue your task from where you left it until you write its outcome", read back off the screen the way `--say` is. It never types into a window showing a permission question or a usage-limit message. It never types into a session on one of the Captain's plan accounts either, because code may not submit a prompt on a plan: that session, or one whose account cannot be read, is reported as stalled at once. One nudge per 20 minutes per task, three at most. A task still stopped after its third is reported once as stalled: a line in `~/state/task-stalls` and `~/logs/task-nudge.log`, and the workspace fails its healthchecks.io check, which emails team@ (the hourly triage on `smd-ops` reads no workspace's files, so that check is how a stall reaches a person). Each nudge is one line in `~/logs/task-nudge.log`.

A workspace runs these only from the image it was last built with, so they reach a workspace at its next `bin/ops-workspace update <slug>`; that boot also adds the watch to a workspace whose schedule was made before it existed. The `--say` line reaches a laptop with its next session start (the tools sync).

## Document requests the workspace finishes by itself

This is the Document Deliverables System (once called the job runner): six components that make a client's documents, most of them working in the ops workspace ([Glossary](/admin/playbook/glossary); `operator/eight/README.md`).

### How a request runs

When a client emails for a chronology, a demand, a drafted document, papers from a matter's file, a litigation status list, a deadlines report or a discovery breakdown, the seat checks who is asking and what they may ask for, then hands the request to the workspace as it arrives (`operator/workspace_broker/task_intake.py`). So does a request the seat has no recipe for, and one nobody answered within 30 minutes. Which of these a workspace takes is its `handover.reasons` in `workspaces.json`; the seat has its own matching list. The client gets no acknowledgement: the first thing they hear is the result.

1. Every 2 minutes `smd-ops` looks for a waiting request (`operator/ops-machine/crontab`, `ops-finisher-tick`) and wakes the workspace. No model runs in that look.
2. Every 5 minutes the workspace runs the Supervisor (`bin/ops-monitor`, on while `monitor.eight` is `standalone`), which starts one Coordinator for each new request. Two requests of one email conversation are done one after the other.
3. The Coordinator carries the request from role to role. The Lead reads the conversation and writes the plan. The Worker makes the deliverable, reading the matter as it needs to, and writes the reply. The Checker reads the work against the file; what is wrong goes back to the Worker, twice at most.
4. Code then looks once more for a new email from the client (one sends the Lead back, once), saves each document once on the matter and reads it back, and sends the one reply as the Operator in the same conversation. Papers from the file that were asked for go with it: at most three, 25 MB in all, to the person who asked alone. A request a message already answered, or an email that asks for nothing, closes with no reply.

The Lead, the Worker and the Checker run on the client's own Anthropic key, never on SMD's Claude subscription, and what they spend counts against one cost limit for the request: $200, or $450 for a chronology. The full rules are in `docs/runbooks/operator/finisher.md`. Where neither the person who signs nor the client has a paper of a kind, `workrunner.firm_standard_attorney` names the one person whose papers stand as the client's standard (the same runbook, "Whose papers stand as the firm's own"); absent, nobody's do.

### When it cannot finish

A request comes to SMD, paged once with a note in the workspace's `~/inbox`, when the Document Deliverables System cannot finish it: the matter cannot be told, the work is still wrong after its two fixes, a save or reply did not go through, a step stopped twice, or its cost limit was reached. The client hears nothing about it, so that page is the signal to finish the request by hand in the workspace; it stays open on the seat so SMD can still save and answer through the Operator. One that someone at SMD has taken is left alone.

The hourly triage lists a request not started within an hour, and one waiting on SMD that nobody has taken for two hours, as a miss.

### Medical chronologies

A chronology goes the same way, with two differences. It is made by a measured program the Worker starts, and a large one runs for hours; that is normal, and nobody is emailed while it runs. And it is saved only when its measured accuracy is within the bar: a refusal goes back to the Worker once, then to SMD.

A client whose `customer.yaml` carries `limits.mode: proceed` is never stopped by the page allowance: the pages past it are approved by that setting on the seat and billed exactly as an approval SMD records is ([Money](/admin/playbook/money)).

### Routines

A routine is a standing task that starts without anyone asking, so there is no Lead, Worker or Checker in it. The seat queues it, the Coordinator starts its program in the workspace and waits, and the Supervisor starts it again if it stops, three starts in all; then SMD is told once. Two kinds run this way: the negotiation watch, and the litigation work the seat queues itself (a scheduled list, a staff reassignment).

A negotiation watch slot still queued or still running when the next one comes gives way to it: the seat ends the older one, the new one runs, and SMD is told once. The one exception is a slot that has begun entering its offers: the seat finishes that one itself, its entries and its emails once, and then starts the new one. While the client's system is down it tries again at each later slot, and no later slot runs until it is done; a person is needed only if it is still unfinished after the next slot.

### Switching it off

With `monitor.stuck_word` at `true`, a person whose request went to SMD is told once, in their own thread, that the Operator is still working on it (`operator/workrunner_adapters/stuck_word.py`). It is on for no client.
With `monitor.eight` at any other word, or none, no request is worked on and SMD is paged once; there is no older route to fall back to. The seat's own older routes for these kinds stay closed (`operator/customers/<slug>/lane-proofs.yaml`; `operator/bin/work-kind-proof.sh <slug> status` shows them), so no request is taken twice.

### What still waits on the seat

A task that is not handed over as it arrives, such as one SMD starts on the seat itself, still waits there for the older pickup. The workspace takes only the kinds listed under `workrunner.enabled_kinds` in `workspaces.json`; for any other, a draft or a demand included (the workspace's older programs for those were deleted on 2026-12-27), someone finishes it by hand. When one of these stops, nothing more is saved or sent and `team@smd.services` gets one email, "[SMD Ops] Finisher held" with the reason, or "[SMD Ops] Finisher waiting on SMD" with what clears it. Before finishing one by hand, check whether saving began (the task's `filed.json` in `~/workrunner/<job>/` on the workspace); the email says so. The rules for these are in `docs/runbooks/operator/finisher.md`.

**Listing a very large case.** Listing every file of a case with tens of thousands of files takes the client's live Operator minutes. When two such listings are already running from a workspace, a third that can wait does, for up to four minutes, then runs anyway. Filing and replying never wait.

## The Claude accounts, and what happens at a usage limit

This covers `smd-ops`, SMD's own machine, and hand-work sessions on a client workspace (the Captain, 2026-12-13: "We had the subscription roller in the workspace and it needs to be put back for any hand work please"; it was off there from 2026-12-11). Everything else on a client workspace runs on the client's key and never on these accounts. If a workspace has no account token, or every account is at its limit when a hand-work session starts, the session runs on the client's key instead, says so in one line and logs it to `~/logs/claude-failover.log`. The selftest checks, without using a model, that a plain launch, `claude -p` and a launch from inside a hand-work session all get the key, and that a hand-work session gets an account.

The Captain has three Claude subscriptions, A, B and C (C, an Ultra plan, added 2026-11-21), each with its own usage limit. On 2026-11-08 the A&P workspace's account hit its weekly limit and every session there sat at Claude's limit prompt until the reset, while the other account went unused. Now a session that reaches the limit moves to the other account by itself, in the same window and the same conversation, with nobody typing.

- **The accounts.** Each account has a long-lived token made by `claude setup-token`, stored in Infisical `/ss` prod as `CLAUDE_OAUTH_TOKEN_<letter>` (`_A`, `_B`, `_C`). Any capital letter works: a fourth account needs only its token stored and the workspaces updated, no code. `smd-ops` receives them with the other `/ss` secrets (crane, `ss-env`); without them it runs on the stored `/login`. `bin/ops-workspace create` and `update` stage them on a client workspace as Fly secrets, and its boot writes them to `~/.claude-oauth`, which only the shim reads and the walled `finisher` user cannot.
- **Which account.** The shim `bin/claude` runs Claude on the first account in the Machine's order that is not marked exhausted. The default order is C, then B, then A, so the ops machines use the Ultra account first and the Captain's laptop, on its own `/login`, mostly uses A. An account with no token is skipped, so the order is unchanged where C's token has not arrived yet. A Machine's order can be changed in `~/.claude-account-order` (for example `login B` to prefer the stored login).
- **Spotting the limit.** Every minute `bin/ops-claude-failover` reads the bottom of each Claude window. A window showing Claude's limit message ("You've hit your weekly limit · resets ...") on two runs in a row, with nothing else changing, is stuck. The watcher records that account as exhausted until the reset the message names (`~/state/claude-accounts.json`, read with `ops-claude-accounts status C B A`), then stops that Claude; the shim resumes the same conversation on the next account and tells it to carry on. Its log is `~/logs/claude-failover.log`.
- **Every account spent.** Nothing is restarted, and team@ gets one notice with every reset time: `smd-ops` emails it the way the triage run does; a workspace fails its own healthchecks.io check, which emails. When the first account resets, the waiting sessions move onto it.
- **What a token session cannot do.** A `setup-token` session can only make model requests: it has no Remote Control and no claude.ai connectors (Gmail, Calendar and the like). The shim drops Remote Control for it; the laptop already reaches workspace sessions by typing into their windows (`ops-handoff --say`), so handoffs are unaffected. A session that needs a claude.ai connector runs on the stored `/login` (the `login` entry in the order).
- **Tools never hold a token.** Claude's Bash tool hands every command the environment Claude has (probed on the pinned version, 2026-11-08), so the shim gives Claude `ops-tool-env` as `CLAUDE_ENV_FILE`: it loads the workspace's own secrets as before and removes every Claude token. The selftest fails if a token could reach a tool.
- **Not covered.** A one-shot `claude -p` run (the hourly triage) uses whichever account is available when it starts; if that account runs out mid-run the run fails and the next hour picks again.

Making the tokens is the Captain's act, once per account and again within a year: on his laptop, signed in to that account at claude.ai, he runs `claude setup-token`, copies the token it prints, and an agent stores it from his clipboard with `crane_secret_set` (the value never appears in a chat). `smd-ops` reads it from `/ss`; for each client workspace an agent then runs `bin/ops-workspace accounts <slug>`, which puts the tokens on the running workspace without a restart. Open sessions pick a new account up too, because the shim reads the account list again before every restart and the watcher asks the shim for the current list rather than the one a session started with.

## How long documents are kept

Delivered work is kept 30 days after delivery, then deleted (Captain, 2026-10-17). A piece of work is marked delivered with `ops-deliver <dir>`. The daily sweep deletes it 30 days later and keeps a ledger of what it held: a hash and path per file, no content, so coverage checks still work. Work not marked delivered is never deleted. A long task runs under `ops-job <command>` so the idle stop leaves the Machine running until it finishes.

## Monitoring

Once a day (`ops-workspace-sweep`) GitHub starts each workspace, runs retention and the selftest over SSH, and pings that workspace's healthchecks.io check (`ops-<slug>`, daily, 6 hours grace). A failed or missing run pages. The sweep also fails 30 days before any of the workspace's tokens expire, naming the command that renews them. It fails, too, when the workspace's disk has under 8 GB free: twice the 4 GB under which the workspace stops taking new work, so the warning comes first. A run someone starts by hand does not check that limit, so the daily sweep is where a filling disk shows.

Before retention, the same sweep tidies the workspace (`bin/ops-workspace-tidy`, streamed from main, so a change reaches every workspace at the next sweep with no image rebuild). It does three things and nothing else. It compresses Claude session transcripts not written for 7 days (`gunzip` gives each back unchanged). It removes an agent's code checkout under `~/dev/<repo>/.claude/worktrees/` only when the checkout has no uncommitted change, no commit missing from GitHub, nothing touched for 24 hours, and no running process inside it. And it slims every work folder (`~/work/<client>/<folder>`) and `~/archive` folder untouched for 14 days and open by no process down to its text and data: PDFs, images, saved emails, zip and tar files, venvs, `node_modules`, code checkouts, Word and Excel files of 10 MB or more and any other file of 5 MB or more that is not text, JSON or SQLite are deleted; text, JSON, CSV, YAML, logs, Python, SQLite (answer keys, extracted facts, ledgers) and smaller Word and Excel files are kept, and a folder left empty is removed. The Captain decided this on 2026-12-10: a chronology update starts from the delivered document and its exhibits in the firm's own matter, so the workspace's old copies are not needed. It never touches `~/outbox`, `~/inbox`, `~/cases`, `~/workrunner` or a repository's own checkout. Its counts go to `~/logs/workspace-tidy.log` on the workspace. Why: on 2026-12-10 a client workspace's disk reached 94% used, mostly transcripts and finished checkouts, and nothing had warned.

Every hour the triage on `smd-ops` also reads each running workspace's disk (`df` over SSH; a stopped workspace is never woken, and its last reading stands, because nothing writes to a stopped disk). At 85% used or more the workspace is listed in the work-health evaluation the way a stuck or failed task is, once as new and then as still open, and the triage agent works it; below 85% nothing is said. What the tidy cannot clear is recent or kept work, so the fix past that point is a bigger volume, which is spend.

## The honest limits

- The tripwire is a habit-breaker, not a lock. It is installed per laptop by `operator/ops-machine/laptop/install.sh`; an agent can phrase a command it does not recognise; the Captain's own logins reach everything.
- The Captain's GitHub login on a workspace reaches what it reaches anywhere: his repos. His Claude plan tokens there can only make model requests.
- The engagements repo (letters, notes, dossiers) is the relationship record and stays on the laptops. It must not hold client documents; its CI refuses document files under `operator/customers/` outside an allowlist of SMD-authored material.
- Break-glass: if a workspace is down and a client is waiting, a laptop session can run the tools with `SS_ALLOW_CLIENT_DATA_ON_LAPTOP="<reason>"` (audited). The laptop is offboarded again afterwards.

## Removing copies from a laptop

This is agent work. `move-to-ops.sh` and `move-by-folder.sh` copy laptop folders onto a workspace and prove every file arrived with a sha256 manifest checked on the Machine. `laptop-offboard.py` deletes a laptop file only if it is listed in a copy's manifest and still hashes to the copied value, so anything changed since the copy stays. It never deletes a whole folder, the agent memory, or `~/dev`, and it reads back that every deleted file is gone. Run it without `--execute` first to see the counts.

## smd-ops, SMD's own machine

`smd-ops` is not a client workspace. It runs SMD's own operations: the hourly work-health triage agent (`bin/ops-triage`, at :47 Phoenix time per its `crontab`, standing orders in `TRIAGE.md`), which runs the work-health evaluation, investigates each new item with read-only tools, and emails team@ only when something new needs a person's decision ([Work Health](/admin/playbook/work-health)). Fixes it proposes wait in `~/state/fixes/` for the next agent session (`.claude/bin/ops-fixes`). It may not change code, deploy, restart anything or message a client. Its silence is caught by the healthchecks.io check `smd-ops-triage` (hourly, 30 minutes grace). It holds the Captain's Max login, a read-only Infisical identity for `/ss` prod (`ss-env <command>`), and per-seat Fly deploy tokens for reading seats (`~/.fly-tokens`). A new seat is unreadable here until an agent adds its token and app name to that file, so standing up a seat includes that step; `hermes-captain-mark` went two weeks without it (2026-10-18 to 2026-11-02). The same file holds `OPS_FLY_TOKEN__<SUFFIX>`, a deploy token for each client workspace the finisher may wake (`bin/ops-finisher-tick`, `bin/ops-workspace-size`), so turning the finisher on for a new workspace includes adding it. Every token in the file is a `fly tokens create deploy` token with a one-year expiry; check one with `fly tokens debug`, which lists each validity window. The token these replaced carried 30-day windows that ran out on 2026-11-15, and Fly refused it from 2026-12-01, which raised the size alarm that night. Connect with `fly ssh console -a smd-ops -u ops`. It holds no client documents. It does keep the Claude transcripts archived from the laptops (`/home/ops/archive/<host>/transcripts`), because they mix clients and ventures and belong to no single client workspace. A daily job in its `crontab` deletes each transcript 30 days after it was last written, the same rule `cleanupPeriodDays: 30` applies on the laptops; the agent memory copies in that tree are kept.
