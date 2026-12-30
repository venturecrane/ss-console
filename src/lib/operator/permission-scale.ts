/**
 * The one scale of what the Operator may do (docs/handbook/product-definition.md,
 * Authority): its four words, least to most, and every spelling a stored level
 * may have. Other TypeScript takes its words, its order and its translations here.
 *
 * The table is `scale` in operator/contracts/client-settings-names.yaml, embedded
 * because a Worker cannot read the repo; tests/permission-scale.test.ts holds the
 * two equal.
 */

export const PERMISSION_SCALE = [
  { word: 'surfaces_it', value: 'refused', older: ['flag-only'] },
  { word: 'prepares_it', value: 'draft_for_review', older: ['prepare-and-route'] },
  { word: 'asks_first', value: 'confirm', older: [] },
  { word: 'handles_it', value: 'autonomous', older: ['auto-handle'] },
] as const

type Level = (typeof PERMISSION_SCALE)[number]

/** A level as a routine list stores it. */
export type PermissionWord = Level['word']

/** A level as the programs hold it, and as the seat enforces it. */
export type PermissionValue = Level['value']

const isOlder = (level: Level, text: string): boolean =>
  (level.older as readonly string[]).includes(text)

/**
 * The word a routine list's level means: one of the four, or an older spelling,
 * which is still read (a list's file, one projected earlier, an agreement's own
 * wording) and which no program writes.
 */
export function permissionWord(stored: string): PermissionWord | null {
  return PERMISSION_SCALE.find((l) => l.word === stored || isOlder(l, stored))?.word ?? null
}

/** The level an agreement names outright ("Flag-only", "Prepares it"); null for any other wording. */
export function wordNamedBy(wording: string): PermissionWord | null {
  return permissionWord(wording.trim().toLowerCase().replace(/\s+/g, '_'))
}

export function permissionValue(word: PermissionWord): PermissionValue {
  return PERMISSION_SCALE.find((l) => l.word === word)!.value
}

/** The word for a level in any stored spelling, the programs' values included. */
export function wordOfStored(stored: string): PermissionWord | null {
  return PERMISSION_SCALE.find((l) => l.value === stored)?.word ?? permissionWord(stored)
}
