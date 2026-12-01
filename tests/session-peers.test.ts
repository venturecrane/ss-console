/**
 * `.claude/hooks/session-peers.sh` lists only live peers.
 *
 * On 2026-12-01 the hook listed all 224 worktrees on this repo (about 16KB of
 * every session's startup context), nearly all abandoned. It now lists a
 * worktree only when its lock names a running pid, and counts the rest in one
 * line. This builds a real repo with three worktrees (one locked by this test
 * process, one locked by a dead pid, one unlocked) and runs the real hook.
 */

import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const HOOK = resolve('.claude/hooks/session-peers.sh')

describe('session-peers lists live peers only', { timeout: 30_000 }, () => {
  let dir: string
  let out: string

  beforeAll(() => {
    dir = mkdtempSync(join(tmpdir(), 'peers-'))
    const repo = join(dir, 'repo')
    const git = (...args: string[]) =>
      execFileSync('git', ['-C', repo, ...args], { stdio: 'pipe', encoding: 'utf8' })
    execFileSync('git', ['init', '-q', '-b', 'main', repo])
    git(
      '-c',
      'user.email=t@example.invalid',
      '-c',
      'user.name=t',
      'commit',
      '-q',
      '--allow-empty',
      '-m',
      'x'
    )
    for (const n of ['live-one', 'dead-one', 'loose-one']) {
      git('worktree', 'add', '-q', '-b', n, join(dir, n))
    }
    const meta = join(repo, '.git', 'worktrees')
    writeFileSync(join(meta, 'live-one', 'locked'), `claude agent (pid ${process.pid})`)
    writeFileSync(join(meta, 'dead-one', 'locked'), 'claude agent (pid 999999)')
    out = execFileSync('bash', [HOOK], {
      input: JSON.stringify({ cwd: repo }),
      encoding: 'utf8',
      env: { ...process.env, SS_BOARD_DIR: join(dir, 'board') },
    })
  })

  afterAll(() => {
    rmSync(dir, { recursive: true, force: true })
  })

  it('names the worktree a running session holds', () => {
    expect(out).toContain(`live-one on live-one (pid ${process.pid}, live)`)
  })

  it('does not name an abandoned or unlocked worktree, and counts them', () => {
    expect(out).not.toContain('dead-one')
    expect(out).not.toContain('loose-one')
    expect(out).toContain('[peers] 2 other worktrees not listed')
  })
})
