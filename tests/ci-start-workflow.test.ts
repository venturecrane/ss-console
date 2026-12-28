/**
 * scripts/ci-start-workflow.sh: a release step starts the next run unless one is
 * really waiting to begin (2026-12-27).
 *
 * From 2026-12-07 GitHub kept one release-tick run `queued` and never ran it. Five
 * copies of the guard took any queued run as covering the change, so no Deploy and
 * no finished ring started the next step, and nothing failed.
 *
 * `gh` is a stub on PATH answering each status from a fixture and logging its
 * dispatches; the script and its jq run for real. What would make this false: a
 * workflow that starts a run by hand again, or a limit shorter than a real wait.
 */
import { execFileSync } from 'node:child_process'
import { chmodSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { parse } from 'yaml'

const SCRIPT = resolve('scripts/ci-start-workflow.sh')
const WORKFLOWS = resolve('.github/workflows')
const TARGETS = ['release-tick.yml', 'deploy.yml']

const GH = `#!/usr/bin/env bash
if [ "$1 $2" = "workflow run" ]; then echo "$*" >> "$STUB/started"; exit 0; fi
while [ $# -gt 0 ]; do
  case "$1" in --status) s="$2" ;; --workflow) w="$2" ;; esac
  shift
done
echo "$w $s" >> "$STUB/asked"
[ -f "$STUB/$s" ] || { echo "HTTP 502" >&2; exit 1; }
cat "$STUB/$s"
`

const dirs: string[] = []
afterEach(() => dirs.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true })))

const agedMinutes = (...ages: number[]): string =>
  JSON.stringify(
    ages.map((m, i) => ({
      databaseId: 100 + i,
      createdAt: new Date(Date.now() - m * 60_000).toISOString().replace(/\.\d+Z$/, 'Z'),
    }))
  )

/** Runs the script; a status left out is one GitHub does not answer. */
function start(workflow: string, answers: { queued?: string; pending?: string }): string[] {
  const dir = mkdtempSync(join(tmpdir(), 'ci-start-workflow-'))
  dirs.push(dir)
  writeFileSync(join(dir, 'gh'), GH)
  chmodSync(join(dir, 'gh'), 0o755)
  for (const file of ['started', 'asked']) writeFileSync(join(dir, file), '')
  for (const [status, body] of Object.entries(answers)) writeFileSync(join(dir, status), body)
  execFileSync('bash', [SCRIPT, workflow], {
    env: {
      ...process.env,
      PATH: `${dir}:${process.env.PATH}`,
      STUB: dir,
      GITHUB_REPOSITORY: 'o/r',
    },
    stdio: 'pipe',
  })
  const lines = (file: string) => readFileSync(join(dir, file), 'utf8').split('\n').filter(Boolean)
  expect(lines('asked').every((l) => l.startsWith(`${workflow} `))).toBe(true)
  return lines('started')
}

describe.each(TARGETS)('starting %s', (workflow) => {
  const STARTED = [`workflow run ${workflow} --repo o/r --ref main`]
  const none = '[]'

  it.each([
    ['no run is waiting', { queued: none, pending: none }],
    ['a queued run is weeks old', { queued: agedMinutes(29_000), pending: none }],
    ['a pending run is older than any real wait', { queued: none, pending: agedMinutes(200) }],
    ['several old runs are left over', { queued: agedMinutes(29_000, 400), pending: none }],
    ['GitHub does not answer', {}],
    ['GitHub answers for queued only', { queued: none }],
    ['the answer is empty', { queued: '', pending: '' }],
    ['the answer is not runs', { queued: '{"message":"Server Error"}', pending: none }],
    [
      'a run carries no readable time',
      { queued: '[{"databaseId":1,"createdAt":""}]', pending: none },
    ],
  ])('starts one when %s', (_what, answers) => {
    expect(start(workflow, answers)).toEqual(STARTED)
  })

  it.each([
    ['a fresh queued run', { queued: agedMinutes(1), pending: none }],
    ['a fresh pending run', { queued: none, pending: agedMinutes(1) }],
    ['a run waiting out a whole tick', { queued: none, pending: agedMinutes(150) }],
    ['a fresh run beside an old one', { queued: agedMinutes(29_000, 2), pending: none }],
    [
      'a fresh pending run behind an old queued one',
      { queued: agedMinutes(29_000), pending: agedMinutes(3) },
    ],
  ])('leaves it to %s', (_what, answers) => {
    expect(start(workflow, answers)).toEqual([])
  })
})

interface Job {
  'timeout-minutes'?: number
  steps?: { name?: string; run?: string }[]
}
const jobsOf = (file: string): Record<string, Job> =>
  (parse(readFileSync(join(WORKFLOWS, file), 'utf8')) as { jobs?: Record<string, Job> }).jobs ?? {}

describe('the rule has one home', () => {
  it('waits longer than the tick ahead of it can run', () => {
    const limit = Number(/^MAX_WAIT_S=(\d+)$/m.exec(readFileSync(SCRIPT, 'utf8'))?.[1])
    const timeout = jobsOf('release-tick.yml').tick['timeout-minutes'] ?? Infinity
    expect(limit).toBeGreaterThan(timeout * 60)
  })

  it('no workflow starts a run, or asks what is waiting, by itself', () => {
    // `gh workflow run`, the REST dispatch, and a query for waiting runs in any spelling.
    const own = /gh workflow run|\/dispatches\b|status[= "']+(queued|pending)\b/
    expect(own.test('gh run list --workflow x.yml --status=pending')).toBe(true)
    const found: string[] = []
    for (const file of readdirSync(WORKFLOWS).filter((f) => /\.ya?ml$/.test(f)))
      for (const [job, body] of Object.entries(jobsOf(file)))
        for (const step of body.steps ?? [])
          if (own.test(step.run ?? '')) found.push(`${file} ${job}: ${step.name}`)
    expect(found, 'call scripts/ci-start-workflow.sh instead').toEqual([])
  })

  it('five steps call it', () => {
    const calls = TARGETS.flatMap((file) =>
      Object.values(jobsOf(file)).flatMap((j) =>
        (j.steps ?? []).filter((s) => s.run?.includes('scripts/ci-start-workflow.sh'))
      )
    )
    expect(calls).toHaveLength(5)
  })
})
