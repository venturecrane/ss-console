---
name: drift-watch
description: Keeps every live work session on this repo on its mission. Run it in a fresh session and leave it; every interval (default 1 hour, or as given, e.g. /drift-watch 30m) it judges each session by the evidence of its last interval, sends a drifted session one short redirect, and gives the Captain one plain line per session when he next writes or at his morning time.
version: 1.0.0
scope: venture:ss
owner: captain
status: stable
depends_on:
  mcp_tools:
    - crane_skill_invoked
---

# /drift-watch - Keep Work Sessions on Their Mission (SMD Services)

> **Invocation:** As your first action, call `crane_skill_invoked(skill_name: "drift-watch")`. Non-blocking.

Born 2026-12-14, approved by the Captain that afternoon. Overnight sessions drift:
one spent hours building and fixing its own testing tool instead of making sure
the Document Deliverables System was ready for the firm's requests the next morning, and drifted
sessions apologize in the morning. This skill is the watcher he starts and
leaves. It redirects; it never controls.

**Usage:** `/drift-watch [interval] [summary HH:MM]`. Interval defaults to `1h`
(accepts forms like `30m`, `2h`). Morning summary time defaults to 7:00 AM MST.

## What this session does and never does

- Does: read the board, read evidence, send one short message to a drifted
  session, keep a small state file, report to the Captain.
- Never: stop, kill, edit or take over another session or its work; merge, push,
  release, or touch a seat or the ops workspace; ask a session whether it is on
  track (its answer is not evidence); copy client text, names or matter details
  into a message, the state file or the report.

## Step 1: Start

1. Parse the interval and summary time from the arguments.
2. State file: `~/.claude/ss-board/drift-watch-state.json` (outside the repo,
   never committed). Create it if missing as
   `{"interval":"1h","summary_at":"07:00","last_run":null,"sessions":{}}`. Each
   session entry, keyed by its board file name, holds `mission`, `branch`,
   `worktree`, `last_head` (commit seen last time), `drift_since` (MST time or
   null), `drift_on` (a few words), `shipped` (short list), `redirects` (list of
   MST times sent), `ignored` (count), `muted` (true after two ignored).
3. Set this watcher's own mission line:
   `.claude/bin/mission set "Every work session stays on its mission, via /drift-watch every <interval>"`.
4. Schedule the cadence with this session's own scheduling tool (CronCreate in
   this harness), recurring, on an off-minute (for 1h, a minute such as `:17` or
   `:43`, never `:00` or `:30`). The prompt it fires is: run Step 2 of
   `/drift-watch` with the state file above. Also schedule one recurring daily
   entry at the summary time (MST, converted to the cron's zone) that runs Step 5.
5. Run Step 2 once now, so the first pass does not wait an interval.

## Step 2: Each interval, find the live sessions

1. `ListAgents` for live sessions and their busy or idle state.
2. Read every `~/.claude/ss-board/wt-*.json` (fields: `worktree`, `branch`,
   `mission`, `focus`, `updated`, `session_id`). A record whose `updated` is
   older than two intervals is not live; skip it. `node .claude/hooks/lib/board.mjs peers <this worktree root>`
   prints the same list in one line per session.
3. Skip this watcher's own record. A live session with an empty `mission` is
   itself a drift sign (Step 3).

## Step 3: Judge each session by evidence of the last interval

Collect, for the interval since `last_run` (or the last interval on a first pass):

- **Commits and changed files:** `git -C <worktree> log --since=<last_run> --oneline`
  and `git -C <worktree> diff --stat <last_head>..HEAD`, plus `git -C <worktree> status --short`.
- **PRs:** `gh pr list --head <branch> --state all --json number,title,state,updatedAt`.
- **Releases and seat or workspace actions:** what its transcript tail shows it
  ran (fleet release, a seat probe or write, an ops workspace hand-off).
- **Transcript tail:** the session's newest `.jsonl` under
  `~/.claude/projects/*/` (match by `session_id`, else by the worktree path in
  the project folder name). Read only the last few turns, for what it was doing,
  never for what it said about itself. Nothing from it is copied anywhere.

Then ask one question: **did that work move a real firm request closer to
being finished by the Operator, per its mission?** A testing, measuring or
review tool counts only when the mission is blocked without it, and never for
more than one interval with nothing reaching the Operator.

Drift signs:

- more than one interval on a tool, or on a fix to a tool, with nothing shipped;
- the same test or review re-run with nothing changed between runs;
- work no firm request has needed;
- no mission line set.

Mark the session **on mission** or **drifted (on what, since when)**, and
record what it shipped (a merged PR, a release, a delivered task) in plain words.
When the evidence is thin (an idle session, no commits), say so; idle is not
drift.

## Step 4: Redirect, do not control

For a drifted session that is not muted, send ONE `SendMessage` to it:

```
Drift check (/drift-watch, <MST time>). Your mission: <mission line, or "none set: set one with .claude/bin/mission set">. Seen this interval: <one line of evidence>. Finish or drop this within the next interval and return to the mission.
```

One message per session per interval, nothing more. Record the time in
`redirects`. On the next interval, if the same drift is still there after a
redirect, add one to `ignored`. After two ignored redirects set `muted`: send
nothing more to that session and carry it in the Captain's summary. A session
that returns to its mission clears `drift_since`, `drift_on` and `ignored`.

Update `last_run`, `last_head` and the entries, then write the state file
(write a temp file and rename it).

## Step 5: The summary for the Captain

When the Captain next writes in this session, or at the summary time, read the
clock first (`TZ=America/Phoenix date`) and give one plain line per session:

```
<what the session is for, in plain words>: on mission | drifted on <what> since <MST time> (<how long>). Shipped: <plain words or nothing>. Redirects: <n> (<stopped messaging it, if muted>).
```

Plain words he can judge, no term he has not been given (CLAUDE.md, "Working
with the Captain"): no branch names, PR numbers or tool names unless he asked.
Every time is an MST clock time read just then. Then keep running.

## Stopping

Run until the Captain says stop. On stop, delete the scheduled entries with this
session's scheduling tool, and leave the state file for the next watcher.
