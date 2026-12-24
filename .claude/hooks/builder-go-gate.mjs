#!/usr/bin/env node
/**
 * Builder Go Gate (PostToolUse: ExitPlanMode; PreToolUse: Agent).
 *
 * Why this exists (2026-12-24): a session started five builders on client-facing
 * code with no approved plan, no "never" list and nothing running end to end,
 * and spent a morning fixing a reviewer's edge cases on a part that was not
 * failing. /auto-build already said not to; nothing made it so. The Captain:
 * "these are patterns ... how do we lock this in?"
 *
 * What it does:
 *   - When a plan leaves plan mode (ExitPlanMode succeeded, which is the
 *     Captain's approval), it writes a marker for this session.
 *   - When an Opus agent is started with a brief that names client-facing code
 *     (operator/ or src/), the brief must carry a line "Tier: fix",
 *     "Tier: capability" or "Tier: read-only". A "capability" builder is refused
 *     until this session has the marker.
 *
 * It cannot see what an agent goes on to do, so "Tier: read-only" and
 * "Tier: fix" are the lead's own word. The point is that the word is said.
 *
 * Fail-open on every error it catches. Escape hatch: SS_SKIP_BUILDER_GATE=1.
 * Env: SS_BOARD_DIR (marker dir), SS_SKIP_BUILDER_GATE.
 */
import { readFileSync, mkdirSync, writeFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { homedir } from 'node:os'

const CLIENT_CODE_RE = /(^|[\s`'"(/])(operator|src)\//
const TIER_RE = /^\s*Tier:\s*(fix|capability|read-only)\b/im

/** What a brief asks for: null when the gate has nothing to say about it. */
export function verdict({ model, prompt }, approved) {
  const text = String(prompt ?? '')
  if (String(model ?? '').toLowerCase() !== 'opus' || !CLIENT_CODE_RE.test(text)) return null
  const tier = text.match(TIER_RE)?.[1]?.toLowerCase()
  if (!tier) {
    return 'This brief sends an Opus agent at client-facing code with no "Tier:" line. Run .claude/bin/tier on the paths and add "Tier: fix", "Tier: capability" or "Tier: read-only" (.claude/skills/auto-build/SKILL.md, Step 7).'
  }
  if (tier === 'capability' && !approved) {
    return 'No plan has been approved in this session. A capability build starts only after /auto-build Step 6: the one page for the Captain, with its "Never:" list, approved by him. Write it and get his go before starting builders.'
  }
  return null
}

function markerPath(sessionId) {
  const dir = join(process.env.SS_BOARD_DIR || join(homedir(), '.claude', 'ss-board'), 'build-go')
  return { dir, file: join(dir, String(sessionId || 'unknown').replace(/[^\w-]/g, '_')) }
}

function main() {
  if (process.env.SS_SKIP_BUILDER_GATE === '1') return
  const input = JSON.parse(readFileSync(0, 'utf8') || '{}')
  const { dir, file } = markerPath(input.session_id)
  if (input.hook_event_name === 'PostToolUse' && input.tool_name === 'ExitPlanMode') {
    mkdirSync(dir, { recursive: true })
    writeFileSync(file, new Date().toISOString() + '\n')
    return
  }
  if (input.hook_event_name !== 'PreToolUse' || input.tool_name !== 'Agent') return
  const why = verdict(input.tool_input ?? {}, existsSync(file))
  if (!why) return
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: why },
    })
  )
}

if (import.meta.url === `file://${process.argv[1]}`) {
  try {
    main()
  } catch {
    // Fail open: a gate that cannot read its input must not stop work.
  }
}
