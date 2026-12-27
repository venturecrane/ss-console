/**
 * Columns with a new name (migration 0156), written under both names.
 *
 * Every reader still uses the old name. The new one is filled alongside it, from
 * the same value, so the readers can move over without a gap. The old names and
 * this file go away together once nothing reads them.
 */
export const NEW_COLUMN_NAME = {
  // operator_request_cards
  job_lane: 'work_kind',
  job_state: 'task_state',
  lane_key: 'task_kind',
  // operator_request_cards and fleet_status
  jobs_queued: 'tasks_queued',
  // fleet_status
  jobs_running: 'tasks_running',
  scheduler_job_count: 'scheduler_routine_count',
} as const

type OldName = keyof typeof NEW_COLUMN_NAME

/** The SQL pieces and the bind values that write each column under both names. */
export function underBothNames<C extends OldName>(oldNames: readonly C[]) {
  const names = oldNames.flatMap((old) => [old, NEW_COLUMN_NAME[old]])
  return {
    columns: names.join(', '),
    marks: names.map(() => '?').join(', '),
    updates: names.map((name) => `${name} = excluded.${name}`).join(', '),
    values: (row: Record<C, string | number | null>) =>
      oldNames.flatMap((old) => [row[old], row[old]]),
  }
}
