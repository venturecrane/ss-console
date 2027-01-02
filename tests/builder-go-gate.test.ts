/**
 * The builder-start check (.claude/hooks/builder-go-gate.mjs): an Opus agent
 * sent at client-facing code says its tier, and a capability builder waits
 * for the Captain's approval of the plan. Invented briefs only.
 */
import { describe, it, expect } from 'vitest'
import { spawnSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { verdict } from '../.claude/hooks/builder-go-gate.mjs'

const HOOK = resolve('.claude/hooks/builder-go-gate.mjs')

function run(input: object, board: string, extra: Record<string, string> = {}) {
  const r = spawnSync('node', [HOOK], {
    input: JSON.stringify(input),
    encoding: 'utf8',
    env: { ...process.env, SS_BOARD_DIR: board, SS_SKIP_BUILDER_GATE: '', ...extra },
  })
  return r.stdout ? JSON.parse(r.stdout).hookSpecificOutput : null
}
const agent = (prompt: string, model = 'opus', session = 's1') => ({
  hook_event_name: 'PreToolUse',
  tool_name: 'Agent',
  session_id: session,
  tool_input: { model, prompt },
})
const approved = (session = 's1') => ({
  hook_event_name: 'PostToolUse',
  tool_name: 'ExitPlanMode',
  session_id: session,
})

describe('builder-go-gate', () => {
  it('refuses an Opus brief at client-facing code that names no tier', () => {
    expect(
      verdict(
        { model: 'opus', prompt: 'Edit operator/document_deliverables/coordinator/finish.py.' },
        true
      )
    ).toMatch(/no "Tier:" line/)
    expect(verdict({ model: 'opus', prompt: 'Change src/pages/index.astro.' }, true)).toMatch(
      /Tier:/
    )
  })

  it('lets a fix or a read-only agent start with no plan', () => {
    expect(verdict({ model: 'opus', prompt: 'Tier: fix\nEdit operator/x.py.' }, false)).toBeNull()
    expect(
      verdict({ model: 'opus', prompt: 'Read operator/x.py.\n  tier: read-only' }, false)
    ).toBeNull()
  })

  it('holds a capability builder until the plan is approved', () => {
    const brief = { model: 'opus', prompt: 'Tier: capability\nBuild operator/new/.' }
    expect(verdict(brief, false)).toMatch(/No plan has been approved/)
    expect(verdict(brief, true)).toBeNull()
  })

  it('says nothing about other models or briefs off client-facing code', () => {
    expect(verdict({ model: 'fable', prompt: 'Review operator/x.py.' }, false)).toBeNull()
    expect(
      verdict({ model: 'opus', prompt: 'Tidy docs/handbook/readme.md and/or tests.' }, false)
    ).toBeNull()
  })

  it('an approval in one session opens the gate for that session only', () => {
    const board = mkdtempSync(join(tmpdir(), 'bgg-'))
    const brief = 'Tier: capability\nBuild operator/new/.'
    expect(run(agent(brief), board)?.permissionDecision).toBe('deny')
    expect(run(approved(), board)).toBeNull()
    expect(run(agent(brief), board)).toBeNull()
    expect(run(agent(brief, 'opus', 's2'), board)?.permissionDecision).toBe('deny')
  })

  it('stands aside for the escape hatch and for input it cannot read', () => {
    const board = mkdtempSync(join(tmpdir(), 'bgg-'))
    expect(run(agent('Edit operator/x.py.'), board, { SS_SKIP_BUILDER_GATE: '1' })).toBeNull()
    const r = spawnSync('node', [HOOK], { input: 'not json', encoding: 'utf8' })
    expect(r.status).toBe(0)
    expect(r.stdout).toBe('')
  })
})
