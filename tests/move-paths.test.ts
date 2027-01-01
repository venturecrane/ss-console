/** scripts/move-paths.ts renames a moved path everywhere it is named and raises no limit. */
import { describe, expect, it } from 'vitest'
import { renameIn, renameInPathList, rewrite, type Moves } from '../scripts/move-paths'

const moves: Moves = {
  'operator/old': 'operator/new/home',
  'operator/old/deep': 'operator/deep',
  'src/lib/one.ts': 'src/lib/two/one.ts',
}
const isFolder = (p: string) => !p.includes('.')
const list = (text: string) => renameInPathList(text, moves, isFolder)

describe('move-paths', () => {
  it('renames paths, imports and joined segments, longest match first', () => {
    expect(renameIn('operator/old/a.py:3 operator/old/deep/b.py', moves)).toBe(
      'operator/new/home/a.py:3 operator/deep/b.py'
    )
    expect(renameIn("from '../src/lib/one'", moves)).toBe("from '../src/lib/two/one'")
    expect(renameIn("join(ROOT, 'operator', 'old', 'x.py')", moves)).toBe(
      "join(ROOT, 'operator', 'new', 'home', 'x.py')"
    )
  })

  it('leaves longer names, other trees and site routes alone', () => {
    const text = 'operator/older docs/operator/old /operator/old src/lib/one.tsx'
    expect(renameIn(text, moves)).toBe(text)
  })

  it('moves a path once when its new name is another old name', () => {
    expect(renameIn('src/a src/b', { 'src/a': 'src/b', 'src/b': 'src/c' })).toBe('src/b src/c')
  })

  it('keeps the old path under # past, and covers what left a wider pattern', () => {
    const once = list('# why\noperator/old/**\n')
    expect(once).toMatch(/^# why\noperator\/new\/home\/\*\*\n\n# past: .*\noperator\/old\/\*\*\n$/)
    expect(list(once)).toBe(once)
    expect(renameInPathList('src/lib/**\n', { 'src/lib/x': 'src/y' }, isFolder)).toBe(
      'src/lib/**\nsrc/y/**\n'
    )
  })

  it('carries baseline numbers over, and refuses to merge two limits', () => {
    const size = 'operator/contracts/operator-module-size.json'
    expect(rewrite(size, '{\n "operator/old/a.py": 517\n}', moves, isFolder)).toBe(
      '{\n "operator/new/home/a.py": 517\n}'
    )
    const fn = 'operator/contracts/operator-function-size.json'
    expect(rewrite(fn, '{\n "old/a.py::f": 80\n}', moves, isFolder)).toBe(
      '{\n "new/home/a.py::f": 80\n}'
    )
    const both = '{\n "operator/old/a.py": 517,\n "operator/new/home/a.py": 600\n}'
    expect(() => rewrite(size, both, moves, isFolder)).toThrow(/already there/)
  })
})
