/**
 * The /sos status lines, composed by code and read in parallel.
 *
 * They were four steps an agent ran and composed by hand, one of them over two
 * minutes long, so a session took up to five minutes to open (2026-12-15).
 *
 * No line carries obligation text: it lands in a transcript, transcripts go to
 * model providers, and this repo is public. Counts and slugs only.
 */
import { execFile } from 'node:child_process'
import { readFileSync, realpathSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../../..')
const TIMEOUT_MS = 45_000

/**
 * What is ours comes first and alone in the total: folding in what waits on a
 * client once read as 50 open when 15 were ours (2026-10-22). Overdue counts
 * every row, because a dated promise is ours to chase whoever moves next.
 */
export function owedLine(rows, today) {
  if (!rows.length) return ''
  const ours = rows.filter((r) => r.move === 'ours')
  const theirs = rows.filter((r) => r.move === 'theirs').length
  const delivered = rows.filter((r) => r.move === 'delivered').length
  const overdue = rows.filter((r) => r.due_at && r.due_at.slice(0, 10) < today).length
  const parts = []
  if (ours.length) {
    const by = new Map()
    for (const r of ours) by.set(r.client, (by.get(r.client) ?? 0) + 1)
    const list = [...by].sort((a, b) => b[1] - a[1]).map(([c, n]) => `${c} ${n}`)
    const oldest = Math.max(...ours.map((r) => r.age_days ?? 0))
    const noun = by.size === 1 ? 'client' : 'clients'
    parts.push(`${ours.length} ours across ${by.size} ${noun} (${list.join(', ')}).`)
    parts.push(`Oldest ${oldest}d.`)
  } else parts.push('nothing ours.')
  if (theirs) parts.push(`${theirs} waiting on the client or a vendor.`)
  if (delivered) parts.push(`${delivered} delivered, certifying tonight.`)
  if (ours.length && !ours.some((r) => r.due_at)) parts.push('None dated.')
  if (overdue) parts.push(`${overdue} overdue.`)
  return `[owed] ${parts.join(' ')}`
}

/** A recurred cause is a fix that did not hold, so it outranks the total. */
export function fixesLine(list, today) {
  const stamps = [...list.matchAll(/^=== (\d{4})(\d\d)(\d\d)T\d{4}\S*\.txt/gm)]
  if (!stamps.length) {
    if (list.trim() === 'No fixes waiting.') return ''
    throw new Error('ops-fixes printed no report and did not say there are none')
  }
  const first = stamps.map((m) => `${m[1]}-${m[2]}-${m[3]}`).sort()[0]
  const days = Math.round((Date.parse(today) - Date.parse(first)) / 86_400_000)
  const fresh = (list.match(/^- NEW CAUSE /gm) ?? []).length
  const recurred = (list.match(/^- RECURRED /gm) ?? []).length
  const lead = fresh || recurred ? `${fresh} new cause(s), ${recurred} recurred; ` : ''
  return `[fixes] ${lead}${stamps.length} report(s) in all, oldest ${days}d. Read: .claude/bin/ops-fixes list`
}

/** A review date nobody is shown is ceremony: four sat past due unseen (2026-10-24). */
export function reviewLine(doctrine, today) {
  const due = []
  let id = ''
  for (const line of doctrine.split('\n')) {
    id = line.match(/^ {2}- id:\s*(\S+)/)?.[1] ?? id
    const date = line.match(/^ {4}review:\s*(\S+)/)?.[1]
    if (date && date < today) due.push(id)
  }
  if (!due.length) return ''
  return `[review] past due: ${due.join(' ')}. Score each against its success_criterion and write last_review.`
}

/** Two changes to California's court dates for 2027 were found by chance, the second three days before the year (2026-12-29). */
export function lawLine(courtdays, today) {
  const due = courtdays.match(/^LAW_CHECK_DUE = "(\S+)"/m)?.[1]
  if (!due) throw new Error('courtdays.py has no LAW_CHECK_DUE')
  if (today < due) return ''
  return `[law] California court dates: check due ${due}. Hold operator/runners/tasks/tasks/litigation/courtdays.py and respdue.py against the courts' holiday list and the year's new laws, then move LAW_CHECK_DUE on.`
}

/** Twenty updates piled up over eleven weeks with nobody told (2026-12-15). */
export function depsLine(prs) {
  if (!prs.length) return ''
  const oldest = prs.map((p) => p.createdAt.slice(0, 10)).sort()[0]
  return `[deps] ${prs.length} package update(s) open, oldest ${oldest}. A session merges them; one touching operator/ is a release to client seats.`
}

function run(cmd, args) {
  return new Promise((ok, fail) => {
    execFile(
      cmd,
      args,
      { cwd: ROOT, timeout: TIMEOUT_MS, maxBuffer: 32 * 1024 * 1024 },
      (err, stdout, stderr) => {
        if (!err) return ok(stdout)
        const why = err.killed ? `no answer in ${TIMEOUT_MS / 1000}s` : stderr.trim() || err.message
        fail(new Error(why.split('\n')[0]))
      }
    )
  })
}

export async function brief(today, sources) {
  return Promise.all(
    Object.entries(sources).map(async ([tag, read]) => {
      try {
        return await read(today)
      } catch (err) {
        return `[${tag}] could not be read: ${err.message}`
      }
    })
  )
}

const SOURCES = {
  owed: async (today) =>
    owedLine(JSON.parse(await run('.claude/bin/register', ['list', '--json'])), today),
  fixes: async (today) => fixesLine(await run('.claude/bin/ops-fixes', ['list']), today),
  review: (today) =>
    reviewLine(
      readFileSync(resolve(ROOT, 'docs/doctrine/agent-operating-doctrine.md'), 'utf8'),
      today
    ),
  law: (today) =>
    lawLine(
      readFileSync(resolve(ROOT, 'operator/runners/tasks/tasks/litigation/courtdays.py'), 'utf8'),
      today
    ),
  deps: async () =>
    depsLine(
      JSON.parse(
        await run('gh', [
          ...['pr', 'list', '--search', 'author:app/dependabot', '--state', 'open'],
          ...['--limit', '100', '--json', 'createdAt'],
        ])
      )
    ),
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Phoenix' }).format(new Date())
  console.log((await brief(today, SOURCES)).filter(Boolean).join('\n'))
}
