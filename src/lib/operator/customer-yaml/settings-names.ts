/**
 * The words a customer.yaml uses for a client's settings, new and old, and the
 * one translation from the new to the old (docs/plans/product-definition/
 * client-settings.md). Every reader on the console side sees the old words;
 * the seat's twin is canonical() in operator/hermes-smd-overlay/shared/
 * seat_config.py.
 *
 * The table is the contract operator/contracts/client-settings-names.yaml,
 * embedded because a Worker cannot read the repo; tests/settings-names.test.ts
 * holds the two equal.
 *
 * Paths are anchored at the root of the file, so a setting that shares a word
 * but sits elsewhere is never touched. Nothing here mutates its input or
 * throws on a malformed one: a shape that is not what the path expects is left
 * as it is for the validator to refuse.
 */

import { isPlainObject } from './helpers'

interface KeyName {
  /** Path of the mapping that holds the key, in the old words; [] is every item of a list. */
  at: string
  new: string
  old: string
}

interface ValueNames {
  /** Path of the value, in the old words. */
  at: string
  /** The value at the path is a mapping, and the names are its values. */
  each_value?: true
  map: Readonly<Record<string, string>>
}

const LEVELS = { handles_it: 'autonomous', asks_first: 'confirm', prepares_it: 'draft_for_review' }

export const SETTINGS_NAMES: {
  version: number
  /** Applied in order, parents first. */
  keys: readonly KeyName[]
  values: readonly ValueNames[]
  /** By kind of action: a level it no longer has, and the level that is read as. */
  older_levels: Readonly<Record<string, Readonly<Record<string, string>>>>
} = {
  version: 2,
  keys: [
    { at: 'personas[]', new: 'permissions', old: 'entitlements' },
    { at: 'personas[].entitlements', new: 'set', old: 'exposure' },
    { at: 'personas[].entitlements', new: 'limit', old: 'exposure_ceiling' },
    { at: 'people[]', new: 'communication_channel', old: 'channel' },
    { at: 'memory', new: 'relationships_enabled', old: 'user_profile_enabled' },
    { at: 'personas[].skills[].settings', new: 'per_task_cap_usd', old: 'per_job_cap_usd' },
    { at: 'machine', new: 'work_memory_mb', old: 'lane_memory_mb' },
  ],
  values: [
    { at: 'personas[].entitlements.exposure', each_value: true, map: LEVELS },
    { at: 'personas[].entitlements.exposure_ceiling', each_value: true, map: LEVELS },
    { at: 'users[].role', map: { administrator: 'principal' } },
  ],
  older_levels: { internal_write: { draft_for_review: 'autonomous' } },
}

type Visit = (node: unknown, path: string) => unknown

const has = (node: Record<string, unknown>, key: string): boolean => Object.hasOwn(node, key)

/**
 * `doc` with `visit` applied to every node at `at`. Only the containers on the
 * way to a changed node are copied, so an unchanged document is returned as the
 * same object, and key order is kept.
 */
function mapAt(doc: unknown, at: string, visit: Visit): unknown {
  const walk = (node: unknown, segments: string[], path: string): unknown => {
    const [segment, ...rest] = segments
    if (segment === undefined) return visit(node, path)
    const key = segment.replace(/\[\]$/, '')
    if (!isPlainObject(node) || !has(node, key)) return node
    const child = node[key]
    const childPath = path === '' ? key : `${path}.${key}`
    const next =
      key === segment ? walk(child, rest, childPath) : walkItems(child, rest, childPath, walk)
    return next === child ? node : { ...node, [key]: next }
  }
  return walk(doc, at.split('.'), '')
}

function walkItems(
  list: unknown,
  rest: string[],
  path: string,
  walk: (node: unknown, segments: string[], path: string) => unknown
): unknown {
  if (!Array.isArray(list)) return list
  const items: unknown[] = list
  const next = items.map((item, i) => walk(item, rest, `${path}[${i}]`))
  return next.some((item, i) => item !== items[i]) ? next : list
}

/** `node` with the new key renamed in place; dropped when the old one is there too. */
function renameKey(node: unknown, name: KeyName): unknown {
  if (!isPlainObject(node) || !has(node, name.new)) return node
  const both = has(node, name.old)
  return Object.fromEntries(
    Object.entries(node).flatMap(([key, value]): [string, unknown][] => {
      if (key !== name.new) return [[key, value]]
      return both ? [] : [[name.old, value]]
    })
  )
}

function renameValue(value: unknown, map: ValueNames['map']): unknown {
  return typeof value === 'string' && Object.hasOwn(map, value) ? map[value] : value
}

function renameValues(node: unknown, names: ValueNames): unknown {
  if (!names.each_value) return renameValue(node, names.map)
  if (!isPlainObject(node)) return node
  const entries = Object.entries(node)
  const next = entries.map(([key, value]) => [key, renameValue(value, names.map)] as const)
  return next.some(([, value], i) => value !== entries[i][1]) ? Object.fromEntries(next) : node
}

/**
 * What a stored level of one kind of action is read as: itself, or the level that
 * took the place of one the kind no longer has. For a level that does not come
 * through `canonicalSettings`: a projected row, a routine list, the seat's answer.
 */
export function readLevel(kind: string, stored: unknown): unknown {
  const older = SETTINGS_NAMES.older_levels
  return Object.hasOwn(older, kind) ? renameValue(stored, older[kind]) : stored
}

function readLevels(node: unknown): unknown {
  if (!isPlainObject(node)) return node
  const entries = Object.entries(node)
  const next = entries.map(([kind, value]) => [kind, readLevel(kind, value)] as const)
  return next.some(([, value], i) => value !== entries[i][1]) ? Object.fromEntries(next) : node
}

/** The document in the old words, each level read as it is now. The same object when neither changes it. */
export function canonicalSettings(doc: unknown): unknown {
  let out = inOldWords(doc)
  for (const names of SETTINGS_NAMES.values) {
    if (names.each_value) out = mapAt(out, names.at, readLevels)
  }
  return out
}

/** The document with its new words put in the old ones, and nothing else. */
export function inOldWords(doc: unknown): unknown {
  let out = doc
  for (const name of SETTINGS_NAMES.keys) {
    out = mapAt(out, name.at, (node) => renameKey(node, name))
  }
  for (const names of SETTINGS_NAMES.values) {
    out = mapAt(out, names.at, (node) => renameValues(node, names))
  }
  return out
}

/** Whether the document holds any new key or new value the translation would change. */
export function usesNewSettingsNames(doc: unknown): boolean {
  return inOldWords(doc) !== doc
}

/** A path's segments: names, and [..] list selectors whatever they hold. */
const SEGMENT = /\[[^\]]*\]|[^.[\]]+/g

/**
 * `path` rewritten segment by segment. `write` is given the parent's path in
 * the old words and answers with the word to write and the old word it stands
 * for; `enter` is told each list selector passed.
 */
function mapPath(
  path: string,
  write: (parent: string, segment: string) => { written: string; old: string },
  enter: (selector: string) => void = () => undefined
): string {
  let parent = ''
  return path.replace(SEGMENT, (segment) => {
    if (segment.startsWith('[')) {
      parent += '[]'
      enter(segment.slice(1, -1))
      return segment
    }
    const { written, old } = write(parent, segment)
    parent = parent === '' ? old : `${parent}.${old}`
    return written
  })
}

/** A settings path in the old words (`personas[slug=x].permissions.set` and the like). */
export function canonicalSettingsPath(path: string): string {
  return mapPath(path, (parent, segment) => {
    const name = SETTINGS_NAMES.keys.find((k) => k.at === parent && k.new === segment)
    const old = name?.old ?? segment
    return { written: old, old }
  })
}

/** A path in the old words, as the author of `doc` spelled it. */
export function authoredSettingsPath(doc: unknown, path: string): string {
  let node = doc
  return mapPath(
    path,
    (parent, old) => {
      const written = authoredKey(node, parent, old)
      node = isPlainObject(node) && has(node, written) ? node[written] : undefined
      return { written, old }
    },
    (selector) => {
      node = Array.isArray(node) ? (node[Number(selector)] as unknown) : undefined
    }
  )
}

function authoredKey(node: unknown, parent: string, old: string): string {
  if (!isPlainObject(node) || has(node, old)) return old
  const name = SETTINGS_NAMES.keys.find((k) => k.at === parent && k.old === old)
  return name !== undefined && has(node, name.new) ? name.new : old
}

export interface SettingsNameConflict {
  /** Both paths, as the author wrote them. */
  newPath: string
  oldPath: string
}

/** Every setting the document writes under both its new and its old word. */
export function settingsNameConflicts(doc: unknown): SettingsNameConflict[] {
  const out: SettingsNameConflict[] = []
  let seen = doc
  for (const name of SETTINGS_NAMES.keys) {
    seen = mapAt(seen, name.at, (node, path) => {
      if (isPlainObject(node) && has(node, name.new) && has(node, name.old)) {
        const parent = authoredSettingsPath(doc, path)
        out.push({ newPath: `${parent}.${name.new}`, oldPath: `${parent}.${name.old}` })
      }
      return renameKey(node, name)
    })
  }
  return out
}
