/**
 * .claude/bin/ops-fixes over a local directory (OPS_FIXES_DIR): both writers'
 * names are counted and listed; a miss-collector report is shown only while
 * every line keeps the collector's grammar; `causes <lane>` prints that lane's
 * open causes with their replay; `done` clears triage files and refuses the
 * collector's, which close by code. Every id here is invented.
 */
import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const OPS_FIXES = fileURLToPath(new URL('../.claude/bin/ops-fixes', import.meta.url))
const JOB = '01KTJ0BX0000000000000000A1'
const SLUG = 'drafting--discovery_response--stop--find--served_none--none_found'
const REPORT = [
  'FIXES (miss collector)',
  `- NEW CAUSE ${SLUG} (2 misses)`,
  'collector: miss-collect',
  `slug: ${SLUG}`,
  'lane: drafting',
  'kind: discovery_response',
  'event: stop',
  'stage: find',
  'code: served_none',
  'sub: none_found',
  'status: new',
  'count: 2',
  'seats: seat-a',
  `jobs: ${JOB}`,
  'release: unknown',
  'fixed_in: -',
  `replay: ops-case-replay drafting ${JOB}`,
  'queued: -',
  'replayed: -',
].join('\n')

const dirs: string[] = []
afterEach(() => {
  while (dirs.length) rmSync(dirs.pop()!, { recursive: true, force: true })
})

function fixes(files: Record<string, string>): string {
  const dir = mkdtempSync(join(tmpdir(), 'ops-fixes-'))
  dirs.push(dir)
  for (const [name, text] of Object.entries(files)) writeFileSync(join(dir, name), text + '\n')
  return dir
}

const run = (dir: string, ...args: string[]) => {
  const r = spawnSync('bash', [OPS_FIXES, ...args], { env: { ...process.env, OPS_FIXES_DIR: dir } })
  return { status: r.status, out: r.stdout.toString(), err: r.stderr.toString() }
}

describe('ops-fixes', () => {
  it('counts and lists both writers, and names a collector file that left the grammar without showing it', () => {
    const edited = REPORT.replace('kind: discovery_response', 'kind: Smithfield v. Ornery')
    const dir = fixes({
      '20261201T0900.txt': 'FIXES\n- a triage proposal',
      [`20261202T1500-${SLUG}.txt`]: REPORT,
      '20261202T1600-drafting--x--stop--x--x--x.txt': edited,
    })
    expect(run(dir, 'count').out.split(' ')[0]).toBe('3')
    const { out, status } = run(dir, 'list')
    expect(status).toBe(0)
    expect(out).toContain('- a triage proposal')
    expect(out).toContain(`- NEW CAUSE ${SLUG} (2 misses)`)
    expect(out).toContain(
      "20261202T1600-drafting--x--stop--x--x--x.txt (not shown: a line outside the collector's grammar)"
    )
    expect(out).not.toContain('Smithfield')
  })

  it("causes <lane> prints that lane's causes with their replay", () => {
    const dir = fixes({ [`20261202T1500-${SLUG}.txt`]: REPORT, '20261201T0900.txt': 'triage' })
    expect(run(dir, 'causes', 'drafting').out).toBe(
      `new ${SLUG} replay: ops-case-replay drafting ${JOB}\n`
    )
    expect(run(dir, 'causes', 'medchron').out).toBe('')
    expect(run(dir, 'causes', '../x').status).toBe(1)
  })

  it('done clears a triage file and refuses a collector file', () => {
    const collector = `20261202T1500-${SLUG}.txt`
    const dir = fixes({ [collector]: REPORT, '20261201T0900.txt': 'triage' })
    expect(run(dir, 'done', '20261201T0900.txt').out).toBe('cleared 20261201T0900.txt\n')
    expect(existsSync(join(dir, '20261201T0900.txt'))).toBe(false)
    const r = run(dir, 'done', collector)
    expect(r.status).toBe(1)
    expect(r.err).toContain('closes by code')
    expect(existsSync(join(dir, collector))).toBe(true)
  })

  it('an unreadable directory fails loudly, never as zero', () => {
    const r = run(join(tmpdir(), 'ops-fixes-does-not-exist'), 'count')
    expect(r.status).toBe(1)
    expect(r.err).toContain('could not read')
  })

  // A stand-in `fly`: lists `names`, then sends the files in `dir` as the real
  // machine does, and logs one line per connection.
  function overFly(dir: string, names: string[]) {
    const bin = mkdtempSync(join(tmpdir(), 'ops-fly-'))
    dirs.push(bin)
    const log = join(bin, 'calls')
    writeFileSync(
      join(bin, 'fly'),
      `#!/bin/bash\necho x >> '${log}'\ncase "$*" in *tar*) cd '${dir}' && tar czf - ./*.txt | base64;; *) printf '%s\\n' reachable ${names.join(' ')};; esac\n`
    )
    chmodSync(join(bin, 'fly'), 0o755)
    const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}` }
    delete env.OPS_FIXES_DIR
    const r = spawnSync('bash', [OPS_FIXES, 'list'], { env })
    return {
      status: r.status,
      out: r.stdout.toString(),
      calls: readFileSync(log, 'utf8').trim().split('\n').length,
    }
  }

  it('reads any number of reports over two connections', () => {
    const files = Object.fromEntries(
      Array.from({ length: 30 }, (_, i) => [`20261201T09${10 + i}.txt`, `proposal ${i}`])
    )
    const r = overFly(fixes(files), Object.keys(files))
    expect(r.status).toBe(0)
    expect(r.out.match(/^=== /gm)).toHaveLength(30)
    expect(r.out).toContain('proposal 29')
    expect(r.calls).toBe(2)
  })

  it('a listed report that did not arrive fails the read, never a shorter list', () => {
    const r = overFly(fixes({ '20261201T0900.txt': 'a' }), [
      '20261201T0900.txt',
      '20261201T0901.txt',
    ])
    expect(r.status).toBe(1)
    expect(r.out).toBe('')
  })
})
