---
name: sos
description: Start of session for SMD Services — briefing, cadence, worktree backstop, and what we owe clients.
---

# /sos - Start of Session (SMD Services)

> **Forked from crane-console on 2026-09-17.** This is SMD's own copy and no
> longer receives enterprise updates; improvements originate here. ss-console is
> the primary venture, so the session lifecycle is authored rather than
> inherited. The fork point is commit `da86b27c` (verbatim copy); everything
> after it is ours. Crane's copy still lives at `.claude/commands/sos.md` and is
> re-synced on every `crane ss` launch, which is exactly why this file lives in
> `.claude/skills/` — nothing in the crane toolchain writes here.
>
> **If `/sos` runs crane's copy instead of this one**, precedence between
> `.claude/commands/` and `.claude/skills/` went the other way. `.claude/commands/`
> is not in Claude Code's documented skill loader at all, so there is no stated
> rule and this was settled empirically. The fallback ladder, in order: add
> `"skillOverrides": {"sos": "off"}` to `.claude/settings.json` and re-check —
> but verify it disabled crane's copy and not this one, since both are named
> `sos`; failing that, rename this skill directory and use the new command.
> Deleting `.claude/commands/sos.md` does not work: the launcher restores it.

> **Invocation:** As your first action, call `crane_skill_invoked(skill_name: "sos")`. This is non-blocking — if the call fails, log the warning and continue. Usage data drives `/skill-audit`.

1. Call `crane_sos` MCP tool (returns formatted briefing).
2. Call `crane_schedule(action: "planned-events", from: "{today}", to: "{today}", type: "planned")`.
3. Run `.claude/bin/sos-brief`. It prints the `[owed]`, `[fixes]`, `[review]`, `[law]` and `[deps]` lines already composed; see "The status lines" below.
4. If the session-start text says a peer session is open and to call `EnterWorktree` first, do that before steps 1 to 3: the isolation gate refuses every other tool until you are inside a worktree. Otherwise the briefing writes nothing and needs no worktree: run it from the directory the session opened in, and enter one after the Captain names the focus. Either way, make the calls in steps 1 to 3 together, in one message, and do not add checks of your own before the briefing is shown.
5. Display briefing. Prepend the `sos-brief` lines as printed. Highlight any Resume block or P0 issues.
6. If cadence items overdue, ask: "Execute any now, or skip?"
7. **STOP.** If Resume block: "Previous session was working on [summary]. Resume or focus elsewhere?" Otherwise: "What would you like to focus on?"
8. **Once the Captain names the focus, take the stance** (see below). Draft the winning line, set it, and move.

## The stance (skunkworks, folded 2026-10-24)

> Folded from crane-console's `/skunkworks` (`.agents/skills/skunkworks/SKILL.md`); the fork point is commit `6e2af4c8`. The Captain typed it to reset agents into an owner's stance; a stance that has to be invoked is the Captain doing the agent's job (Law 11). Crane's `/skunkworks` still works as a mid-session re-anchor.

The stance does not live in this file, because this file is read once and `/clear` drops it. It lives on the two surfaces that fire with or without `/sos`: the SessionStart prompt (`.claude/hooks/session-peers.sh`) and the `[mission]` line the primer re-injects every turn, whose suffix is the stance itself (`.claude/hooks/lib/board.mjs`, `STANCE`). The laws it rests on (1, 8, 9, 12, 14, 16) arrive every turn in the primer. This section only says what to do at the moment of focus:

1. **Winning line.** Draft it yourself: `<outcome>, via <task>`, where the outcome is what the business or a client experiences. Set it with `.claude/bin/mission set "<line>" --focus <issue#|branch>`. Product work never names a client. Ask the Captain only when the focus is genuinely ambiguous; otherwise state the line and proceed.
2. **Risk class.** Reversible repo work (code, PRs, tests): name the risk and mitigation in one line, then move. Client deliverables, paid runs, seat restarts or releases: Law 16 path proof before the first long run. That split is settled; speed never means guessing.
3. **Subagent briefs carry it.** A spawned agent never ran `/sos` and does not see the primer as you do. Its brief states the winning line, the risk class, and any holds.
4. **Before saying done,** check the deliverable against the request line by line, and run `/wired` when the effect is observable outside this repo.

## The status lines

`.claude/hooks/lib/sos-brief.mjs` reads every source at once and composes each line. Show them as printed. Until 2026-12-15 an agent ran and composed them by hand, and opening a session had reached five minutes.

- **`[owed]`** is the obligation register (ADR 0088, `docs/handbook/obligation-register.md`): what is ours, then what waits on the client or a vendor, then what is delivered. The rows it reads carry no `what` field and there must not be one, because this line lands in a session transcript and ss-console is a public repo. Reading the text is a separate deliberate act (`.claude/bin/register list`). SMD Services is itself a client here: our own seats roll up to `smd-services`.
- **`[fixes]`** is what ops triage and the miss collector left on smd-ops. The Captain is deliberately not emailed about these (2026-11-02), so this line is the only place they surface. A recurred cause is a fix that did not hold and outranks the rest. A session with no other focus takes them, and clears a triage report it fixed or ruled out with `.claude/bin/ops-fixes done <name>`. A collector report is never cleared by hand: its fix's commit message carries `Miss-fixed: <signature>` and the collector closes it once the fix holds on the seat.
- **`[review]`** is each rule whose review date has passed.
- **`[law]`** shows once the yearly check of our California court dates is due.
- **`[deps]`** is package updates nobody has merged.

A line reading `could not be read` is shown as it is: unreachable must never look like none.

Leftover worktrees are cleaned by `/eos`, where nobody is waiting on it.

## Rules

- All GitHub issues this session target the repo shown in context. Targeting a different repo? STOP.
- Do NOT start working automatically.
- Do NOT create calendar events for cadence items.
- If MCP tools unavailable: check `claude mcp list`, ensure started with `crane ss`.
