/**
 * No hold is worded to the firm by a skill, and no reply can send the firm back
 * to resubmit or to SMD (2026-10-13; silent on every hold since 2026-12-27).
 *
 * The A&P Operator emailed the firm, on a litigation task held at its gates
 * (our own seed data), "did not complete ... tell me whether to resubmit the
 * same request, or send it to SMD". No template produced that: the wake carried
 * counts only and the skill said "surface and ask", so the model improvised.
 * The runner now classifies every hold into a closed, firm-safe token
 * (`operator/runners/tasks/tasks/proof/holds.py`) the wake carries as
 * `Hold class: <token>.`.
 *
 * A string gate on the skill bodies, because the seat reads SKILL.md at turn
 * time and acts on what it says. Pinned:
 *   1. The token set is read from holds.py, so a class added there and listed
 *      for neither kind of work goes red.
 *   2. Neither skill's held step carries a sentence for the firm.
 *   3. The phrases that sent the firm back are absent everywhere.
 *
 * 2026-10-24 (the Captain): the CHRONOLOGY kind of work tells the firm about a
 * chronology only when it is delivered. A held chronology sends nothing, so its
 * hold classes carry no wording at all; the chronology block below pins that
 * instead (the held step sends nothing and no shape asks the firm whose a
 * record is).
 *
 * 2026-12-27: the LITIGATION page is silent on a hold too. The broker has
 * refused a held litigation reply since 2026-11-06
 * (`workspace_broker/work_kinds.py` SILENT_STOP_TASK_KINDS), so its wording left
 * the page, and `rerouted_to_update`, written by nothing any more, left the
 * chronology's.
 *
 * 2026-12-29: the ban on "surface and ask" and its spellings covers every page of
 * every skill a law-firm seat loads. Code holds a reply that asks the firm
 * something (`shared/firm_question.py`), so a skill that says to ask ends in
 * "Let me look into that". The reply templates themselves are read by
 * `operator/bin/tests/test_skill_replies_ask_nothing.py`.
 */

import { describe, it, expect } from 'vitest'
import { existsSync, readdirSync, readFileSync } from 'fs'
import { join, relative, resolve } from 'path'
import { parse as parseYaml } from 'yaml'

const read = (p: string) => readFileSync(p, 'utf8')
const flat = (s: string) => s.replace(/\s+/g, ' ')

const HOLDS_PY = read(
  resolve(import.meta.dirname, '../operator/runners/tasks/tasks/proof/holds.py')
)
// The closed set is holds.CLASSES = frozenset({NAME, ...}); each NAME is a
// module-level `NAME = "token"`. Read both, comment or not, so a class cannot
// leave the "every class worded or silenced" check by losing its comment.
const TOKEN_OF = new Map(
  [...HOLDS_PY.matchAll(/^([A-Z][A-Z0-9_]*) = "([a-z_]+)"/gm)].map((m) => [m[1], m[2]])
)
const CLASS_NAMES = [
  ...(/^CLASSES = frozenset\(\s*\{([^}]*)\}/m.exec(HOLDS_PY)?.[1] ?? '').matchAll(
    /[A-Z][A-Z0-9_]*/g
  ),
].map((m) => m[0])
const CLASSES = CLASS_NAMES.map((n) => TOKEN_OF.get(n) ?? `<unresolved ${n}>`)

const SKILLS = {
  litigation: {
    skill: resolve(import.meta.dirname, '../operator/skills/litigation-status/SKILL.md'),
    shapes: resolve(
      import.meta.dirname,
      '../operator/skills/litigation-status/references/reply-shapes.md'
    ),
    // The litigation kind of work can produce only these (holds._LITIGATION + the default).
    classes: [
      'smd_finishing',
      'nothing_in_scope',
      'staff_unresolved',
      'case_unresolved',
      'awaiting_go',
      'requester_unresolved',
    ],
  },
} as const

const CHRONOLOGY = {
  skill: resolve(import.meta.dirname, '../operator/skills/medical-chronology-maintainer/SKILL.md'),
  shapes: resolve(
    import.meta.dirname,
    '../operator/skills/medical-chronology-maintainer/references/reply-shapes.md'
  ),
  // Every class the chronology kind of work can produce. None is worded to the firm.
  classes: [
    'smd_finishing',
    'smd_finishing_filed',
    'already_current',
    'another_person',
    'which_chronology',
    'rerouted_to_update',
  ],
}

/** The DELIVER held section of a skill: from `- **held**:` to the next step. */
function heldSection(body: string): string {
  const start = body.indexOf('- **held**:')
  expect(start, 'the skill must have a held step').toBeGreaterThan(-1)
  const rest = body.slice(start)
  const end = rest.search(/\n {3}- In every message|\n5\. \*\*Stop\.\*\*|\n4\. \*\*Stop\.\*\*/)
  return flat(end > -1 ? rest.slice(0, end) : rest)
}

describe('hold classes: the closed set', () => {
  it('reads every member of holds.CLASSES and resolves each to its token', () => {
    // Not vacuous: the frozenset was found and is non-empty.
    expect(CLASS_NAMES.length).toBeGreaterThan(0)
    // Every member is a module-level string constant (a name that does not
    // resolve shows as <unresolved NAME> and fails here).
    expect(CLASSES.filter((c) => c.startsWith('<unresolved'))).toEqual([])
    // And every module-level token that looks like a hold class is in the set:
    // a new constant cannot be added beside CLASSES and skip the wording check.
    const declared = [...TOKEN_OF.entries()]
      .filter(([name]) => HOLDS_PY.indexOf(`${name} = `) < HOLDS_PY.indexOf('CLASSES = frozenset'))
      .map(([, token]) => token)
    expect(new Set(declared)).toEqual(new Set(CLASSES))
  })

  it('every token belongs to a kind of work whose page is silent on a hold', () => {
    const covered = new Set<string>([
      ...Object.values(SKILLS).flatMap((s) => [...s.classes]),
      ...CHRONOLOGY.classes,
    ])
    for (const c of CLASSES) expect(covered.has(c), `${c} is handled nowhere`).toBe(true)
  })
})

for (const [name, cfg] of Object.entries(SKILLS)) {
  describe(`${name}: a hold is never worded to the firm`, () => {
    const body = read(cfg.skill)
    const shapes = flat(read(cfg.shapes))

    it('the held step sends nothing and carries no firm wording', () => {
      const held = heldSection(body)
      expect(held).toContain('nothing is sent')
      expect(held).not.toMatch(/"[^"]{20,}"/)
      expect(flat(body)).toContain('The firm hears only on `delivered`')
    })

    for (const cls of cfg.classes) {
      it(`${cls}: named in neither the skill nor reply-shapes`, () => {
        expect(body).not.toContain(cls)
        expect(shapes).not.toContain(cls)
      })
    }
  })
}

describe('chronology: the firm hears only on delivery (2026-10-24)', () => {
  const body = read(CHRONOLOGY.skill)
  const held = heldSection(body)
  const shapes = flat(read(CHRONOLOGY.shapes))

  it('the held step sends nothing and carries no firm wording', () => {
    expect(held).toContain('nothing is sent, ever')
    expect(held).toContain('Bind nothing and draft nothing.')
    // No quoted sentence: there is nothing to say to the firm about a hold.
    expect(held).not.toMatch(/"[^"]{20,}"/)
    expect(flat(body)).toContain('The firm hears only on `delivered`.')
  })

  it('names no hold class: nothing on a held wake is work for the turn', () => {
    for (const cls of CHRONOLOGY.classes) {
      expect(body).not.toContain(`\`${cls}\``)
      expect(shapes).not.toContain(`\`${cls}\``)
    }
  })

  it('no shape asks the firm whose a record is, and the record is disclosed instead', () => {
    for (const text of [flat(body), shapes]) {
      expect(text).not.toContain("Is it the client's record?")
      expect(text).not.toContain('one question:')
    }
    expect(shapes).toContain(
      'names a person other than the client, so it was left out of this chronology'
    )
  })

  it('reply-shapes states the delivered-only rule and carries no held wording', () => {
    expect(shapes).toContain('ONLY when it is delivered')
    for (const old of [
      'SMD is finishing it',
      'already covers every visit',
      'carry the same date',
    ]) {
      expect(shapes).not.toContain(old)
    }
  })
})

const OPERATOR = resolve(import.meta.dirname, '../operator')

/** Every skill named in a law-firm seat's customer.yaml. */
function firmSkills(): string[] {
  const names = new Set<string>()
  for (const seat of readdirSync(join(OPERATOR, 'customers'))) {
    const path = join(OPERATOR, 'customers', seat, 'customer.yaml')
    if (!existsSync(path)) continue
    const config = parseYaml(read(path)) as {
      vertical?: string
      personas?: { skills?: { name: string }[] }[]
    }
    if (config.vertical !== 'law-firm') continue
    for (const p of config.personas ?? []) for (const s of p.skills ?? []) names.add(s.name)
  }
  return [...names].sort()
}

/** "surface and ask", "surface-and-ask", "Surface & ask", "surfaces the date and asks", "reply asking which". */
const TOLD_TO_ASK =
  /\bsurfac(?:e|es|ed|ing)\b[\s*-]+(?:\w+[\s*-]+){0,3}(?:and|&|to)[\s*-]+ask(?:s|ed|ing)?\b|(?<!\ba )\breply(?:ing)?\s+asking\b/i

describe('no skill a law-firm seat loads tells the Operator Agent to ask the firm', () => {
  const skills = firmSkills()

  it('finds the seats, and a page for every skill they name', () => {
    expect(skills.length).toBeGreaterThan(0)
    for (const s of skills)
      expect(existsSync(join(OPERATOR, 'skills', s, 'SKILL.md')), s).toBe(true)
  })

  it.each([
    'Fail closed: surface and ask; never guess.',
    'it surfaces and asks.',
    '**Shape D** surface-and-ask',
    '## Shape C - Surface & ask (fail-closed)',
    'it surfaces to ask which mode governs',
    'surface it and ask the attorney',
    'it surfaces the open item and asks who owns it',
    'reply asking for the date and stop',
  ])('the pattern reads: %s', (line) => {
    expect(line).toMatch(TOLD_TO_ASK)
  })

  it.each(skills)('%s', (skill) => {
    const dir = join(OPERATOR, 'skills', skill)
    const pages = readdirSync(dir, { recursive: true, encoding: 'utf8' }).filter((f) =>
      f.endsWith('.md')
    )
    for (const page of pages) {
      expect(flat(read(join(dir, page))), relative(OPERATOR, join(dir, page))).not.toMatch(
        TOLD_TO_ASK
      )
    }
  })
})

describe('no held reply sends the firm back (both skills, both reply-shapes)', () => {
  const files = [
    ...Object.values(SKILLS).flatMap((s) => [s.skill, s.shapes]),
    CHRONOLOGY.skill,
    CHRONOLOGY.shapes,
  ]

  for (const f of files) {
    it(`${f}: the forbidden phrases are absent`, () => {
      const text = flat(read(f))
      expect(text).not.toMatch(/send it to SMD/i)
      expect(text).not.toMatch(/resubmit the same request/i)
      expect(text).not.toMatch(/Relay only the sentence AFTER/)
      expect(text).not.toMatch(/what the FILES or the REQUEST need/)
    })
  }

  it('each skill forbids resubmit, narrow, split and SMD-as-a-route in every held reply', () => {
    for (const s of [...Object.values(SKILLS), CHRONOLOGY]) {
      const text = flat(read(s.skill))
      expect(text).toMatch(/ask the firm to resubmit, repeat, narrow,? (or )?split/i)
      expect(text).toMatch(/(route the firm to SMD|tell it to send anything to SMD)/)
    }
  })

  it('a chronology that cannot start says so and what it needs, and asks nothing', () => {
    const text = flat(read(CHRONOLOGY.skill))
    expect(text).toContain(
      `"I couldn't tell which matter this chronology is for, so it has not started. It needs the matter number to start."`
    )
    expect(text).not.toMatch(/Which matter is this|Which of these is it|ask the requester for/)
  })
})

/**
 * ANSWER mode (2026-10-22). An attorney answered the Operator's one hold
 * question in the thread ("just leave it out") and the Operator told him it
 * "cannot act on that from this mailbox", that "the hold clears only when the
 * release determination is recorded on the task", and named the attachment's
 * internal tag and the page allowance. He forwarded it to SMD: "Operator is
 * speaking over my head." The mode's wording is fixed; the machinery stays out.
 */
describe('chronology ANSWER mode: a requester writing on a held task gets fixed plain words', () => {
  const skill = read(CHRONOLOGY.skill)
  const shapes = flat(read(CHRONOLOGY.shapes))
  const answer = flat(
    skill.slice(skill.indexOf('## ANSWER - the requester'), skill.indexOf('## The autonomy dial'))
  )

  it('exists, moves nothing, and names the page that reaches SMD', () => {
    expect(answer.length).toBeGreaterThan(200)
    expect(answer).toContain('Nothing in this mode changes the job.')
    expect(answer).toContain('`held_reply` request card')
    expect(answer).toContain('no email talks a seat past a hold')
  })

  it.each([
    'Understood. It stays out of the chronology for matter <number>, as you say. Nothing else is needed from you; the next message you get about this chronology will be the filed one.',
    'The chronology for matter <number> is under way. Nothing is needed from you; the next message you get about it will be the filed one.',
  ])('fixed wording in the skill, mirrored in reply-shapes: %s', (w) => {
    expect(answer).toContain(w)
    expect(shapes).toContain(w)
    expect(w).not.toMatch(
      /\b(gate|gates|cap|budget|allowance|seed|stage|reason|resubmit|narrow|split|mailbox|release|access|tag|job)\b/i
    )
  })

  it('forbids the machinery words in every ANSWER reply', () => {
    for (const s of [
      'say what you can or cannot do, or from where',
      'who has access',
      'open, find or read anything in the matter',
      'promise a time',
      'say the chronology stopped, or why',
    ]) {
      expect(answer).toContain(s)
    }
  })

  it('the words that sent the attorney to SMD appear in no reply shape', () => {
    // The skill may quote them once, as the incident; the shapes file, which is
    // only wording, may not carry them at all.
    for (const phrase of [
      /from this mailbox/i,
      /release determination/i,
      /recorded on the job/i,
      /with that access/i,
      /msgatt-[0-9a-f]/i,
    ]) {
      expect(shapes).not.toMatch(phrase)
    }
    // The procedure (from step 1 on); the intro above it quotes the incident.
    const procedure = answer.slice(answer.indexOf('1. **Read the job**'))
    const quoted = [...procedure.matchAll(/"([^"]+)"/g)].map((m) => m[1])
    expect(quoted.length).toBeGreaterThan(3)
    for (const q of quoted.filter((q) => q.length > 60)) {
      expect(q).not.toMatch(/mailbox|release|recorded on the job|access|msgatt|allowance/i)
    }
  })
})
