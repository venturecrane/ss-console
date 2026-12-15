import { DatabaseSync } from 'node:sqlite'
import { describe, expect, it } from 'vitest'
import { closePausedSeatAlerts, withoutPausedSeats } from './paused-seats'

describe('withoutPausedSeats', () => {
  it('names a paused seat and keeps a running one (the falsifier)', () => {
    const rows = [
      { customer_slug: 'running' },
      { customer_slug: 'stopped' },
      { customer_slug: 'unknown' },
    ]
    const registry = { running: { paused: null }, stopped: { paused: 'Stopped to cut cost.' } }
    expect(withoutPausedSeats(rows, registry)).toEqual({
      kept: [{ customer_slug: 'running' }, { customer_slug: 'unknown' }],
      paused: [{ slug: 'stopped', reason: 'Stopped to cut cost.' }],
    })
  })

  it('reads the generated registry: the stopped seats are paused, the running client seat is not', () => {
    const { kept, paused } = withoutPausedSeats(
      ['ashton-price', 'brokery', 'captain-mark', 'pilot-smokeball', 'smd-guide', 'smd-office'].map(
        (customer_slug) => ({ customer_slug })
      )
    )
    expect(kept.map((r) => r.customer_slug)).toEqual(['ashton-price'])
    expect(paused.map((p) => p.slug)).toEqual([
      'brokery',
      'captain-mark',
      'pilot-smokeball',
      'smd-guide',
      'smd-office',
    ])
  })
})

describe('closePausedSeatAlerts', () => {
  function alerts() {
    const db = new DatabaseSync(':memory:')
    db.exec(
      `CREATE TABLE fleet_alert_state (customer_slug TEXT, condition TEXT, status TEXT,
         resolved_at TEXT, updated_at TEXT);
       INSERT INTO fleet_alert_state VALUES
         ('stopped', 'heartbeat_red', 'open', NULL, '2026-12-02'),
         ('stopped', 'connector_token_expiring:smokeball', 'open', NULL, '2026-12-02'),
         ('stopped', 'hard_stop', 'resolved', '2026-11-01', '2026-11-01'),
         ('running', 'heartbeat_red', 'open', NULL, '2026-12-02');`
    )
    const d1 = {
      prepare: (sql: string) => ({
        bind: (...args: string[]) => ({ run: async () => db.prepare(sql).run(...args) }),
      }),
    } as unknown as D1Database
    const read = () =>
      db
        .prepare(`SELECT customer_slug s, condition c, resolved_at r FROM fleet_alert_state`)
        .all() as { s: string; c: string; r: string | null }[]
    return { d1, read }
  }

  it('closes every open alert on a stopped seat and leaves a running seat alone', async () => {
    const { d1, read } = alerts()
    await closePausedSeatAlerts(d1, [{ slug: 'stopped', reason: 'Stopped to cut cost.' }])
    const open = read().filter((x) => x.r === null)
    expect(open.map((x) => `${x.s}:${x.c}`)).toEqual(['running:heartbeat_red'])
  })

  it('does not restamp an alert that had already recovered', async () => {
    const { d1, read } = alerts()
    await closePausedSeatAlerts(d1, [{ slug: 'stopped', reason: 'Stopped to cut cost.' }])
    expect(read().find((x) => x.c === 'hard_stop')?.r).toBe('2026-11-01')
  })

  it('a failed write is survived: the pager goes on to the running seats', async () => {
    const broken = {
      prepare: () => {
        throw new Error('D1 down')
      },
    } as unknown as D1Database
    await expect(
      closePausedSeatAlerts(broken, [{ slug: 'stopped', reason: 'x' }])
    ).resolves.toBeUndefined()
  })
})
