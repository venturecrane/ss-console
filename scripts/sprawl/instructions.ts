/**
 * The instruction-page census: how many words each page of instructions an
 * agent reads at run time holds. The sprawl audit's other measures read code;
 * none sees prose, and a page of instructions only ever grew (the lead's brief
 * went from 1,517 to 4,283 words in 32 changes, none shorter), because each
 * fix added a sentence and nobody's job was to take one out.
 *
 * A page is listed by its key in scripts/sprawl/instruction-baseline.json:
 *   - `<path>`: a tracked file, counted whole;
 *   - `<path>::<NAME>`: the module-level triple-quoted string `NAME` in a
 *     Python file (a prompt held in code), counted as written;
 *   - `<path>::*`: every one-line string literal in a Python file (the words
 *     code says at the moment they are needed, such as a refusal's `say`),
 *     never its comments or triple-quoted docstrings. A sentence moved from a
 *     brief into one of these is still counted.
 * To put another page under the ratchet, add its key with its count today.
 *
 * What the count cannot see: a prompt built from a listed string by
 * concatenation, `.replace` or `{CONSTANT}` interpolation is counted only for
 * the parts that are themselves listed strings. verify_reader.py's
 * PICTURE_BRIEF is BRIEF with its inserted paragraph (PICTURE_READING, listed)
 * and two short phrase swaps, which are not counted.
 *
 * tests/instruction-ratchet.test.ts gates it: a page longer than its number
 * fails, so a sentence goes in only when as much comes out in the same change.
 * The fix for a failure is never a higher number: give the instruction its
 * right home (what the tool prints when it is used, the refusal's own message,
 * the document kind's guidance) and the page is the last place it goes.
 */

import { readFileSync } from 'node:fs'

export const INSTRUCTION_BASELINE = 'scripts/sprawl/instruction-baseline.json'

/** Words as `wc -w` counts them: runs of non-whitespace. */
export function wordCount(text: string): number {
  const words = text.match(/\S+/g)
  return words === null ? 0 : words.length
}

/**
 * The body of the module-level triple-quoted string `name` in Python source,
 * or undefined when the file assigns no such string.
 */
export function pythonString(source: string, name: string): string | undefined {
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) return undefined
  const m = new RegExp(`^${name}(?::[^=\\n]+)? = ([rfRF]{0,2})"""([\\s\\S]*?)"""`, 'm').exec(source)
  if (m === null) return undefined
  // A backslash ending a line inside a string that is not raw joins the lines: it is not in the value.
  return /[rR]/.test(m[1]) ? m[2] : m[2].replace(/\\\n/g, '')
}

/**
 * The bodies of every one-line string literal in Python source ('...' or
 * "...", any prefix), one per line; comments and triple-quoted strings are
 * skipped, so a docstring is not counted as something the agent is told.
 */
export function pythonLiterals(source: string): string {
  const out: string[] = []
  let i = 0
  while (i < source.length) {
    const c = source[i]
    if (c === '#') {
      const end = source.indexOf('\n', i)
      i = end === -1 ? source.length : end
    } else if (c === '"' || c === "'") {
      const triple = source.startsWith(c.repeat(3), i)
      const quote = triple ? c.repeat(3) : c
      let j = i + quote.length
      while (j < source.length && !source.startsWith(quote, j)) j += source[j] === '\\' ? 2 : 1
      if (!triple) out.push(source.slice(i + 1, j))
      i = j + quote.length
    } else i += 1
  }
  return out.join('\n')
}

/** The text a key names. Throws when the file or the string is gone: a stale key must not pass as zero. */
export function instructionText(key: string, cwd = '.'): string {
  const [path, name] = key.split('::')
  const source = readFileSync(`${cwd}/${path}`, 'utf8')
  if (name === undefined) return source
  if (name === '*') return pythonLiterals(source)
  const body = pythonString(source, name)
  if (body === undefined) throw new Error(`${path}: no module-level triple-quoted string ${name}`)
  return body
}

/** Each listed page's word count today. */
export function instructionCensus(keys: string[], cwd = '.'): Map<string, number> {
  return new Map(keys.map((key) => [key, wordCount(instructionText(key, cwd))]))
}

/**
 * The baseline rewritten from the tree. A page that grew is refused: this
 * lowers numbers, it never raises one.
 */
export function loweredBaseline(
  now: Map<string, number>,
  baseline: Record<string, number>
): Record<string, number> {
  const grew = [...now].filter(([key, n]) => n > (baseline[key] ?? 0))
  if (grew.length > 0) {
    throw new Error(
      `refusing to raise: ${grew.map(([k, n]) => `${k} is ${n} words (baseline ${baseline[k]})`).join('; ')}`
    )
  }
  return Object.fromEntries([...now].sort(([a], [b]) => a.localeCompare(b)))
}
