/**
 * The nightly tidy on every client ops workspace
 * (operator/ops-machine/bin/ops-workspace-tidy, run by the workspace sweep).
 *
 * On 2026-12-10 a client workspace's volume reached 94%: session transcripts
 * and finished agent checkouts grew without bound. The tidy does two safe
 * steps and nothing else: gzip transcripts untouched for 7 days, and remove a
 * checkout only when it is clean, fully pushed, untouched for 24 hours and not
 * open by any process. Each case below plants the thing a gate must protect
 * and shows it kept, beside the one the tidy may clear.
 *
 * Runs the real script against a temporary HOME holding a real git repo with a
 * bare "origin" and real worktrees; old files are made old with `touch -t`.
 */
import { execFileSync, spawn, spawnSync } from 'node:child_process'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  realpathSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const TIDY = join(REPO_ROOT, 'operator', 'ops-machine', 'bin', 'ops-workspace-tidy')

const dirs: string[] = []
const kids: { kill: () => void }[] = []
afterEach(() => {
  for (const k of kids.splice(0)) k.kill()
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})

/** `touch -t` stamp for a time this many hours ago (local time, as touch reads it). */
function stampHoursAgo(hours: number): string {
  const d = new Date(Date.now() - hours * 3_600_000)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}${p(d.getHours())}${p(d.getMinutes())}`
}

/** Make every file and directory under these paths this many hours old. */
function age(hours: number, ...paths: string[]) {
  for (const p of paths)
    execFileSync('find', [p, '-exec', 'touch', '-h', '-t', stampHoursAgo(hours), '{}', '+'])
}

const GIT_ENV: Record<string, string> = {}
for (const [k, v] of Object.entries(process.env))
  if (v !== undefined && !k.startsWith('GIT_')) GIT_ENV[k] = v
Object.assign(GIT_ENV, {
  GIT_AUTHOR_NAME: 'Test',
  GIT_AUTHOR_EMAIL: 'test@example.com',
  GIT_COMMITTER_NAME: 'Test',
  GIT_COMMITTER_EMAIL: 'test@example.com',
  GIT_CONFIG_NOSYSTEM: '1',
})

function git(cwd: string, ...args: string[]) {
  return execFileSync('git', args, {
    cwd,
    env: GIT_ENV,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
}

function setup() {
  const home = realpathSync(mkdtempSync(join(tmpdir(), 'ops-tidy-')))
  dirs.push(home)
  GIT_ENV.HOME = home
  const origin = join(home, 'origin.git')
  git(home, 'init', '-q', '--bare', '-b', 'main', origin)
  const repo = join(home, 'dev', 'example-repo')
  mkdirSync(join(home, 'dev'))
  git(home, 'clone', '-q', origin, repo)
  writeFileSync(join(repo, 'README'), 'hello\n')
  git(repo, 'add', 'README')
  git(repo, 'commit', '-q', '-m', 'first')
  git(repo, 'push', '-q', 'origin', 'HEAD:main')
  mkdirSync(join(repo, '.claude', 'worktrees'), { recursive: true })
  writeFileSync(join(repo, '.gitignore'), '.claude/\n')
  git(repo, 'add', '.gitignore')
  git(repo, 'commit', '-q', '-m', 'ignore worktrees')
  git(repo, 'push', '-q', 'origin', 'HEAD:main')

  /** A worktree on its own branch, pushed. */
  const worktree = (name: string) => {
    const w = join(repo, '.claude', 'worktrees', name)
    git(repo, 'worktree', 'add', '-q', '-b', `b-${name}`, w, 'main')
    git(w, 'push', '-q', 'origin', `b-${name}`)
    return w
  }
  const gitdirOf = (w: string) => git(w, 'rev-parse', '--absolute-git-dir')

  const run = (extra: Record<string, string> = {}) => {
    const r = spawnSync('bash', [TIDY], {
      env: { ...GIT_ENV, HOME: home, ...extra },
      encoding: 'utf8',
      cwd: home,
    })
    return { rc: r.status ?? -1, out: r.stdout + r.stderr }
  }
  return { home, repo, worktree, gitdirOf, run }
}

// Each run reads every process's open files (lsof on a laptop): seconds, not ms.
describe('ops-workspace-tidy: checkouts', { timeout: 60_000 }, () => {
  it('removes a clean, pushed, day-old, unopened checkout and keeps a dirty, an unpushed and a recent one', () => {
    const { repo, worktree, gitdirOf, run } = setup()
    const done = worktree('done')
    const dirty = worktree('dirty')
    writeFileSync(join(dirty, 'README'), 'changed, never committed\n')
    const unpushed = worktree('unpushed')
    writeFileSync(join(unpushed, 'new.txt'), 'x\n')
    git(unpushed, 'add', 'new.txt')
    git(unpushed, 'commit', '-q', '-m', 'local only')
    const recent = worktree('recent')
    for (const w of [done, dirty, unpushed]) age(48, w, gitdirOf(w))

    const r = run()
    expect(r.rc).toBe(0)
    expect(r.out).toMatch(
      /checkouts removed 1, kept dirty 1, unpushed 1, recent 1, open 0, refused 0/
    )
    expect(existsSync(done)).toBe(false)
    expect(existsSync(join(dirty, 'README'))).toBe(true)
    expect(readFileSync(join(dirty, 'README'), 'utf8')).toBe('changed, never committed\n')
    expect(existsSync(join(unpushed, 'new.txt'))).toBe(true)
    expect(existsSync(recent)).toBe(true)
    // The removed checkout's branch is still on the remote.
    expect(git(repo, 'ls-remote', 'origin', 'b-done')).toContain('refs/heads/b-done')
    // Idempotent: a second run removes nothing more.
    expect(run().out).toMatch(/checkouts removed 0, /)
  })

  it('keeps a checkout a running process works in', () => {
    const { worktree, gitdirOf, run } = setup()
    const busy = worktree('busy')
    age(48, busy, gitdirOf(busy))
    const child = spawn('sleep', ['60'], { cwd: busy, stdio: 'ignore' })
    kids.push(child)
    const r = run()
    expect(r.out).toMatch(/checkouts removed 0, .* open 1,/)
    expect(existsSync(busy)).toBe(true)
  })

  it('keeps a checkout named in the open list (test seam)', () => {
    const { home, worktree, gitdirOf, run } = setup()
    const held = worktree('held')
    age(48, held, gitdirOf(held))
    const list = join(home, 'open.txt')
    writeFileSync(list, `${join(held, 'README')}\n`)
    const r = run({ OPS_TIDY_OPEN_PATHS: list })
    expect(r.out).toMatch(/checkouts removed 0, .* open 1,/)
    expect(existsSync(held)).toBe(true)
  })
})

describe('ops-workspace-tidy: transcripts', { timeout: 60_000 }, () => {
  it('compresses a transcript untouched for 7 days, readable with gunzip, and leaves a recent one', () => {
    const { home, run } = setup()
    const proj = join(home, '.claude', 'projects', '-home-ops-dev-x')
    mkdirSync(proj, { recursive: true })
    const old = join(proj, 'old-session.jsonl')
    const body = '{"type":"user","message":"hello"}\n{"type":"assistant","message":"hi"}\n'
    writeFileSync(old, body)
    age(24 * 9, old)
    const fresh = join(proj, 'fresh-session.jsonl')
    writeFileSync(fresh, '{"type":"user"}\n')

    const r = run()
    expect(r.rc).toBe(0)
    expect(r.out).toMatch(/transcripts compressed 1 /)
    expect(existsSync(old)).toBe(false)
    expect(existsSync(`${old}.gz`)).toBe(true)
    expect(execFileSync('gunzip', ['-c', `${old}.gz`], { encoding: 'utf8' })).toBe(body)
    expect(existsSync(fresh)).toBe(true)
    // Idempotent.
    expect(run().out).toMatch(/transcripts compressed 0 /)
  })

  it('leaves an old transcript a process holds open', () => {
    const { home, run } = setup()
    const proj = join(home, '.claude', 'projects', 'p')
    mkdirSync(proj, { recursive: true })
    const held = join(proj, 'held.jsonl')
    writeFileSync(held, '{}\n')
    age(24 * 9, held)
    const list = join(home, 'open.txt')
    writeFileSync(list, `${held}\n`)
    const r = run({ OPS_TIDY_OPEN_PATHS: list })
    expect(r.out).toMatch(/transcripts compressed 0 .* kept open 1,/)
    expect(existsSync(held)).toBe(true)
  })

  it('never touches the outbox, inbox, cases, workrunner folder or a repo outside agent checkouts', () => {
    const { home, run } = setup()
    const kept: string[] = []
    for (const top of [
      'outbox',
      'inbox',
      'cases',
      'workrunner',
      join('dev', 'example-repo', 'notes'),
    ]) {
      const d = join(home, top, 'example-matter')
      mkdirSync(d, { recursive: true })
      for (const name of ['session.jsonl', 'chronology.pdf', 'scan.png', 'mail.msg']) {
        writeFileSync(join(d, name), 'x')
        kept.push(join(d, name))
      }
      age(24 * 60, d)
    }
    run()
    for (const f of kept) expect(existsSync(f)).toBe(true)
  })

  it('logs its counts line', () => {
    const { home, run } = setup()
    run()
    expect(readFileSync(join(home, 'logs', 'workspace-tidy.log'), 'utf8')).toMatch(
      /tidy: transcripts compressed 0 .* checkouts removed 0/
    )
  })
})

const MB = 1024 * 1024

describe('ops-workspace-tidy: old task and archive folders', { timeout: 60_000 }, () => {
  /** An old task folder with one of everything the slimming step judges. */
  function plantTask(home: string, rel: string) {
    const d = join(home, rel)
    const mk = (p: string, body: string | Buffer = 'x') => {
      mkdirSync(join(d, p, '..'), { recursive: true })
      writeFileSync(join(d, p), body)
    }
    mk('answer-key.txt', 'the answer key\n')
    mk('facts.json', '{}')
    mk('notes.md', '# notes')
    mk('ledger.sqlite', 'db')
    mk('big-extract.txt', Buffer.alloc(6 * MB))
    mk('letter.docx', Buffer.alloc(1 * MB))
    mk('huge.docx', Buffer.alloc(11 * MB))
    mk('small.bin', Buffer.alloc(1 * MB))
    mk('large.bin', Buffer.alloc(6 * MB))
    mk('records/r1.pdf', 'pdf')
    mk('records/R2.PDF', 'pdf')
    mk('images/scan.TIFF', 'img')
    mk('images/p.jpeg', 'img')
    mk('mail/m.msg', 'msg')
    mk('mail/m.eml', 'eml')
    mk('bundle.zip', 'zip')
    mk('pv/bin/python', '')
    mk('pv/lib/site.txt', 'kept only if the venv were kept')
    mk('tools/env/bin/python', '')
    mk('tools/run.py', 'print(1)')
    mk('node_modules/a/index.js', '')
    mk('app/package.json', '{}')
    mk('app/readme.txt', 'inside a checkout')
    mk('repo/.git/HEAD', 'ref')
    mk('repo/x.txt', 'inside a checkout')
    age(24 * 30, d)
    return d
  }

  it('slims an old task folder to its text and data, keeping the answer key', () => {
    const { home, run } = setup()
    const d = plantTask(home, join('work', 'example-firm', 'job-1'))
    const r = run()
    expect(r.rc).toBe(0)
    expect(r.out).toMatch(/folders slimmed 1 \(files deleted 9, whole folders deleted 5, /)
    const keep = [
      'answer-key.txt',
      'facts.json',
      'notes.md',
      'ledger.sqlite',
      'big-extract.txt',
      'letter.docx',
      'small.bin',
      'tools/run.py',
    ]
    for (const f of keep) expect(existsSync(join(d, f)), f).toBe(true)
    expect(readFileSync(join(d, 'answer-key.txt'), 'utf8')).toBe('the answer key\n')
    const gone = [
      'huge.docx',
      'large.bin',
      'records',
      'images',
      'mail',
      'bundle.zip',
      'pv',
      'tools/env',
      'node_modules',
      'app',
      'repo',
    ]
    for (const f of gone) expect(existsSync(join(d, f)), f).toBe(false)
    // Idempotent: a second run deletes nothing more.
    expect(run().out).toMatch(/files deleted 0, whole folders deleted 0, empty folders removed 0/)
  })

  it('removes a folder the slimming leaves empty, and slims archive folders too', () => {
    const { home, run } = setup()
    const onlyPdfs = join(home, 'work', 'example-firm', 'job-2')
    mkdirSync(join(onlyPdfs, 'records'), { recursive: true })
    writeFileSync(join(onlyPdfs, 'records', 'a.pdf'), 'pdf')
    age(24 * 30, onlyPdfs)
    const arch = join(home, 'archive', 'old-copy')
    mkdirSync(arch, { recursive: true })
    writeFileSync(join(arch, 'chronology.pdf'), 'pdf')
    writeFileSync(join(arch, 'chronology.txt'), 'text')
    age(24 * 30, arch)
    run()
    expect(existsSync(onlyPdfs)).toBe(false)
    expect(existsSync(join(home, 'work', 'example-firm'))).toBe(true)
    expect(existsSync(join(arch, 'chronology.pdf'))).toBe(false)
    expect(existsSync(join(arch, 'chronology.txt'))).toBe(true)
  })

  it('keeps a recently touched folder whole', () => {
    const { home, run } = setup()
    const d = plantTask(home, join('work', 'example-firm', 'job-3'))
    writeFileSync(join(d, 'records', 'new-today.pdf'), 'pdf')
    const r = run()
    expect(r.out).toMatch(/folders slimmed 0 .* kept recent 1, kept open 0/)
    expect(existsSync(join(d, 'records', 'r1.pdf'))).toBe(true)
    expect(existsSync(join(d, 'pv', 'bin', 'python'))).toBe(true)
  })

  it('keeps a folder a running process has open', () => {
    const { home, run } = setup()
    const d = plantTask(home, join('work', 'example-firm', 'job-4'))
    const list = join(home, 'open.txt')
    writeFileSync(list, `${join(d, 'records', 'r1.pdf')}\n`)
    const r = run({ OPS_TIDY_OPEN_PATHS: list })
    expect(r.out).toMatch(/folders slimmed 0 .* kept recent 0, kept open 1/)
    expect(existsSync(join(d, 'records', 'r1.pdf'))).toBe(true)
  })
})
