/**
 * The Captain-approval merge gate (rule 1, your-calls-in-plain-words; Law 1).
 *
 * Two calls are the Captain's and no agent's: raising a spend limit, and what
 * a client is told about the engagement. A PR that does either is held until
 * its description carries his own words approving it:
 *
 *   Captain approval: "yes, raise it to forty" (2026-12-10)
 *
 * What it reads, from the PR's changed files and their patches:
 *
 * - A SPEND LIMIT RAISED OR REMOVED. A money-limit name (`per_job_cap_usd`,
 *   `cost_cap_daily_cents`, `monthly_budget_usd`, `REVISE_CAP_USD`,
 *   or one in micros, `cap_micros`) in any form a line may set it, on a client
 *   surface whose number goes up between a removed line and an added
 *   line, or whose line is removed and appears on no added line of that file.
 *   A limit lowered, or a new limit added, is not held. A limit whose name moved
 *   to the setting's other word (operator/contracts/client-settings-names.yaml)
 *   is the same limit: held when its number changed at all, silent when it did not.
 * - ENGAGEMENT TEXT CHANGED. An added or removed line in a file that holds
 *   what a client reads about scope, price or terms (ENGAGEMENT_TEXT_RE).
 *
 * What it cannot do: tell whether the quoted words are really his. It makes
 * the claim explicit, dated and reviewable; a false quote is a fabrication on
 * the record, not a silent raise. Letters themselves live in the engagements
 * repository, which this check does not read.
 *
 * Pure: `checkCaptainApproval` takes the body and the files.
 */
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { classifyPath, isTestPath } from './lib/touch-map.mjs'
import { filesFromGitDiff } from './fix-kind-proof.mjs'

/** Files in this repo that hold what a client is told about the engagement. */
export const ENGAGEMENT_TEXT_RE =
  /^(src\/lib\/pdf\/sow-template[\w-]*\.tsx|src\/lib\/portal\/agreement-documents\.ts)$/

/** A name that is a limit ... */
const LIMIT_WORD_RE = /(cap|limit|ceiling|fence|budget|max|allowance)/i
/** ... on money: a money word, or money's unit here, micros (millionths of a dollar; never microseconds). */
const MONEY_WORD_RE = /(usd|cents|cost|spend|dollar|price|micros(?![a-z]))/i
/** `1_000`, `1,000`, `12.5`, `3e7`: a comma between digits is part of the number, never its end. */
const NUMBER = String.raw`\d(?:[\d_]|,(?=\d))*(?:\.\d+)?(?:e\d+)?`
/** What a value is: a number, or numbers multiplied (`5 * 1_000_000`), then the end of that value. */
const VALUE = String.raw`(${NUMBER}(?:\s*\*\s*${NUMBER})*)["']?(?=\s*(?:,(?!\d)|[;)}\]\\]|$))`
/**
 * Every `name: 12`, `NAME = 12.5`, `name: int = 1_000`, `"name": 12` and
 * `name=12` on a line, however many there are, and a command's `--name 12`.
 */
const ASSIGN_RE = new RegExp(
  String.raw`(?<![\w$.-])["']?([A-Za-z_][\w.-]*)["']?\s*(?::\s*[A-Za-z_][\w.|[\] ]*=|[:=])\s*["']?${VALUE}`,
  'g'
)
const FLAG_RE = new RegExp(String.raw`(?<![\w$.-])--([a-z][\w-]*)(?:\s+|=)["']?${VALUE}`, 'gi')
const COMMENT_LINE_RE = /^\s*(?:#|\/\/|\/?\*)/
const COMMENT_TAIL_RE = /\s(?:#|\/\/).*$/

/**
 * new word -> old word, from the settings-name contract's one-line `keys`. Read
 * by pattern because this gate runs from a bare checkout with nothing installed.
 */
const SETTINGS_NAMES_URL = new URL(
  '../operator/contracts/client-settings-names.yaml',
  import.meta.url
)
const RENAMED = new Map(
  [
    ...readFileSync(SETTINGS_NAMES_URL, 'utf8').matchAll(
      /^\s*-\s*\{\s*at:.*,\s*new:\s*(\w+),\s*old:\s*(\w+)\s*\}/gm
    ),
  ].map((m) => [m[1], m[2]])
)
const settingOf = (name) => RENAMED.get(name) ?? name

const valueOf = (text) =>
  text.split('*').reduce((product, n) => product * Number(n.trim().replace(/[_,]/g, '')), 1)

/** The money limits a line sets. */
function limitsOn(text) {
  if (COMMENT_LINE_RE.test(text)) return []
  const code = text.replace(COMMENT_TAIL_RE, '')
  return [...code.matchAll(ASSIGN_RE), ...code.matchAll(FLAG_RE)]
    .filter((m) => LIMIT_WORD_RE.test(m[1]) && MONEY_WORD_RE.test(m[1]))
    .map((m) => ({ name: m[1], value: valueOf(m[2]) }))
}

/** Removed and added money limits in one patch, by name, with new-file line numbers. */
function limitsIn(patch) {
  const removed = []
  const added = []
  let newLine = 0
  for (const raw of patch.split('\n')) {
    const hunk = /^@@ -\d+(?:,\d+)? \+(\d+)/.exec(raw)
    if (hunk) {
      newLine = Number(hunk[1]) - 1
      continue
    }
    if (raw.startsWith('\\')) continue
    const sign = raw[0]
    if (sign !== '-') newLine++
    if (sign !== '+' && sign !== '-') continue
    for (const limit of limitsOn(raw.slice(1)))
      (sign === '+' ? added : removed).push({ ...limit, line: newLine })
  }
  return { removed, added }
}

/** What became of each removed limit: the added line it is now, by its own name first, then by its other word. */
function fates(removed, added) {
  const left = [...added]
  const now = new Map()
  const pair = (same) => {
    for (const was of removed) {
      const i = now.has(was) ? -1 : left.findIndex((a) => same(a.name, was.name))
      if (i !== -1) now.set(was, left.splice(i, 1)[0])
    }
  }
  pair((a, b) => a === b)
  pair((a, b) => settingOf(a) === settingOf(b))
  return removed.map((was) => ({ was, now: now.get(was) }))
}

/**
 * Added limits above the highest removed one of the same setting, whatever each
 * pairs with: an added copy of the old amount never hides the raise beside it.
 */
function above(removed, added) {
  return added.flatMap((now) => {
    const were = removed.filter((r) => settingOf(r.name) === settingOf(now.name))
    const was = were.reduce((top, r) => (top && top.value >= r.value ? top : r), were[0])
    return was && now.value > was.value ? [{ was, now }] : []
  })
}

/** Why one limit is held, or null. */
function heldWhy(was, now) {
  if (!now) return `removes the limit ${was.name} (was ${was.value})`
  if (now.name !== was.name && now.value !== was.value)
    return `renames ${was.name} to ${now.name} and changes it from ${was.value} to ${now.value}`
  return now.value > was.value ? `raises ${now.name} from ${was.value} to ${now.value}` : null
}

/**
 * Spend limits a PR raises or removes.
 * @param {{ filename: string, patch?: string }[]} files
 * @returns {{ file: string, line: number, what: string }[]}
 */
export function scanSpendRaises(files) {
  const out = []
  for (const f of files ?? []) {
    if (!f?.patch || isTestPath(f.filename) || classifyPath(f.filename) === 'none') continue
    const { removed, added } = limitsIn(f.patch)
    const pairs = fates(removed, added)
    const paired = new Set(pairs.filter((p) => heldWhy(p.was, p.now)).map((p) => p.now))
    for (const { was, now } of [
      ...pairs,
      ...above(removed, added).filter((p) => !paired.has(p.now)),
    ]) {
      const what = heldWhy(was, now)
      if (what) out.push({ file: f.filename, line: (now ?? was).line, what })
    }
  }
  return out
}

/**
 * Engagement-text files a PR changes.
 * @param {{ filename: string, patch?: string }[]} files
 * @returns {string[]}
 */
export function scanEngagementText(files) {
  return (files ?? []).filter((f) => ENGAGEMENT_TEXT_RE.test(f.filename)).map((f) => f.filename)
}

/**
 * The `Captain approval:` line: his words in quotes (three words or more) and
 * the date he said them. Guidance left in an HTML comment is not an answer.
 * @param {string} body
 */
export function parseApproval(body) {
  const text = String(body ?? '').replace(/<!--[\s\S]*?-->/g, '')
  const m = /^[\s>*-]*\**Captain approval:\**\s*(.+)$/im.exec(text)
  if (!m) return { present: false, ok: false }
  const quote = /["\u201c]([^"\u201d]+)["\u201d]/.exec(m[1])?.[1] ?? ''
  const dated = /\b20\d{2}-\d{2}-\d{2}\b/.test(m[1])
  const words = quote.split(/\s+/).filter((w) => /[a-z]/i.test(w)).length
  return { present: true, ok: words >= 3 && dated }
}

/**
 * The rule on one PR.
 * @param {{ body: string, files: { filename: string, patch?: string }[] }} pr
 * @returns {{ applies: boolean, raises: ReturnType<typeof scanSpendRaises>, textFiles: string[], blocking: string[] }}
 */
export function checkCaptainApproval({ body, files }) {
  const raises = scanSpendRaises(files)
  const textFiles = scanEngagementText(files)
  const applies = raises.length > 0 || textFiles.length > 0
  const result = { applies, raises, textFiles, blocking: /** @type {string[]} */ ([]) }
  if (!applies) return result
  const approval = parseApproval(body)
  if (approval.ok) return result
  const found = [
    ...raises.slice(0, 8).map((r) => `  ${r.file}:${r.line} ${r.what}`),
    ...textFiles
      .slice(0, 8)
      .map((f) => `  ${f} changes what a client is told about the engagement`),
  ].join('\n')
  result.blocking.push(
    `This change is the Captain's call, not an agent's:\n${found}\n` +
      (approval.present
        ? 'The `Captain approval:` line must quote his own words (three or more) and carry the date he said them.'
        : 'Spend and what a client is told are his to decide. Add his own words from chat to the description:') +
      '\n\nCaptain approval: "<his words>" (YYYY-MM-DD)\n\n' +
      'If he has not said yes, ask him in plain words and leave this held. Never write the quote for him.'
  )
  return result
}

function main(argv) {
  const arg = (name) => {
    const i = argv.indexOf(name)
    return i === -1 ? undefined : argv[i + 1]
  }
  const bodyFile = arg('--body-file')
  const body = bodyFile ? readFileSync(bodyFile, 'utf8') : (arg('--body') ?? '')
  const r = checkCaptainApproval({ body, files: filesFromGitDiff(arg('--base') ?? 'origin/main') })
  if (r.blocking.length > 0) {
    console.log(`HELD (${r.blocking.length}):\n\n${r.blocking.join('\n\n')}`)
    return 1
  }
  console.log(
    r.applies
      ? 'ok: the change is the Captain\u2019s call and carries his approval line.'
      : 'ok: no spend limit raised and no engagement text changed.'
  )
  return 0
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exit(main(process.argv.slice(2)))
}
