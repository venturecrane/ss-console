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
const JOB = 'operator/runners/jobs/jobs/drafting/revise.py'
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

  it('HOLDS a cap raise in job code', () => {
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
        { filename: 'operator/runners/jobs/tests/test_revise.py', patch: CAP_RAISE[0].patch },
        { filename: 'scripts/thing.mjs', patch: CAP_RAISE[0].patch },
      ])
    ).toEqual([])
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
