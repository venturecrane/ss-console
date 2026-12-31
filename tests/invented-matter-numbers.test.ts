/**
 * This repository is public, and a firm's case number identifies its client's
 * case. An example case number is therefore invented: six digits starting with 9.
 *
 * The check knows no real number, only the shape one has today (six digits
 * starting with 20), so it needs no list to keep and gives none away. It does
 * not see a case number of another shape, a number inside a PDF or Word
 * fixture, or one written in a commit message or a PR.
 */
import { describe, it, expect } from 'vitest'
import { execFileSync } from 'node:child_process'
import { readFileSync, lstatSync } from 'node:fs'

const SHAPES = [
  // Standing alone: not part of a longer number, id, amount, decimal, dashed
  // code (SOW-YYYYMM-001), unicode escape, or a year with a clock time or a second date run into it.
  /(?<![\w.$])(?<!\\u)(?<!\d[-,:])20\d{4}(?!\w)(?!\.\d)(?!,\d{3}(?!\d))(?!-\d)(?!:\d)(?!\/\d)/g,
  // Built from a prefix: the fixed part, then a counter in braces.
  /["'`]20(?:\d{2,3}\$?\{\w+\}|\$?\{\w+:04d\})["'`]/g,
]

/** Six digits that are not a case number, or a record that is not rewritten. */
const EXEMPT: { path: RegExp; why: string }[] = [
  { path: /(^|\/)[^/]*(\.lock|-lock\.json|\.svg)$/, why: 'package hashes and sizes, drawings' },
  { path: /(^|\/)locks?\/|requirements[^/]*\.txt$|_reference\.txt$/, why: 'package hashes' },
  { path: /^\.stitch\/audits\/backlog-snapshot-/, why: 'dated copies of the backlog' },
  { path: /^docs\/runbooks\/operator\/incidents\//, why: 'dated incident records' },
  { path: /drafting-answer-key-2026-11-05\.md$/, why: 'clock times of runs (HHMMSS)' },
  { path: /\/goldens\/text_rules\//, why: 'dollar amounts the rules read' },
  // Changed by open PRs #5071 and #5067: delete each line once its number is replaced.
  { path: /^operator\/skills\/matter-inbox-router\/SKILL\.md$/, why: 'waits for #5071' },
  { path: /^operator\/workspace_broker\/delivery_proof\.py$/, why: 'waits for #5071' },
  { path: /^tests\/client-data-guard\.test\.ts$/, why: 'waits for #5067' },
  { path: /^tests\/medchron-skill-dob-from-documents\.test\.ts$/, why: 'waits for #5067' },
]

function looksReal(text: string): number[] {
  const lines: number[] = []
  text.split('\n').forEach((line, i) => {
    const hit = SHAPES.some((shape) =>
      // Round thousands are limits and amounts.
      [...line.matchAll(shape)].some((m) => !/^20\d000$/.test(m[0]))
    )
    if (hit) lines.push(i + 1)
  })
  return lines
}

describe('case numbers in this public repository are invented', () => {
  const n = (rest: string) => `20${rest}` // so this file holds none itself

  it.each([
    `matter ${n('4321')}`,
    `"matter_number": "${n('4321')}"`,
    `# ${n('4321')}: the repair ran`,
    `"/matters/${n('4321')}/documents"`,
    `(A&P ${n('4321')}, 2026-10-20)`,
    `Subject: RE: #${n('4321')}`,
    `number=f"${n('432')}{n}"`,
    `number=f"${n('')}{n:04d}"`,
  ])('sees: %s', (line) => expect(looksReal(line)).toEqual([1]))

  it.each([
    'matter 954321',
    `SOW-${n('2604')}-001`,
    `${n('2502')}:15 PM`,
    `10/09/${n('2409')}/05/2024`,
    `"\\u${n('1445')}"`,
    `size = 1${n('4321')}`,
    `$${n('4321')}`,
    `limit = ${n('0000')}`,
    `20261110_${n('4321')}_mail`,
  ])('leaves alone: %s', (line) => expect(looksReal(line)).toEqual([]))

  it('no tracked file holds a number with the shape of a real one', () => {
    const files = execFileSync('git', ['ls-files', '-z'], { maxBuffer: 1 << 26 })
      .toString()
      .split('\0')
      .filter((f) => f && !EXEMPT.some((e) => e.path.test(f)))
    const found: string[] = []
    for (const file of files) {
      const stat = lstatSync(file, { throwIfNoEntry: false })
      if (!stat?.isFile()) continue
      const bytes = readFileSync(file)
      if (bytes.subarray(0, 8000).includes(0)) continue
      // The place only: the number itself must not reach a public CI log.
      for (const line of looksReal(bytes.toString('utf8'))) found.push(`${file}:${line}`)
    }
    expect(
      found,
      'Use an invented case number: six digits starting with 9. If this is not a case number, add its path to EXEMPT with the reason.'
    ).toEqual([])
  })
})
