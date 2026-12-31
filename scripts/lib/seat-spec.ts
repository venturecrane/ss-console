/**
 * The compiled seat spec (Wave 2, W4): one canonical, signed description of what
 * a seat is configured to run and what that configuration requires of the
 * image it runs on. Pure: nothing here touches R2, git or the disk except
 * `readKindSchemaDigests`, which hashes this checkout's schema modules.
 *
 * WHAT A SPEC IS. `fleet/specs/<slug>/<spec_sha256>.json`, content-addressed,
 * plus a pointer `vaults/<slug>/spec-pointer.json` naming it and carrying an
 * Ed25519 signature over the spec's exact bytes. The spec carries references
 * (sha256 and object key), never the referenced bytes: the customer.yaml, the
 * kind-proofs seed, the skills release. Each staged kind's firm inputs are
 * named by KEY ONLY, with no digest (2026-11-05, ADR 0094 amendment): they
 * publish on an engagements merge (operator/bin/lib/publish-firm-inputs.sh)
 * and the seat adopts them live, so the spec pins what guards the seat, the
 * schema module those inputs are validated against, and not their bytes.
 *
 * REQUIREMENTS. What the config asks of an image, in three families:
 *   image         skill:<name>, pin:<name>@<6hex>, pre_run:<skill>/<file>,
 *                 checked against the image's image-manifest.json plus the
 *                 seat's skills release (the 2026-10-13 outage guard);
 *   capabilities  the paths, tools, broker verbs and action classes the
 *                 enabled skills need (the skills manifest's `needs`),
 *                 checked against the image's image-capabilities.json, except
 *                 that on a seat with a tasks bundle pointer the paths the
 *                 bundle guarantees (operator/templates/tasks-bundle-paths.txt,
 *                 ADR 0100 W5) count as provided, and the spec records them
 *                 under `bundles.jobs.provides`;
 *   kinds of work         for each kind of work whose firm inputs are staged, the digest of
 *                 the schema module those inputs are validated against,
 *                 checked against the image's lane-inputs.json.
 *
 * Image refusals block the customer.yaml publish (as the image guard always
 * has); a kind refusal blocks only the spec, because a schema the image does
 * not run says nothing about whether the customer.yaml is runnable.
 */

import {
  FIRM_INPUT_FILE_KINDS,
  FIRM_INPUT_KINDS,
  KIND_FIRM_MODULE,
} from '../../src/lib/operator/work-kinds.generated'
import { SETTINGS_NAMES } from '../../src/lib/operator/customer-yaml/settings-names'
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

export const SPEC_SCHEMA_VERSION = 1

/**
 * kind of work -> the runner module its firm inputs are validated against, and the
 * vault object (the kind's manifest, which pins every firm input of that kind
 * by sha256) whose presence says the kind is staged. The module
 * table equals operator/bin/lib/fleet/build.py WORK_KIND_SCHEMA_MODULES, the one
 * `fleet build` hashes into lane-inputs.json (tests/compile-seat-spec.test.ts
 * holds the two equal).
 */
export const KIND_INPUTS: Record<string, { module: string; manifest: string }> = Object.fromEntries(
  FIRM_INPUT_KINDS.map((kind) => [
    kind,
    {
      module: `operator/runners/tasks/${(KIND_FIRM_MODULE as Record<string, string>)[kind].replaceAll('.', '/')}.py`,
      manifest: FIRM_INPUT_FILE_KINDS.includes(kind)
        ? `${kind}-firm.yaml`
        : `${kind}/${kind}-firm.yaml`,
    },
  ])
)

const NEED_KINDS = ['paths', 'tools', 'verbs', 'action_classes'] as const
type NeedKind = (typeof NEED_KINDS)[number]
export type Capabilities = Record<NeedKind, string[]>

type Json = null | boolean | number | string | Json[] | { [k: string]: Json }
type Obj = Record<string, unknown>

const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const obj = (v: unknown): Obj | null =>
  typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Obj) : null

export function sha256Hex(bytes: Uint8Array | string): string {
  return createHash('sha256').update(bytes).digest('hex')
}

/** Canonical JSON: keys sorted at every depth, no whitespace. The signed bytes. */
export function canonicalJson(value: unknown): string {
  const norm = (v: unknown): Json => {
    if (Array.isArray(v)) return v.map(norm)
    const o = obj(v)
    if (o === null) return v as Json
    const out: { [k: string]: Json } = {}
    for (const k of Object.keys(o).sort()) if (o[k] !== undefined) out[k] = norm(o[k])
    return out
  }
  return JSON.stringify(norm(value))
}

// ---------------------------------------------------------------- requirements

function enabledSkillEntries(config: unknown): Obj[] {
  const out: Obj[] = []
  for (const persona of list(obj(config)?.personas)) {
    for (const s of list(obj(persona)?.skills)) {
      const skill = obj(s)
      if (skill && skill.enabled === true && typeof skill.name === 'string' && skill.name)
        out.push(skill)
    }
  }
  return out
}

/** Names of every enabled skill, sorted and unique. */
export function enabledSkills(config: unknown): string[] {
  return [...new Set(enabledSkillEntries(config).map((s) => scalar(s.name)))].sort()
}

/** A YAML scalar as text, or `fallback` for anything else (absent, a map, a list). */
export function scalar(value: unknown, fallback = ''): string {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
    ? String(value)
    : fallback
}

function cronRequirements(config: unknown, out: Set<string>): void {
  for (const persona of list(obj(config)?.personas)) {
    for (const e of list(obj(persona)?.cron)) {
      const entry = obj(e)
      const skill = scalar(entry?.skill).trim()
      const preRun = scalar(entry?.pre_run).trim()
      if (skill && preRun && scalar(entry?.wake_policy).trim() === 'pre_run_decides')
        out.add(`pre_run:${skill}/${preRun}`)
    }
  }
}

/** The image requirements a parsed customer.yaml carries (skill:, pin:, pre_run:). */
export function imageRequirements(config: unknown): Set<string> {
  const out = new Set<string>()
  for (const skill of enabledSkillEntries(config)) {
    const name = scalar(skill.name)
    out.add(`skill:${name}`)
    const version = scalar(skill.version, 'pending')
    if (version !== 'pending') out.add(`pin:${name}@${version}`)
  }
  cronRequirements(config, out)
  return out
}

/** What an image manifest provides, or null when it is not a schema_version 1 manifest. */
export function providedByImage(manifest: unknown): Set<string> | null {
  const m = obj(manifest)
  const skills = obj(m?.skills)
  if (!m || m.schema_version !== 1 || !skills) return null
  const out = new Set<string>()
  for (const [name, body] of Object.entries(skills)) {
    out.add(`skill:${name}`)
    const b = obj(body)
    if (typeof b?.pin === 'string') out.add(`pin:${name}@${b.pin}`)
    for (const file of list(b?.files)) out.add(`pre_run:${name}/${String(file)}`)
  }
  return out
}

/** What a skills release manifest provides (fleet/skills/<version>.json), or null. */
export function providedBySkills(manifest: unknown): Set<string> | null {
  const m = obj(manifest)
  const files = obj(m?.files)
  if (!m || !files || typeof m.version !== 'string') return null
  const out = new Set<string>()
  for (const rel of Object.keys(files)) {
    const [name, ...rest] = rel.split('/')
    if (!name || rest.length === 0) continue
    out.add(`skill:${name}`)
    out.add(`pre_run:${name}/${rest.join('/')}`)
  }
  for (const [name, pin] of Object.entries(obj(m.pins) ?? {}))
    if (typeof pin === 'string') out.add(`pin:${name}@${pin}`)
  return out
}

/** The union of the needs the skills manifest records for the given skills. */
export function capabilityNeeds(skills: string[], skillsManifest: unknown): Capabilities {
  const needs = obj(obj(skillsManifest)?.needs) ?? {}
  const out = Object.fromEntries(NEED_KINDS.map((k) => [k, new Set<string>()])) as Record<
    NeedKind,
    Set<string>
  >
  for (const skill of skills) {
    const n = obj(needs[skill])
    for (const kind of NEED_KINDS) for (const v of list(n?.[kind])) out[kind].add(String(v))
  }
  return Object.fromEntries(NEED_KINDS.map((k) => [k, [...out[k]].sort()])) as Capabilities
}

function directories(paths: Set<string>): Set<string> {
  const out = new Set<string>()
  for (const p of paths) {
    const parts = p.split('/')
    for (let i = 2; i < parts.length; i++) out.add(parts.slice(0, i).join('/'))
  }
  return out
}

/** Every need the image's capabilities do not provide (port of fleet/skills.py unmet_needs). */
export function unmetCapabilities(needs: Capabilities, caps: unknown): string[] {
  const c = obj(caps) ?? {}
  const have = Object.fromEntries(NEED_KINDS.map((k) => [k, new Set(list(c[k]).map(String))]))
  const dirs = directories(have.paths)
  const missing: string[] = []
  for (const kind of NEED_KINDS) {
    for (const need of needs[kind]) {
      const ok =
        kind === 'paths'
          ? have.paths.has(need) || dirs.has(need.replace(/\/+$/, ''))
          : have[kind].has(need)
      if (!ok) missing.push(`${kind.replace(/s$/, '')}:${need}`)
    }
  }
  return missing
}

/** sha256 of each kind's schema module in a checkout. */
export function readKindSchemaDigests(repo: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [kind, { module }] of Object.entries(KIND_INPUTS)) {
    const path = join(repo, module)
    if (existsSync(path)) out[kind] = sha256Hex(readFileSync(path))
  }
  return out
}

/** The image path a kind's schema module is installed at (operator/ -> /app/). */
export function imagePathOf(module: string): string {
  return `/app/${module.replace(/^operator\//, '')}`
}

// ---------------------------------------------------------------- tasks bundle

/**
 * The paths the tasks bundle guarantees on a seat that mounts it (ADR 0100
 * W5), relative to /opt. The one list scripts/ci-publish-bundle.sh refuses a
 * tarball against and gen-image-capabilities.py records as `bundle_paths`.
 */
export const TASKS_BUNDLE_PATHS_FILE = 'operator/templates/tasks-bundle-paths.txt'

/** The tasks bundle's guaranteed absolute paths in a checkout, or [] when it has no list. */
export function readTasksBundlePaths(repo: string): string[] {
  const path = join(repo, TASKS_BUNDLE_PATHS_FILE)
  if (!existsSync(path)) return []
  return readFileSync(path, 'utf8')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'))
    .map((l) => `/opt/${l}`)
    .sort()
}

const BUNDLE_VERSION_RE = /^[0-9]{12}-[0-9a-f]{8}$/

/**
 * Whether an image's capabilities file, or a tasks bundle's manifest, declares
 * that its programs read the new settings names (operator/contracts/
 * client-settings-names.yaml): a top-level `settings_names` at least the
 * contract's version. A file built before the declaration existed has none.
 */
export function declaresSettingsNames(doc: unknown): boolean {
  const declared = obj(doc)?.settings_names
  return (
    typeof declared === 'number' && Number.isInteger(declared) && declared >= SETTINGS_NAMES.version
  )
}

/**
 * True when `pointer` is a well-formed vaults/<slug>/bundles/jobs-pointer.json
 * (operator/bin/lib/fleet/bundles.py writes it): the seat mounts that release
 * at its next boot. Anything else (absent, unreadable, a key outside
 * fleet/bundles/jobs/) is "no bundle", so the image alone must provide.
 */
export function isTasksBundlePointer(pointer: unknown): pointer is { version: string } {
  const p = obj(pointer)
  if (!p) return false
  const { version, manifest_key: key, manifest_sha256: sha } = p
  return (
    typeof version === 'string' &&
    BUNDLE_VERSION_RE.test(version) &&
    key === `fleet/bundles/jobs/${version}.json` &&
    typeof sha === 'string' &&
    /^[0-9a-f]{64}$/.test(sha)
  )
}

/**
 * Split `needs` into what the image must provide and the paths the tasks bundle
 * provides instead. A path need is the bundle's when it is one of the bundle's
 * guaranteed paths or a directory above one (the rule unmetCapabilities applies
 * to the image's paths). Only paths move; tools, verbs and action classes are
 * always the image's.
 */
export function splitBundleNeeds(
  needs: Capabilities,
  bundlePaths: string[]
): { image: Capabilities; fromBundle: string[] } {
  const have = new Set(bundlePaths)
  const dirs = directories(have)
  const fromBundle = needs.paths.filter((p) => have.has(p) || dirs.has(p.replace(/\/+$/, '')))
  return {
    image: { ...needs, paths: needs.paths.filter((p) => !fromBundle.includes(p)) },
    fromBundle,
  }
}
