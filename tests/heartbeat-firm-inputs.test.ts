/**
 * The `firm_inputs` heartbeat field (firm inputs adopt live, migration 0149).
 *
 * A firm's configuration per kind of work published to R2 reaches a running seat through
 * the root firm-inputs applier, and the way to confirm it landed is `fleet
 * status` reading `fleet_status.firm_inputs_json` back against the vault's
 * ETag. So the column must hold exactly what the seat said on its newest beat:
 * a validated `{lane: {etag8, verdict, applied_at}}` map, NULL when the beat
 * said nothing or something malformed, never a partial map. Storage through the
 * real handler is pinned by the parity gate (heartbeat-field-parity.test.ts,
 * from the manifest's sample); this pins the shape.
 *
 * FALSIFIER: accept an unknown kind of work, a free-text verdict, the validator's
 * detail line, or a partial map, and a case below fails.
 */

import { describe, it, expect } from 'vitest'
import { parseFirmInputs } from '../src/lib/operator/heartbeat-firm-inputs'

const OK = { etag8: '1a2b3c4d', verdict: 'fetched', applied_at: '2026-11-04T12:00:00Z' }

describe('parseFirmInputs', () => {
  it('stores a valid map canonically, keys sorted', () => {
    expect(parseFirmInputs({ litigation: OK, demand: OK })).toBe(
      JSON.stringify({ demand: OK, litigation: OK })
    )
    expect(parseFirmInputs({})).toBe('{}')
  })

  it("stores the firm's attorney roster beside the kinds of work (a firm input, not a kind of work)", () => {
    // FALSIFIER: leave `attorneys` out of the known set and a seat that has a
    // roster installed reports NULL for every kind of work it holds.
    expect(parseFirmInputs({ attorneys: OK, drafting: OK })).toBe(
      JSON.stringify({ attorneys: OK, drafting: OK })
    )
  })

  it('keeps a rejected kind of work with the refused version, and a kind of work with no live copy', () => {
    const rejected = { ...OK, verdict: 'rejected', rejected_etag8: 'badbadba' }
    expect(JSON.parse(parseFirmInputs({ litigation: rejected }) ?? 'null')).toEqual({
      litigation: rejected,
    })
    const none = { etag8: null, verdict: 'rejected', applied_at: null, rejected_etag8: 'badbadba' }
    expect(JSON.parse(parseFirmInputs({ medchron: none }) ?? 'null')).toEqual({ medchron: none })
  })

  it('stores NULL for anything malformed, never a partial map', () => {
    for (const v of [undefined, null, 'records', 3, [OK], true])
      expect(parseFirmInputs(v)).toBeNull()
    expect(parseFirmInputs({ litigation: OK, negotiation: OK })).toBeNull()
    // A kind of work the seat no longer has (the records task, removed 2026-12-25).
    expect(parseFirmInputs({ litigation: OK, records: OK })).toBeNull()
    expect(parseFirmInputs({ litigation: { ...OK, verdict: 'applied' } })).toBeNull()
    expect(parseFirmInputs({ litigation: { ...OK, etag8: '1A2B3C4D' } })).toBeNull()
    expect(parseFirmInputs({ litigation: { ...OK, etag8: '1a2b3c4' } })).toBeNull()
    expect(parseFirmInputs({ litigation: { ...OK, applied_at: 'yesterday' } })).toBeNull()
    expect(parseFirmInputs({ litigation: { ...OK, rejected_etag8: 'badbadba' } })).toBeNull()
    // The validator's words stay on the seat.
    expect(parseFirmInputs({ litigation: { ...OK, detail: 'litigation-firm.yaml: x' } })).toBeNull()
  })
})
