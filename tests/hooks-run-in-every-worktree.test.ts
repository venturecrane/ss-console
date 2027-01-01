/**
 * A commit or a push from ANY worktree runs the real hooks or is refused.
 *
 * WHY. `core.hooksPath` is one setting shared by every worktree, and it named
 * `.husky/_`, a folder husky generated at `npm install`. A worktree that never
 * ran one had no folder, and git skips a missing hook without a word: on
 * 2026-12-31, 64 of 74 agent worktrees had none, so a client token could have
 * been pushed to this public repo with every builder believing the gate ran.
 *
 * Each case builds a small repo holding this repo's real `.husky` files, with a
 * stand-in for the two secret gates that fails on a marker file, adds a
 * worktree the way an agent gets one (no install, nothing generated), and
 * pushes to a local bare remote. What the remote holds is the verdict.
 */
import { spawnSync } from 'node:child_process'
import { cpSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync } from 'node:fs'
import { symlinkSync, writeFileSync, existsSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'

// Each case runs git and a nested vitest several times; CI is slower than a laptop.
vi.setConfig({ testTimeout: 60_000 })

const REPO_ROOT = resolve(__dirname, '..')
const INSTALLED = resolve(
  dirname(createRequire(import.meta.url).resolve('vitest/package.json')),
  '..'
)
const PREPARE = (
  JSON.parse(readFileSync(join(REPO_ROOT, 'package.json'), 'utf8')) as {
    scripts: { prepare: string }
  }
).scripts.prepare

// The machine's own git config is out of reach (it names a hooks folder too),
// and CI is unset so `prepare` does what it does on a person's machine.
const ENV = {
  ...Object.fromEntries(
    Object.entries(process.env).filter(([k]) => !/^(GIT_|CI$|VITEST|SMD_SKIP_LIMITS$)/.test(k))
  ),
  GIT_CONFIG_GLOBAL: '/dev/null',
  GIT_CONFIG_SYSTEM: '/dev/null',
  // No installed packages on PATH: only the hook may find them.
  PATH: (process.env.PATH ?? '')
    .split(':')
    .filter((p) => !p.includes('node_modules'))
    .join(':'),
}

const GATE = `import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it } from 'vitest'
it('no leak in this tree', () => expect(existsSync(resolve(__dirname, '../LEAK'))).toBe(false))
`

const made: string[] = []
afterEach(() => {
  for (const d of made.splice(0)) rmSync(d, { recursive: true, force: true })
})

function sh(cwd: string, cmd: string, args: string[]) {
  const r = spawnSync(cmd, args, { cwd, env: ENV, encoding: 'utf8' })
  return { ok: r.status === 0, out: `${r.stdout}${r.stderr}` }
}

function git(cwd: string, ...args: string[]) {
  return sh(cwd, 'git', ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', ...args])
}

function must(r: { ok: boolean; out: string }) {
  expect(r.ok, r.out).toBe(true)
  return r.out
}

/** A primary checkout with this repo's hooks, and a bare remote beside it. */
function primary(opts: { installed: boolean }) {
  const root = realpathSync(mkdtempSync(join(tmpdir(), 'hooks-every-worktree-')))
  made.push(root)
  const dir = join(root, 'primary')
  mkdirSync(join(dir, 'tests'), { recursive: true })
  must(git(root, 'init', '-q', '--bare', 'remote.git'))
  must(git(dir, 'init', '-q', '-b', 'main'))
  // What git tracks, so a folder that exists only because something generated
  // it on this machine cannot make the test pass.
  const tracked = must(sh(REPO_ROOT, 'git', ['ls-files', '--', '.husky'])).split('\n')
  for (const f of tracked.filter(Boolean)) cpSync(join(REPO_ROOT, f), join(dir, f))
  cpSync(join(REPO_ROOT, '.lintstagedrc.json'), join(dir, '.lintstagedrc.json'))
  writeFileSync(join(dir, '.gitignore'), 'node_modules\n.claude/worktrees/\n')
  writeFileSync(join(dir, 'package.json'), '{ "name": "fixture", "type": "module" }\n')
  for (const t of ['medchron-scrub', 'customer-yaml-secret-detector'])
    writeFileSync(join(dir, `tests/${t}.test.ts`), GATE)
  must(git(dir, 'remote', 'add', 'origin', join(root, 'remote.git')))
  must(git(dir, 'add', '-A'))
  must(git(dir, '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'base'))
  if (opts.installed) symlinkSync(INSTALLED, join(dir, 'node_modules'))
  must(sh(dir, 'sh', ['-c', PREPARE]))
  return { root, dir }
}

function worktree(from: string, at: string, branch: string) {
  must(git(from, 'worktree', 'add', '-q', '-b', branch, at))
  expect(existsSync(join(at, 'node_modules'))).toBe(false)
  return at
}

function push(tree: string, root: string, branch: string) {
  const r = git(tree, 'push', 'origin', branch)
  const landed = git(join(root, 'remote.git'), 'rev-parse', '--verify', '-q', branch).ok
  return { ...r, landed }
}

/** The setting as `prepare` and husky each write it, and with no launcher between. */
const SETTINGS: [string, (primaryDir: string) => string | null][] = [
  ['what `prepare` sets', () => null],
  ['husky, relative to each worktree', () => '.husky/_'],
  ['the hooks folder itself, absolute', (p) => join(p, '.husky')],
]

describe('the pre-push gate in a worktree that never ran an install', () => {
  it.each(SETTINGS)('runs on that tree, with hooksPath as %s', (_name, value) => {
    const { root, dir } = primary({ installed: true })
    const set = value(dir)
    if (set !== null) must(git(dir, 'config', 'core.hooksPath', set))
    const wt = worktree(dir, join(dir, '.claude/worktrees/agent-a'), 'b')

    writeFileSync(join(wt, 'LEAK'), '')
    const leaking = push(wt, root, 'b')
    expect(leaking.landed, leaking.out).toBe(false)
    expect(leaking.out).toContain('no leak in this tree')

    // A leak in the PRIMARY's tree is not this push's: the gate reads the
    // worktree even though the packages it runs on are the primary's.
    rmSync(join(wt, 'LEAK'))
    writeFileSync(join(dir, 'LEAK'), '')
    const clean = push(wt, root, 'b')
    expect(clean.landed, clean.out).toBe(true)
    expect(clean.out).toContain('2 passed')
    expect(existsSync(join(wt, 'node_modules'))).toBe(false)
  })

  it('runs in a worktree made inside another worktree', () => {
    const { root, dir } = primary({ installed: true })
    const outer = worktree(dir, join(dir, '.claude/worktrees/outer'), 'outer')
    const inner = worktree(outer, join(outer, '.claude/worktrees/inner'), 'inner')
    writeFileSync(join(inner, 'LEAK'), '')
    const r = push(inner, root, 'inner')
    expect(r.landed, r.out).toBe(false)
    expect(r.out).toContain('no leak in this tree')
  })

  it.each([
    ['the primary checkout has no packages either', false, 'primary/.claude/worktrees/w'],
    ['it sits outside the primary checkout', true, 'elsewhere'],
  ])('refuses by name when %s', (_name, installed, at) => {
    const { root, dir } = primary({ installed })
    const wt = worktree(dir, join(root, at), 'b')
    const r = push(wt, root, 'b')
    expect(r.landed, r.out).toBe(false)
    expect(r.out).toContain('pre-push: refused, vitest is not installed')
  })

  it('refuses by name when the tree has no pre-push hook of its own', () => {
    const { root, dir } = primary({ installed: true })
    const wt = worktree(dir, join(dir, '.claude/worktrees/w'), 'b')
    rmSync(join(wt, '.husky/pre-push'))
    const r = push(wt, root, 'b')
    expect(r.landed, r.out).toBe(false)
    expect(r.out).toContain('has no .husky/pre-push')
  })
})

describe('the real seat-secret gate at push', () => {
  // Built at runtime, so no scanner reads this file as carrying a key.
  const FAKE = ['xoxb', '0'.repeat(12), 'plantedfaketoken'].join('-')
  const DETECTOR = 'tests/customer-yaml-secret-detector.test.ts'

  it.each([
    ['in a field', `\nplanted: ${FAKE}\n`],
    ['in a comment', `\n# ${FAKE}\n`],
  ])('refuses a copy of a seat config with a planted token %s', (_name, planted) => {
    const { root, dir } = primary({ installed: true })
    const real = must(
      sh(REPO_ROOT, 'git', ['ls-files', '--', DETECTOR, 'src/lib', 'operator/customers/*.yaml'])
    ).split('\n')
    for (const f of real.filter(Boolean)) cpSync(join(REPO_ROOT, f), join(dir, f))
    must(git(dir, 'add', '-A'))
    must(git(dir, '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'real gate'))
    const wt = worktree(dir, join(dir, '.claude/worktrees/w'), 'b')
    const clean = push(wt, root, 'b')
    expect(clean.landed, clean.out).toBe(true)

    const config = real.find((f) => /^operator\/customers\/[^_/]+\/customer\.yaml$/.test(f))
    writeFileSync(join(wt, config!), readFileSync(join(wt, config!), 'utf8') + planted)
    must(git(wt, 'checkout', '-qb', 'leak'))
    must(git(wt, '-c', 'core.hooksPath=/dev/null', 'commit', '-qam', 'leak'))
    const r = push(wt, root, 'leak')
    expect(r.landed, r.out).toBe(false)
    expect(r.out).toContain('resembles a Slack token')
    expect(r.out).not.toContain(FAKE)
  })
})

describe('the pre-commit hook in a worktree that never ran an install', () => {
  it.each([
    ['formats what is staged, on the packages above it', true],
    ['refuses by name when no packages are in reach', false],
  ])('%s', (_name, installed) => {
    const { dir } = primary({ installed })
    const wt = worktree(dir, join(dir, '.claude/worktrees/w'), 'b')
    writeFileSync(join(wt, 'a.json'), '{"a":1}')
    must(git(wt, 'add', 'a.json'))
    const r = git(wt, 'commit', '-m', 'x')
    expect(r.ok, r.out).toBe(installed)
    if (installed) expect(git(wt, 'show', 'HEAD:a.json').out).toBe('{ "a": 1 }\n')
    else expect(r.out).toContain('pre-commit: refused, lint-staged is not installed')
  })
})

describe('the shared setting', () => {
  it('an install inside a worktree points it at the primary checkout, where the folder is', () => {
    const { dir } = primary({ installed: true })
    const wt = worktree(dir, join(dir, '.claude/worktrees/w'), 'b')
    must(git(dir, 'config', 'core.hooksPath', 'nowhere'))
    must(sh(wt, 'sh', ['-c', PREPARE]))
    expect(must(git(wt, 'config', 'core.hooksPath')).trim()).toBe(join(dir, '.husky/_'))
  })

  it('`prepare` does nothing, and does not fail, where there is no repo', () => {
    const bare = mkdtempSync(join(tmpdir(), 'hooks-no-repo-'))
    made.push(bare)
    must(sh(bare, 'sh', ['-c', PREPARE]))
  })
})
