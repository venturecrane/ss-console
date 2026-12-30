/**
 * Operator Compliance dashboard — read resolver.
 *
 * Backs the dedicated Compliance view at
 * `/portal/products/operator/compliance` (issue #895).
 *
 * One page where a client's administrators find the audit log, the
 * retention posture and the evidence packet together.
 *
 * `compliance_enabled` on `customer.yaml` is the explicit opt-in. The
 * caller decides what to do when it is false (the page renders an empty
 * state per docs/style/empty-state-pattern.md; no fabricated controls).
 *
 * Retention is READ-ONLY in this view: it shows what is currently in
 * effect. The current value comes from the
 * projected `customer.yaml.memory.retention.audit_log_days`; when the
 * projection has not yet been wired (today), the resolver returns null
 * for the override and the view falls back to displaying the vertical's
 * default. This is honest: the vertical default is the value in effect
 * until an override projects.
 */

import { VERTICAL_AUDIT_LOG_DAYS_DEFAULTS } from '../../operator/customer-yaml'
import type { Vertical } from '../../operator/customer-yaml'

/**
 * Retention posture surfaced to the Compliance dashboard. `defaultDays`
 * is the per-vertical minimum from
 * `VERTICAL_AUDIT_LOG_DAYS_DEFAULTS`; `overrideDays` is the customer's
 * declared override (null when omitted, in which case the default
 * applies). `effectiveDays` is the value in effect — equal to override
 * when present, else default.
 */
export interface RetentionPosture {
  vertical: Vertical
  defaultDays: number
  overrideDays: number | null
  effectiveDays: number
}

/**
 * Snapshot the Compliance view renders. Empty by intent when the
 * customer has not opted into the view (compliance_enabled = false) or
 * the projection has not landed; the view branches on the snapshot
 * rather than fabricating any field.
 */
export interface ComplianceView {
  /** Whether the firm has opted into the dedicated Compliance view. */
  enabled: boolean
  /** Vertical-aware retention posture, or null when the firm's
   * vertical is not yet on file (entity row has vertical=null). */
  retention: RetentionPosture | null
}

/**
 * Resolve the Compliance view snapshot for a given customer.
 *
 * `complianceEnabled` is the projected value from `customer_configs`
 * (defaulting to false when no row exists yet, mirroring the schema
 * default). `vertical` is the entity's vertical; we derive the default
 * retention window from it. `auditLogDaysOverride` is the projected
 * override from `customer.yaml.memory.retention.audit_log_days` —
 * pass `null` when the projection has not been wired or no override
 * was declared.
 *
 * No DB calls here: the view's data is small enough that the page
 * fetches what it needs and hands it to this resolver. That keeps the
 * resolver unit-testable without a D1 fixture.
 */
export function resolveComplianceView(input: {
  complianceEnabled: boolean
  vertical: Vertical | null
  auditLogDaysOverride: number | null
}): ComplianceView {
  const { complianceEnabled, vertical, auditLogDaysOverride } = input

  let retention: RetentionPosture | null = null
  if (vertical !== null) {
    const defaultDays = VERTICAL_AUDIT_LOG_DAYS_DEFAULTS[vertical]
    const overrideDays =
      typeof auditLogDaysOverride === 'number' && auditLogDaysOverride > 0
        ? auditLogDaysOverride
        : null
    retention = {
      vertical,
      defaultDays,
      overrideDays,
      effectiveDays: overrideDays ?? defaultDays,
    }
  }

  return {
    enabled: complianceEnabled,
    retention,
  }
}

/**
 * Friendly label for a retention window. Days are an unfamiliar unit
 * for most readers; this renders the equivalent
 * year count alongside.
 *
 * Examples:
 *   formatRetentionWindow(2555) → "2555 days (about 7 years)"
 *   formatRetentionWindow(1095) → "1095 days (about 3 years)"
 *   formatRetentionWindow(365)  → "365 days (1 year)"
 *   formatRetentionWindow(30)   → "30 days"
 */
export function formatRetentionWindow(days: number): string {
  if (days < 365) {
    return `${days} days`
  }
  const years = days / 365
  if (Number.isInteger(years)) {
    return `${days} days (${years === 1 ? '1 year' : `${years} years`})`
  }
  const rounded = Math.round(years)
  return `${days} days (about ${rounded === 1 ? '1 year' : `${rounded} years`})`
}
