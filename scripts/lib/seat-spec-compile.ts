/**
 * Compile one seat's spec from resolved inputs, and sign or verify it.
 *
 * The inputs are resolved by the caller (scripts/compile-seat-spec.ts reads
 * them from files the shell fetched from R2), so this module is pure and every
 * refusal rule is testable on values alone. See ./seat-spec.ts for the shape.
 *
 * "CANNOT DETERMINE" NEVER PASSES ON ITS OWN (the image guard's rule, kept).
 * With no readable image manifest or capabilities file, the config may still
 * compile if it adds no requirement over the object the seat already boots
 * from: that claims nothing about the image, only that this publish cannot make
 * the seat worse. A kind whose image digests are unknown is refused outright,
 * because a kind schema has no "already booting" fallback to compare against.
 */

import { createPrivateKey, createPublicKey, sign, verify, type KeyObject } from 'node:crypto'

import { parse as parseYaml } from 'yaml'

import { reportedTasksBundle } from '../../src/lib/operator/heartbeat-wire-names'
import { usesNewSettingsNames } from '../../src/lib/operator/customer-yaml/settings-names'
import {
  KIND_INPUTS,
  SPEC_SCHEMA_VERSION,
  canonicalJson,
  capabilityNeeds,
  declaresSettingsNames,
  enabledSkills,
  imagePathOf,
  imageRequirements,
  isTasksBundlePointer,
  providedByImage,
  providedBySkills,
  scalar,
  sha256Hex,
  splitBundleNeeds,
  unmetCapabilities,
  type Capabilities,
} from './seat-spec'

/** A JSON input that may be absent (undefined), unreadable (Error), or parsed. */
export type MaybeJson = unknown

export interface CompileInputs {
  slug: string
  compiledFrom: string
  customerYaml: Buffer
  kindProofs: Buffer | null
  /**
   * The kinds of work whose firm-input manifest is present in the vault. Presence
   * only: the spec pins the SCHEMA a kind's inputs are read by, never the
   * inputs' bytes (2026-11-05, ADR 0094 amendment). Firm inputs publish on an
   * engagements merge and the seat adopts them live, so a byte pin would go
   * stale on every merge without an ss-console push to recompile it.
   */
  kinds: string[]
  /** kind of work -> sha256 of the schema module in the compiling checkout. */
  kindSchemaDigests: Record<string, string>
  imageManifest?: MaybeJson
  imageCapabilities?: MaybeJson
  imageKindInputs?: MaybeJson
  skillsPointer?: MaybeJson
  skillsManifest?: MaybeJson
  /**
   * vaults/<slug>/bundles/jobs-pointer.json: present and well formed only when
   * the seat mounts a tasks bundle at boot (ADR 0100 W5).
   */
  tasksBundlePointer?: MaybeJson
  /**
   * The manifest that pointer names. An Error here also stands for a pointer
   * that could not be read, so "could not tell" is never taken for "no bundle".
   */
  tasksBundleManifest?: MaybeJson
  /**
   * The seat's last heartbeat `bundles_json`, e.g. {"jobs": "<version>"}. A seat
   * that cannot install the bundle it is pointed at boots its previous one, so
   * the pointer alone does not say what runs.
   */
  tasksBundleReported?: MaybeJson
  /** The tasks bundle's guaranteed absolute paths, from the compiling checkout. */
  tasksBundlePaths?: string[]
  /** The customer.yaml the seat boots from now, for the cannot-determine fallback. */
  published?: Buffer
  /**
   * Provisioning: the image this config will run is built and deployed in the
   * same run, so there is no running image to check against (the reason the
   * image guard never ran there). Requirements are recorded, not checked; the
   * seat checks them against its own image when it verifies the spec.
   */
  unchecked?: boolean
}

export interface CompileResult {
  spec: Record<string, unknown>
  /** Refusals that block the customer.yaml publish as well as the spec. */
  imageRefusals: string[]
  /** Refusals that block only the spec. */
  kindRefusals: string[]
  notes: string[]
}

const isObj = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v) && !(v instanceof Error)

function describeImage(inputs: CompileInputs): { have: Set<string> | null; note: string } {
  let have: Set<string> | null = null
  let note = 'no image manifest for this seat'
  const m = inputs.imageManifest
  if (m instanceof Error) note = `the image manifest is unreadable (${m.message})`
  else if (m !== undefined) {
    have = providedByImage(m)
    note =
      have === null
        ? 'the image manifest is not a schema_version 1 manifest'
        : `image built from ${scalar((m as Record<string, unknown>).built_from, 'unknown commit')}`
  }
  const sm = inputs.skillsManifest
  if (sm instanceof Error)
    return { have, note: `${note}; the skills manifest is unreadable (${sm.message})` }
  if (sm === undefined) return { have, note }
  const fromSkills = providedBySkills(sm)
  if (fromSkills === null)
    return { have, note: `${note}; the skills manifest is not a fleet skills manifest (ignored)` }
  const version = String((sm as Record<string, unknown>).version)
  const merged = new Set([...(have ?? []), ...fromSkills])
  return {
    have: merged,
    note:
      have !== null
        ? `${note} plus skills release ${version}`
        : `skills release ${version} (${note})`,
  }
}

function publishedConfig(inputs: CompileInputs): { config: unknown } | { error: string } {
  if (!inputs.published) return { error: 'no published object to compare against' }
  try {
    return { config: parseYaml(inputs.published.toString()) }
  } catch (err) {
    return { error: `the published object is unreadable (${(err as Error).message})` }
  }
}

function checkImage(config: unknown, inputs: CompileInputs, notes: string[]): string[] {
  const required = imageRequirements(config)
  const { have, note } = describeImage(inputs)
  if (have !== null) {
    const missing = [...required].filter((r) => !have.has(r)).sort()
    if (missing.length === 0) {
      notes.push(`every skill and pre_run this config names is in the running image (${note})`)
      return []
    }
    return [
      `config names what the seat's running image lacks (${note}):`,
      ...missing.map((m) => `  ${m}`),
      'Rebuild the seat (reprovision) to publish this config with an image that carries it.',
    ]
  }
  const before = publishedConfig(inputs)
  if ('error' in before) {
    return [
      `cannot determine what the seat's running image carries: ${note}, and ${before.error}.`,
      'Refusing to publish; the seat rebuild (reprovision) publishes this config with its image.',
    ]
  }
  const was = imageRequirements(before.config)
  const added = [...required].filter((r) => !was.has(r)).sort()
  if (added.length > 0) {
    return [
      `cannot determine what the seat's running image carries (${note}), and this config adds:`,
      ...added.map((a) => `  ${a}`),
      'Refusing to publish; the seat rebuild (reprovision) publishes this config with its image.',
    ]
  }
  notes.push(
    `${note}; publishing because this config adds no skill or pre_run over the object the seat already boots from`
  )
  return []
}

function checkCapabilities(
  needs: Capabilities,
  config: unknown,
  inputs: CompileInputs,
  notes: string[]
): string[] {
  const total = Object.values(needs).reduce((n, v) => n + v.length, 0)
  if (total === 0) return []
  const caps = inputs.imageCapabilities
  if (isObj(caps)) {
    const missing = unmetCapabilities(needs, caps)
    return missing.length === 0
      ? []
      : [
          `the enabled skills need what the seat's image does not provide:`,
          ...missing.map((m) => `  ${m}`),
        ]
  }
  const why = caps instanceof Error ? `unreadable (${caps.message})` : 'not available'
  const before = publishedConfig(inputs)
  const was =
    'error' in before ? null : capabilityNeeds(enabledSkills(before.config), inputs.skillsManifest)
  const added = Object.entries(needs).flatMap(([kind, values]) =>
    values
      .filter((v) => !was || !(was as Record<string, string[]>)[kind].includes(v))
      .map((v) => `${kind.replace(/s$/, '')}:${v}`)
  )
  if (added.length === 0) {
    notes.push(
      `the image's capabilities are ${why}; the enabled skills need nothing new over the object the seat boots from`
    )
    return []
  }
  return [
    `cannot determine what the seat's image provides (its capabilities are ${why}), and this config adds needs:`,
    ...added.map((a) => `  ${a}`),
  ]
}

/** Whether the object the seat boots from is already in the new names; says so in a note. */
function alreadyRenamed(inputs: CompileInputs, notes: string[], unknown: string): boolean {
  const before = publishedConfig(inputs)
  if ('error' in before || !usesNewSettingsNames(before.config)) return false
  notes.push(`${unknown}; the object the seat boots from already uses the new settings names`)
  return true
}

/** Why the seat's image is not known to read the new settings names, or null when it is. */
function imageNamesProblem(inputs: CompileInputs, notes: string[]): string | null {
  const caps = inputs.imageCapabilities
  if (isObj(caps)) {
    return declaresSettingsNames(caps)
      ? null
      : "the seat's running image does not declare that it reads them"
  }
  const why = caps instanceof Error ? `unreadable (${caps.message})` : 'not available'
  if (alreadyRenamed(inputs, notes, `the image's capabilities are ${why}`)) return null
  return `cannot determine whether the seat's running image reads them (its capabilities are ${why})`
}

/**
 * Why the seat is not known to run the bundle it is pointed at, or null when it
 * is. The report is the seat's last one, which a paused seat keeps: it is held
 * here only for its first config in the new names, never for a later one.
 */
function bundleRunningProblem(
  version: string,
  inputs: CompileInputs,
  notes: string[]
): string | null {
  const report = inputs.tasksBundleReported
  const running = isObj(report) ? reportedTasksBundle(report) : undefined
  if (running === version) return null
  const why =
    typeof running === 'string'
      ? `the seat is pointed at tasks bundle ${version} but last reported running ${running === 'image' ? "the image's own copy" : running}`
      : `the seat has not reported which tasks bundle it runs, or its report could not be read (it is pointed at ${version})`
  return alreadyRenamed(inputs, notes, why) ? null : why
}

/** The same for its tasks bundle. No pointer means no bundle: the image's own copy runs. */
function bundleNamesProblem(inputs: CompileInputs, notes: string[]): string | null {
  const { tasksBundlePointer: pointer, tasksBundleManifest: manifest } = inputs
  if (pointer === undefined && manifest === undefined) return null
  if (isTasksBundlePointer(pointer) && isObj(manifest)) {
    return declaresSettingsNames(manifest)
      ? bundleRunningProblem(pointer.version, inputs, notes)
      : `the seat's tasks bundle ${String(manifest.version)} does not declare that it reads them`
  }
  const why = manifest instanceof Error ? manifest.message : 'its pointer or manifest is missing'
  return `cannot determine whether the seat's tasks bundle reads them (${why})`
}

/**
 * A config in the new settings names is read only by an image and a tasks bundle
 * built since the names were added; an older one would silently read every
 * renamed setting as unset. A config in the old names is never held here.
 */
function checkSettingsNames(config: unknown, inputs: CompileInputs, notes: string[]): string[] {
  if (!usesNewSettingsNames(config)) return []
  const problems = [imageNamesProblem(inputs, notes), bundleNamesProblem(inputs, notes)].filter(
    (p) => p !== null
  )
  if (problems.length === 0) return []
  return [
    'this config uses the new settings names, and:',
    ...problems.map((p) => `  ${p}`),
    'Release the seat onto an image and a tasks bundle that read them, then publish this config.',
  ]
}

function checkKinds(inputs: CompileInputs, kinds: string[]): string[] {
  const out: string[] = []
  const image = isObj(inputs.imageKindInputs) ? inputs.imageKindInputs : null
  for (const kind of kinds) {
    const want = inputs.kindSchemaDigests[kind]
    if (!want)
      out.push(
        `kind of work ${kind}: this checkout has no schema module ${KIND_INPUTS[kind].module}`
      )
    else if (image === null)
      out.push(
        `kind of work ${kind}: cannot determine the seat image's schema for it (no lane-inputs.json for its image)`
      )
    else if (image[kind] !== want) {
      out.push(
        `kind of work ${kind}: the seat image validates firm inputs against schema ${scalar(image[kind], 'none').slice(0, 12)}, this checkout against ${want.slice(0, 12)}; release the seat onto an image built from this schema`
      )
    }
  }
  return out
}

function skillsRef(pointer: unknown): Record<string, string> | null {
  if (!isObj(pointer)) return null
  const { version, manifest_key: key, manifest_sha256: sha } = pointer
  if (typeof version !== 'string' || typeof key !== 'string' || typeof sha !== 'string') return null
  return { version, manifest_key: key, manifest_sha256: sha }
}

/**
 * ADR 0100 W5: the Smokeball connector venv and the Document Deliverables System
 * ship in the tasks
 * bundle, not the image. On a seat whose pointer names a bundle, the bundle's
 * guaranteed paths are provided and recorded in the spec; on any other seat the
 * image alone must provide every need, exactly as before. The record names the
 * pointer's key, not its version, so a bundle release does not make every
 * published spec stale; `provides` is which needs the bundle answers.
 */
function bundleSplit(
  needs: Capabilities,
  inputs: CompileInputs,
  notes: string[]
): { bundles: Record<string, unknown> | undefined; imageNeeds: Capabilities } {
  if (!isTasksBundlePointer(inputs.tasksBundlePointer))
    return { bundles: undefined, imageNeeds: needs }
  const { image, fromBundle } = splitBundleNeeds(needs, inputs.tasksBundlePaths ?? [])
  if (fromBundle.length > 0) {
    notes.push(
      `the seat's tasks bundle provides ${fromBundle.length} path need(s) the image is not asked for`
    )
  }
  const pointerKey = `vaults/${inputs.slug}/bundles/jobs-pointer.json`
  return { bundles: { jobs: { pointer_key: pointerKey, provides: fromBundle } }, imageNeeds: image }
}

/** Compile a spec. Never throws on a refusal; the caller reads the refusal lists. */
export function compileSpec(inputs: CompileInputs): CompileResult {
  const notes: string[] = []
  const vault = `vaults/${inputs.slug}`
  let config: unknown
  try {
    config = parseYaml(inputs.customerYaml.toString())
  } catch (err) {
    return {
      spec: {},
      imageRefusals: [`customer.yaml is not YAML: ${(err as Error).message}`],
      kindRefusals: [],
      notes,
    }
  }
  const skills = enabledSkills(config)
  const needs = capabilityNeeds(
    skills,
    inputs.skillsManifest instanceof Error ? undefined : inputs.skillsManifest
  )
  const { bundles, imageNeeds } = bundleSplit(needs, inputs, notes)
  const kinds = [...new Set(inputs.kinds)].filter((l) => l in KIND_INPUTS).sort()
  const imageRefusals = inputs.unchecked
    ? []
    : [
        ...checkImage(config, inputs, notes),
        ...checkCapabilities(imageNeeds, config, inputs, notes),
        ...checkSettingsNames(config, inputs, notes),
      ]
  const kindRefusals = inputs.unchecked ? [] : checkKinds(inputs, kinds)
  if (inputs.unchecked) {
    notes.push('provisioning: requirements recorded, not checked (the image ships in this run)')
  }
  const spec = {
    schema_version: SPEC_SCHEMA_VERSION,
    slug: inputs.slug,
    compiled_from: inputs.compiledFrom,
    customer_yaml: { key: `${vault}/customer.yaml`, sha256: sha256Hex(inputs.customerYaml) },
    lane_proofs: inputs.kindProofs
      ? { key: `${vault}/lane-proofs.yaml`, sha256: sha256Hex(inputs.kindProofs) }
      : null,
    // Where each staged kind's inputs live, by key only: no digest of them.
    lanes: Object.fromEntries(
      kinds.map((l) => [l, { key: `${vault}/${KIND_INPUTS[l].manifest}` }])
    ),
    skills: skillsRef(inputs.skillsPointer),
    bundles,
    requires: {
      skills,
      image: [...imageRequirements(config)].sort(),
      capabilities: needs,
      lane_schema_digests: Object.fromEntries(
        kinds
          .filter((l) => inputs.kindSchemaDigests[l])
          .map((l) => [
            l,
            { path: imagePathOf(KIND_INPUTS[l].module), sha256: inputs.kindSchemaDigests[l] },
          ])
      ),
    },
  }
  return { spec, imageRefusals, kindRefusals, notes }
}

/** The bytes that are hashed, stored and signed. */
export function specBytes(spec: Record<string, unknown>): Uint8Array {
  return new TextEncoder().encode(canonicalJson(spec))
}

function toBase64(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes))
}

function fromBase64(text: string): Uint8Array {
  return Uint8Array.from(atob(text), (c) => c.charCodeAt(0))
}

/** Equal in everything but the commit it was compiled at: republishing would change nothing on the seat. */
export function sameSpec(a: unknown, b: unknown): boolean {
  if (!isObj(a) || !isObj(b)) return false
  const strip = (s: Record<string, unknown>) => canonicalJson({ ...s, compiled_from: undefined })
  return strip(a) === strip(b)
}

/** first 16 hex of sha256 over the raw 32-byte Ed25519 public key. */
export function keyIdOf(key: KeyObject): string {
  const der = key.export({ format: 'der', type: 'spki' })
  return sha256Hex(der.subarray(der.length - 32)).slice(0, 16)
}

export function specKey(slug: string, sha: string): string {
  return `fleet/specs/${slug}/${sha}.json`
}

/** Sign a spec. Refuses a key whose public half is not the committed one. */
export function signedPointer(
  spec: Record<string, unknown>,
  privatePem: string,
  publicPem: string
): Record<string, unknown> {
  const priv = createPrivateKey(privatePem)
  const committed = keyIdOf(createPublicKey(publicPem))
  const own = keyIdOf(createPublicKey(priv))
  if (own !== committed) {
    throw new Error(
      `the signing key (key_id ${own}) is not the committed seat-spec key (key_id ${committed})`
    )
  }
  const bytes = specBytes(spec)
  const sha = sha256Hex(bytes)
  return {
    schema_version: SPEC_SCHEMA_VERSION,
    slug: spec.slug,
    spec_sha256: sha,
    spec_key: specKey(String(spec.slug), sha),
    compiled_from: spec.compiled_from,
    key_id: own,
    signature: toBase64(sign(null, bytes, priv)),
  }
}

/** Why a pointer and spec bytes do not verify against the committed key, or null when they do. */
export function pointerProblem(
  pointer: unknown,
  bytes: Uint8Array,
  publicPem: string
): string | null {
  if (!isObj(pointer)) return 'the pointer is not a JSON object'
  const pub = createPublicKey(publicPem)
  if (pointer.key_id !== keyIdOf(pub))
    return `the pointer names key_id ${String(pointer.key_id)}, not the committed key`
  if (pointer.spec_sha256 !== sha256Hex(bytes))
    return 'the spec bytes do not hash to the pointer spec_sha256'
  if (typeof pointer.signature !== 'string') return 'the pointer carries no signature'
  let signature: Uint8Array
  try {
    signature = fromBase64(pointer.signature)
  } catch {
    return 'the pointer signature is not base64'
  }
  const ok = verify(null, bytes, pub, signature)
  return ok ? null : 'the signature does not verify against the committed key'
}
