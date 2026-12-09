/**
 * GENERATED from operator/customers/<slug>/seat.yaml (`purpose:`, `twin_of:`) by
 * scripts/gen-seat-registries.ts. Do not edit. Regenerate with `npm run gen:seat-registries`;
 * tests/seat-inventory.test.ts fails while this file is stale.
 *
 * Data only: what every seat is for (ADR 0107). Read through this module, never
 * by slug: a client seat is `purpose === 'client'`, a release twin names its
 * client in `twinOf`, `provisioned` is false for a seat with no Fly app, and
 * `paused` says why a seat is deliberately stopped (null while it runs).
 */

export type SeatPurpose = 'client' | 'release-twin' | 'demo' | 'internal'

export interface SeatPurposeEntry {
  purpose: SeatPurpose
  twinOf: string | null
  provisioned: boolean
  /** Why the seat is deliberately stopped; monitors skip it by name. Null while it runs. */
  paused: string | null
}

/** Seat slug -> what it is for. */
export const SEAT_PURPOSES: Readonly<Record<string, SeatPurposeEntry>> = Object.freeze({
  'ap-staging': {
    purpose: 'release-twin',
    twinOf: 'ashton-price',
    provisioned: true,
    paused: null,
  },
  'ashton-price': { purpose: 'client', twinOf: null, provisioned: true, paused: null },
  'ashton-price-marketing': { purpose: 'client', twinOf: null, provisioned: false, paused: null },
  brokery: {
    purpose: 'client',
    twinOf: null,
    provisioned: true,
    paused:
      'Stopped 2026-12-02 by the Captain to cut Fly cost; not supporting revenue. Remove this key and run fleet unhold to bring it back.',
  },
  'captain-mark': {
    purpose: 'client',
    twinOf: null,
    provisioned: true,
    paused:
      'Stopped 2026-12-08 by the Captain until he asks to restart it. Remove this key, set autostart back on, start the Machine and run fleet unhold to bring it back.',
  },
  'pilot-smokeball': {
    purpose: 'demo',
    twinOf: null,
    provisioned: true,
    paused:
      'Stopped 2026-12-02 by the Captain to cut Fly cost; not supporting revenue. Remove this key and run fleet unhold to bring it back.',
  },
  'smd-guide': {
    purpose: 'internal',
    twinOf: null,
    provisioned: true,
    paused:
      'Stopped 2026-12-02 by the Captain to cut Fly cost; not supporting revenue. Remove this key and run fleet unhold to bring it back.',
  },
  'smd-office': {
    purpose: 'internal',
    twinOf: null,
    provisioned: true,
    paused:
      'Stopped 2026-12-02 by the Captain to cut Fly cost; not supporting revenue. Remove this key and run fleet unhold to bring it back.',
  },
})
