/**
 * Chronology tasks read (routine 11, ss#2614). The four properties the
 * admin page rests on: a dark read path performs no read, a malformed row is
 * dropped rather than invented, an unreachable seat reports unreachable, and
 * the month's totals count delivered tasks only.
 */

import { describe, it, expect } from 'vitest'
import {
  allowanceFromPersonas,
  loadChronologyTasksView,
  monthTotals,
  parseCreditRow,
  parseTaskRow,
} from '../src/lib/admin/medchron-tasks-read'
import { cycleWindow } from '../src/lib/admin/cycle-window'

/** The calendar-month window for a `YYYY-MM`, which is what these cases mean:
 * an unanchored seat meters exactly as it always did. The cycle cases live in
 * tests/cycle-window.test.ts against the shared fixture. */
const monthOf = (ym: string) => cycleWindow(`${ym}-15T12:00:00.000Z`)

const ACTOR = { actor: 'captain@smd.services', actorRole: 'admin' }
const noopAudit = { record: async () => {} }

function row(over: Record<string, unknown> = {}) {
  return {
    id: '01J',
    created_at: '2026-08-29T10:00:00.000Z',
    updated_at: '2026-08-29T14:00:00.000Z',
    state: 'delivered',
    matter_number: '2026-PI-102',
    documents: 40,
    pages: 900,
    cents: 4100,
    reason: null,
    folder_id: 'f-1',
    ...over,
  }
}

describe('parseTaskRow', () => {
  it('parses a well-formed ledger row', () => {
    const r = parseTaskRow(row())
    expect(r?.state).toBe('delivered')
    expect(r?.documents).toBe(40)
    expect(r?.folderId).toBe('f-1')
  })

  it('drops a row without an id or with an unknown state, and zeroes junk counts', () => {
    expect(parseTaskRow(row({ id: '' }))).toBeNull()
    expect(parseTaskRow(row({ state: 'done' }))).toBeNull()
    expect(parseTaskRow('nope')).toBeNull()
    expect(parseTaskRow(row({ pages: 'many', cents: -5 }))?.pages).toBe(0)
    expect(parseTaskRow(row({ pages: 'many', cents: -5 }))?.cents).toBe(0)
  })
})

describe('monthTotals', () => {
  it('counts delivered tasks only, in the month asked for', () => {
    const tasks = [
      parseTaskRow(row())!,
      parseTaskRow(row({ id: '02', state: 'held', reason: 'seat paused', documents: 99 }))!,
      parseTaskRow(row({ id: '03', created_at: '2026-07-02T00:00:00.000Z', documents: 7 }))!,
    ]
    const m = monthTotals(tasks, monthOf('2026-08'))
    expect(m).toEqual({
      month: '2026-08',
      cycleStart: '2026-08-01T00:00:00.000Z',
      cycleEnd: '2026-09-01T00:00:00.000Z',
      cycleAnchored: false,
      tasks: 2,
      delivered: 1,
      held: 1,
      documents: 40,
      pages: 900,
      cents: 4100,
      // The held task also recorded cents, so it debits the month even though
      // it delivered nothing.
      pagesUsed: 1800,
      centsUsed: 8200,
      pagesCredited: 0,
    })
  })

  // 2026-09-09: the tiles read pagesUsed/centsUsed, which follow the BROKER's
  // debit rule. Counting delivered tasks only would let a run that read 3,000
  // pages and spent real money show as zero on the page a person checks the
  // month against, because it held after the money had moved.
  it('counts pages and spend for every task that recorded a cost, not delivered ones only', () => {
    const tasks = [
      parseTaskRow(row({ id: '01', pages: 100, cents: 500 }))!,
      parseTaskRow(
        row({ id: '02', state: 'held', pages: 3000, cents: 2000, reason: 'per_job_cap_usd: ...' })
      )!,
      parseTaskRow(row({ id: '03', state: 'failed', pages: 40, cents: 90 }))!,
      parseTaskRow(
        row({ id: '04', state: 'held', pages: 9000, cents: 0, reason: 'the matter is too big' })
      )!,
    ]
    const m = monthTotals(tasks, monthOf('2026-08'))
    expect(m.pagesUsed, 'a held or failed task that spent money still debits the month').toBe(3140)
    expect(m.centsUsed).toBe(2590)
    // A hold at zero cents read nothing and spent nothing: not a debit.
    expect(m.pagesUsed).not.toBe(12140)
    // The delivered-only figures are still what actually reached the firm.
    expect(m.pages).toBe(100)
    expect(m.cents).toBe(500)
  })

  // 2026-12-07: the firm's workspace reads a chronology on SMD's Claude subscription, so its delivery
  // carries no metered cost. Its pages debit the month as the seat's rule does; its money does not.
  it('debits the pages of a delivery recorded with pages_debit at zero cents, and no money', () => {
    const tasks = [
      parseTaskRow(row({ id: '01', pages: 100, cents: 500 }))!,
      parseTaskRow(
        row({ id: '05', matter_number: '2026-PI-105', pages: 400, cents: 0, pages_debit: 1 })
      )!,
    ]
    const m = monthTotals(tasks, monthOf('2026-08'))
    expect(m.pagesUsed).toBe(500)
    expect(m.centsUsed).toBe(500)
  })

  // A delivery recorded before the flag existed counts exactly as it did: by its cents. Whether such a
  // row's pages count is a decision about past work, not this rule's.
  it('leaves a zero-cent delivery recorded without pages_debit out of the debit', () => {
    const tasks = [
      parseTaskRow(row({ id: '01', pages: 100, cents: 500 }))!,
      parseTaskRow(row({ id: '06', matter_number: '2026-PI-106', pages: 2474, cents: 0 }))!,
    ]
    expect(monthTotals(tasks, monthOf('2026-08')).pagesUsed).toBe(100)
    expect(parseTaskRow(row({ pages_debit: 1 }))?.pagesDebit).toBe(true)
    expect(parseTaskRow(row())?.pagesDebit).toBe(false)
  })

  // The keying half of the debit rule, shared with the broker. A month-of-
  // charge key would live in a ledger column that is not in the broker's
  // PROJECTION, and PROJECTION's shape is pinned by the overlay this release,
  // so this surface could never see it: the seat would debit one month and the
  // console would show the other. `createdAt` is a column both surfaces have.
  it('counts a task against the month it was created in, not the month it finished', () => {
    const spanning = parseTaskRow(
      row({
        id: '01',
        created_at: '2026-08-31T23:50:00.000Z',
        updated_at: '2026-09-01T04:20:00.000Z',
        pages: 420,
        cents: 1500,
      })
    )!
    expect(monthTotals([spanning], monthOf('2026-08')).pagesUsed).toBe(420)
    expect(monthTotals([spanning], monthOf('2026-08')).centsUsed).toBe(1500)
    expect(monthTotals([spanning], monthOf('2026-09')).pagesUsed).toBe(0)
    expect(monthTotals([spanning], monthOf('2026-09')).centsUsed).toBe(0)
  })

  // 2026-09-16: the grouping half of the debit rule, shared with the seat's
  // `_DEBITS_SQL`. The live incident: one 3,568-page chronology on the first
  // client seat sat as three cents>0 rows and the tile read 10,704 of 15,000.
  it('counts one piece of work once however many launches it took, and sums their cents', () => {
    const digest = 'sha256:46a30e67'
    const tasks = [
      parseTaskRow(
        row({ id: '01', state: 'failed', pages: 3568, cents: 1323, work_digest: digest })
      )!,
      parseTaskRow(
        row({ id: '02', state: 'failed', pages: 3568, cents: 6201, work_digest: digest })
      )!,
      parseTaskRow(
        row({ id: '03', state: 'delivered', pages: 3568, cents: 6280, work_digest: digest })
      )!,
    ]
    const m = monthTotals(tasks, monthOf('2026-08'))
    expect(m.pagesUsed, 'the SUM rule read 10,704 here').toBe(3568)
    expect(m.centsUsed, 'every launch spent money').toBe(13804)
  })

  it("takes the largest attempt as the work's pages, and an update is its own debit", () => {
    const tasks = [
      parseTaskRow(
        row({ id: '01', state: 'failed', pages: 1200, cents: 300, work_digest: 'sha256:run' })
      )!,
      parseTaskRow(row({ id: '02', pages: 3568, cents: 900, work_digest: 'sha256:run' }))!,
      // The update names new document ids in its selection: a different digest.
      parseTaskRow(row({ id: '03', pages: 40, cents: 20, work_digest: 'sha256:update' }))!,
    ]
    expect(monthTotals(tasks, monthOf('2026-08')).pagesUsed).toBe(3608)
  })

  it('treats a row without a work digest as its own group, never guessed into another', () => {
    const tasks = [
      parseTaskRow(row({ id: '01', pages: 100, cents: 50, work_digest: null }))!,
      parseTaskRow(row({ id: '02', pages: 100, cents: 50, work_digest: null }))!,
      parseTaskRow(row({ id: '03', pages: 100, cents: 50 }))!, // an overlay that does not project the column
    ]
    expect(monthTotals(tasks, monthOf('2026-08')).pagesUsed).toBe(300)
  })

  it("never counts an SMD redo's pages as the firm's, whatever it ended in, but counts its cents", () => {
    const tasks = [
      parseTaskRow(row({ id: '01', pages: 900, cents: 4100, work_digest: 'sha256:run' }))!,
      parseTaskRow(
        row({
          id: '02',
          state: 'held',
          pages: 880,
          cents: 700,
          work_digest: 'sha256:redo',
          redo_of: '01',
        })
      )!,
      parseTaskRow(
        row({
          id: '03',
          state: 'failed',
          pages: 880,
          cents: 300,
          work_digest: 'sha256:redo2',
          redo_of: '01',
        })
      )!,
    ]
    const m = monthTotals(tasks, monthOf('2026-08'))
    expect(m.pagesUsed).toBe(900)
    expect(m.centsUsed).toBe(5100)
  })
})

describe('allowanceFromPersonas', () => {
  const personas = (settings: unknown, over: Record<string, unknown> = {}) =>
    JSON.stringify([
      { slug: 'other', skills: [{ name: 'client-verification-tracker' }] },
      { slug: 'operator', skills: [{ name: 'medical-chronology-maintainer', settings, ...over }] },
    ])

  it('reads the authored page allowance', () => {
    expect(
      allowanceFromPersonas(personas({ chronology_package_page_allowance_per_month: 15000 }))
    ).toBe(15000)
  })

  it('fails closed rather than inventing a denominator', () => {
    // The pre-rename key is NOT a fallback: metering 2000 documents as 2000
    // pages would show a firm a denominator it never authored.
    expect(
      allowanceFromPersonas(personas({ chronology_package_document_allowance_per_month: 2000 }))
    ).toBeNull()
    expect(allowanceFromPersonas(personas({}))).toBeNull()
    expect(allowanceFromPersonas(personas(null))).toBeNull()
    expect(
      allowanceFromPersonas(
        personas({ chronology_package_page_allowance_per_month: 15000 }, { enabled: false })
      )
    ).toBeNull()
    expect(
      allowanceFromPersonas(personas({ chronology_package_page_allowance_per_month: '15000' }))
    ).toBeNull()
    expect(allowanceFromPersonas('not json')).toBeNull()
    expect(allowanceFromPersonas(undefined)).toBeNull()
    expect(allowanceFromPersonas('{}')).toBeNull()
  })
})

describe('loadChronologyTasksView', () => {
  it('returns not_enabled without reading when the seam is dark', async () => {
    let reads = 0
    const transport = {
      read: async () => {
        reads += 1
        return { data: { entries: [row()] } }
      },
    }
    const result = await loadChronologyTasksView(
      { transport, audit: noopAudit },
      'example',
      ACTOR,
      false
    )
    expect(result).toEqual({ status: 'not_enabled' })
    expect(reads).toBe(0)
  })

  it('reads the kind once, drops malformed rows, sorts newest first', async () => {
    const transport = {
      read: async (_slug: string, query: { kind: string }) => {
        expect(query.kind).toBe('medchron_tasks')
        return {
          data: {
            entries: [
              row({ id: 'old', created_at: '2026-08-01T00:00:00.000Z' }),
              { id: 'broken' },
              row({ id: 'new', created_at: '2026-08-29T00:00:00.000Z', state: 'running' }),
            ],
          },
        }
      },
    }
    const result = await loadChronologyTasksView(
      { transport, audit: noopAudit },
      'example',
      ACTOR,
      true,
      monthOf('2026-08')
    )
    expect(result.status).toBe('items')
    if (result.status !== 'items') return
    expect(result.tasks.map((j) => j.id)).toEqual(['new', 'old'])
    expect(result.month.tasks).toBe(2)
    expect(result.month.delivered).toBe(1)
  })

  it('reports unreachable rather than an empty table when the seat cannot be read', async () => {
    const transport = {
      read: async () => {
        throw new Error('boom')
      },
    }
    const result = await loadChronologyTasksView(
      { transport, audit: noopAudit },
      'example',
      ACTOR,
      true
    )
    expect(result.status).toBe('unreachable')
  })

  it('is empty when the ledger has no rows', async () => {
    const transport = { read: async () => ({ data: { entries: [] } }) }
    const result = await loadChronologyTasksView(
      { transport, audit: noopAudit },
      'example',
      ACTOR,
      true
    )
    expect(result).toEqual({ status: 'empty' })
  })
})

// 2026-10-29: SMD's page credits. The seat's rule (operator/workspace_broker/
// medchron_credits.py): used = debited minus credited in the window, floored at
// 0; the window is the credit's `applies_at` (the task's own created_at for a
// task-linked credit). The figures mirror the broker's
// test_medchron_page_credits.py cases so the two surfaces cannot disagree.
describe('monthTotals with page credits', () => {
  const credit = (over: Record<string, unknown> = {}) =>
    parseCreditRow({
      id: 'C1',
      created_at: '2026-08-20T00:00:00Z',
      applies_at: '2026-08-20T00:00:00Z',
      pages: 300,
      task_id: null,
      ...over,
    })!
  const one = [parseTaskRow(row({ cents: 10 }))!]

  it('reduces pages used in its window, pages only', () => {
    const m = monthTotals(one, monthOf('2026-08'), [credit()])
    expect(m.pagesUsed).toBe(600)
    expect(m.pagesCredited).toBe(300)
    expect(m.centsUsed).toBe(10)
    expect(m.pages).toBe(900)
  })

  it('never takes used below zero', () => {
    expect(monthTotals(one, monthOf('2026-08'), [credit({ pages: 5000 })]).pagesUsed).toBe(0)
  })

  it('has no effect in another window', () => {
    const m = monthTotals(one, monthOf('2026-08'), [credit({ applies_at: '2026-07-20T00:00:00Z' })])
    expect(m.pagesUsed).toBe(900)
    expect(m.pagesCredited).toBe(0)
  })

  it("a task credit written next month lands in the task's month, by applies_at", () => {
    const late = credit({
      created_at: '2026-09-01T09:00:00Z',
      applies_at: '2026-08-29T10:00:00.000Z',
      task_id: '01J',
    })
    expect(monthTotals(one, monthOf('2026-08'), [late]).pagesUsed).toBe(600)
    expect(monthTotals(one, monthOf('2026-09'), [late]).pagesCredited).toBe(0)
  })

  it("reads a credit's task by either name, and a name nobody knows as no task", () => {
    const credit = { id: 'C1', created_at: 'x', applies_at: '2026-08-20T00:00:00Z', pages: 5 }
    const today = parseCreditRow({ ...credit, task_id: 'T1' })
    expect(today?.taskId).toBe('T1')
    expect(parseCreditRow({ ...credit, job_id: 'T1' })).toEqual(today)
    expect(parseCreditRow({ ...credit, task_id: 'T1', job_id: 'T2' })).toEqual(today)
    expect(parseCreditRow({ ...credit, undertaking_id: 'T1' })?.taskId).toBeNull()
  })

  it('drops a malformed credit rather than guessing', () => {
    expect(parseCreditRow({ id: 'x', applies_at: '2026-08-01', pages: 0 })).toBeNull()
    expect(parseCreditRow({ id: 'x', pages: 5 })).toBeNull()
    expect(parseCreditRow({ applies_at: '2026-08-01', pages: 5 })).toBeNull()
    expect(parseCreditRow('nope')).toBeNull()
  })

  it('reads the credits the seat sends beside the tasks', async () => {
    const transport = {
      read: async () => ({
        data: {
          entries: [row({ cents: 10 })],
          credits: [
            {
              id: 'C1',
              created_at: 'x',
              applies_at: '2026-08-20T00:00:00Z',
              pages: 300,
              task_id: null,
            },
            { id: 'bad', pages: -1 },
          ],
        },
      }),
    }
    const result = await loadChronologyTasksView(
      { transport, audit: noopAudit },
      'example',
      ACTOR,
      true,
      monthOf('2026-08')
    )
    expect(result.status).toBe('items')
    if (result.status !== 'items') return
    expect(result.credits.map((c) => c.id)).toEqual(['C1'])
    expect(result.month.pagesUsed).toBe(600)
  })
})
