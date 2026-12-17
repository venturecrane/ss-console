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
 * log and summary, never dropped silently.
 *
 * An alert already open for it is closed, with no email (2026-12-15). Nothing
 * evaluates a stopped seat, so an open alert could never recover: seven sat open
 * on five stopped seats and were counted as work owed. Bringing the seat back
 * means deleting the key, and the next run grades it again and opens whatever is
 * still wrong.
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

/**
 * Close what is open on the paused seats, without a recovery notice: the fault
 * was not repaired, the seat is off. Fail-soft, like every read in the pager.
 */
export async function closePausedSeatAlerts(db: D1Database, paused: PausedSeat[]): Promise<void> {
  for (const { slug } of paused) {
    try {
      await db
        .prepare(
          `UPDATE fleet_alert_state
              SET status = 'resolved', resolved_at = datetime('now'), updated_at = datetime('now')
            WHERE customer_slug = ? AND status = 'open'`
        )
        .bind(slug)
        .run()
    } catch (err) {
      console.error('[fleet-alerts] closing paused seat alerts failed:', slug, err)
    }
  }
}
