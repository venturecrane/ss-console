import { execFileSync } from 'node:child_process'
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'

/**
 * A session that opened on a client workspace on 2026-12-29 moved the checkout
 * to main while three requests ran from it: the hook did not ask.
 */
const LIB = 'operator/ops-machine/bin/ops-checkout-lib.sh'
const made: string[] = []
afterEach(() => made.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true })))

const git = (cwd: string, ...args: string[]) =>
  execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', ...args], {
    cwd,
    encoding: 'utf8',
  }).trim()

/** A checkout one commit behind origin/main, started with the lock `at` held, free or absent. */
function start(at: string | null, held: boolean) {
  const root = mkdtempSync(join(tmpdir(), 'sync-primary-'))
  made.push(root)
  const [origin, repo, home, bin] = ['origin', 'repo', 'home', 'bin'].map((d) => join(root, d))
  mkdirSync(join(origin, 'operator/ops-machine/bin'), { recursive: true })
  cpSync(resolve(LIB), join(origin, LIB))
  git(origin, 'init', '-q', '-b', 'main')
  git(origin, 'add', '-A')
  git(origin, 'commit', '-qm', 'one')
  git(root, 'clone', '-q', origin, repo)
  const old = git(repo, 'rev-parse', 'HEAD')
  git(origin, 'commit', '-q', '--allow-empty', '-m', 'two')
  mkdirSync(home)
  mkdirSync(bin)
  writeFileSync(join(bin, 'flock'), `#!/bin/sh\nexit ${held ? 1 : 0}\n`, { mode: 0o755 })
  if (at) {
    mkdirSync(join(home, at, '..'), { recursive: true })
    writeFileSync(join(home, at), '')
  }
  const said = execFileSync('bash', [resolve('.claude/hooks/sync-primary.sh')], {
    encoding: 'utf8',
    env: {
      ...process.env,
      HOME: home,
      PATH: `${bin}:${process.env.PATH}`,
      CLAUDE_PROJECT_DIR: repo,
    },
  })
  return { said, moved: git(repo, 'rev-parse', 'HEAD') !== old }
}

describe('opening a session brings the primary checkout to main', () => {
  it.each(['state/monitor/eight/R1/lock', 'workrunner/R2/ready/lock'])(
    'not while a request runs from it (%s)',
    (lock) => {
      const { said, moved } = start(lock, true)
      expect(moved).toBe(false)
      expect(said).toContain('a client request is running from this checkout')
    }
  )

  it('when the last request has ended and left its lock file', () => {
    expect(start('state/monitor/eight/R1/lock', false).moved).toBe(true)
  })

  it('on a machine where no request ever ran', () => {
    expect(start(null, true).moved).toBe(true)
  })
})
