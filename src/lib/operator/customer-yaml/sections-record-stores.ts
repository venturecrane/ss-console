/**
 * Optional `record_stores:` block validator (ss-console#2793).
 *
 * A record store is a directory on the seat's volume that an inbound-email
 * turn may write into, by name. The overlay's `hermes-smd-record-store` plugin
 * registers `record_store_list` / `record_store_read` / `record_store_write`
 * only on a seat that authors at least one store; the model names a store and a
 * record, never a path, and the write lands inside the authored directory or is
 * refused. This is the only write the webhook platform is ever offered, and
 * why the file toolset can stay off it.
 *
 * The rules here are the overlay's rules (`shared/record_store.py`
 * `path_problem`), restated so a config the console accepts is one the seat
 * will serve:
 *
 *   - `name` is kebab-case and unique; the skill text names the store by it.
 *   - `path` is an absolute, normalized directory under `/opt/data`, outside
 *     the runtime-owned prefixes (profile homes, the attachment spool, the
 *     extraction cache, `.smd`, medchron). A store on a profile home would put
 *     a cron store or a skill body one record name away.
 *   - the access posture, optional (ss#2793 follow-on, the broker view):
 *     `owner_field` names the frontmatter key that says whose a record is
 *     (present = private per owner, absent = shared by the roster);
 *     `readers` are addresses that may open every owner's records, read only;
 *     `index` are frontmatter keys the listing exposes so a capture can notice
 *     a colleague already holds this visitor without opening their notes.
 *     `readers` needs `owner_field`: a shared store has nothing to grant.
 *     `writers` are addresses that may write to the store at all: on an
 *     inbound turn nobody else may create or change a record (a program the
 *     roster reads and only the broker edits). With or without `owner_field`.
 *     `partition: sender` walls the store per person: each person's records
 *     live in their own directory, named by code from the turn's verified
 *     sender, and nobody reads across it, so it refuses `owner_field`,
 *     `readers` and `writers`. `managed: true` means only code writes the
 *     store; the model-facing write tool refuses it.
 *   - no other keys.
 *
 * Validate-only (pushes errors); the block is materialized by the overlay and
 * read by the plugin at boot, not consumed from the parsed CustomerYaml.
 */

import type { ValidationError } from './types'
import { isPlainObject } from './helpers'
import { SEAT_LAYOUT } from '../seat-layout.generated'

const STORE_NAME = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/
// A frontmatter key, as the overlay's FIELD_RE spells it.
const FIELD_NAME = /^[a-z][a-z0-9_]{0,63}$/
const POLICY_KEYS = ['owner_field', 'readers', 'index', 'writers', 'partition', 'managed'] as const
// The one partition mode, and the keys a partitioned store refuses: each would
// let someone see or change across the wall.
const PARTITION_MODES = ['sender'] as const
const PARTITION_EXCLUSIVE = ['owner_field', 'readers', 'writers'] as const
const ALLOWED_KEYS = new Set<string>(['name', 'path', ...POLICY_KEYS])
// The seat paths come from the generated seat layout (operator/contracts/seat-layout.yaml);
// .smd is not declared there, and medchron is the pre-ADR 0103 tree it leaves out.
const VOLUME_ROOT = SEAT_LAYOUT.data
const RESERVED_PREFIXES = [
  SEAT_LAYOUT.profiles,
  SEAT_LAYOUT.attachment_spool,
  SEAT_LAYOUT.smokeball_extract_cache,
  '/opt/data/.smd',
  '/opt/data/medchron',
  '/opt/data/jobs',
  SEAT_LAYOUT.tasks_data,
] as const

/**
 * Why an authored store path is refused, or null when it is fine. Purely
 * lexical, like the overlay's: it judges the authored string, not a disk.
 */
export function recordStorePathProblem(path: string): string | null {
  if (!path.startsWith('/')) return 'must be an absolute path'
  const segments = path.split('/')
  const normalized = segments.every((s, i) =>
    i === 0 ? s === '' : s !== '' && s !== '.' && s !== '..'
  )
  if (!normalized || (path.length > 1 && path.endsWith('/'))) {
    return "must be a normalized absolute path (no '..', '.', doubled or trailing separators)"
  }
  if (path === VOLUME_ROOT) return 'must be a directory under /opt/data, not /opt/data itself'
  if (!path.startsWith(VOLUME_ROOT + '/'))
    return "must live under /opt/data (the seat's persistent volume)"
  for (const reserved of RESERVED_PREFIXES) {
    if (path === reserved || path.startsWith(reserved + '/')) {
      return `must not live under ${reserved} (owned by the runtime)`
    }
  }
  return null
}

export function checkRecordStores(root: Record<string, unknown>, errors: ValidationError[]): void {
  const raw = root['record_stores']
  if (raw === undefined || raw === null) return // optional block
  if (!Array.isArray(raw)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'record_stores',
      message: 'record_stores must be a list of {name, path} entries',
    })
    return
  }
  const seen = new Set<string>()
  raw.forEach((entry, i) => {
    const prefix = `record_stores[${i}]`
    if (!isPlainObject(entry)) {
      errors.push({
        code: 'TypeMismatch',
        path: prefix,
        message: `${prefix} must be a mapping with name and path`,
      })
      return
    }
    const extra = Object.keys(entry)
      .filter((k) => !ALLOWED_KEYS.has(k))
      .sort()
    if (extra.length > 0) {
      errors.push({
        code: 'InvalidFormat',
        path: prefix,
        message: `${prefix}: unknown key(s) ${JSON.stringify(extra)}; only name, path, ${POLICY_KEYS.join(', ')}`,
      })
    }
    checkStorePolicy(entry, prefix, errors)
    const name = entry['name']
    if (typeof name !== 'string' || !STORE_NAME.test(name)) {
      errors.push({
        code: 'InvalidSlug',
        path: `${prefix}.name`,
        message: `${prefix}.name must be kebab-case (a-z, 0-9, -)`,
      })
    } else if (seen.has(name)) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.name`,
        message: `${prefix}.name: '${name}' is authored twice`,
      })
    } else {
      seen.add(name)
    }
    const path = entry['path']
    if (typeof path !== 'string') {
      errors.push({
        code: 'TypeMismatch',
        path: `${prefix}.path`,
        message: `${prefix}.path must be an absolute path string`,
      })
      return
    }
    const problem = recordStorePathProblem(path)
    if (problem) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.path`,
        message: `${prefix}.path: ${problem}`,
      })
    }
  })
}

/**
 * The access posture keys, judged as the overlay's `policy_problems` judges
 * them: same faults, same words, so a config the console accepts is one the
 * seat will serve.
 */
function checkStorePolicy(
  entry: Record<string, unknown>,
  prefix: string,
  errors: ValidationError[]
): void {
  checkPartitionKeys(entry, prefix, errors)
  if ('owner_field' in entry) {
    const owner = entry['owner_field']
    if (typeof owner !== 'string' || !FIELD_NAME.test(owner)) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.owner_field`,
        message: `${prefix}.owner_field: must be a frontmatter key (a-z, 0-9, _)`,
      })
    }
  }
  for (const key of ['readers', 'index', 'writers'] as const) {
    if (!(key in entry)) continue
    const value = entry[key]
    if (!Array.isArray(value) || !value.every((v) => typeof v === 'string' && v.length > 0)) {
      errors.push({
        code: 'TypeMismatch',
        path: `${prefix}.${key}`,
        message: `${prefix}.${key}: must be a list of non-empty strings`,
      })
      continue
    }
    if (key === 'readers' && !('owner_field' in entry)) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.readers`,
        message: `${prefix}.readers: needs owner_field (a shared store has nothing to grant)`,
      })
    }
    checkPolicyValues(key, value as string[], prefix, errors)
  }
}

/**
 * `partition` and `managed`, judged as the overlay's `policy_problems` judges
 * them: one partition mode (`sender`), no reader or writer across the wall, and
 * `managed` a boolean.
 */
function checkPartitionKeys(
  entry: Record<string, unknown>,
  prefix: string,
  errors: ValidationError[]
): void {
  if ('partition' in entry) {
    const mode = entry['partition']
    if (typeof mode !== 'string' || !(PARTITION_MODES as readonly string[]).includes(mode)) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.partition`,
        message: `${prefix}.partition: must be 'sender'`,
      })
    }
    for (const key of PARTITION_EXCLUSIVE) {
      if (key in entry) {
        errors.push({
          code: 'InvalidFormat',
          path: `${prefix}.partition`,
          message: `${prefix}.partition: cannot be combined with ${key} (a partitioned store has no reader or writer across its wall)`,
        })
      }
    }
  }
  if ('managed' in entry && typeof entry['managed'] !== 'boolean') {
    errors.push({
      code: 'TypeMismatch',
      path: `${prefix}.managed`,
      message: `${prefix}.managed: must be true or false`,
    })
  }
}

/** Each value of a list-valued posture key: an email address, or a frontmatter key for `index`. */
function checkPolicyValues(
  key: 'readers' | 'index' | 'writers',
  values: string[],
  prefix: string,
  errors: ValidationError[]
): void {
  for (const v of values) {
    if (key === 'index') {
      if (!FIELD_NAME.test(v)) {
        errors.push({
          code: 'InvalidFormat',
          path: `${prefix}.index`,
          message: `${prefix}.index: '${v}' is not a frontmatter key (a-z, 0-9, _)`,
        })
      }
    } else if (!v.includes('@') || v.trim() !== v) {
      errors.push({
        code: 'InvalidFormat',
        path: `${prefix}.${key}`,
        message: `${prefix}.${key}: '${v}' is not an email address`,
      })
    }
  }
}
