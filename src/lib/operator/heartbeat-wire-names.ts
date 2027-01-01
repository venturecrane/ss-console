/**
 * What the seat reports running from the tasks bundle, out of a stored
 * `bundles_json` map. The map itself is stored as the seat sent it, because the
 * release tool (operator/bin/lib/fleet/bundles.py) reads its key back.
 */
export function reportedTasksBundle(bundles: Record<string, unknown>): unknown {
  return 'tasks' in bundles ? bundles.tasks : bundles.jobs
}
