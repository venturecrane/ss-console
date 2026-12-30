import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { parse } from 'yaml'
import { describe, expect, it } from 'vitest'

/**
 * Every skill the router or self-initiation tells the model to READ is either
 * enabled on the seat or refused out loud (2026-10-06).
 *
 * The image ships every skill under /app/skills (a page names a skill's file as
 * <<SKILLS_DIR>>/<slug>/..., the persona's own copy, filled at install), and a seat's kind of work is
 * fail-closed by OMISSION from its customer.yaml. On 2026-10-06 the router told
 * the model to read_file an omitted drafting skill and carry it out, and it
 * did. The overlay now refuses to load an omitted skill's files (its skill
 * read fence answers "could not load ... say so plainly"). This test is the
 * other half: for the firm's seat, every skill named as a read target is either
 * enabled, or the sentence that names it already tells the model what to do
 * when the file will not load, so the refusal lands on a written instruction
 * rather than on an improvisation.
 */

const SEAT = 'operator/customers/ashton-price/customer.yaml'
const SKILLS = 'operator/skills'
const SOURCES = [
  `${SKILLS}/matter-inbox-router/SKILL.md`,
  `${SKILLS}/matter-inbox-router/references/routing-rubric.md`,
  `${SKILLS}/matter-inbox-router/references/algorithm.md`,
  `${SKILLS}/operator-self-initiation/SKILL.md`,
]
/** The router's own instruction for a skill file that will not load, in any of the forms the page
 * gives it: a file it cannot read, a file that does not load, or the older "say so plainly". */
const COULD_NOT_LOAD =
  /(cannot|will not|could not) read (the|that|this) skill file|(the|that|this) skill file (does not|will not) load|if that file will not read|say so plainly/i

function enabledSkills(): Set<string> {
  const doc = parse(readFileSync(SEAT, 'utf8')) as {
    personas?: { skills?: { name?: string; enabled?: boolean }[] }[]
  }
  const out = new Set<string>()
  for (const p of doc.personas ?? [])
    for (const s of p.skills ?? []) if (s.name && s.enabled !== false) out.add(s.name)
  return out
}

/** Each sentence-ish unit (a bullet or a table row) that names a skill as a read target. */
function readTargets(): { slug: string; unit: string; file: string }[] {
  const slugs = new Set(readdirSync(SKILLS).filter((d) => existsSync(`${SKILLS}/${d}/SKILL.md`)))
  const found: { slug: string; unit: string; file: string }[] = []
  for (const file of SOURCES.filter((f) => existsSync(f))) {
    const units = readFileSync(file, 'utf8').split(/\n(?=\s*(?:- |\| |\d+\. ))/)
    for (const unit of units) {
      for (const [, slug] of unit.matchAll(
        /(?:<<SKILLS_DIR>>|\/(?:app|opt\/data)\/skills)\/([a-z0-9-]+)\//g
      )) {
        if (slugs.has(slug)) found.push({ slug, unit, file })
      }
      // The drafting kind of work names its slugs in backticks beside a <slug> path.
      if (/(?:<<SKILLS_DIR>>|\/app\/skills)\/<slug>\//.test(unit)) {
        for (const [, slug] of unit.matchAll(/`([a-z][a-z0-9-]+-drafter)`/g)) {
          if (slugs.has(slug)) found.push({ slug, unit, file })
        }
      }
    }
  }
  return found
}

describe('skills the router and self-initiation read, on the firm seat', () => {
  it('finds read targets at all', () => {
    // A check that cannot fail measured nothing.
    expect(readTargets().length).toBeGreaterThan(5)
  })

  it('recognises the could-not-load instruction where the pages give it', () => {
    // Most read targets carry the instruction; a recogniser that stops knowing the
    // pages' wording finds it in few, and the check below would then fail on a
    // skill that is merely unenabled although its instruction is present.
    const targets = readTargets()
    const known = targets.filter(({ unit }) => COULD_NOT_LOAD.test(unit))
    expect(known.length).toBeGreaterThan(targets.length / 2)
  })

  it('are each enabled, or named beside the could-not-load instruction', () => {
    const enabled = enabledSkills()
    const bad = readTargets()
      .filter(({ slug, unit }) => !enabled.has(slug) && !COULD_NOT_LOAD.test(unit))
      .map(({ slug, file }) => `${slug} (${file})`)
    expect([...new Set(bad)], `omitted skills read with no refusal instruction`).toEqual([])
  })

  it('enables the demand and queued drafting kinds of work', () => {
    const enabled = enabledSkills()
    expect(enabled.has('demand-letter-drafter')).toBe(true)
    // 2026-10-07: the firm's own written ask activated the queued drafting kind of work.
    expect(enabled.has('document-drafter')).toBe(true)
    // 2026-10-07: letter 93's litigation status list, accepted, is the queued litigation kind of work.
    expect(enabled.has('litigation-status')).toBe(true)
  })
})
