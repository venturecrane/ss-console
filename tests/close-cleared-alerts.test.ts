/**
 * scripts/close-cleared-alerts.sh: an alert closes once its own check ran clean,
 * and nothing else does. `gh` is a stand-in that logs what it was asked to close.
 */
import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

import { afterEach, describe, expect, it } from 'vitest'

const SCRIPT = resolve(__dirname, '../scripts/close-cleared-alerts.sh')
const dirs: string[] = []
afterEach(() => {
  while (dirs.length) rmSync(dirs.pop()!, { recursive: true, force: true })
})

function run(
  titles: Record<number, string>,
  prefix: string,
  listFails = false,
  byPerson: number[] = []
) {
  const bin = mkdtempSync(join(tmpdir(), 'alerts-'))
  dirs.push(bin)
  const issues = Object.entries(titles).map(([n, title]) => ({
    number: Number(n),
    title,
    author: { login: byPerson.includes(Number(n)) ? 'a-person' : 'app/github-actions' },
  }))
  writeFileSync(join(bin, 'issues.json'), JSON.stringify(issues))
  writeFileSync(
    join(bin, 'gh'),
    `#!/bin/bash\nif [ "$2" = list ]; then ${listFails ? 'exit 1' : `cat '${bin}/issues.json'`}; else echo "$3" >> '${bin}/closed'; fi\n`
  )
  chmodSync(join(bin, 'gh'), 0o755)
  const r = spawnSync('bash', [SCRIPT, prefix], {
    env: {
      ...process.env,
      PATH: `${bin}:${process.env.PATH}`,
      GITHUB_SERVER_URL: 'https://example.test',
      GITHUB_REPOSITORY: 'o/r',
      GITHUB_RUN_ID: '1',
    },
  })
  const log = join(bin, 'closed')
  return {
    status: r.status,
    closed: existsSync(log) ? readFileSync(log, 'utf8').trim().split('\n').map(Number) : [],
  }
}

describe('close-cleared-alerts', () => {
  it("closes every dated alert of its own check and leaves every other check's", () => {
    const r = run(
      {
        1: 'R2 seat config drift 2026-11-13',
        2: 'R2 seat config drift 2026-10-28',
        3: 'R2 seat config refused by the image guard',
        4: 'Unaudited send detected 2026-11-11',
        5: 'R2 seat config drift 2026-11-13 is back, keep this one',
        6: 'Epic: R2 seat config drift 2026-11-13',
      },
      'R2 seat config drift'
    )
    expect(r).toEqual({ status: 0, closed: [1, 2] })
  })

  it('a list that could not be read fails, and closes nothing', () => {
    const r = run({ 1: 'R2 seat config drift 2026-11-13' }, 'R2 seat config drift', true)
    expect(r.status).not.toBe(0)
    expect(r.closed).toEqual([])
  })

  it('a rolling alert, whose title carries no date, closes too', () => {
    const r = run({ 1: 'Missing slots (rolling)', 2: 'Missing slots' }, 'Missing slots (rolling)')
    expect(r.closed).toEqual([1])
  })

  it('an issue a person opened under the same title is left alone', () => {
    const r = run({ 1: 'Alert 2026-11-13', 2: 'Alert 2026-11-12' }, 'Alert', false, [1])
    expect(r.closed).toEqual([2])
  })
})
