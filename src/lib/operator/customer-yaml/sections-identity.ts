/**
 * Identity + runtime + users section validators for customer.yaml.
 * Kept apart from validator.ts to honor the 500/75/15 ceiling.
 */

import {
  ACCEPTED_SCHEMA_VERSIONS,
  ACCEPTED_USER_ROLES,
  WORK_MEMORY_MB_BOUNDS,
  SLUG_PATTERN,
  type WorkMemoryMb,
  type MachineSpec,
  type User,
  type UserRole,
  type ValidationError,
} from './types'
import { isPlainObject } from './helpers'

/**
 * Per-user voice profile slug — validates against SLUG_PATTERN and
 * enforces uniqueness across users[]. Sharing a profile defeats the
 * per-user attribution model, so duplicates are an authoring error.
 *
 * Returns the slug on success, '' when the field is absent (legacy
 * users continue to work), or null when the field is present but
 * invalid (the matching ValidationError has been pushed).
 */
function checkVoiceProfileId(
  raw: unknown,
  i: number,
  seenVoiceProfileIds: Set<string>,
  errors: ValidationError[]
): string | null {
  if (raw === undefined || raw === null) return null
  if (typeof raw !== 'string') {
    errors.push({
      code: 'TypeMismatch',
      path: `users[${i}].voice_profile_id`,
      message: 'users[].voice_profile_id must be a string when present',
    })
    return null
  }
  if (!SLUG_PATTERN.test(raw)) {
    errors.push({
      code: 'InvalidSlug',
      path: `users[${i}].voice_profile_id`,
      message: 'users[].voice_profile_id must match ^[a-z0-9][a-z0-9-]{0,31}$',
    })
    return null
  }
  if (seenVoiceProfileIds.has(raw)) {
    errors.push({
      code: 'DuplicateVoiceProfileId',
      path: `users[${i}].voice_profile_id`,
      message: `users[].voice_profile_id "${raw}" is duplicated; two users cannot share a voice profile`,
    })
    return raw
  }
  seenVoiceProfileIds.add(raw)
  return raw
}

export function checkSchemaVersion(
  root: Record<string, unknown>,
  errors: ValidationError[]
): number {
  const v = root['schema_version']
  if (v === undefined || v === null) {
    errors.push({
      code: 'MissingField',
      path: 'schema_version',
      message: 'schema_version is required (must be 1)',
    })
    return 0
  }
  if (typeof v !== 'number' || !Number.isInteger(v)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'schema_version',
      message: 'schema_version must be an integer',
    })
    return 0
  }
  if (!(ACCEPTED_SCHEMA_VERSIONS as readonly number[]).includes(v)) {
    errors.push({
      code: 'SchemaVersionUnsupported',
      path: 'schema_version',
      message: `schema_version ${v} is not in the accepted set [${ACCEPTED_SCHEMA_VERSIONS.join(', ')}]`,
    })
    return 0
  }
  return v
}

export function checkCustomerId(
  root: Record<string, unknown>,
  errors: ValidationError[]
): string | null {
  const id = root['customer_id']
  if (id === undefined || id === null) {
    errors.push({
      code: 'MissingField',
      path: 'customer_id',
      message: 'customer_id is required',
    })
    return null
  }
  if (typeof id !== 'string') {
    errors.push({
      code: 'TypeMismatch',
      path: 'customer_id',
      message: 'customer_id must be a string',
    })
    return null
  }
  if (id.length === 0) {
    errors.push({
      code: 'EmptyField',
      path: 'customer_id',
      message: 'customer_id must not be empty',
    })
    return null
  }
  if (!SLUG_PATTERN.test(id)) {
    errors.push({
      code: 'InvalidSlug',
      path: 'customer_id',
      message: 'customer_id must match ^[a-z0-9][a-z0-9-]{0,31}$',
    })
    return null
  }
  return id
}

export function checkPracticeAreas(
  root: Record<string, unknown>,
  vertical: string | null,
  errors: ValidationError[]
): string[] {
  const raw = root['practice_areas']
  if (raw === undefined || raw === null) {
    if (vertical === 'law-firm') {
      errors.push({
        code: 'MissingField',
        path: 'practice_areas',
        message: 'practice_areas is required when vertical=law-firm',
      })
    }
    return []
  }
  if (!Array.isArray(raw)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'practice_areas',
      message: 'practice_areas must be a list of strings',
    })
    return []
  }
  const out: string[] = []
  for (let i = 0; i < raw.length; i++) {
    const item: unknown = raw[i]
    if (typeof item !== 'string' || item.length === 0) {
      errors.push({
        code: 'TypeMismatch',
        path: `practice_areas[${i}]`,
        message: 'practice_areas entries must be non-empty strings',
      })
      continue
    }
    out.push(item)
  }
  return out
}

export function checkMachine(
  root: Record<string, unknown>,
  errors: ValidationError[]
): MachineSpec | null {
  const m = root['machine']
  if (m === undefined || m === null) {
    errors.push({ code: 'MissingField', path: 'machine', message: 'machine is required' })
    return null
  }
  if (!isPlainObject(m)) {
    errors.push({ code: 'TypeMismatch', path: 'machine', message: 'machine must be an object' })
    return null
  }
  return checkMachineFields(m, errors)
}

/**
 * No seat runs below 2 GB. The core Operator alone (gateway ~500 MB, webhook,
 * gate) left the 1 GB seats 15-60 MB free and stalling (captain-mark,
 * 2026-10-31; 49 MB on 2026-11-03 with no law machinery loaded), and pilot hit
 * a startup crash loop at 1 GB on 2026-09-01. A size the product cannot run on
 * is not a choice a seat gets to author.
 */
export const MIN_SEAT_MEMORY_MB = 2048

/**
 * No seat runs on one shared CPU either. Raising memory to 2 GB (above) left
 * the CPU at shared-cpu-1x, and on 2026-11-09 captain-mark sat at 84% CPU steal
 * after a routine release: its gateway's startup (a session-store sweep, then
 * session recovery) could not finish inside hermes' 3-minute loop watchdog,
 * which killed it with exit 75 at 01:10 and 01:30 UTC while the couple's
 * assistant went unanswered. Two shared CPUs is the floor; performance sizes
 * and larger shared sizes pass.
 */
export const MIN_SEAT_SHARED_CPUS = 2

/** The vCPU count a Fly size names, or null when the name is not a Fly size. */
export function seatSizeCpus(
  size: string
): { kind: 'shared' | 'performance'; cpus: number } | null {
  const match = /^(shared|performance)-cpu-(\d+)x$/.exec(size)
  if (!match) return null
  return { kind: match[1] as 'shared' | 'performance', cpus: Number(match[2]) }
}

function checkMachineSize(size: string, errors: ValidationError[]): boolean {
  const parsed = seatSizeCpus(size)
  if (parsed && parsed.kind === 'shared' && parsed.cpus < MIN_SEAT_SHARED_CPUS) {
    errors.push({
      code: 'EnumViolation',
      path: 'machine.size',
      message: `machine.size must be shared-cpu-${MIN_SEAT_SHARED_CPUS}x or larger (a one-CPU seat cannot finish its own startup under load)`,
    })
    return false
  }
  return true
}

function checkMachineFields(
  m: Record<string, unknown>,
  errors: ValidationError[]
): MachineSpec | null {
  const size = m['size']
  const mem = m['memory_mb']
  let ok = true
  if (typeof size !== 'string' || size.length === 0) {
    errors.push({
      code: 'MissingField',
      path: 'machine.size',
      message: 'machine.size is required',
    })
    ok = false
  } else if (!checkMachineSize(size, errors)) {
    ok = false
  }
  if (typeof mem !== 'number' || !Number.isInteger(mem)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'machine.memory_mb',
      message: 'machine.memory_mb must be an integer',
    })
    ok = false
  } else if (mem < MIN_SEAT_MEMORY_MB || mem > 8192) {
    errors.push({
      code: 'EnumViolation',
      path: 'machine.memory_mb',
      message: `machine.memory_mb must be between ${MIN_SEAT_MEMORY_MB} and 8192`,
    })
    ok = false
  }
  const workMemory = checkWorkMemory(m['lane_memory_mb'], errors)
  if (workMemory === false || !ok) return null
  const spec: MachineSpec = { size: size as string, memory_mb: mem as number }
  if (workMemory) spec.lane_memory_mb = workMemory
  return spec
}

const WORK_MEMORY_KEYS = ['medchron', 'demand'] as const

function checkWorkMemoryValue(
  key: (typeof WORK_MEMORY_KEYS)[number],
  v: unknown,
  errors: ValidationError[]
): boolean {
  const path = `machine.lane_memory_mb.${key}`
  if (typeof v !== 'number' || !Number.isInteger(v)) {
    errors.push({ code: 'TypeMismatch', path, message: `${path} must be an integer (MiB)` })
    return false
  }
  if (v < WORK_MEMORY_MB_BOUNDS.min || v > WORK_MEMORY_MB_BOUNDS.max) {
    errors.push({
      code: 'EnumViolation',
      path,
      message: `${path} must be between ${WORK_MEMORY_MB_BOUNDS.min} and ${WORK_MEMORY_MB_BOUNDS.max}`,
    })
    return false
  }
  return true
}

/**
 * `machine.lane_memory_mb`: optional; each kind of work optional, an integer MiB in
 * bounds. Returns undefined when unauthored, false when invalid (errors pushed).
 */
function checkWorkMemory(
  raw: unknown,
  errors: ValidationError[]
): WorkMemoryMb | undefined | false {
  if (raw === undefined || raw === null) return undefined
  if (!isPlainObject(raw)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'machine.lane_memory_mb',
      message: 'machine.lane_memory_mb must be an object',
    })
    return false
  }
  let ok = true
  for (const key of Object.keys(raw)) {
    if (!(WORK_MEMORY_KEYS as readonly string[]).includes(key)) {
      errors.push({
        code: 'EnumViolation',
        path: `machine.lane_memory_mb.${key}`,
        message: `machine.lane_memory_mb.${key}: unknown kind of work (known: ${WORK_MEMORY_KEYS.join(', ')})`,
      })
      ok = false
    }
  }
  const out: WorkMemoryMb = {}
  for (const key of WORK_MEMORY_KEYS) {
    const v = raw[key]
    if (v === undefined) continue
    if (checkWorkMemoryValue(key, v, errors)) out[key] = v as number
    else ok = false
  }
  return ok ? out : false
}

export function checkUsers(root: Record<string, unknown>, errors: ValidationError[]): User[] {
  const raw = root['users']
  if (raw === undefined || raw === null) {
    errors.push({ code: 'MissingField', path: 'users', message: 'users is required' })
    return []
  }
  if (!Array.isArray(raw)) {
    errors.push({ code: 'TypeMismatch', path: 'users', message: 'users must be a list' })
    return []
  }
  if (raw.length === 0) {
    errors.push({
      code: 'EmptyList',
      path: 'users',
      message: 'users must contain at least one entry',
    })
    return []
  }
  const out: User[] = []
  const seenVoiceProfileIds = new Set<string>()
  for (let i = 0; i < raw.length; i++) {
    const u = checkOneUser(raw[i], i, seenVoiceProfileIds, errors)
    if (u !== null) out.push(u)
  }
  return out
}

function checkOneUser(
  u: unknown,
  i: number,
  seenVoiceProfileIds: Set<string>,
  errors: ValidationError[]
): User | null {
  if (!isPlainObject(u)) {
    errors.push({
      code: 'TypeMismatch',
      path: `users[${i}]`,
      message: 'users entries must be objects',
    })
    return null
  }
  const email = u['email']
  const role = u['role']
  const fullName = u['full_name']
  let valid = true
  if (typeof email !== 'string' || email.length === 0) {
    errors.push({
      code: 'MissingField',
      path: `users[${i}].email`,
      message: 'users[].email is required',
    })
    valid = false
  }
  if (typeof role !== 'string' || !(ACCEPTED_USER_ROLES as readonly string[]).includes(role)) {
    errors.push({
      code: 'EnumViolation',
      path: `users[${i}].role`,
      message: `users[].role must be one of: ${ACCEPTED_USER_ROLES.join(', ')}`,
    })
    valid = false
  }
  if (typeof fullName !== 'string' || fullName.length === 0) {
    errors.push({
      code: 'MissingField',
      path: `users[${i}].full_name`,
      message: 'users[].full_name is required',
    })
    valid = false
  }
  const voiceProfileId = checkVoiceProfileId(u['voice_profile_id'], i, seenVoiceProfileIds, errors)
  if (!valid) return null
  return {
    email: email as string,
    role: role as UserRole,
    full_name: fullName as string,
    voice_profile_id: voiceProfileId,
  }
}
