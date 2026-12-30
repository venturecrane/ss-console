/**
 * The /sos status lines (.claude/hooks/lib/sos-brief.mjs): what each says, and
 * that a source which could not be read never looks like one with nothing in it.
 * Every slug and date here is invented.
 */
import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

import * as sos from '../.claude/hooks/lib/sos-brief.mjs'

const TODAY = '2026-12-15'
const row = (client: string, move: string, age_days = 1, due_at: string | null = null) => ({
  client,
  move,
  age_days,
  due_at,
})

describe('[owed]', () => {
  it('totals only what is ours and keeps the rest as separate numbers', () => {
    const rows = [
      row('acme', 'ours', 9),
      row('acme', 'ours', 30),
      row('birch', 'ours', 2),
      row('acme', 'theirs', 80),
      row('birch', 'delivered'),
    ]
    expect(sos.owedLine(rows, TODAY)).toBe(
      '[owed] 3 ours across 2 clients (acme 2, birch 1). Oldest 30d. 1 waiting on the client or a vendor. 1 delivered, certifying tonight. None dated.'
    )
  })

  it('names an overdue date whoever moves next, and never calls waiting work ours', () => {
    expect(sos.owedLine([row('acme', 'theirs', 5, '2026-12-14')], TODAY)).toBe(
      '[owed] nothing ours. 1 waiting on the client or a vendor. 1 overdue.'
    )
    expect(sos.owedLine([row('acme', 'theirs', 5, TODAY)], TODAY)).not.toContain('overdue')
    expect(sos.owedLine([], TODAY)).toBe('')
  })
})

describe('[fixes]', () => {
  it('leads with new and recurred causes and dates the oldest report', () => {
    const list = [
      '=== 20261205T0900.txt',
      '- a triage proposal',
      '=== 20261214T0900-lane--a.txt',
      '- NEW CAUSE lane--a (2 misses)',
      '=== 20261214T0901-lane--b.txt',
      '- RECURRED lane--b (1 miss)',
    ].join('\n')
    expect(sos.fixesLine(list, TODAY)).toContain(
      '[fixes] 1 new cause(s), 1 recurred; 3 report(s) in all, oldest 10d.'
    )
  })

  it('says nothing only when the tool said there are none', () => {
    expect(sos.fixesLine('No fixes waiting.\n', TODAY)).toBe('')
    expect(() => sos.fixesLine('', TODAY)).toThrow(/did not say there are none/)
  })
})

it('[review] names each rule past its date, not one due today', () => {
  const doc = [
    '  - id: early',
    '    review: 2026-12-01',
    '  - id: today',
    `    review: ${TODAY}`,
    '  - id: late',
    '    review: 2026-12-14',
  ].join('\n')
  expect(sos.reviewLine(doc, TODAY)).toContain('past due: early late.')
})

it('[law] shows from the day the court-date check is due, and says so when the date is gone', () => {
  const file = readFileSync('operator/runners/tasks/tasks/litigation/courtdays.py', 'utf8')
  expect(sos.lawLine(file, TODAY)).toBe('')
  expect(sos.lawLine('LAW_CHECK_DUE = "2030-02-01"\n', '2030-02-01')).toContain(
    'check due 2030-02-01.'
  )
  expect(() => sos.lawLine('nothing here', TODAY)).toThrow('LAW_CHECK_DUE')
})

it('[deps] counts open updates and dates the oldest', () => {
  const prs = [{ createdAt: '2026-12-01T00:00:00Z' }, { createdAt: '2026-10-06T00:00:00Z' }]
  expect(sos.depsLine(prs)).toContain('2 package update(s) open, oldest 2026-10-06.')
  expect(sos.depsLine([])).toBe('')
})

it('a source that fails says so on its own line and the others still print', async () => {
  const lines = await sos.brief(TODAY, {
    owed: async () => '[owed] nothing ours.',
    fixes: async () => {
      throw new Error('could not read smd-ops')
    },
  })
  expect(lines).toEqual([
    '[owed] nothing ours.',
    '[fixes] could not be read: could not read smd-ops',
  ])
})
