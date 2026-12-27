/**
 * Services list composition (ADR 0046).
 *
 * The global, cross-client delivery view. The `service` spine table does
 * not exist yet, so this composes a unified list view-side from the two
 * delivery sources that do: consulting engagements and operators
 * (customer_configs + subscriptions). Risk-sorted so what needs
 * attention floats to the top.
 *
 * Pure and deterministic — `now` is injected, never read from the clock,
 * so the risk ranking is unit-testable.
 */

import type { Engagement, EngagementStatus } from '../db/engagements'
import { ENGAGEMENT_STATUSES } from '../db/engagements'
import type { Quote } from '../db/quotes'
import type { ServiceTone } from './client-hub'
import { subscriptionState } from './operator-overview'
import type { RosterCustomer } from './fleet-roster'
import { seatLines } from './billing-view'
import type { OperatorSeatCommercial } from '../db/services'
import { formatDollarsHalfUp } from '../format/money'

export type ServiceKind = 'consulting' | 'operator'
export type RiskTone = 'alert' | 'warn' | 'muted'

export interface ServiceListRow {
  kind: ServiceKind
  clientId: string
  clientName: string
  title: string
  statusLabel: string
  tone: ServiceTone
  /** Formatted value, or null when no real figure exists. */
  value: string | null
  risk: string
  riskTone: RiskTone
  /** Lower = more urgent; the sort key. */
  riskRank: number
  /** Where the row drills to. */
  href: string
}

/** Consulting statuses that are still "in motion". */
const IN_FLIGHT: EngagementStatus[] = ['scheduled', 'active', 'handoff', 'safety_net']

const ENGAGEMENT_TONE: Record<EngagementStatus, ServiceTone> = {
  scheduled: 'muted',
  active: 'good',
  handoff: 'attention',
  safety_net: 'attention',
  completed: 'muted',
  cancelled: 'muted',
}

const DAY_MS = 24 * 60 * 60 * 1000

export interface OperatorInput {
  entityId: string
  clientName: string
  configError: string | null
  /**
   * The seat's `subscriptions.status`. Null when the seat read found none: a
   * seat bought online is not in that read, so null is "not known here".
   */
  subscriptionStatus: string | null
  /**
   * Monthly price from the spine (`services.recurring_price`), joined by
   * entity_id. Null when no operator service exists yet or its price is
   * unauthored — rendered as "unpriced", never fabricated. (ADR 0046.)
   */
  recurringPrice: number | null
}

/**
 * One input per roster seat, priced and labelled from the service and the
 * subscription its own row points at (migration 0126), never from another seat
 * of the same client. Home and Services both build their operators here.
 */
export function operatorInputs(
  roster: RosterCustomer[],
  seats: OperatorSeatCommercial[]
): OperatorInput[] {
  const lineBySeat = seatLines(seats)
  const statusBySeat = seatStatuses(seats)
  return roster.map((r) => ({
    entityId: r.entity_id,
    clientName: r.entity_name ?? r.customer_slug,
    configError: r.config_error,
    subscriptionStatus: statusBySeat.get(r.customer_slug) ?? null,
    recurringPrice: lineBySeat.get(r.customer_slug)?.price ?? null,
  }))
}

/** Seat (customer_slug) to its live subscription's status. */
export function seatStatuses(
  seats: ReadonlyArray<Pick<OperatorSeatCommercial, 'instance_slug' | 'subscription_status'>>
): Map<string | null, string> {
  return new Map(seats.map((s) => [s.instance_slug, s.subscription_status]))
}

/**
 * The subscription state in words that say it is the subscription's, not the
 * Operator's ("Subscription active"), or a dash when it is not known here.
 */
export function seatSubscription(status: string | null): { label: string; warn: boolean } {
  if (status === null) return { label: '—', warn: false }
  const state = subscriptionState(status)
  return {
    label: `Subscription ${state.label.toLowerCase()}`,
    warn: state.needsAttention === true,
  }
}

export interface BuildServiceListInput {
  engagements: Engagement[]
  entityName: (entityId: string) => string
  quotesById: Map<string, Quote>
  operators: OperatorInput[]
  now: Date
}

interface RiskInfo {
  risk: string
  riskTone: RiskTone
  riskRank: number
}

function consultingRisk(eng: Engagement, status: EngagementStatus, now: Date): RiskInfo {
  if (status === 'handoff' && eng.handoff_date) {
    const overdueDays = Math.floor((now.getTime() - new Date(eng.handoff_date).getTime()) / DAY_MS)
    return overdueDays > 0
      ? { risk: `Handoff overdue ${overdueDays}d`, riskTone: 'alert', riskRank: 1 }
      : { risk: 'In handoff', riskTone: 'warn', riskRank: 3 }
  }
  if (status === 'safety_net' && eng.safety_net_end) {
    const daysLeft = Math.ceil((new Date(eng.safety_net_end).getTime() - now.getTime()) / DAY_MS)
    const risk =
      daysLeft >= 0 ? `Safety-net ends in ${daysLeft}d` : `Safety-net ended ${-daysLeft}d ago`
    return daysLeft <= 7
      ? { risk, riskTone: 'warn', riskRank: 2 }
      : { risk, riskTone: 'muted', riskRank: 4 }
  }
  if (status === 'scheduled') {
    return {
      risk: eng.start_date ? 'Kickoff scheduled' : 'Scheduled',
      riskTone: 'muted',
      riskRank: 5,
    }
  }
  return { risk: 'Active', riskTone: 'muted', riskRank: 4 }
}

function consultingRow(eng: Engagement, quotesById: Map<string, Quote>, now: Date): ServiceListRow {
  const status = eng.status as EngagementStatus
  const statusLabel = ENGAGEMENT_STATUSES.find((s) => s.value === status)?.label ?? eng.status
  const quote = eng.quote_id ? (quotesById.get(eng.quote_id) ?? null) : null
  return {
    kind: 'consulting',
    clientId: eng.entity_id,
    clientName: '',
    title: eng.scope_summary?.trim() || 'Consulting engagement',
    statusLabel,
    tone: ENGAGEMENT_TONE[status] ?? 'muted',
    value: quote ? formatDollarsHalfUp(quote.total_price) : null,
    ...consultingRisk(eng, status, now),
    href: `/admin/clients/${eng.entity_id}`,
  }
}

interface OperatorStatus {
  statusLabel: string
  tone: ServiceTone
  risk: string
  riskTone: RiskTone
  riskRank: number
}

/**
 * An operator row says what the subscription says. Whether the seat is up is
 * the fleet page's to say (its heartbeat), so this list never claims health
 * and never shows the row green.
 */
function operatorStatus(op: OperatorInput): OperatorStatus {
  if (op.configError) {
    return {
      statusLabel: 'Config issue',
      tone: 'attention',
      risk: 'Config needs attention',
      riskTone: 'warn',
      riskRank: 2,
    }
  }
  const { label, warn } = seatSubscription(op.subscriptionStatus)
  return {
    statusLabel: label,
    tone: warn ? 'attention' : 'muted',
    risk: label,
    riskTone: warn ? 'warn' : 'muted',
    riskRank: warn ? 2 : 4,
  }
}

function operatorRow(op: OperatorInput): ServiceListRow {
  const s = operatorStatus(op)
  return {
    kind: 'operator',
    clientId: op.entityId,
    clientName: op.clientName,
    title: 'Operator',
    statusLabel: s.statusLabel,
    tone: s.tone,
    // Monthly price from the spine; null renders as "—" (unpriced), never fabricated.
    value: op.recurringPrice == null ? null : `${formatDollarsHalfUp(op.recurringPrice)}/mo`,
    risk: s.risk,
    riskTone: s.riskTone,
    riskRank: s.riskRank,
    href: '/admin/operator',
  }
}

export function buildServiceList(input: BuildServiceListInput): ServiceListRow[] {
  const rows: ServiceListRow[] = []

  for (const eng of input.engagements) {
    if (!IN_FLIGHT.includes(eng.status as EngagementStatus)) continue
    const row = consultingRow(eng, input.quotesById, input.now)
    row.clientName = input.entityName(eng.entity_id)
    rows.push(row)
  }

  for (const op of input.operators) {
    rows.push(operatorRow(op))
  }

  rows.sort((a, b) => a.riskRank - b.riskRank || a.clientName.localeCompare(b.clientName))
  return rows
}

export interface ServiceListStats {
  inMotion: number
  consulting: number
  operator: number
  atRisk: number
}

export function serviceListStats(rows: ServiceListRow[]): ServiceListStats {
  return {
    inMotion: rows.length,
    consulting: rows.filter((r) => r.kind === 'consulting').length,
    operator: rows.filter((r) => r.kind === 'operator').length,
    atRisk: rows.filter((r) => r.riskTone === 'alert' || r.riskTone === 'warn').length,
  }
}
