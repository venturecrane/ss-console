/**
 * The fix-kind merge gate (scripts/fix-kind-proof.mjs), Law 19: fix the root
 * cause, not the symptom (the class, not the instance).
 *
 * Every value here is invented. The planted violation is the shape of the
 * 2026-12-10 case (provider names typed into a per-firm alias list to make one
 * chronology's exhibits group); the names are made up.
 *
 * The check must be able to fail (Law 12), so each rule has a row that is held
 * and a row that passes, and the replay's false alarms are pinned as silent.
 */
import { describe, it, expect } from 'vitest'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdtempSync, writeFileSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import {
  checkFixKind,
  isFixTitle,
  parseKindSection,
  scanTypedIn,
} from '../scripts/fix-kind-proof.mjs'

const LANE = 'operator/runners/tasks/tasks/medchron/exhibits.py'
const LANE_TEST = 'operator/runners/tasks/tests/test_exhibits.py'

/** A patch that adds `lines` to a file at line 10, after one context line. */
function patch(lines: string[], context = 'def group(pages):'): string {
  return [`@@ -9,1 +9,${lines.length + 1} @@`, ` ${context}`, ...lines.map((l) => `+${l}`)].join(
    '\n'
  )
}

const GENERAL_FIX = patch([
  '    key = normalise(page.letterhead or page.footer)',
  '    groups.setdefault(key, []).append(page)',
])

const ALIAS_PATCH = patch(
  [
    '    "Northfield Imaging": "Northfield Radiology Associates",',
    '    "NRA": "Northfield Radiology Associates",',
  ],
  'PROVIDER_ALIASES = {'
)

const GOOD_BODY = `## Summary

Exhibits group by the provider printed on the page.

## Root cause

- Cause: one provider appears under several spellings and each spelling becomes its own exhibit; 7 of 25 chronologies, counted with the exhibit census over every delivered job
- Unseen: ${LANE_TEST} covers a provider whose letterhead and footer disagree, which no delivered job has shown
- No special lists: none typed in
`

const files = (lanePatch: string, withTest = true) => [
  { filename: LANE, patch: lanePatch },
  ...(withTest
    ? [{ filename: LANE_TEST, patch: patch(['def test_footer_disagrees(): ...']) }]
    : []),
]

describe('which pull requests the rule reads', () => {
  it('recognises a fix title in its conventional forms', () => {
    expect(isFixTitle('fix: one')).toBe(true)
    expect(isFixTitle('fix(drafting): two')).toBe(true)
    expect(isFixTitle('fix(drafting)!: three')).toBe(true)
    expect(isFixTitle('feat(drafting): four')).toBe(false)
    expect(isFixTitle('config(seat): fix the cap')).toBe(false)
  })

  it('is silent on a fix that touches no client surface', () => {
    const r = checkFixKind({
      title: 'fix(docs): a typo',
      body: '',
      files: [
        { filename: 'docs/handbook/README.md', patch: patch(['aliases = ["Northfield Imaging"]']) },
      ],
    })
    expect(r).toMatchObject({ applies: false, blocking: [], warnings: [], hits: [] })
  })

  it('is silent on a client-surface change that is not a fix and types nothing in', () => {
    const r = checkFixKind({
      title: 'feat(medchron): group by page',
      body: '',
      files: files(GENERAL_FIX),
    })
    expect(r).toMatchObject({ applies: false, blocking: [], warnings: [] })
  })
})

describe('a fix on a client surface names its kind', () => {
  it('PASSES the clean case: kind, count, a changed variation test, nothing typed in', () => {
    const r = checkFixKind({
      title: 'fix(medchron): one exhibit per provider',
      body: GOOD_BODY,
      files: files(GENERAL_FIX),
    })
    expect(r.applies).toBe(true)
    expect(r.blocking).toEqual([])
  })

  it('HOLDS a fix with no Root cause section, and says what to add', () => {
    const r = checkFixKind({
      title: 'fix(medchron): one exhibit per provider',
      body: '## Summary\n\nFixed.',
      files: files(GENERAL_FIX),
    })
    expect(r.blocking).toHaveLength(1)
    expect(r.blocking[0]).toContain('## Root cause')
  })

  it('HOLDS the unfilled template (guidance in comments is not an answer)', () => {
    const body =
      '## Root cause\n\n- Cause: <!-- the root cause -->\n- Unseen:\n- No special lists:\n'
    const r = checkFixKind({ title: 'fix(medchron): x', body, files: files(GENERAL_FIX) })
    expect(r.blocking).toHaveLength(3)
  })

  it('HOLDS a count with no number', () => {
    const body = GOOD_BODY.replace(
      /- Cause:.*/,
      '- Cause: one provider appears under several spellings, a few times recently'
    )
    const r = checkFixKind({ title: 'fix(medchron): x', body, files: files(GENERAL_FIX) })
    expect(r.blocking.join('\n')).toMatch(/`Cause:` needs a count/)
    expect(r.blocking).toHaveLength(1)
  })

  it('HOLDS a fix that changes no test file', () => {
    const r = checkFixKind({
      title: 'fix(medchron): x',
      body: GOOD_BODY,
      files: files(GENERAL_FIX, false),
    })
    expect(r.blocking.join('\n')).toMatch(/changes no test file/)
  })

  it('HOLDS a variation test that names a file this PR does not change', () => {
    const body = GOOD_BODY.replace(LANE_TEST, 'operator/runners/tasks/tests/test_other.py')
    const r = checkFixKind({ title: 'fix(medchron): x', body, files: files(GENERAL_FIX) })
    expect(r.blocking.join('\n')).toMatch(/must name a test file changed in this PR/)
  })

  it('HOLDS a variation test that names the file and not the variation', () => {
    const body = GOOD_BODY.replace(/- Unseen:.*/, `- Unseen: ${LANE_TEST}`)
    const r = checkFixKind({ title: 'fix(medchron): x', body, files: files(GENERAL_FIX) })
    expect(r.blocking.join('\n')).toMatch(/not the variation/)
  })
})

describe('the one way out: a fix with no code to test', () => {
  const SKILL = 'operator/skills/example-skill/SKILL.md'
  const body = (line: string) => GOOD_BODY.replace(/- Unseen:.*/, `- Unseen: ${line}`)
  const why = 'none: the change is one sentence of skill text and no code path reads it'

  it('PASSES none with a reason when only words or settings changed', () => {
    const r = checkFixKind({
      title: 'fix(skills): say which folder',
      body: body(why),
      files: [{ filename: SKILL, patch: patch(['Read the folder list first.']) }],
    })
    expect(r.applies).toBe(true)
    expect(r.blocking).toEqual([])
  })

  it('HOLDS a bare none there', () => {
    const r = checkFixKind({
      title: 'fix(skills): say which folder',
      body: body('none'),
      files: [{ filename: SKILL, patch: patch(['Read the folder list first.']) }],
    })
    expect(r.blocking).toHaveLength(1)
  })

  it('HOLDS none with a reason when the fix changes code', () => {
    const r = checkFixKind({
      title: 'fix(medchron): x',
      body: body(why),
      files: files(GENERAL_FIX, false),
    })
    expect(r.blocking.join('\n')).toMatch(/changes no test file/)
  })
})

describe('a typed-in value holds the fix (the planted violation)', () => {
  it('HOLDS provider names typed into an alias list, even with a full section saying none', () => {
    const r = checkFixKind({
      title: 'fix(medchron): one exhibit per provider',
      body: GOOD_BODY,
      files: files(ALIAS_PATCH),
    })
    expect(r.hits).toHaveLength(2)
    expect(r.hits[0]).toMatchObject({
      file: LANE,
      line: 10,
      why: 'adds a typed-in value to a list of special cases',
    })
    expect(r.blocking).toHaveLength(1)
    expect(r.blocking[0]).toMatch(/does not ship/)
  })

  it('PASSES once the flagged file is answered on the No special lists line', () => {
    const body = GOOD_BODY.replace(
      '- No special lists: none typed in',
      `- No special lists: ${LANE} holds the two names the firm itself files this provider under, read from its folder list`
    )
    const r = checkFixKind({
      title: 'fix(medchron): one exhibit per provider',
      body,
      files: files(ALIAS_PATCH),
    })
    expect(r.blocking).toEqual([])
  })

  it('reports, and does not block, the same lines on a PR that is not a fix', () => {
    const r = checkFixKind({
      title: 'feat(medchron): provider names',
      body: '',
      files: files(ALIAS_PATCH),
    })
    expect(r.blocking).toEqual([])
    expect(r.warnings).toHaveLength(1)
  })

  it('flags a YAML alias list in a seat config, entry by entry', () => {
    const hits = scanTypedIn([
      {
        filename: 'operator/customers/example-firm/customer.yaml',
        patch: patch(['  - Northfield Imaging', '  - "Northfield Radiology"'], 'provider_aliases:'),
      },
    ])
    expect(hits.map((h) => h.line)).toEqual([10, 11])
  })

  it('flags a branch on a typed-in name and on a typed-in number', () => {
    const hits = scanTypedIn([
      {
        filename: LANE,
        patch: patch([
          '    if provider == "Northfield Imaging":',
          '    if matter_number == "2041977":',
        ]),
      },
    ])
    expect(hits.map((h) => h.why)).toEqual([
      'branches on a typed-in name',
      'branches on a typed-in number',
    ])
  })

  it('never reads test files or files off the client surface', () => {
    expect(
      scanTypedIn([
        { filename: LANE_TEST, patch: ALIAS_PATCH },
        { filename: 'scripts/thing.mjs', patch: ALIAS_PATCH },
      ])
    ).toEqual([])
  })

  it('stays silent on the false alarms the replay found (2026-12-10, 400 merged PRs)', () => {
    const quiet = [
      'logger.exception("applier: lane proofs step failed; config apply unaffected")',
      'except Exception as exc:  # could not look is never "no file is named for it"',
      'UNKNOWN_PRICE_TABLE = "price table unreadable"',
      'rule = {**rules[oldest], **words, "at": rules[newest].get("at", ""), "aliases": aliases}',
      'aliases = [str(rules[i]["rule_id"]) for i in idx if i != oldest]',
      '__all__ = ["asks_new", "ensure", "known_words", "record"]',
      'if el.tag == f"{_CT}Override" and el.get("PartName", "").startswith(f"/{_FONT_PARTS}"):',
      '# aliases = ["Northfield Imaging"] was the rejected patch',
    ]
    expect(scanTypedIn([{ filename: LANE, patch: patch(quiet) }])).toEqual([])
  })
})

describe('the section parser', () => {
  it('reads bold labels, bullets and wrapped lines, and stops at the next heading', () => {
    const { present, fields } = parseKindSection(
      '### Root cause\n\n**Cause:** spelled several ways\nand grouped apart, 3 of 9\n* Unseen: tests/a.test.ts\n\n## Next\n- No special lists: none typed in'
    )
    expect(present).toBe(true)
    expect(fields['Cause']).toBe('spelled several ways and grouped apart, 3 of 9')
    expect(fields['Unseen']).toBe('tests/a.test.ts')
    expect(fields['No special lists']).toBeUndefined()
  })
})

describe('the command a builder runs before the PR exists', () => {
  const SCRIPT = resolve(__dirname, '../scripts/fix-kind-proof.mjs')

  function repoWith(laneContent: string) {
    const dir = mkdtempSync(join(tmpdir(), 'fix-kind-'))
    const env = Object.fromEntries(
      Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_'))
    )
    const git = (...args: string[]) =>
      execFileSync('git', ['-c', 'user.email=t@example.com', '-c', 'user.name=t', ...args], {
        cwd: dir,
        env,
      })
    git('init', '-q', '-b', 'main')
    mkdirSync(join(dir, 'operator/runners/tasks/tasks/medchron'), { recursive: true })
    mkdirSync(join(dir, 'operator/runners/tasks/tests'), { recursive: true })
    writeFileSync(join(dir, LANE), 'def group(pages):\n    return {}\n')
    git('add', '-A')
    git('commit', '-q', '-m', 'base')
    git('checkout', '-q', '-b', 'work')
    writeFileSync(join(dir, LANE), laneContent)
    writeFileSync(join(dir, LANE_TEST), 'def test_footer_disagrees():\n    assert True\n')
    git('add', '-A')
    git('commit', '-q', '-m', 'work')
    writeFileSync(join(dir, 'body.md'), GOOD_BODY)
    return { dir, env }
  }

  const run = (dir: string, env: NodeJS.ProcessEnv) =>
    spawnSync(
      'node',
      [
        SCRIPT,
        '--title',
        'fix(medchron): one exhibit per provider',
        '--body-file',
        'body.md',
        '--base',
        'main',
      ],
      { cwd: dir, env, encoding: 'utf8' }
    )

  it('exits 1 and says HELD on the planted alias list', () => {
    const { dir, env } = repoWith(
      'PROVIDER_ALIASES = {\n    "Northfield Imaging": "Northfield Radiology Associates",\n}\n'
    )
    const r = run(dir, env)
    expect(r.status).toBe(1)
    expect(r.stdout).toMatch(/^HELD/m)
  })

  it('exits 0 on the general fix', () => {
    const { dir, env } = repoWith('def group(pages):\n    return by_printed_provider(pages)\n')
    const r = run(dir, env)
    expect(r.stdout).toMatch(/^ok:/m)
    expect(r.status).toBe(0)
  })
})
