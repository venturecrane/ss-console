/**
 * Shape rules stored beside a format body (ADR 0083 §3), read back and shown.
 *
 * Three properties here are load-bearing enough that a regression would be
 * silent and would reach a running Operator:
 *
 *  1. THE VOCABULARY IS PINNED. A rule this surface offers that the seat's
 *     `shared/format_check.py::KNOWN_ASSERTIONS` does not carry is IGNORED on
 *     the seat — safe degradation, but it leaves the client believing something
 *     is enforced that is not. Growing the set must be a deliberate, reviewed,
 *     two-repo act, so the set is asserted literally.
 *  2. FORMAT ONLY. Voice is probabilistic and graded; format is binary and
 *     decided. A checkable rule on the voice property would promise enforcement
 *     of how something sounds.
 *  3. RULES → SENTENCE. Every rule renders back in plain English, so the rule
 *     and the client's understanding of it cannot drift apart. A rule with no
 *     sentence is invisible.
 */

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import {
  ASSERTION_RULES,
  assertionsApplyTo,
  describeAssertions,
  parseAssertions,
  type Assertions,
} from '../src/lib/operator/format-assertions'
import { parseSpecDocument } from '../src/lib/operator/output-class-specs'

describe('the rule vocabulary is a closed set the seat also understands', () => {
  it('pins the exact rules, so growing the set is deliberate', () => {
    // Mirrors shared/format_check.py::KNOWN_ASSERTIONS. If this fails because a
    // rule was ADDED, the seat must understand it first — an unknown rule is
    // ignored there, which silently under-enforces.
    expect([...ASSERTION_RULES]).toEqual([
      'opening_line_prefix',
      'closing_line_prefix',
      'single_closing_line',
      'forbid_bullets',
      'forbid_substrings',
      'max_chars',
    ])
  })

  it('gives every rule a sentence', () => {
    const everything: Assertions = {
      opening_line_prefix: 'Summary:',
      closing_line_prefix: 'Next:',
      single_closing_line: true,
      forbid_bullets: true,
      forbid_substrings: ['ASAP'],
      max_chars: 900,
    }
    // One sentence per authored rule — nothing enforced without being stated.
    expect(describeAssertions(everything)).toHaveLength(ASSERTION_RULES.length)
  })

  it('says nothing when nothing is authored', () => {
    expect(describeAssertions(null)).toEqual([])
    expect(describeAssertions({})).toEqual([])
  })
})

describe('rules attach to format and never to voice', () => {
  it('answers for each property', () => {
    expect(assertionsApplyTo('format')).toBe(true)
    expect(assertionsApplyTo('voice')).toBe(false)
  })

  it('refuses a vault document that put rules on voice', () => {
    const parsed = parseSpecDocument(
      JSON.stringify({
        schema_version: 1,
        classes: {
          staff: { voice: { body: 'x', sha256: 'a', assertions: { forbid_bullets: true } } },
        },
      })
    )
    expect(parsed.ok).toBe(false)
    if (parsed.ok) return
    expect(parsed.errors.join(' ')).toMatch(/only the format property carries rules/)
  })
})

describe('a rule outside the vocabulary is refused', () => {
  it('refuses a vault document carrying an unknown rule', () => {
    // Strictness here is the point: a rule this surface cannot render is a rule
    // the client cannot see, and skipping it would leave the page
    // describing something other than what the Operator enforces.
    const errors: string[] = []
    const parsed = parseAssertions(
      { conjure_a_tone: true },
      'classes.staff.format.assertions',
      errors
    )
    expect(parsed).toBeNull()
    expect(errors.join(' ')).toMatch(/not a rule this surface can show/)
  })

  it('refuses a malformed value for a known rule', () => {
    const errors: string[] = []
    parseAssertions({ max_chars: 0 }, 'p', errors)
    parseAssertions({ forbid_bullets: 'yes' }, 'p', errors)
    parseAssertions({ forbid_substrings: ['ok', ''] }, 'p', errors)
    expect(errors).toHaveLength(3)
  })
})

describe('a stored rule set reads back whole', () => {
  it('returns every rule unchanged', () => {
    const stored: Assertions = {
      opening_line_prefix: 'Summary:',
      closing_line_prefix: 'Next:',
      single_closing_line: true,
      forbid_bullets: true,
      forbid_substrings: ['ASAP', 'circle back'],
      max_chars: 1200,
    }
    const parsed = parseSpecDocument(
      JSON.stringify({
        schema_version: 1,
        classes: { staff: { format: { body: 'Lead.', sha256: 'a', assertions: stored } } },
      })
    )
    expect(parsed.ok).toBe(true)
    if (parsed.ok) expect(parsed.doc.classes.staff?.format?.assertions).toEqual(stored)
  })
})

describe('the page shows a rule only where it binds', () => {
  it('withholds the rule controls where the seat would not check them', () => {
    // Showing rules under a class the gate does not bind would tell a client
    // something is enforced while nothing checks it. The
    // binding is computed from the declaration in one component and consumed as
    // the only branch in the other.
    const specs = readFileSync(
      fileURLToPath(
        new URL('../src/components/portal/operator/OutputClassSpecs.astro', import.meta.url)
      ),
      'utf8'
    )
    const rules = readFileSync(
      fileURLToPath(
        new URL('../src/components/portal/operator/OutputClassRules.astro', import.meta.url)
      ),
      'utf8'
    )
    expect(specs).toMatch(/rulesBind: entry\.format_spec === 'expected'/)
    expect(specs).toMatch(/binds=\{row\.rulesBind\}/)
    expect(rules).toMatch(/binds \? \(/)
  })
})
