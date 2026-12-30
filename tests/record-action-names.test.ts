/**
 * The Record's action names said `JOB` for one task; new entries take new names and
 * past entries keep the name they were written under. Every page and filter must
 * read an entry the same way under either name, and what is copied out of the
 * Record must carry the stored one, because the entry's hash covers it.
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { bothActions, currentAction } from '../src/lib/operator/work-kinds.generated'
import {
  activityDisposition,
  clientSummaryFor,
  isClientVisibleAction,
  isWithheldEntry,
  mappedActionsForCategories,
} from '../src/lib/portal/operator/activity-language'
import {
  type AuditEntry,
  buildAuditListPage,
  parseAuditListParams,
} from '../src/lib/portal/operator/audit'
import {
  parseObjectAuditRows,
  scopeToRef,
  toObjectAuditCsv,
} from '../src/lib/portal/operator/object-audit-record'

const { renamed } = JSON.parse(
  readFileSync(resolve('operator/contracts/audit-action-vocabulary.json'), 'utf-8')
) as { renamed: Record<string, string> }

/** Names no list declares: only on past entries, or of a kind of work that does not exist. */
const UNDECLARED: Record<string, string> = {
  CASEFILE_JOB_SUBMITTED: 'CASEFILE_TASK_SUBMITTED',
  CASEFILE_JOB_DELIVERED: 'CASEFILE_TASK_DELIVERED',
  DRAFTING_JOB_QUEUED: 'DRAFTING_TASK_QUEUED',
  RECORDS_JOB_REVIEW: 'RECORDS_TASK_REVIEW',
  LIBRARY_SETUP_JOB_ADDED: 'LIBRARY_SETUP_TASK_ADDED',
  INVOICES_JOB_LANE_HELD: 'INVOICES_TASK_KIND_HELD',
  ENTITLEMENT_REVOKED: 'PERMISSION_REVOKED',
}
const PAIRS = [...Object.entries(renamed), ...Object.entries(UNDECLARED)]

const entry = (action: string, at = 0): AuditEntry => ({
  id: `e-${at}`,
  ts: `2026-12-27T00:0${at}:00Z`,
  actor: 'agent',
  actorRole: 'agent',
  action,
  target: 'M-1',
  decision: null,
  reason: null,
  skill: null,
})

const query = (search: string) => parseAuditListParams(new URLSearchParams(search))

describe('the rule, as the console holds it', () => {
  it.each(PAIRS)('%s and %s are one action', (old, now) => {
    expect([currentAction(old), currentAction(now)]).toEqual([now, now])
    expect([bothActions(old), bothActions(now)]).toEqual([
      [old, now],
      [old, now],
    ])
  })

  it.each(['REPLY_SENT', 'JOB_HELD', '_JOB_', 'A_JOB_HELD\n', ''])('leaves %j alone', (name) => {
    expect(currentAction(name)).toBe(name)
    expect(bothActions(name)).toEqual([name])
  })
})

describe('the client reads the same thing under either name', () => {
  it.each(PAIRS)('%s and %s', (old, now) => {
    expect(clientSummaryFor(entry(now))).toBe(clientSummaryFor(entry(old)))
    expect(activityDisposition(now)).toBe(activityDisposition(old))
    expect(isClientVisibleAction(now)).toBe(isClientVisibleAction(old))
    expect(isWithheldEntry(entry(now))).toBe(isWithheldEntry(entry(old)))
  })

  // One task, first entry to last. Which entries carry the new name is the only difference.
  const TASK = ['SUBMITTED', 'LANE_HELD', 'RUNNING', 'PROGRESS', 'DELIVERED']
  const feed = (isNew: (step: number) => boolean) => {
    const history = TASK.map((rest, i) => {
      const old = `DRAFTING_JOB_${rest}`
      return entry(isNew(i) ? currentAction(old) : old, i)
    })
    const params = {
      ...query('sort=ts_asc'),
      actions: mappedActionsForCategories(['configuration']),
    }
    const page = buildAuditListPage(
      history.filter((e) => isClientVisibleAction(e.action)),
      params
    )
    return page.rows.map((e) => clientSummaryFor(e))
  }

  it.each([
    ['all old', () => false],
    ['all new', () => true],
    ['submitted under the old name, delivered under the new', (i: number) => i === 4],
    ['changed over while it waited', (i: number) => i >= 2],
  ])('one finished task: %s', (_, isNew) => {
    expect(feed(isNew)).toEqual([
      'Started drafting a document for a matter',
      'Is drafting a document',
      'Filed a drafted document on the matter',
    ])
  })
})

describe('the action filter', () => {
  const rows = [
    entry('DEMAND_JOB_DELIVERED', 1),
    entry('DEMAND_TASK_DELIVERED', 2),
    entry('DEMAND_TASK_FAILED', 3),
  ]

  it.each(['DEMAND_JOB_DELIVERED', 'DEMAND_TASK_DELIVERED'])(
    '?action=%s finds the entries stored under both names, and no others',
    (name) => {
      const found = buildAuditListPage(rows, query(`action=${name}&sort=ts_asc`)).rows
      expect(found).toEqual(rows.slice(0, 2))
    }
  )

  it('an old ?action=ENTITLEMENT_CHANGED address still shows only the permission changes', () => {
    const changed = entry('PERMISSION_CHANGED', 4)
    const found = buildAuditListPage([...rows, changed], query('action=ENTITLEMENT_CHANGED')).rows
    expect(found).toEqual([changed])
  })

  it('still drops a name no list declares', () => {
    expect(query('action=INVOICES_TASK_DELIVERED').actions).toEqual([])
  })
})

describe('the Record download', () => {
  it.each(['MEDCHRON_JOB_LANE_HELD', 'MEDCHRON_TASK_KIND_HELD'])(
    'carries %s exactly as stored, beside its hash',
    (stored) => {
      const raw = { id: 'r1', ts: '2026-12-27T00:00:00Z', actor: 'agent', matter_ref: 'M-1' }
      const rows = parseObjectAuditRows([{ ...raw, action_type: stored, row_hash: 'abc123' }])
      const csv = toObjectAuditCsv(scopeToRef(rows, { ref: 'M-1', from: null, to: null }))
      expect(csv).toContain(`,${stored},`)
      expect(csv).toContain(',abc123,')
    }
  )
})
