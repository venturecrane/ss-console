/**
 * What an image already on a Machine asks of the checkout, and that this checkout answers.
 *
 * A workspace and smd-ops run the image they were deployed with and pull main by themselves. So a folder moved in main
 * is moved under an image nobody redeploys: each path of the checkout that image names, each program it asks the
 * launcher for, and each thing the checkout's own code runs in the image, must be there after the pull. Read off the
 * files the image is built from, never off a list kept here: what an image of tomorrow asks is covered too.
 */
import { spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, describe, expect, it } from 'vitest'
import { oldNames } from './_support/workspace-bin'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const OPS = join(ROOT, 'operator', 'ops-machine')
const DOCKERFILE = readFileSync(join(OPS, 'Dockerfile'), 'utf8')
/** Each `COPY <from> <to>` of the image, as from (in this folder) and to (in the image). */
const COPIES = [...DOCKERFILE.matchAll(/^COPY\s+(?!--)(\S+)\s+(\S+)$/gm)].map((m) => [m[1], m[2]])
const scratch = mkdtempSync(join(tmpdir(), 'ops-image-checkout-'))
afterAll(() => rmSync(scratch, { recursive: true, force: true }))

function baked(): string[] {
  return COPIES.map(([from]) => join(OPS, from)).flatMap((p) =>
    statSync(p).isDirectory() ? readdirSync(p).map((f) => join(p, f)) : [p]
  )
}

/** Each file or folder of the checkout a text names: what follows the checkout's root, a glob's fixed part. */
function paths(text: string): string[] {
  const at = /(?<![\w.-])(?:operator|docs|tests)\/[\w./-]*[\w/]|\.claude\/bin\/[\w-]+/g
  return [...text.matchAll(at)].map((m) => m[0])
}

/** The launcher run in this checkout with a python that only says what it was given. */
function launched(args: string[]): string {
  const r = spawnSync(join(OPS, 'run'), args, {
    encoding: 'utf8',
    env: { PATH: '/usr/bin:/bin', HOME: scratch, OPS_PY: '/bin/echo' },
  })
  expect(r.stderr).toBe('')
  return r.stdout.trim()
}

describe('a checkout pulled under an image already deployed', () => {
  it('has every file and folder the image names in it', () => {
    const asked = new Map<string, string>()
    for (const f of baked())
      for (const p of paths(readFileSync(f, 'utf8'))) asked.set(p, relative(OPS, f))
    expect([...asked.keys()]).toEqual(
      expect.arrayContaining([
        'operator/ops-machine/run',
        'operator/ops-machine/workspaces.json',
        'operator/bin/work-health.py',
        'operator/ops-machine/bin/ops-workspace-size',
        'operator/connectors/_contract',
        '.claude/bin/register',
      ])
    )
    expect([...asked].filter(([p]) => !existsSync(join(ROOT, p)))).toEqual([])
  })

  // MUTATION: point one name of the launcher at a module that is not there.
  it('starts every program the image asks the launcher for, from a file that is there', () => {
    const names = new Set<string>()
    for (const f of baked()) {
      const text = readFileSync(f, 'utf8')
      for (const m of text.matchAll(/"\$(?:RUN|run)" "?([a-z][a-z-]*)/g)) names.add(m[1])
      for (const m of text.matchAll(/^\s*driver=(\S+)$/gm)) names.add(m[1])
    }
    // what installs, answers a question, or runs what it is given has its own tests (ops-run, the venv's)
    const plain = new Set([
      'tasks-venv',
      'path',
      'says',
      'in-use',
      'ready',
      'case-replay',
      'take-wall',
    ])
    const started = [...names].filter((n) => !plain.has(n) && n !== 'candidates')
    expect(started.length).toBeGreaterThan(5)
    const missing = started.filter((name) => {
      const said = launched([name, 'x'])
      const file =
        /-m ([\w.]+)/.exec(said)?.[1].replaceAll('.', '/').concat('.py') ?? said.split(' ')[0]
      return !existsSync(join(ROOT, 'operator', file))
    })
    expect(missing).toEqual([])
    expect(launched(['ready'])).toBe('')
  })

  it("starts smd-ops's pickup with the system's python, which finds its settings", () => {
    const r = spawnSync(join(OPS, 'run'), ['candidates', '--help'], {
      encoding: 'utf8',
      env: { PATH: process.env.PATH, HOME: scratch },
    })
    expect([r.status, r.stderr]).toEqual([0, ''])
    const pickup = join(ROOT, 'operator/document_deliverables/pickup')
    const settings = spawnSync(
      'python3',
      ['-B', '-c', 'import candidates; print(candidates.DEFAULT_WORKSPACES)'],
      {
        encoding: 'utf8',
        env: { PATH: process.env.PATH, PYTHONPATH: pickup },
      }
    )
    expect(settings.stdout.trim()).toBe(join(OPS, 'workspaces.json'))
  })

  it('runs nothing in the image that the image does not have: the walled agent, and its no-network runner', () => {
    const code = readFileSync(
      join(ROOT, 'operator/document_deliverables/support/worker_cli.py'),
      'utf8'
    )
    const said = [...code.matchAll(/^WALLED_(?:AGENT|OFFLINE) = .*$/gm)].flatMap(
      (m) => m[0].match(/\/opt\/ops\/[\w/-]+/g) ?? []
    )
    expect(said).toEqual(['/opt/ops/bin/walled-agent', '/opt/ops/walled/offline'])
    const olds = new Map(oldNames())
    const there = (at: string) =>
      COPIES.some(
        ([from, to]) =>
          to === at ||
          (to.endsWith('/') &&
            at.startsWith(to) &&
            existsSync(join(OPS, from, at.slice(to.length))))
      )
    expect(said.filter((p) => !there(p))).toEqual([])
    expect(said.filter((p) => olds.has(p.split('/').at(-1) ?? ''))).toEqual([]) // by its own name, not a link's
  })

  it('has every setting the image reads of a client in the workspaces file', () => {
    const file = JSON.parse(readFileSync(join(OPS, 'workspaces.json'), 'utf8')) as {
      workspaces: Record<string, Record<string, unknown>>
    }
    const spaces = Object.values(file.workspaces)
    const keys = new Set<string>()
    for (const f of baked())
      for (const m of readFileSync(f, 'utf8').matchAll(
        /(?:workspaces\[\$\w+\]|\.value|\| )\.((?:eight|workrunner|monitor)(?:\.[a-z_]+)?)/g
      ))
        keys.add(m[1])
    expect([...keys].sort()).toEqual(['eight.ready_made', 'monitor', 'workrunner.enabled_kinds'])
    const has = (w: Record<string, unknown>, key: string) =>
      key
        .split('.')
        .reduce<unknown>((at, k) => (at as Record<string, unknown> | undefined)?.[k], w) !==
      undefined
    expect([...keys].filter((k) => !spaces.some((w) => has(w, k)))).toEqual([])
  })
})
