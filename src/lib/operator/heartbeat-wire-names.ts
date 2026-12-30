/**
 * The one place that knows a heartbeat field by two names.
 *
 * The Product Definition calls a piece of work a task; a seat built before its
 * own rename still says `jobs`. A seat changes name only when its image is next
 * released, so both arrive for a while. Everything past this file sees the new
 * name only. When every seat sends the new names, delete this file and its
 * two callers' use of it.
 */

/** New field name -> the name an older seat sends it under. */
const RENAMED_FIELDS = {
  tasks_running: 'jobs_running',
  tasks_queued: 'jobs_queued',
  scheduler_routine_count: 'scheduler_job_count',
} as const

/**
 * The beat with each renamed field under its new name. A beat carrying both
 * says the same thing twice, and the new name is the one that is read, even
 * when its value is junk: an unreadable count is unknown, never the old one.
 */
export function withNewFieldNames(beat: Record<string, unknown>): Record<string, unknown> {
  const out = { ...beat }
  for (const [now, old] of Object.entries(RENAMED_FIELDS)) {
    if (!(now in out) && old in out) out[now] = out[old]
    delete out[old]
  }
  return out
}

/**
 * What the seat reports running from the tasks bundle, out of a stored
 * `bundles_json` map. The map itself is stored as the seat sent it, because the
 * release tool (operator/bin/lib/fleet/bundles.py) reads its key back.
 */
export function reportedTasksBundle(bundles: Record<string, unknown>): unknown {
  return 'tasks' in bundles ? bundles.tasks : bundles.jobs
}
