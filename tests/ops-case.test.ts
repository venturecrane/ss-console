/**
 * ops-case-save and ops-case-replay: a missed task kept as a case in the client's
 * ops workspace, and its $0 replay (learning from misses,
 * operator/bin/miss-collect.py). Every id here is invented.
 *
 * What must hold: a case is codes only unless a task copy is given, and it is
 * kept until its report closes; a case with no task copy replays as exit 2
 * (never clean); a stage no registered replay covers is exit 4; ids and codes
 * that are not plain tokens are refused.
 */
import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const SAVE = join(REPO_ROOT, 'operator', 'ops-machine', 'bin', 'ops-case-save')
const REPLAY = join(REPO_ROOT, 'operator', 'ops-machine', 'bin', 'ops-case-replay')
const TASK = '01KTJ0BX0000000000000000B2'
// The replay registry is read by miss-collect.py, which needs PyYAML (the
// workspace's tasks venv has it). CI's verify job may not: that one test then
// says it is skipped and why, rather than passing on a python that cannot read.
const PY = process.env.SMD_TEST_PY ?? 'python3'
const HAS_YAML = spawnSync(PY, ['-c', 'import yaml']).status === 0

const dirs: string[] = []
afterEach(() => {
  while (dirs.length) rmSync(dirs.pop()!, { recursive: true, force: true })
})

function env(): { cases: string; vars: Record<string, string> } {
  const root = mkdtempSync(join(tmpdir(), 'ops-case-'))
  dirs.push(root)
  const vars: Record<string, string> = {}
  for (const [k, v] of Object.entries(process.env))
    if (v !== undefined && !k.startsWith('GIT_')) vars[k] = v
  Object.assign(vars, { OPS_CASES: join(root, 'cases'), OPS_REPO: REPO_ROOT, OPS_JOBS_PY: PY })
  return { cases: join(root, 'cases'), vars }
}

const save = (vars: Record<string, string>, ...args: string[]) =>
  execFileSync('bash', [SAVE, ...args], { env: vars }).toString()

describe('ops-case-save', () => {
  it('keeps codes only without a task copy, and refuses ids and codes that are not tokens', () => {
    const { cases, vars } = env()
    const out = save(
      vars,
      'save',
      'drafting',
      TASK,
      'kind=discovery_response',
      'stage=find',
      'code=served_none',
      'sub=none_found'
    )
    expect(out.trim()).toBe(`SAVED drafting ${TASK} job=no final=no`)
    const miss = JSON.parse(readFileSync(join(cases, 'drafting', TASK, 'miss.json'), 'utf8'))
    expect(miss).toMatchObject({
      lane: 'drafting',
      job: TASK,
      stage: 'find',
      code: 'served_none',
      sub: 'none_found',
    })
    expect(spawnSync('bash', [SAVE, 'save', 'drafting', '../x'], { env: vars }).status).toBe(2)
    expect(
      spawnSync('bash', [SAVE, 'save', 'drafting', TASK, 'code=Not A Code'], { env: vars }).status
    ).toBe(2)
  })

  it('keeps the task copy until the case is dropped', () => {
    const { cases, vars } = env()
    const job = mkdtempSync(join(tmpdir(), 'ops-case-job-'))
    dirs.push(job)
    writeFileSync(join(job, 'state.json'), '{}')
    expect(save(vars, 'save', 'drafting', TASK, 'code=served_none', '--job', job)).toContain(
      'job=yes'
    )
    expect(existsSync(join(cases, 'drafting', TASK, 'job', 'state.json'))).toBe(true)
    save(vars, 'drop', 'drafting', TASK)
    expect(existsSync(join(cases, 'drafting', TASK))).toBe(false)
  })
})

describe('ops-case-replay', () => {
  it('a case with no task copy is exit 2, never clean', () => {
    const { vars } = env()
    save(
      vars,
      'save',
      'drafting',
      TASK,
      'kind=discovery_response',
      'stage=find',
      'code=served_none'
    )
    const r = spawnSync('bash', [REPLAY, 'drafting', TASK], { env: vars })
    expect(r.status).toBe(2)
    expect(r.stdout.toString()).toMatch(
      new RegExp(`^REPLAY drafting ${TASK} exit=2 release=\\S+ why=no_job_copy`)
    )
  })

  it.skipIf(!HAS_YAML)('a stage no registered replay covers is exit 4 (needs PyYAML)', () => {
    const { cases, vars } = env()
    save(
      vars,
      'save',
      'drafting',
      TASK,
      'kind=discovery_response',
      'stage=compose',
      'code=audit_unrepaired'
    )
    mkdirSync(join(cases, 'drafting', TASK, 'job'))
    const r = spawnSync('bash', [REPLAY, 'drafting', TASK], { env: vars })
    expect(r.status).toBe(4)
    expect(r.stdout.toString()).toContain('why=replay_gap')
  })
})
