/**
 * The `fleet_status` row: the console's projection of each seat's last beat.
 *
 * Written by `POST /api/internal/heartbeat` and read by the admin fleet view
 * and the ss-fleet-alerts pager. The upsert and the freshness derivation
 * lived inside the route until 2026-09-10 (code review 2026-09-10,
 * Architecture 3); the route now parses and delegates here.
 *
 * This module knows nothing about the heartbeat wire body: the route hands
 * it already-parsed values, so a field can never reach the row unparsed.
 */

import type { D1Database } from '@cloudflare/workers-types'
import { parseAuditWriteFailureReasons } from '../operator/heartbeat-parsers'
import type { ParsedFleetRelease } from '../operator/heartbeat-parsers'
import { underBothNames } from './renamed-columns'

export const DEFAULT_PERIOD_SECONDS = 60
export const DEFAULT_GRACE_MINUTES = 5

/** The five liveness fields, already parsed by the route. */
export interface HeartbeatCore {
  heartbeatTs: string
  lastAuditTs: string | null
  lastSkillTs: string | null
  processUptimeSeconds: number | null
  version: string | null
}

export interface FleetStatusUpsert {
  entityId: string
  slug: string
  beat: HeartbeatCore
  heartbeatStatus: string
  stickyStopLevel: string | null
  stickyStopReason: string | null
  stickyStopCondition: string | null
  schedulerOk: 0 | 1 | null
  schedulerJobCount: number | null
  schedulerMaxOverdueSeconds: number | null
  connectorsJson: string | null
  connectorCheckOk: 0 | 1 | null
  connectorTokenAgeJson: string | null
  specControlJson: string | null
  specControlOk: 0 | 1 | null
  webhookSurfaceJson: string | null
  webhookSurfaceOk: 0 | 1 | null
  cronContainment: 0 | 1 | null
  auditWriteFailures: number | null
  /** Migration 0131. Cumulative lost rows by reason key; COALESCE like the count. */
  auditWriteFailureReasons: Record<string, number> | null
  auditHead: string | null
  auditRows: number | null
  gatewayLoopOk: 0 | 1 | null
  gatewayLoopAgeSeconds: number | null
  gatewaySupervisorState: string | null
  gatewayRestartsLastHour: number | null
  sendRefusals: number | null
  sendRefusalsLastTs: string | null
  sendRefusalsJson: string | null
  toolFailuresJson: string | null
  shortfalls: number | null
  shortfallsLastTs: string | null
  shortfallsJson: string | null
  /** Migration 0137. The in-image self-test verdict; plain overwrite, NULL holds. */
  selftestJson: string | null
  /** Migration 0139. The seat-spec verifier's verdict; plain overwrite, NULL holds. */
  specJson: string | null
  /** Migration 0129. Plain overwrite, including to NULL (absent = unknown). */
  release: ParsedFleetRelease
}

const RENAMED = underBothNames(['scheduler_job_count', 'jobs_running', 'jobs_queued'])

/**
 * The upsert, and the two update disciplines it deliberately mixes.
 *
 * `COALESCE` for the four fields where a beat that omits one has nothing to say
 * (timestamps, uptime, version). Plain overwrite — INCLUDING back to NULL — for
 * everything an alert reads, because a stale pinned verdict must never outlive
 * the signal that produced it.
 */
// Lifted out of the function body (ss#2547) rather than shortened: the
// statement is one declaration and the ESLint per-function line ceiling counts
// it as flow. Splitting the SQL itself would be worse than the ceiling it was
// tripping. Re-keyed on customer_slug (migration 0093): several seats share one
// entity, so ON CONFLICT(entity_id) would collide them into one row. entity_id
// is now a plain column and is refreshed from the request on every upsert.
const FLEET_STATUS_UPSERT_SQL = `INSERT INTO fleet_status (
       ${RENAMED.columns},
       entity_id, customer_slug, last_heartbeat_ts, last_audit_ts, last_skill_ts,
       process_uptime_seconds, version, heartbeat_status, sticky_stop_level,
       sticky_stop_reason, sticky_stop_condition,
       scheduler_ok, scheduler_max_overdue_seconds,
       connectors_json, connector_check_ok, connector_token_age_json,
       spec_control_json, spec_control_ok,
       webhook_surface_json, webhook_surface_ok, cron_containment,
       audit_write_failures, audit_write_failure_reasons_json, audit_head, audit_rows,
       gateway_loop_ok, gateway_loop_age_seconds, gateway_supervisor_state,
       gateway_restarts_last_hour,
       send_refusals, send_refusals_last_ts, send_refusals_json, tool_failures_json,
       shortfalls, shortfalls_last_ts, shortfalls_json,
       image_ref, skills_version, config_digest,
       wakes_pending, selftest_json, spec_json, bundles_json, firm_inputs_json, sender_enrollment_json, audit_write_failures_rose_at, updated_at
     ) VALUES (${RENAMED.marks}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
               ?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? > 0 THEN datetime('now') END, datetime('now'))
     ON CONFLICT(customer_slug) DO UPDATE SET
       ${RENAMED.updates},
       entity_id               = excluded.entity_id,
       last_heartbeat_ts       = excluded.last_heartbeat_ts,
       last_audit_ts           = COALESCE(excluded.last_audit_ts, fleet_status.last_audit_ts),
       last_skill_ts           = COALESCE(excluded.last_skill_ts, fleet_status.last_skill_ts),
       process_uptime_seconds  = COALESCE(excluded.process_uptime_seconds, fleet_status.process_uptime_seconds),
       version                 = COALESCE(excluded.version, fleet_status.version),
       heartbeat_status        = excluded.heartbeat_status,
       sticky_stop_level       = excluded.sticky_stop_level,
       sticky_stop_reason      = excluded.sticky_stop_reason,
       sticky_stop_condition   = excluded.sticky_stop_condition,
       scheduler_ok                  = excluded.scheduler_ok,
       scheduler_max_overdue_seconds = excluded.scheduler_max_overdue_seconds,
       connectors_json         = excluded.connectors_json,
       connector_check_ok      = excluded.connector_check_ok,
       connector_token_age_json = excluded.connector_token_age_json,
       spec_control_json       = excluded.spec_control_json,
       spec_control_ok         = excluded.spec_control_ok,
       webhook_surface_json    = excluded.webhook_surface_json,
       webhook_surface_ok      = excluded.webhook_surface_ok,
       cron_containment        = excluded.cron_containment,
       audit_write_failures    = COALESCE(excluded.audit_write_failures, fleet_status.audit_write_failures),
       audit_write_failure_reasons_json = COALESCE(excluded.audit_write_failure_reasons_json, fleet_status.audit_write_failure_reasons_json),
       audit_write_failures_rose_at = CASE
         WHEN excluded.audit_write_failures > COALESCE(fleet_status.audit_write_failures, 0) THEN datetime('now')
         ELSE fleet_status.audit_write_failures_rose_at END,
       audit_head              = COALESCE(excluded.audit_head, fleet_status.audit_head),
       audit_rows              = COALESCE(excluded.audit_rows, fleet_status.audit_rows),
       gateway_loop_ok            = excluded.gateway_loop_ok,
       gateway_loop_age_seconds   = excluded.gateway_loop_age_seconds,
       gateway_supervisor_state   = excluded.gateway_supervisor_state,
       gateway_restarts_last_hour = excluded.gateway_restarts_last_hour,
       send_refusals           = COALESCE(excluded.send_refusals, fleet_status.send_refusals),
       send_refusals_last_ts   = COALESCE(excluded.send_refusals_last_ts, fleet_status.send_refusals_last_ts),
       send_refusals_json      = COALESCE(excluded.send_refusals_json, fleet_status.send_refusals_json),
       tool_failures_json      = excluded.tool_failures_json,
       shortfalls              = COALESCE(excluded.shortfalls, fleet_status.shortfalls),
       shortfalls_last_ts      = COALESCE(excluded.shortfalls_last_ts, fleet_status.shortfalls_last_ts),
       shortfalls_json         = COALESCE(excluded.shortfalls_json, fleet_status.shortfalls_json),
       image_ref               = excluded.image_ref,
       skills_version          = excluded.skills_version,
       config_digest           = excluded.config_digest,
       wakes_pending           = excluded.wakes_pending,
       selftest_json           = excluded.selftest_json,
       spec_json               = excluded.spec_json,
       bundles_json            = excluded.bundles_json,
       firm_inputs_json        = excluded.firm_inputs_json,
       sender_enrollment_json  = excluded.sender_enrollment_json,
       updated_at              = datetime('now')`

export async function upsertFleetStatus(db: D1Database, u: FleetStatusUpsert): Promise<void> {
  await db
    .prepare(FLEET_STATUS_UPSERT_SQL)
    .bind(
      ...RENAMED.values({
        scheduler_job_count: u.schedulerJobCount,
        jobs_running: u.release.jobsRunning,
        jobs_queued: u.release.jobsQueued,
      }),
      u.entityId,
      u.slug,
      u.beat.heartbeatTs,
      u.beat.lastAuditTs,
      u.beat.lastSkillTs,
      u.beat.processUptimeSeconds,
      u.beat.version,
      u.heartbeatStatus,
      u.stickyStopLevel,
      u.stickyStopReason,
      u.stickyStopCondition,
      u.schedulerOk,
      u.schedulerMaxOverdueSeconds,
      u.connectorsJson,
      u.connectorCheckOk,
      u.connectorTokenAgeJson,
      u.specControlJson,
      u.specControlOk,
      u.webhookSurfaceJson,
      u.webhookSurfaceOk,
      u.cronContainment,
      u.auditWriteFailures,
      u.auditWriteFailureReasons === null ? null : JSON.stringify(u.auditWriteFailureReasons),
      u.auditHead,
      u.auditRows,
      u.gatewayLoopOk,
      u.gatewayLoopAgeSeconds,
      u.gatewaySupervisorState,
      u.gatewayRestartsLastHour,
      u.sendRefusals,
      u.sendRefusalsLastTs,
      u.sendRefusalsJson,
      u.toolFailuresJson,
      u.shortfalls,
      u.shortfallsLastTs,
      u.shortfallsJson,
      u.release.imageRef,
      u.release.skillsVersion,
      u.release.configDigest,
      u.release.wakesPending,
      u.selftestJson,
      u.specJson,
      u.release.bundlesJson,
      u.release.firmInputsJson,
      u.release.senderEnrollmentJson,
      // A first beat that already reports losses is a rise (it is how the
      // heartbeat's own delta treats it); migration 0132.
      u.auditWriteFailures
    )
    .run()
}

interface AuditWriteFailureState {
  total: number | null
  reasons: Record<string, number> | null
}

/**
 * The prior cumulative audit-write-failure count for a seat and its reason
 * histogram, each null when the seat has never reported one. Read BEFORE the
 * upsert overwrites them (#2498, migration 0131). The stored histogram was
 * written by this module from a parsed beat, and is re-parsed on the way out
 * all the same: a value that is not the shape reads as unknown.
 */
export async function readAuditWriteFailureState(
  db: D1Database,
  slug: string
): Promise<AuditWriteFailureState> {
  const row = await db
    .prepare(
      'SELECT audit_write_failures, audit_write_failure_reasons_json FROM fleet_status WHERE customer_slug = ?'
    )
    .bind(slug)
    .first<{
      audit_write_failures: number | null
      audit_write_failure_reasons_json: string | null
    }>()
  let reasons: Record<string, number> | null = null
  if (typeof row?.audit_write_failure_reasons_json === 'string') {
    try {
      reasons = parseAuditWriteFailureReasons(JSON.parse(row.audit_write_failure_reasons_json))
    } catch {
      reasons = null
    }
  }
  return { total: row?.audit_write_failures ?? null, reasons }
}

export function deriveHeartbeatStatus(
  heartbeatIso: string,
  periodSec: number,
  graceMin: number
): 'green' | 'yellow' | 'red' | 'unknown' {
  const ts = Date.parse(heartbeatIso)
  if (Number.isNaN(ts)) return 'unknown'
  const ageSec = Math.floor((Date.now() - ts) / 1000)
  if (ageSec < 2 * periodSec) return 'green'
  if (ageSec < graceMin * 60) return 'yellow'
  return 'red'
}
