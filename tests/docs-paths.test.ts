/** Every file path a current document names exists (scripts/lib/doc-paths.ts says why and how). */
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { deadPaths, isCurrentDoc } from '../scripts/lib/doc-paths'

const tracked = new Set(
  execFileSync('git', ['ls-files'], { encoding: 'utf8', maxBuffer: 64 << 20 }).split('\n')
)

describe('current documents name files that exist', () => {
  const docs = [...tracked].filter(isCurrentDoc)

  it('finds the current documents', () => {
    expect(docs.length).toBeGreaterThan(60)
  })

  it('no current document points at a file that is gone', () => {
    const dead = docs.flatMap((d) =>
      deadPaths(readFileSync(d, 'utf8'), tracked).map((hit) => `${d}:${hit}`)
    )
    expect(dead, dead.join('\n')).toEqual([])
  })

  it('catches a dead path, and lets a document say a file was removed', () => {
    const tree = new Set(['src/a.ts', 'docs/runbooks/operator/b.md'])
    expect(deadPaths('Run `src/a.ts:12`, then `operator/b.md`.', tree)).toEqual([])
    expect(deadPaths('ok\nRun `src/gone.ts`.', tree)).toEqual(['2: src/gone.ts'])
    expect(deadPaths('`src/gone.ts` was removed in May.', tree)).toEqual([])
    expect(deadPaths('# T\n\n> **Archived 2026-12-15.** Old.\n\n`src/gone.ts`', tree)).toEqual([])
  })
})
