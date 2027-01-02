// Generated from operator/observability/heartbeat-fields.json. Do not edit: run
// `npx tsx scripts/gen-heartbeat-fields.ts`.

export interface HeartbeatBody {
  heartbeat_ts: string
  last_audit_ts?: unknown
  last_skill_ts?: unknown
  process_uptime_seconds?: unknown
  version?: unknown
  sticky_stop_level?: unknown
  sticky_stop_reason?: unknown
  sticky_stop_condition?: unknown
  scheduler_ok?: unknown
  scheduler_routine_count?: unknown
  scheduler_max_overdue_seconds?: unknown
  connector_check_ok?: unknown
  connectors?: unknown
  connector_token_age?: unknown
  spec_control_ok?: unknown
  spec_control?: unknown
  webhook_surface_ok?: unknown
  webhook_surface?: unknown
  cron_containment?: unknown
  audit_write_failures?: unknown
  audit_write_failure_reasons?: unknown
  audit_head?: unknown
  audit_rows?: unknown
  gateway_loop_ok?: unknown
  gateway_loop_age_seconds?: unknown
  gateway_supervisor_state?: unknown
  gateway_restarts_last_hour?: unknown
  send_refusals?: unknown
  send_refusals_last_ts?: unknown
  send_refusals_json?: unknown
  tool_failures?: unknown
  shortfalls?: unknown
  shortfalls_last_ts?: unknown
  shortfalls_json?: unknown
  image_ref?: unknown
  skills_version?: unknown
  config_digest?: unknown
  tasks_running?: unknown
  tasks_queued?: unknown
  wakes_pending?: unknown
  selftest?: unknown
  spec?: unknown
  bundles?: unknown
  firm_inputs?: unknown
  sender_enrollment?: unknown
}
