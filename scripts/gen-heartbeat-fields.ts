/**
 * Write the console's heartbeat type from the field list the seat and the
 * console share (scripts/lib/heartbeat-fields.ts).
 *
 *   npx tsx scripts/gen-heartbeat-fields.ts
 *
 * tests/heartbeat-field-parity.test.ts fails when the written file is stale.
 */

import { writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { HEARTBEAT_FIELDS_OUTPUT, renderHeartbeatFields } from './lib/heartbeat-fields'

const repoRoot = resolve(import.meta.dirname, '..')
writeFileSync(resolve(repoRoot, HEARTBEAT_FIELDS_OUTPUT), renderHeartbeatFields(repoRoot))
console.log(`wrote ${HEARTBEAT_FIELDS_OUTPUT}`)
