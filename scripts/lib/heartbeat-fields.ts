/**
 * The console's `HeartbeatBody` type, rendered from the one list of heartbeat
 * fields: `operator/observability/heartbeat-fields.json`.
 *
 * `heartbeat_ts` is the one field the ingest requires. Every other field is
 * `unknown`, so its parser has to check it.
 */

import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const SOURCE = 'operator/observability/heartbeat-fields.json'
export const HEARTBEAT_FIELDS_OUTPUT = 'src/lib/operator/heartbeat-fields.generated.ts'

export function renderHeartbeatFields(repoRoot: string): string {
  const { fields } = JSON.parse(readFileSync(resolve(repoRoot, SOURCE), 'utf8')) as {
    fields: { name: string }[]
  }
  const lines = fields.map(({ name }) =>
    name === 'heartbeat_ts' ? `  ${name}: string` : `  ${name}?: unknown`
  )
  return [
    `// Generated from ${SOURCE}. Do not edit: run`,
    '// `npx tsx scripts/gen-heartbeat-fields.ts`.',
    '',
    'export interface HeartbeatBody {',
    ...lines,
    '}',
    '',
  ].join('\n')
}
