/**
 * The instruction-page ratchet: the same strict shape as
 * tests/sprawl-ratchet.test.ts, for prose an agent reads at run time.
 *
 * Each page listed in scripts/sprawl/instruction-baseline.json may not hold
 * more words than its number. A change that adds a sentence to a listed page
 * passes only by taking as much out of that page in the same change. A page
 * that got shorter fails too, until the number is lowered with
 * `npx tsx scripts/sprawl-audit.ts --write-instruction-baseline`, which
 * refuses to raise one.
 *
 * Never raise a number to pass. The page is the last place a fix goes: first
 * try what the tool prints when it is used, the refusal's own message, or the
 * document kind's guidance (scripts/sprawl/instructions.ts).
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { countRatchet } from '../scripts/sprawl/analyze'
import {
  INSTRUCTION_BASELINE,
  instructionCensus,
  loweredBaseline,
  pythonLiterals,
  pythonString,
  wordCount,
} from '../scripts/sprawl/instructions'
import { parseLiteralBaseline } from '../scripts/sprawl/sources'

describe('instruction-page census, on known answers', () => {
  it('counts words as wc -w does', () => {
    expect(wordCount('')).toBe(0)
    expect(wordCount('  one\ttwo\n\nthree `four`  ')).toBe(4)
  })

  it('reads a module-level triple-quoted string, plain or f-string, and no other', () => {
    const source = 'A = 1\nBRIEF = f"""one {X} two\nthree"""\nOTHER = """four"""\n'
    expect(pythonString(source, 'BRIEF')).toBe('one {X} two\nthree')
    expect(pythonString(source, 'OTHER')).toBe('four')
    expect(pythonString(source, 'MISSING')).toBeUndefined()
    expect(pythonString('    BRIEF = """indented"""\n', 'BRIEF')).toBeUndefined()
    expect(pythonString('JOINED = """one \\\ntwo"""\n', 'JOINED')).toBe('one two')
    expect(pythonString('RAW = r"""one \\\ntwo"""\n', 'RAW')).toBe('one \\\ntwo')
  })

  it('reads every one-line string literal, never a comment or a docstring', () => {
    const source = [
      'def f():',
      '    """a docstring"""',
      `    return "one two" + f'three {x}'  # four`,
      'X = {"k": "five \\" six"}',
      '',
    ].join('\n')
    expect(wordCount(pythonLiterals(source))).toBe(8)
    expect(pythonLiterals(source)).not.toMatch(/docstring|four/)
  })

  it('lowers a number and refuses to raise one', () => {
    expect(loweredBaseline(new Map([['a', 3]]), { a: 5 })).toEqual({ a: 3 })
    expect(() => loweredBaseline(new Map([['a', 6]]), { a: 5 })).toThrow(/refusing to raise/)
  })
})

describe('instruction-page ratchet', () => {
  const baseline = parseLiteralBaseline(
    readFileSync(INSTRUCTION_BASELINE, 'utf8'),
    INSTRUCTION_BASELINE
  )
  const census = instructionCensus(Object.keys(baseline))

  it('still lists the briefs the workspace lead and worker read, the words its refusals say, the words its tools print and the seat routing page, so deleting a line cannot drop a page from the cap', () => {
    expect(Object.keys(baseline)).toEqual(
      expect.arrayContaining([
        'operator/ops-machine/finisher/lead-brief.md',
        'operator/ops-machine/finisher/worker-brief.md',
        'operator/skills/matter-inbox-router/SKILL.md',
        'operator/workrunner_adapters/lead_says.py::*',
        'operator/workrunner_adapters/lead_says_rows.py::*',
        'operator/workrunner_adapters/tool_says.py::*',
      ])
    )
  })

  it('lists pages and reads words in each, so an empty list or a blind count cannot pass', () => {
    expect(census.size).toBeGreaterThan(0)
    expect([...census].filter(([, n]) => n === 0).map(([key]) => key)).toEqual([])
  })

  it('no listed page is longer than its number: take as much out as goes in', () => {
    expect(countRatchet(census, baseline, 0, 'words').rose).toEqual([])
  })

  it('the number is lowered whenever a page gets shorter', () => {
    expect(countRatchet(census, baseline, 0, 'words').fell).toEqual([])
  })
})
