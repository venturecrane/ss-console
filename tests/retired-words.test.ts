/**
 * The one check that a word we have retired, and the stored names made of it,
 * leave the product and do not come back (docs/handbook/product-definition.md,
 * "Words we've retired").
 *
 * The table is operator/contracts/retired-words.yaml: each word, what to say
 * instead, how its ordinary uses are told apart, how many uses are left, and
 * the only exemptions there are. Every file git tracks or would add is read,
 * and every file's own name, and the console's database as migrations/ leaves it.
 *
 *   - In a name (an identifier, a key, a table or column, a file's name) and in
 *     a program's strings, the word itself is counted.
 *   - In prose (a page, a comment, a docstring) only the forms that can mean
 *     nothing else are counted, plus any longer name quoted there (`job_id`).
 *   - In outputs recorded to compare with, each name is counted once for all of
 *     them, so recording one more case of today's product is not a rise.
 *
 * Each count may only fall. A rise fails and says what to say instead. A fall
 * fails too, until the table is lowered, so what has been cleaned stays clean:
 *
 *   RETIRED_WORDS=lower npx vitest run tests/retired-words.test.ts
 *
 * lowers the counts that fell and never raises one. To see where a word is:
 *
 *   RETIRED_WORDS="list Persona" npx vitest run tests/retired-words.test.ts
 *
 * (`list` alone lists them all).
 */
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import { beforeAll, describe, expect, it } from 'vitest'
import { parse } from 'yaml'

const ROOT = resolve(__dirname, '..')
const TABLE = 'operator/contracts/retired-words.yaml'
const MODE = process.env.RETIRED_WORDS ?? ''

type Word = {
  word: string
  say: string
  /** How many uses are left; null for a word no rule can count, with `why_not`. */
  count: number | null
  /** Counted wherever it is said, prose too, however it is joined (`job runner`, `job_runner`, `JobRunner`). */
  anywhere?: string[]
  /** Counted as a part of any longer name, and alone in code. */
  names?: string[]
  /** Regular expressions, for a word only its surroundings tell apart; counted wherever they match. */
  forms?: string[]
  /** The only places it is counted, for a word that is ordinary everywhere else. */
  only_in?: string[]
  told_apart?: string
  why_not?: string
}
type Ordinary = { word: string; phrase?: string; in?: string[]; why: string }
type Table = {
  words: Word[]
  recorded_outputs: string[]
  exempt: {
    migrations: { up_to: number; folders: string[] }
    dated_records: string[]
    the_words_themselves: { path: string; section?: string }[]
    history_readers: string[]
    ordinary_uses: Ordinary[]
  }
}
type Hit = { word: string; path: string; line: number; text: string; name: string }

const table = parse(readFileSync(resolve(ROOT, TABLE), 'utf8')) as Table
const counted = table.words.filter((w) => w.count !== null)

// ---------------------------------------------------------------- what is read

/** `*` is anything inside one folder name, `**` anything at all; a path ending in `/` is the whole folder. */
function pathMatcher(globs: string[]): (path: string) => boolean {
  if (globs.length === 0) return () => false
  const one = (g: string) =>
    g
      .replace(/[.+?^${}()|[\]\\]/g, '\\$&')
      .replace(/\*\*|\*/g, (s) => (s === '**' ? '.*' : '[^/]*')) + (g.endsWith('/') ? '.*' : '')
  const re = new RegExp(`^(?:${globs.map(one).join('|')})$`)
  return (path) => re.test(path)
}

const isExemptPath = ((): ((path: string) => boolean) => {
  const e = table.exempt
  const listed = pathMatcher([
    ...e.migrations.folders,
    ...e.dated_records,
    ...e.the_words_themselves.filter((x) => !x.section).map((x) => x.path),
    ...e.history_readers,
  ])
  return (path) => {
    const migration = /^migrations\/(\d+)_/.exec(path)
    return migration ? Number(migration[1]) <= e.migrations.up_to : listed(path)
  }
})()

/** A page's exempt section, blanked from its heading to the next one as high. */
function withoutExemptSection(path: string, text: string): string {
  const section = table.exempt.the_words_themselves.find((x) => x.path === path)?.section
  if (!section) return text
  const start = text.indexOf(section)
  if (start < 0) throw new Error(`${TABLE}: ${path} has no section "${section}"`)
  const level = /^#+/.exec(section)![0].length
  const next = new RegExp(`\\n#{1,${level}} `, 'g')
  next.lastIndex = start + section.length
  const end = next.exec(text)?.index ?? text.length
  return text.slice(0, start) + text.slice(start, end).replace(/[^\n]/g, ' ') + text.slice(end)
}

// ---------------------------------------------------------------- prose or code

const C_LIKE =
  /\/\/[^\n]*|\/\*[\s\S]*?\*\/|<!--[\s\S]*?-->|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`/g
const PYTHON = /#[^\n]*|("""|''')[\s\S]*?\1|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"/g
const HASH = /(?<![^\s])#[^\n]*/g
const SQL = /--[^\n]*|\/\*[\s\S]*?\*\/|'[^']*'/g
const MARKDOWN_CODE = /^(```|~~~)[\s\S]*?^\1|`[^`\n]+`/gm

type Lexer = { re: RegExp; isProse: (token: string, at: number, text: string) => boolean }
const LEXERS: Record<string, Lexer> = {
  c: { re: C_LIKE, isProse: (t) => /^(\/\/|\/\*|<!--)/.test(t) },
  py: {
    re: PYTHON,
    // A triple-quoted string that starts its line is a docstring; one that is assigned or passed is a string.
    isProse: (t, at, text) =>
      t[0] === '#' ||
      (/^("""|''')/.test(t) && /^\s*$/.test(text.slice(text.lastIndexOf('\n', at - 1) + 1, at))),
  },
  hash: { re: HASH, isProse: () => true },
  sql: { re: SQL, isProse: (t) => /^(--|\/\*)/.test(t) },
}
const LEXER_OF: Record<string, string> = {
  ...Object.fromEntries(['ts', 'tsx', 'js', 'mjs', 'cjs', 'astro', 'css'].map((x) => [x, 'c'])),
  ...Object.fromEntries(['yaml', 'yml', 'sh', 'toml', 'example', 'in'].map((x) => [x, 'hash'])),
  py: 'py',
  sql: 'sql',
}

type Span = [start: number, end: number]

/** Whether an offset is prose, for one file's text. */
function proseOf(path: string, text: string): (at: number) => boolean {
  if (!text.includes('\n') && path.endsWith(text)) return () => false // a file's own name
  const ext = /\.(\w+)$/.exec(path)?.[1] ?? 'sh'
  const inside = (spans: Span[], at: number) => {
    let lo = 0
    let hi = spans.length
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (spans[mid][1] <= at) lo = mid + 1
      else hi = mid
    }
    return lo < spans.length && spans[lo][0] <= at
  }
  if (ext === 'md') {
    const code = [...text.matchAll(MARKDOWN_CODE)].map((m): Span => [
      m.index,
      m.index + m[0].length,
    ])
    return (at) => !inside(code, at)
  }
  if (ext === 'txt' || ext === 'html') return () => true
  const lexer = LEXERS[LEXER_OF[ext]]
  if (!lexer) return () => false
  const prose = [...text.matchAll(lexer.re)]
    .filter((m) => lexer.isProse(m[0], m.index, text))
    .map((m): Span => [m.index, m.index + m[0].length])
  return (at) => inside(prose, at)
}

// ---------------------------------------------------------------- the words

/** Between the words of a phrase: nothing, a joiner, or a line break with its comment mark. */
const JOIN = '(?:[ _-]|\\s*\\n[ \\t#*/>]*)?'
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

type Kind = 'anywhere' | 'names' | 'forms'
type Form = { rule: Word; kind: Kind; source: string; here: RegExp; at: (path: string) => boolean }
/** In the table's order, so `trust ceiling` is counted once, as itself and not as `ceiling` too. */
const FORMS: Form[] = counted.flatMap((rule) => {
  const at = rule.only_in ? pathMatcher(rule.only_in) : () => true
  const form = (kind: Kind, source: string, flags: string): Form => ({
    rule,
    kind,
    source,
    here: new RegExp(source, flags),
    at,
  })
  const plural = (p: string) => `${p.split(' ').map(escape).join(JOIN)}s?`
  return [
    ...(rule.anywhere ?? []).map((p) => form('anywhere', plural(p), 'iy')),
    ...(rule.names ?? []).map((p) => form('names', plural(p), 'iy')),
    ...(rule.forms ?? []).map((p) => form('forms', p, 'y')),
  ]
})
/** One expression finds every place any form could start. */
const CANDIDATE = new RegExp(FORMS.map((f) => f.source).join('|'), 'gi')

const isLower = (c: string | undefined) => c !== undefined && c >= 'a' && c <= 'z'
const isUpper = (c: string | undefined) => c !== undefined && c >= 'A' && c <= 'Z'
const isLetter = (c: string | undefined) => isLower(c) || isUpper(c)

/** The word stands alone or as a whole part of a name: `Job` in `liveJobs`, never `lane` in `plane`. */
function isWholePart(text: string, start: number, end: number): boolean {
  const before = text[start - 1]
  const escaped = text[start - 2] === '\\' && 'nrt'.includes(before)
  const startsOk =
    !isLetter(before) ||
    escaped ||
    (isUpper(text[start]) && (isLower(before) || isLower(text[start + 1])))
  return startsOk && (!isLetter(text[end]) || (isLower(text[end - 1]) && isUpper(text[end])))
}

/** Joined to another part by an underscore or a capital: `job_id`, `liveJobs`. */
function isInLongerName(text: string, start: number, end: number): boolean {
  const joins = (c: string | undefined) => isLetter(c) || c === '_'
  return (joins(text[start - 1]) && text[start - 2] !== '\\') || joins(text[end])
}

/** `word: any` is an ordinary use of every word, such as the name of a dated record. */
const ORDINARY = table.exempt.ordinary_uses.map((o) => ({
  word: o.word,
  at: o.in ? pathMatcher(o.in) : () => true,
  phrase: o.phrase ? new RegExp(o.phrase, 'g') : null,
}))

/** How far either side of a use an ordinary phrase is looked for, on its own line. */
const REACH = 80

function isOrdinary(word: string, path: string, text: string, start: number, end: number): boolean {
  const from = Math.max(text.lastIndexOf('\n', start - 1) + 1, start - REACH)
  const eol = text.indexOf('\n', end)
  const near = text.slice(from, Math.min(eol < 0 ? text.length : eol, end + REACH))
  return ORDINARY.some((o) => {
    if ((o.word !== word && o.word !== 'any') || !o.at(path)) return false
    if (!o.phrase) return true
    for (const m of near.matchAll(o.phrase)) {
      if (from + m.index <= start && from + m.index + m[0].length >= end) return true
    }
    return false
  })
}

function counts(form: Form, text: string, start: number, end: number, prose: () => boolean) {
  if (form.kind === 'forms') return true
  if (!isWholePart(text, start, end)) return false
  if (form.kind === 'anywhere' || isInLongerName(text, start, end)) return true
  return !prose()
}

/** The first form that counts at an offset, and where it ends. */
function formAt(
  forms: Form[],
  text: string,
  start: number,
  prose: () => boolean
): { form: Form; end: number } | null {
  for (const form of forms) {
    form.here.lastIndex = start
    if (!form.here.test(text)) continue
    const end = form.here.lastIndex
    if (counts(form, text, start, end, prose)) return { form, end }
  }
  return null
}

/** The whole name a use is part of. */
function nameAround(text: string, start: number, end: number): string {
  let from = start
  let to = end
  while (/\w/.test(text[from - 1] ?? '')) from--
  while (/\w/.test(text[to] ?? '')) to++
  return text.slice(from, to)
}

/** Every use of a retired word in one text. */
function usesIn(path: string, text: string): Hit[] {
  const hits: Hit[] = []
  const forms = FORMS.filter((f) => f.at(path))
  let isProse: ((at: number) => boolean) | null = null
  let line = 1
  let lineAt = 0
  CANDIDATE.lastIndex = 0
  for (let m = CANDIDATE.exec(text); m; m = CANDIDATE.exec(text)) {
    const start = m.index
    const found = formAt(forms, text, start, () => (isProse ??= proseOf(path, text))(start))
    CANDIDATE.lastIndex = found?.end ?? start + 1
    if (!found) continue
    const { word } = found.form.rule
    if (isOrdinary(word, path, text, start, found.end)) continue
    for (
      let nl = text.indexOf('\n', lineAt);
      nl >= 0 && nl < start;
      nl = text.indexOf('\n', lineAt)
    ) {
      line++
      lineAt = nl + 1
    }
    const around = text.slice(Math.max(lineAt, start - 60), found.end + 60).split('\n')[0]
    hits.push({ word, path, line, text: around.trim(), name: nameAround(text, start, found.end) })
  }
  return hits
}

// ---------------------------------------------------------------- the whole tree

function git(...args: string[]): string {
  return execFileSync('git', args, {
    cwd: ROOT,
    encoding: 'utf8',
    maxBuffer: 1 << 28,
    stdio: ['ignore', 'pipe', 'ignore'],
  })
}

/** A tracked file's text; null when it is not text, or another session has just removed it. */
function textOf(path: string): string | null {
  try {
    const text = readFileSync(resolve(ROOT, path), 'utf8')
    return text.slice(0, 8000).includes('\0') ? null : text
  } catch {
    return null
  }
}

/** Each folder and file name once, as a line of code. */
function pathNames(paths: string[]): string[] {
  const all = new Set<string>()
  for (const p of paths) {
    for (let at = p.indexOf('/'); at >= 0; at = p.indexOf('/', at + 1)) all.add(p.slice(0, at))
    all.add(p)
  }
  return [...all]
}

function usesInNames(paths: string[]): Hit[] {
  return pathNames(paths).flatMap((p) => {
    const name = p.slice(p.lastIndexOf('/') + 1)
    return usesIn(p, name).map((h) => ({ ...h, line: 0, text: `the name ${name}` }))
  })
}

/** The console's tables and columns, as every migration leaves them. */
async function databaseNames(): Promise<string> {
  const db = createTestD1()
  await runMigrations(db, { files: discoverNumericMigrations(resolve(ROOT, 'migrations')) })
  const { results } = await db
    .prepare(
      `SELECT m.type || ' ' || m.name AS said FROM sqlite_master m
       UNION ALL
       SELECT m.name || '.' || c.name FROM sqlite_master m, pragma_table_info(m.name) c WHERE m.type = 'table'`
    )
    .all<{ said: string }>()
  return results.map((r) => r.said).join('\n')
}

/** Of the uses in recorded outputs, one for each name. */
function eachNameOnce(hits: Hit[]): Hit[] {
  return [...new Map(hits.map((h) => [`${h.word} ${h.name}`, h])).values()]
}

/** Files and lines this branch adds, so a rise can name its own; empty when git cannot say. */
function addedLines(): Set<string> {
  const added = new Set(git('ls-files', '-z', '--others', '--exclude-standard').split('\0'))
  try {
    const base = git('merge-base', 'HEAD', 'origin/main').trim()
    let path = ''
    for (const l of git('diff', '-U0', '--no-renames', base).split('\n')) {
      if (l.startsWith('+++ ')) path = l.slice(6)
      const at = /^@@ -\S+ \+(\d+)(?:,(\d+))? @@/.exec(l)
      if (!at) continue
      for (let i = 0; i < Number(at[2] ?? 1); i++) added.add(`${path}:${Number(at[1]) + i}`)
    }
  } catch {
    // A shallow checkout has no base to compare with.
  }
  return added
}

const show = (h: Hit) => `  ${h.path}${h.line ? `:${h.line}` : ''}  ${h.text}`

function rise(rule: Word, now: number, hits: Hit[], added: Set<string>): string {
  const mine = hits.filter(
    (h) => h.word === rule.word && (added.has(h.path) || added.has(`${h.path}:${h.line}`))
  )
  return [
    `"${rule.word}" is a retired word. Say: ${rule.say}.`,
    `  ${now} uses, and ${TABLE} allows ${rule.count}. Reword the new one; never raise the number.`,
    ...(mine.length ? ['  Uses on lines this branch adds:', ...mine.slice(0, 20).map(show)] : []),
    `  Every use: RETIRED_WORDS="list ${rule.word}" npx vitest run tests/retired-words.test.ts`,
  ].join('\n')
}

/** Lowers in place each count that fell, leaving every other byte of the table as it is. */
function lowerTable(now: Map<string, number>): void {
  let text = readFileSync(resolve(ROOT, TABLE), 'utf8')
  for (const w of counted) {
    const left = now.get(w.word) ?? 0
    if (left >= w.count!) continue
    const entry = new RegExp(
      `(- word: ${escape(w.word)}\\n(?:(?!  - word:).*\\n)*?    count: )\\d+`
    )
    text = text.replace(entry, `$1${left}`)
  }
  writeFileSync(resolve(ROOT, TABLE), text)
}

describe('words we have retired', () => {
  const listed = git('ls-files', '-z', '--cached', '--others', '--exclude-standard')
  const paths = [...new Set(listed.split('\0').filter(Boolean))]
  const now = new Map<string, number>()
  let hits: Hit[] = []
  let read = 0

  beforeAll(async () => {
    const live = paths.filter((p) => !isExemptPath(p))
    const isRecorded = pathMatcher(table.recorded_outputs)
    const recorded: Hit[] = []
    hits = usesInNames(live)
    for (const path of live) {
      const text = textOf(path)
      if (text === null) continue
      read++
      const found = usesIn(path, withoutExemptSection(path, text))
      ;(isRecorded(path) ? recorded : hits).push(...found)
    }
    hits.push(...eachNameOnce(recorded))
    hits.push(...usesIn('the console database (migrations/)', await databaseNames()))
    for (const h of hits) now.set(h.word, (now.get(h.word) ?? 0) + 1)
    if (MODE === 'lower') lowerTable(now)
    if (MODE.startsWith('list')) {
      const of = hits.filter((h) => MODE === 'list' || h.word === MODE.slice(5))
      process.stdout.write(
        `${of.map((h) => `${h.word}:${show(h)}`).join('\n')}\n${of.length} uses\n`
      )
    }
  }, 60_000)

  it('reads the tree, so an empty count cannot pass by accident', () => {
    expect(read).toBeGreaterThan(5000)
  })

  it('no retired word is used more than the table allows', () => {
    const over = counted.filter((w) => (now.get(w.word) ?? 0) > w.count!)
    const added = over.length ? addedLines() : new Set<string>()
    expect(over.map((w) => rise(w, now.get(w.word)!, hits, added)).join('\n\n')).toBe('')
  })

  it('a count that fell is lowered in the table, so it cannot climb back', () => {
    const fell = counted.filter((w) => (now.get(w.word) ?? 0) < w.count!)
    const say = fell.map((w) => `"${w.word}": ${w.count} -> ${now.get(w.word) ?? 0}`)
    if (say.length && MODE !== 'lower') {
      say.push('Lower them: RETIRED_WORDS=lower npx vitest run tests/retired-words.test.ts')
      expect(say.join('\n')).toBe('')
    }
  })
})
