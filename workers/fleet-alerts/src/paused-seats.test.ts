import { describe, expect, it } from 'vitest'
import { withoutPausedSeats } from './paused-seats'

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

  it('reads the generated registry: the seats stopped 2026-12-02 are paused, the client seat is not', () => {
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
