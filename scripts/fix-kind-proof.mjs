/**
 * Fix-kind proof: the merge gate behind Law 19 (a fix solves the kind of
 * problem, not the case in front of us).
 *
 * Why this exists (2026-12-10). The Captain said "build holistic solutions, not
 * patches" five times in one day, while the rule was already written twice: the
 * last sentence of Law 18 (2026-11-04) and a saved correction of 2026-11-24.
 * Seventeen saved corrections restate it. That day's case: the chronology
 * exhibit grouping split one provider into several exhibits, and the first fix
 * proposed was to type those provider names into a per-firm alias list. A rule
 * that lives as text is read after the patch is written; this check reads the
 * fix itself, at the point it would merge.
 *
 * What it holds. A pull request titled `fix` that touches a client surface
 * (scripts/lib/touch-map.mjs) must carry a `## Kind of problem` section:
 *
 *   - Kind: the kind of problem, in one sentence, not the case.
 *   - Seen before: a count across past jobs, and where it was counted.
 *   - Variation test: a test file CHANGED IN THIS PR, and the case in it that
 *     the fix was not built from.
 *   - Typed-in values: `none`, or each flagged file with the reason its value
 *     is a fact of a firm's setup and not the answer to one case.
 *
 * It also reads the added lines of the diff for the shape of a patch: a quoted
 * value added to a list of aliases, overrides or special cases, and a branch
 * that compares against a typed-in name or number. On a `fix` PR each flagged
 * file must be answered on the `Typed-in values` line or the check fails; on
 * any other client-surface PR the flags are reported and never block.
 *
 * What it cannot see, said plainly (Law 12): whether the named kind is the
 * right one, and whether the variation test is a real variation. Those belong
 * to the reviewer (`/critique`, the `/auto-build` bug review, `/code-review`),
 * whose briefs carry the same four questions. The scan is a net with known
 * holes: a typed-in value in a shape it does not match passes it.
 *
 * Silent on everything else. It runs inside the required "Runtime ACs carry a
 * verification ID" job, so it must report on every PR; a PR that is not a
 * client-surface fix passes with at most a warning.
 *
 * Also a command, so a builder runs it before the PR exists:
 *
 *   node scripts/fix-kind-proof.mjs --title "fix(x): ..." --body-file body.md [--base origin/main]
 *
 * @see docs/doctrine/agent-operating-doctrine.md - Law 19, rule fix-the-kind-not-the-case
 */
import { execFileSync } from 'node:child_process'
import { readFileSync, realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { classifyPath, classifyPaths, isTestPath } from './lib/touch-map.mjs'

/** A conventional-commit `fix` title: `fix: ...`, `fix(scope): ...`, `fix(scope)!: ...`. */
export function isFixTitle(title) {
  return /^\s*fix(\([^)]*\))?!?:/i.test(String(title ?? ''))
}

const SECTION_RE = /^#{2,4}\s*Kind of problem\s*$/im
const FIELDS = ['Kind', 'Seen before', 'Variation test', 'Typed-in values']
/** Words that fill a field without saying anything. */
const PLACEHOLDER_RE = /^\s*(tbd|tba|todo|n\/a|na|none|unknown|\?+|-+|<[^>]*>|\.\.\.)?\s*$/i

/**
 * The `## Kind of problem` section of a PR body, as its four fields.
 * A field's text runs to the next field or the next heading. HTML comments
 * (the template's own guidance) are dropped first, so an unfilled template
 * reads as empty rather than as an answer.
 * @param {string} body
 * @returns {{ present: boolean, fields: Record<string, string> }}
 */
export function parseKindSection(body) {
  const text = String(body ?? '').replace(/<!--[\s\S]*?-->/g, '')
  const m = SECTION_RE.exec(text)
  if (!m) return { present: false, fields: {} }
  const rest = text.slice(m.index + m[0].length)
  const end = rest.search(/^#{1,4}\s+\S/m)
  const section = end === -1 ? rest : rest.slice(0, end)
  /** @type {Record<string, string>} */
  const fields = {}
  let current = null
  for (const raw of section.split('\n')) {
    const line = raw.replace(/^\s*(?:[-*]\s+)?/, '').replace(/^[*_`]+/, '')
    const hit = FIELDS.find((f) => new RegExp(`^${f}[*_\`]*\\s*:`, 'i').test(line))
    if (hit) {
      current = hit
      fields[hit] = line.replace(new RegExp(`^${hit}[*_\`]*\\s*:[*_\`]*`, 'i'), '').trim()
    } else if (current && raw.trim() !== '') {
      fields[current] = `${fields[current]} ${raw.trim()}`.trim()
    }
  }
  return { present: true, fields }
}

/**
 * A NAME that holds a list of special cases, at the point it is assigned,
 * keyed or added to: `aliases = [`, `provider_aliases:`, `overrides["x"] =`,
 * `SPECIAL_CASES.add(`. The word must be part of the name on the left; the
 * first cut matched the word anywhere and fired on `logger.exception(` and
 * `except Exception` in 37 of 252 replayed PRs, every one a false alarm.
 */
const SPECIAL_LIST_KEY_RE =
  /(?:^|[\s,{(])["']?(?:[\w.-]*[_.-])?(?:alias(?:es)?|synonyms?|overrides?|special_?cases?|exceptions|known_[a-z_]+|fix_?ups?|remaps?)[\w-]*["']?\s*(?:=(?!=)|:(?!:)|\.(?:append|add|update|extend|setdefault)\(|\[[^\]]*\]\s*=)/i

/**
 * The string literals on a line from a position on, read quote by quote. (A
 * regex over the whole line pairs the closing quote of one string with the
 * opening quote of the next and reads the code between them as a value.)
 * @param {string} text
 * @param {number} from
 * @returns {string[]}
 */
function literalsFrom(text, from) {
  const out = []
  let open = null
  let start = 0
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (open === null) {
      if (c === '"' || c === "'") {
        open = c
        start = i + 1
      } else if (c === '#' || (c === '/' && text[i + 1] === '/')) {
        break // a trailing comment
      }
    } else if (c === '\\') {
      i++
    } else if (c === open) {
      if (start > from) out.push(text.slice(start, i))
      open = null
    }
  }
  return out
}

/**
 * A value a person typed: it has a letter, and a space or a capital. A bare
 * lowercase token (`rule_id`, `utf-8`) is a key or a constant, not a name.
 */
function isTypedValue(literal) {
  return literal.length >= 3 && /[A-Za-z]/.test(literal) && /[A-Z ]/.test(literal)
}

/** Whether a line assigns or adds a typed value to a special-case name. */
function addsToSpecialList(text) {
  const m = SPECIAL_LIST_KEY_RE.exec(text)
  return m !== null && literalsFrom(text, m.index + m[0].length - 1).some(isTypedValue)
}

/** A line that only opens a list, map or call (so its entries follow on later lines). */
const OPENS_BLOCK_RE = /[[{(:]\s*$/
/** A line that is one entry of a list or map of literals. */
const LITERAL_ENTRY_RE =
  /^\s*(?:-\s+)?(["'])(?=[^"']*[A-Z ])[^"']+\1\s*(?::\s*.*)?,?\s*$|^\s*-\s+[A-Za-z][^:#]*$/
/** A comparison or membership test. */
const COMPARES_RE =
  /(===?|!==?|\bin\s*[[({]|\bnot in\b|\.includes\(|\.startswith\(|\.endswith\(|\.startsWith\(|\.endsWith\(|^\s*case\b)/
/** A proper name: two or more capitalised words separated by spaces. */
const PROPER_NAME_RE = /^[A-Z][a-z]+(?:[,.&']? +[A-Z][\w.&'-]*)+$/
/** A quoted or bare number of five or more digits (a matter, a file, an id). */
const LONG_NUMBER_RE = /(===?|!==?|\bin\s*[[({])\s*["']?\d{5,}["']?/
const COMMENT_RE = /^\s*(#|\/\/|\*|\/\*|<!--)/

const SPECIAL = 'adds a typed-in value to a list of special cases'

/** Why one added line has the shape of a patch, or null. */
function whyTypedIn(text, inSpecialList) {
  if (addsToSpecialList(text)) return SPECIAL
  if (inSpecialList && LITERAL_ENTRY_RE.test(text)) return SPECIAL
  if (COMPARES_RE.test(text) && literalsFrom(text, 0).some((l) => PROPER_NAME_RE.test(l)))
    return 'branches on a typed-in name'
  return LONG_NUMBER_RE.test(text) ? 'branches on a typed-in number' : null
}

/** Whether the lines after this one are still entries of a special-case list. */
function nextInSpecialList(text, inSpecialList) {
  if (SPECIAL_LIST_KEY_RE.test(text) && OPENS_BLOCK_RE.test(text)) return true
  if (inSpecialList && !LITERAL_ENTRY_RE.test(text) && text.trim() !== '') return false
  return inSpecialList
}

/** The hits in one file's patch. */
function scanPatch(filename, patch) {
  const hits = []
  let newLine = 0
  let inSpecialList = false
  for (const raw of patch.split('\n')) {
    const hunk = /^@@ -\d+(?:,\d+)? \+(\d+)/.exec(raw)
    if (hunk) {
      newLine = Number(hunk[1]) - 1
      inSpecialList = false
      continue
    }
    if (raw.startsWith('-') || raw.startsWith('\\')) continue
    newLine++
    const text = raw.slice(1)
    if (COMMENT_RE.test(text)) continue
    const why = raw.startsWith('+') ? whyTypedIn(text, inSpecialList) : null
    if (why) hits.push({ file: filename, line: newLine, text: text.trim().slice(0, 120), why })
    inSpecialList = nextInSpecialList(text, inSpecialList)
  }
  return hits
}

/**
 * Read the added lines of each file's patch for the shape of a patch.
 * Test files and files off the client surface are skipped.
 *
 * @param {{ filename: string, patch?: string }[]} files
 * @returns {{ file: string, line: number, text: string, why: string }[]}
 */
export function scanTypedIn(files) {
  return (files ?? [])
    .filter((f) => f?.patch && !isTestPath(f.filename) && classifyPath(f.filename) !== 'none')
    .flatMap((f) => scanPatch(f.filename, f.patch))
}

const wordCount = (text) => text.split(/\s+/).filter((w) => /[a-z]{2,}/i.test(w)).length

const NO_SECTION =
  'This is a fix on a client surface and its description has no `## Kind of problem` section. ' +
  'A fix solves the kind of problem, not the case in front of us. Add:\n\n' +
  '## Kind of problem\n\n' +
  '- Kind: <the kind of problem in one sentence, not this case>\n' +
  '- Seen before: <how many times across past jobs, and where that was counted>\n' +
  '- Variation test: <a test file changed in this PR> covers <a case the fix was not built from>\n' +
  '- Typed-in values: none'

/** The `Kind:` and `Seen before:` rows. */
function checkKindAndCount(fields) {
  const out = []
  const kind = fields['Kind'] ?? ''
  if (PLACEHOLDER_RE.test(kind) || kind.split(/\s+/).length < 4) {
    out.push(
      '`Kind:` does not name a kind of problem. Say in one sentence what kind this is, so the next case of it is recognised.'
    )
  }
  const seen = fields['Seen before'] ?? ''
  if (PLACEHOLDER_RE.test(seen) || !/\d/.test(seen) || seen.split(/\s+/).length < 3) {
    out.push(
      '`Seen before:` needs a count across past jobs and where it was counted (a command, a file or a report). ' +
        'A first sighting is written as its count too, for example "1 of 84 jobs, counted with .claude/bin/lanes".'
    )
  }
  return out
}

/** The `Variation test:` row against the test files the PR changes. */
function checkVariation(variation, paths) {
  // The one way out: a fix that changes only words or settings on the client
  // surface (a skill's text, a config value) has no code for a test to run, so
  // `none: <why>` is accepted there. A fix that changes code never takes it.
  const changesCode = paths.some(
    (p) => classifyPath(p) !== 'none' && /\.(py|[cm]?[jt]sx?|sh)$/.test(p)
  )
  const noneWhy = /^\s*none\s*:\s*(.+)$/i.exec(variation)?.[1] ?? ''
  if (!changesCode && wordCount(noneWhy) >= 5) return []

  const changedTests = paths.filter(isTestPath)
  const named = changedTests.filter((p) => variation.includes(p))
  if (named.length === 0) {
    return [
      '`Variation test:` must name a test file changed in this PR, by its path. ' +
        (changedTests.length === 0
          ? 'This PR changes no test file: a fix must show a test on a case it was not built from.'
          : `Test files this PR changes: ${changedTests.slice(0, 5).join(', ')}.`),
    ]
  }
  const said = named.reduce((t, p) => t.replace(p, ' '), variation).replace(/[`*_|:;,.()[\]]/g, ' ')
  return wordCount(said) < 4
    ? [
        '`Variation test:` names the file but not the variation. Say which case in it the fix was NOT built from.',
      ]
    : []
}

/** The `Typed-in values:` row against the lines the scan flagged. */
function checkTyped(fields, hits, hitLines) {
  if (!('Typed-in values' in fields)) {
    return ['`Typed-in values:` is missing. Write `none`, or each flagged file and why.']
  }
  const typed = fields['Typed-in values'] ?? ''
  const flagged = [...new Set(hits.map((h) => h.file))]
  const unanswered = flagged.filter((file) => !typed.includes(file))
  const bareNone = /^\s*none\b/i.test(typed)
  if (flagged.length === 0 || (!bareNone && unanswered.length === 0)) return []
  return [
    `${hits.length} added line(s) have the shape of a patch (a value typed in for one case):\n${hitLines}\n` +
      'A fix that works only because of a typed-in name, value, matter or document does not ship. ' +
      'Replace it with the general rule, or on the `Typed-in values:` line name each file ' +
      `(${(bareNone ? flagged : unanswered).join(', ')}) and say why its value is a fact of a firm's setup and not the answer to one case.`,
  ]
}

/**
 * The fix-kind rule on one PR.
 *
 * `warnings` are reported and never fail the check; `blocking` fails it.
 *
 * @param {{ title: string, body: string, files: { filename: string, patch?: string }[] }} pr
 * @returns {{ applies: boolean, cls: string, hits: ReturnType<typeof scanTypedIn>, warnings: string[], blocking: string[] }}
 */
export function checkFixKind({ title, body, files }) {
  const paths = (files ?? []).map((f) => f.filename)
  const touch = classifyPaths(paths)
  const hits = touch.clientSurface ? scanTypedIn(files) : []
  const result = {
    applies: false,
    cls: touch.cls,
    hits,
    warnings: /** @type {string[]} */ ([]),
    blocking: /** @type {string[]} */ ([]),
  }
  if (!touch.clientSurface) return result

  const hitLines = hits
    .slice(0, 8)
    .map((h) => `  ${h.file}:${h.line} ${h.why}: ${h.text}`)
    .join('\n')

  if (!isFixTitle(title)) {
    if (hits.length > 0) {
      result.warnings.push(
        `${hits.length} added line(s) have the shape of a patch (a value typed in for one case):\n${hitLines}\n` +
          'Reported only on a PR that is not titled fix. If this answers one case, design the general rule instead.'
      )
    }
    return result
  }

  result.applies = true
  const { present, fields } = parseKindSection(body)
  result.blocking = present
    ? [
        ...checkKindAndCount(fields),
        ...checkVariation(fields['Variation test'] ?? '', paths),
        ...checkTyped(fields, hits, hitLines),
      ]
    : [NO_SECTION]
  return result
}

/**
 * The changed files of this checkout against a base, as the GitHub files API
 * shapes them (`filename`, `patch`), for the command-line form.
 * @param {string} base
 */
export function filesFromGitDiff(base, cwd = process.cwd()) {
  const diff = execFileSync('git', ['diff', '--unified=3', '--no-color', `${base}...HEAD`], {
    cwd,
    encoding: 'utf8',
    maxBuffer: 256 * 1024 * 1024,
  })
  const files = []
  for (const chunk of diff.split(/^diff --git /m).slice(1)) {
    const name = /^\+\+\+ b\/(.+)$/m.exec(chunk)?.[1] ?? /^a\/(\S+) b\//.exec(chunk)?.[1]
    if (!name) continue
    const at = chunk.search(/^@@ /m)
    files.push({ filename: name, patch: at === -1 ? '' : chunk.slice(at) })
  }
  return files
}

function main(argv) {
  const arg = (name) => {
    const i = argv.indexOf(name)
    return i === -1 ? null : (argv[i + 1] ?? null)
  }
  const title = arg('--title')
  const bodyFile = arg('--body-file')
  if (!title || !bodyFile) {
    process.stderr.write(
      'usage: node scripts/fix-kind-proof.mjs --title "<PR title>" --body-file <file> [--base origin/main]\n'
    )
    return 2
  }
  const files = filesFromGitDiff(arg('--base') ?? 'origin/main')
  const result = checkFixKind({ title, body: readFileSync(bodyFile, 'utf8'), files })
  for (const w of result.warnings) process.stdout.write(`warning: ${w}\n`)
  if (result.blocking.length > 0) {
    process.stdout.write(`HELD (${result.blocking.length}):\n\n${result.blocking.join('\n\n')}\n`)
    return 1
  }
  process.stdout.write(
    result.applies
      ? 'ok: the fix names its kind, its count and a variation test.\n'
      : `ok: not a fix on a client surface (touch map: ${result.cls}).\n`
  )
  return 0
}

const invoked = process.argv[1] ? realpathSync(process.argv[1]) : ''
if (invoked === fileURLToPath(import.meta.url)) process.exit(main(process.argv.slice(2)))
