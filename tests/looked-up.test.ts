/**
 * Looked up, not remembered (rule 2): the Stop hook sends back a reply that
 * says client work was sent, filed, delivered, finished or is running, or
 * gives a clock time for it, when nothing in the turn looked it up.
 *
 * Proven by EXECUTING the hook against a transcript on disk. The planted
 * violation is the 2026-12-10 miss itself: "the message went out", said with
 * no lookup in the turn. The same reply after a read of the sent message
 * passes. Every value is invented.
 */
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { statusClaims, turnLookups, unreadClaims } from '../.claude/hooks/lib/looked-up.mjs'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const HOOK = join(REPO_ROOT, '.claude', 'hooks', 'reply-contract.mjs')

let dir: string
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'ss-looked-up-'))
})
afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
})

const user = (text: string) => ({ type: 'user', message: { role: 'user', content: text } })
const toolUse = (name: string) => ({
  type: 'assistant',
  message: { role: 'assistant', content: [{ type: 'tool_use', id: 't1', name, input: {} }] },
})
const toolResult = () => ({
  type: 'user',
  message: { role: 'user', content: [{ type: 'tool_result', tool_use_id: 't1', content: 'ok' }] },
})
const said = (text: string) => ({
  type: 'assistant',
  message: { role: 'assistant', content: [{ type: 'text', text }] },
})

function transcript(rows: unknown[]): string {
  const path = join(dir, `t-${Math.random().toString(36).slice(2)}.jsonl`)
  writeFileSync(path, rows.map((r) => JSON.stringify(r)).join('\n') + '\n')
  return path
}

function runHook(reply: string, transcriptPath?: string): string {
  return execFileSync('node', [HOOK], {
    input: JSON.stringify({
      session_id: `s-${Math.random()}`,
      last_assistant_message: reply,
      ...(transcriptPath ? { transcript_path: transcriptPath } : {}),
    }),
    encoding: 'utf8',
    env: { ...process.env, SS_BOARD_DIR: dir, SS_MEMORY_DIR: join(dir, 'no-store') },
  })
}

describe('looked-up: a task is client work, one of our own is not', () => {
  it('reads "the task is running now" as a claim', () => {
    expect(statusClaims('The task is running now.')).toHaveLength(1)
    expect(statusClaims("The builder's task is finished.")).toHaveLength(0)
  })
})

const WENT_OUT = 'The message went out.'

describe('the planted miss: a sent claim nothing looked up', () => {
  it('HOLDS "the message went out" said in a turn with no lookup', () => {
    const out = runHook(WENT_OUT, transcript([user('did the reply go to the firm?')]))
    expect(out).toContain('The message went out.')
    expect(out).toContain('Look it up now')
  })

  it('PASSES the same reply after a read of the sent message in the same turn', () => {
    const t = transcript([
      user('did the reply go to the firm?'),
      toolUse('mcp__claude_ai_Gmail__get_message'),
      toolResult(),
    ])
    expect(runHook(WENT_OUT, t)).toBe('')
  })

  it('HOLDS when the only lookup was in an earlier turn', () => {
    const t = transcript([
      user('send it'),
      toolUse('Bash'),
      toolResult(),
      said('Working on it.'),
      user('did it go?'),
    ])
    expect(runHook(WENT_OUT, t)).toContain('Look it up now')
  })

  it('HOLDS when the turn only wrote a file or heard from another agent', () => {
    const t = transcript([
      user('did it go?'),
      toolUse('Write'),
      toolResult(),
      toolUse('Agent'),
      toolResult(),
    ])
    expect(runHook(WENT_OUT, t)).toContain('Look it up now')
  })

  it('is silent when there is no transcript to read (fail open)', () => {
    expect(runHook(WENT_OUT)).toBe('')
    expect(runHook(WENT_OUT, join(dir, 'missing.jsonl'))).toBe('')
  })
})

describe('what counts as a claim', () => {
  const claims = [
    'The message went out.',
    'Both drafts are already delivered.',
    'The demand letter was filed to the matter.',
    'We sent the reply in his thread.',
    'The chronology job is still running, now on the billing step.',
    'The job finished at 3:42 PM MST.',
    'His request came in at 5:01 PM MST.',
  ]
  const notClaims = [
    'The message will go out once the check passes.',
    'Has the message been sent?',
    'If the draft is delivered tonight, the fix can wait.',
    'The wording is checked before anything is filed.',
    'The message went out, not re-checked since my last read.',
    'Two builders are running and the review is complete.',
    'The tests are finished and the checks are running.',
    'The log line reads `the message went out` on a good run.',
    'He wrote "the letter was sent yesterday" in his email.',
    '| Pause and resume | a job is running | Built |',
  ]

  it.each(claims)('reads as a claim: %s', (s) => {
    expect(statusClaims(s)).toHaveLength(1)
  })

  it.each(notClaims)('does not read as a claim: %s', (s) => {
    expect(statusClaims(s)).toEqual([])
  })
})

describe('the turn reader', () => {
  it('counts lookups since the last message, not tool results or writes', () => {
    const t = transcript([
      user('one'),
      toolUse('Read'),
      toolResult(),
      user('two'),
      toolUse('Edit'),
      toolResult(),
      toolUse('Grep'),
      toolResult(),
    ])
    expect(turnLookups(t)).toEqual({ known: true, lookups: ['Grep'] })
  })

  it('says it does not know when the transcript is missing or has no message', () => {
    expect(turnLookups(join(dir, 'nope.jsonl')).known).toBe(false)
    expect(turnLookups(transcript([toolUse('Read')])).known).toBe(false)
    expect(unreadClaims(WENT_OUT, { known: false, lookups: [] })).toEqual([])
  })
})
