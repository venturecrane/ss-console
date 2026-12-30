/**
 * Rewrites a customer.yaml into the new settings names, for tests. It reads the
 * contract itself (operator/contracts/client-settings-names.yaml) and works the
 * other way round from the code under test, so the two cannot share a mistake
 * in the table.
 */
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { parse as parseYaml } from 'yaml'

interface Contract {
  version: number
  /** The permission scale, held to its own embedded copy in tests/permission-scale.test.ts. */
  scale: { word: string; value: string; older: string[] }[]
  keys: { at: string; new: string; old: string }[]
  values: { at: string; each_value?: boolean; map: Record<string, string> }[]
  older_levels: Record<string, Record<string, string>>
}

export const CONTRACT = parseYaml(
  readFileSync(resolve('operator/contracts/client-settings-names.yaml'), 'utf8')
) as Contract

export const CUSTOMERS = resolve('operator/customers')

/** Every seat directory that holds a customer.yaml. */
export function seatsWithConfig(): string[] {
  return readdirSync(CUSTOMERS).filter((d) => existsSync(join(CUSTOMERS, d, 'customer.yaml')))
}

export function seatConfig(slug: string): unknown {
  return parseYaml(readFileSync(join(CUSTOMERS, slug, 'customer.yaml'), 'utf8')) as unknown
}

type Node = Record<string, unknown>
const isMap = (v: unknown): v is Node => typeof v === 'object' && v !== null && !Array.isArray(v)

/** The mapping and key each contract path ends at, in `doc`. */
function ends(doc: unknown, at: string): { holder: Node; key: string }[] {
  const steps = at.split('.')
  let nodes: unknown[] = [doc]
  for (const step of steps.slice(0, -1)) {
    const key = step.replace('[]', '')
    nodes = nodes.filter(isMap).flatMap((n) => {
      const child = n[key]
      if (!step.endsWith('[]')) return [child]
      return Array.isArray(child) ? (child as unknown[]) : []
    })
  }
  const key = steps.at(-1) ?? ''
  return nodes
    .filter(isMap)
    .filter((n) => key.replace('[]', '') in n)
    .map((holder) => ({ holder, key }))
}

function mappings(doc: unknown, at: string): Node[] {
  return ends(doc, at).flatMap(({ holder, key }) => {
    const v = holder[key.replace('[]', '')]
    const items: unknown[] = key.endsWith('[]') && Array.isArray(v) ? v : [v]
    return items.filter(isMap)
  })
}

function renameInPlace(node: Node, from: string, to: string): void {
  const entries = Object.entries(node)
  for (const [k] of entries) delete node[k]
  for (const [k, v] of entries) node[k === from ? to : k] = v
}

/** A copy of `doc` in the new names; `choose` says yes or no at each place a name could change. */
export function inNewNames(doc: unknown, choose: () => boolean = () => true): unknown {
  const out = structuredClone(doc)
  for (const { at, each_value: each, map } of CONTRACT.values) {
    const back = Object.fromEntries(Object.entries(map).map(([n, o]) => [o, n]))
    const swap = (holder: Node, key: string): void => {
      const v = holder[key]
      if (typeof v === 'string' && Object.hasOwn(back, v) && choose()) holder[key] = back[v]
    }
    if (each) for (const m of mappings(out, at)) for (const k of Object.keys(m)) swap(m, k)
    else for (const { holder, key } of ends(out, at)) swap(holder, key)
  }
  // Children first: a path is written with the old words above it.
  for (const { at, new: to, old: from } of [...CONTRACT.keys].reverse()) {
    for (const node of mappings(out, at)) {
      if (from in node && choose()) renameInPlace(node, from, to)
    }
  }
  return out
}
