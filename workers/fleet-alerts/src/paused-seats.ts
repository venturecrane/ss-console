/**
 * Seats stopped on purpose are not paged on (2026-12-02).
 *
 * WHY. The Captain stopped five seats to cut Fly cost (their Machines are off,
 * autostart is off, their releases are held). A stopped seat stops
 * heartbeating, so every heartbeat-, drift- and spec-shaped condition would open
 * on it within minutes: an alarm about a silence somebody chose.
 *
 * WHAT. A seat whose `operator/customers/<slug>/seat.yaml` authors `paused:`
 * (rendered into src/lib/operator/seat-purposes.generated.ts) is left out of
 * the fleet_status rows before any condition is evaluated, and named in the run
 * log and summary, never dropped silently. An alert already open for it stays
 * open (nothing evaluates it); bringing the seat back means deleting the key,
 * and the next run grades it again.
 */

import {
  SEAT_PURPOSES,
  type SeatPurposeEntry,
} from '../../../src/lib/operator/seat-purposes.generated'

export interface PausedSeat {
  slug: string
  reason: string
}

/** Split rows into the seats to evaluate and the paused seats to name instead. */
export function withoutPausedSeats<T extends { customer_slug: string }>(
  rows: T[],
  registry: Readonly<Record<string, Pick<SeatPurposeEntry, 'paused'>>> = SEAT_PURPOSES
): { kept: T[]; paused: PausedSeat[] } {
  const kept: T[] = []
  const paused: PausedSeat[] = []
  for (const row of rows) {
    const reason = registry[row.customer_slug]?.paused
    if (reason) paused.push({ slug: row.customer_slug, reason })
    else kept.push(row)
  }
  return { kept, paused }
}
