/**
 * The Captain-approval merge gate (scripts/captain-approval-proof.mjs), rule 1:
 * raising a spend limit and changing what a client is told about the
 * engagement are the Captain's calls, so the change carries his quoted words.
 *
 * Every value is invented. Each rule has a row that is held and a row that
 * passes (Law 12: the check must be able to fail).
 */
import { describe, it, expect } from 'vitest'
import {
  checkCaptainApproval,
  parseApproval,
  scanSpendRaises,
} from '../scripts/captain-approval-proof.mjs'

const SEAT = 'operator/customers/example-firm/customer.yaml'
const JOB = 'operator/runners/tasks/tasks/drafting/revise.py'
const SOW = 'src/lib/pdf/sow-template.tsx'

/** A patch that swaps `before` for `after` at line 10. */
function swap(before: string[], after: string[]): string {
  return [
    `@@ -9,${before.length + 1} +9,${after.length + 1} @@`,
    ' limits:',
    ...before.map((l) => `-${l}`),
    ...after.map((l) => `+${l}`),
  ].join('\n')
}

const CAP_RAISE = [
  { filename: SEAT, patch: swap(['  per_job_cap_usd: 25'], ['  per_job_cap_usd: 40']) },
]
const APPROVED = 'Raises the cap.\n\nCaptain approval: "yes, raise it to forty" (2026-12-10)\n'

describe('a spend limit raised (the planted violation)', () => {
  it('HOLDS a cap raise in seat config with no approval line', () => {
    const r = checkCaptainApproval({ body: 'Raises the cap for a long matter.', files: CAP_RAISE })
    expect(r.raises).toEqual([
      { file: SEAT, line: 10, what: 'raises per_job_cap_usd from 25 to 40' },
    ])
    expect(r.blocking).toHaveLength(1)
    expect(r.blocking[0]).toContain('Captain approval:')
  })

  it('PASSES the same change with his quoted words and the date', () => {
    const r = checkCaptainApproval({ body: APPROVED, files: CAP_RAISE })
    expect(r.applies).toBe(true)
    expect(r.blocking).toEqual([])
  })

  it('HOLDS a cap raise in task code', () => {
    const files = [
      { filename: JOB, patch: swap(['REVISE_CAP_USD = 10.0'], ['REVISE_CAP_USD = 25.0']) },
    ]
    expect(checkCaptainApproval({ body: '', files }).blocking).toHaveLength(1)
  })

  it('HOLDS a spend limit removed outright', () => {
    const files = [{ filename: SEAT, patch: swap(['  cost_cap_daily_cents: 5000'], []) }]
    const r = checkCaptainApproval({ body: '', files })
    expect(r.raises[0].what).toBe('removes the limit cost_cap_daily_cents (was 5000)')
    expect(r.blocking).toHaveLength(1)
  })

  it('is silent on a limit lowered, a limit added, and a limit moved unchanged', () => {
    const quiet = [
      swap(['  per_job_cap_usd: 40'], ['  per_job_cap_usd: 25']),
      swap([], ['  monthly_budget_usd: 300']),
      swap(['  per_job_cap_usd: 25'], ['  note: moved', '  per_job_cap_usd: 25']),
    ]
    for (const patch of quiet) {
      expect(scanSpendRaises([{ filename: SEAT, patch }])).toEqual([])
    }
  })

  it('is silent on limits that are not money, on tests, and off the client surface', () => {
    expect(
      scanSpendRaises([
        { filename: JOB, patch: swap(['READ_CAP_BYTES = 64'], ['READ_CAP_BYTES = 256']) },
        { filename: JOB, patch: swap(['TICK_BUDGET_SECONDS_X = 20'], ['WINDOW_CAP = 12']) },
        { filename: 'operator/runners/tasks/tests/test_revise.py', patch: CAP_RAISE[0].patch },
        { filename: 'scripts/thing.mjs', patch: CAP_RAISE[0].patch },
      ])
    ).toEqual([])
  })
})

describe('a limit moved to its other settings name', () => {
  const one = (before: string[], after: string[], filename = SEAT) =>
    scanSpendRaises([{ filename, patch: swap(before, after) }]).map((r) => r.what)

  it('is silent at the same amount, in either direction and in task code', () => {
    expect(one(['  per_job_cap_usd: 25'], ['  per_task_cap_usd: 25'])).toEqual([])
    expect(one(['  per_task_cap_usd: 25'], ['  per_job_cap_usd: 25'])).toEqual([])
    expect(one(['  per_job_cap_usd: 25'], ['  per_task_cap_usd: 25.0'], JOB)).toEqual([])
  })

  it('HOLDS any changed amount across the rename, and a raise under the new name', () => {
    expect(one(['  per_job_cap_usd: 25'], ['  per_task_cap_usd: 40'])).toEqual([
      'renames per_job_cap_usd to per_task_cap_usd and changes it from 25 to 40',
    ])
    expect(one(['  per_job_cap_usd: 25'], ['  per_task_cap_usd: 10'])).toHaveLength(1)
    expect(one(['  per_task_cap_usd: 25'], ['  per_task_cap_usd: 40'])).toEqual([
      'raises per_task_cap_usd from 25 to 40',
    ])
  })

  it('HOLDS a removal under the new name, and a rename to an unrelated limit', () => {
    expect(one(['  per_task_cap_usd: 25'], [])).toHaveLength(1)
    expect(one(['  per_job_cap_usd: 25'], ['  monthly_budget_usd: 25'])).toEqual([
      'removes the limit per_job_cap_usd (was 25)',
    ])
  })

  it('HOLDS a raise hidden among several limits renamed together', () => {
    const before = ['  per_job_cap_usd: 25', '  per_job_cap_usd: 40', '  per_job_cap_usd: 10']
    const same = before.map((l) => l.replace('job', 'task'))
    expect(one(before, same)).toEqual([])
    for (const i of before.keys()) {
      const raised = same.with(i, '  per_task_cap_usd: 60')
      expect(one(before, raised), `limit ${i}`).toHaveLength(1)
      // One limit left under the old word while the rest move.
      expect(one(before, same.with(i, '  per_job_cap_usd: 60')).length).toBeGreaterThan(0)
    }
  })

  it('still HOLDS two raises that shipped (5ebee3aaf in task code, cedf8c3c7 in seat config)', () => {
    const job = 'operator/document_deliverables/coordinator/seat_task.py'
    expect(one(['DEFAULT_CAP_USD = 20.0'], ['DEFAULT_CAP_USD = 30.0'], job)).toEqual([
      'raises DEFAULT_CAP_USD from 20 to 30',
    ])
    expect(one(['  monthly_budget_usd: 25'], ['  monthly_budget_usd: 100'])).toEqual([
      'raises monthly_budget_usd from 25 to 100',
    ])
  })
})

describe('what a client is told about the engagement', () => {
  const files = [
    {
      filename: SOW,
      patch: swap(['  Payment is due on signing.'], ['  Payment is due in thirds.']),
    },
  ]

  it('HOLDS a change to the statement of work text with no approval line', () => {
    const r = checkCaptainApproval({ body: 'Rewords the payment line.', files })
    expect(r.textFiles).toEqual([SOW])
    expect(r.blocking).toHaveLength(1)
  })

  it('PASSES it with the line', () => {
    expect(checkCaptainApproval({ body: APPROVED, files }).blocking).toEqual([])
  })
})

describe('the approval line', () => {
  it('needs his words in quotes and a date', () => {
    expect(parseApproval('Captain approval: "yes, add that check" (2026-12-10)').ok).toBe(true)
    expect(parseApproval('- **Captain approval:** “go ahead and raise it”, 2026-12-10').ok).toBe(
      true
    )
    expect(parseApproval('Captain approval: yes (2026-12-10)')).toEqual({
      present: true,
      ok: false,
    })
    expect(parseApproval('Captain approval: "yes, add that check"').ok).toBe(false)
    expect(parseApproval('Captain approval: "ok" (2026-12-10)').ok).toBe(false)
    expect(
      parseApproval('<!-- Captain approval: "his words here please" (2026-12-10) -->').present
    ).toBe(false)
    expect(parseApproval('No approval here.').present).toBe(false)
  })

  it('a present but empty line is HELD with the reason', () => {
    const r = checkCaptainApproval({ body: 'Captain approval: he said yes', files: CAP_RAISE })
    expect(r.blocking[0]).toContain('must quote his own words')
  })
})

describe('a change that is not his call', () => {
  it('is not read at all', () => {
    const r = checkCaptainApproval({
      body: '',
      files: [{ filename: JOB, patch: swap(['    return a'], ['    return b']) }],
    })
    expect(r).toMatchObject({ applies: false, blocking: [] })
  })
})

describe('a money limit in every form the tracked files use', () => {
  const held = (before: string, after: string, filename = JOB) =>
    scanSpendRaises([{ filename, patch: swap([before], [after]) }]).map((r) => r.what)
  const KIND = 'operator/packs/law_ca/kinds/demand_letter/kind.toml'

  it("HOLDS 64577e521's patch without his words, and passes it with them", () => {
    const files = [
      {
        filename: KIND,
        patch: [
          '@@ -25,7 +25,7 @@ type = "list"',
          ' required = false',
          ' ',
          ' [cost]',
          '-cap_micros = 30000000',
          '+cap_micros = 60000000',
          ' ',
          ' [help]',
          ' max_round_trips = 2',
        ].join('\n'),
      },
    ]
    const without = checkCaptainApproval({ body: 'The cap is $60, from $30.', files })
    expect(without.blocking[0]).toContain('raises cap_micros from 30000000 to 60000000')
    const body = 'The cap.\n\nCaptain approval: "yes to both" (2026-12-11)'
    expect(checkCaptainApproval({ body, files }).blocking).toEqual([])
  })

  it('HOLDS a raise and a removal in each form', () => {
    const forms: ((n: string) => string)[] = [
      (n) => `READ_CEILING_MICROS = ${n}`,
      (n) => `READ_CEILING_MICROS = ${n}  # a read's own limit`,
      (n) => `    cap_micros: int = ${n}`,
      (n) => `    cap_usd: float | None = ${n},`,
      (n) => `  run(key, cost_cap_micros=${n}, timeout_s=9)`,
      (n) => `  "stock_reader": { "first_fill_max_usd": ${n}, "recent_months": 24 },`,
      (n) => `  {"limits":{"max_cost_micros":${n},"timeout_s":1}}`,
      (n) => `export const maxDailyCents: number = ${n};`,
      (n) => `   --max-budget-usd ${n} \\`,
      (n) => `ALLOWANCE_USD="${n}"`,
      (n) => `JOB_CAP_MICROS = ${n} * 1_000_000`,
    ]
    for (const form of forms) {
      expect(held(form('5'), form('5_0')), form('5')).toHaveLength(1)
      expect(held(form('5'), '  gone = true'), form('5')).toHaveLength(1)
      expect(held(form('5_0'), form('5')), form('5')).toEqual([])
      expect(held(form('5'), form('5.0')), form('5')).toEqual([])
    }
  })

  it('HOLDS the one raised among several on a line', () => {
    const line = (a: number, b: number) => `{"max_cost_micros":${a},"budget_micros":${b}}`
    expect(held(line(10, 20), line(10, 30))).toEqual(['raises budget_micros from 20 to 30'])
  })

  it('HOLDS a raise beside a copy of the old amount, whatever the copy looks like', () => {
    const cases: [string[], string[], string][] = [
      [['CAP_USD = 5'], ['check(CAP_USD=5)', 'CAP_USD = 500'], 'raises CAP_USD from 5 to 500'],
      [
        ['per_job_cap_usd: 5'],
        ['demo: {per_job_cap_usd: 5}', 'per_job_cap_usd: 500'],
        'raises per_job_cap_usd from 5 to 500',
      ],
      [['CAP_USD = 5'], ['CAP_USD = 5; CAP_USD = 500'], 'raises CAP_USD from 5 to 500'],
      [['cap_usd: 5'], ['cap_usd: 1,000'], 'raises cap_usd from 5 to 1000'],
      // Its other settings word, and more than one removed: above the highest.
      [
        ['per_job_cap_usd: 5', 'per_job_cap_usd: 9'],
        ['per_job_cap_usd: 5', 'per_job_cap_usd: 9', 'per_task_cap_usd: 12'],
        'renames per_job_cap_usd to per_task_cap_usd and changes it from 9 to 12',
      ],
    ]
    for (const [before, after, what] of cases) {
      const found = scanSpendRaises([{ filename: SEAT, patch: swap(before, after) }])
      expect(
        found.map((r) => r.what),
        after.join(' / ')
      ).toEqual([what])
    }
  })

  it('is silent on copies at or under the old amount, and on a new limit under another name', () => {
    const after = ['CAP_USD = 5', 'check(CAP_USD=5)', 'low(CAP_USD=1)', 'NEW_CAP_USD = 90']
    expect(scanSpendRaises([{ filename: JOB, patch: swap(['CAP_USD = 5'], after) }])).toEqual([])
    expect(held('cap_usd: 1,000', 'cap_usd: 900')).toEqual([])
    expect(held('cap_usd: 1,000', 'cap_usd: 1000')).toEqual([])
  })

  it('is silent on a unit of time, prose in a comment, and a comparison', () => {
    const quiet = [
      ['MAX_WAIT_MICROSECONDS = 5', 'MAX_WAIT_MICROSECONDS = 50'],
      ['# cap_micros = 5', '# cap_micros = 50'],
      ['if cap_usd <= 5:', 'if cap_usd <= 50:'],
      ['CAP_USD = base  # was CAP_USD = 5', 'CAP_USD = base  # was CAP_USD = 50'],
    ]
    for (const [before, after] of quiet) expect(held(before, after), before).toEqual([])
  })
})
