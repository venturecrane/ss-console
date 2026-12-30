/**
 * The obligation capture CLI's grounding gate (ADR 0088).
 *
 * An email is the usual source, and since 2026-12-30 no copy of it is kept, so its
 * quote is NOT compared to it (see "an email is the source"). A file at a commit or
 * a GitHub issue is still opened and matched; that gate's whole job is to REFUSE. So the cases that matter are the refusals,
 * and the falsifier for each is its mirror: a gate that refused everything
 * would pass every rejection test while being useless, so each rejection is
 * paired with an acceptance that must still work.
 *
 * The hardest case, and the reason normalization exists: a quote copied out of
 * a markdown file arrives with smart quotes, line wrapping and emphasis
 * markers that the source does not literally contain in that form. If those
 * were refused, agents would stop quoting accurately and start quoting
 * whatever passed — and the gate would have made grounding worse.
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { mkdtempSync, writeFileSync, rmSync, readFileSync, readdirSync, chmodSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'

const LETTER = `# Letter 26 — Scott to Christa, 2026-08-14

We reviewed the task templates on the twelve matters you flagged.

We will clean up the duplicated task set on your matters, and we will confirm
with you before anything is deleted. The chronology package runs **once per
billing cycle from the 15th**, and we'll send the summary the same day.

Nothing here changes the fee.
`

let dir: string
let journal: string

async function loadLib() {
  return await import('../.claude/hooks/lib/register.mjs')
}

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'register-test-'))
  journal = join(dir, 'journal')
  process.env.SS_OBLIGATION_JOURNAL_DIR = journal
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  delete process.env.SS_OBLIGATION_JOURNAL_DIR
})

/** An email, cited the way an agent types it. */
const EMAIL = { from: 'Pat@Example.com', sent: '2026-08-14', subject: 'The duplicated  tasks' }
const EMAIL_REF = 'email from pat@example.com, 2026-08-14, "The duplicated tasks"'
const emailFlags = Object.entries(EMAIL).flatMap(([k, v]) => [`--${k}`, v])
/** A source code can open. Its text is handed in, so no git or network is needed. */
const OPENABLE = 'git:abc1234:docs/agreement.md'
const text = { sourceText: LETTER }

function capture(overrides: Record<string, unknown> = {}) {
  return {
    client: 'ashton-price',
    kind: 'deliverable',
    key: 'smokeball-task-cleanup',
    what: 'Clean up the duplicated Smokeball task set.',
    source: OPENABLE,
    quote: 'We will clean up the duplicated task set on your matters',
    ...overrides,
  }
}

describe('quote normalization', () => {
  it('matches across line wrapping, smart quotes, and emphasis markers', async () => {
    const { normalize } = await loadLib()
    expect(normalize('runs **once per\nbilling cycle** from the 15th')).toBe(
      normalize('runs once per billing cycle from the 15th')
    )
    expect(normalize('the firm’s matters')).toBe(normalize("the firm's matters"))
    expect(normalize('a — b')).toBe(normalize('a - b'))
  })

  it('does not collapse a paraphrase into a match', async () => {
    // The falsifier for normalization: if it stripped punctuation and
    // stopwords, a reworded sentence would pass and the gate would be theatre.
    const { normalize } = await loadLib()
    expect(normalize('we will clean up the duplicated task set')).not.toBe(
      normalize('we will clean up duplicated tasks')
    )
  })
})

describe('the grounding gate', () => {
  it('accepts a quote that is verbatim in the source', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(capture(), text)
    expect(result.ok).toBe(true)
  })

  it('accepts a quote whose only differences are wrapping and markdown', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(
      capture({ quote: 'The chronology package runs once per billing cycle from the 15th' }),
      text
    )
    expect(result.ok).toBe(true)
  })

  it('refuses a quote that is not in the source', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(
      capture({ quote: 'We will migrate your entire practice to a new system' }),
      text
    )
    expect(result.ok).toBe(false)
    expect(result.error).toBe('quote_not_found')
  })

  it('refuses a plausible paraphrase of a real sentence', async () => {
    // This is the actual threat model: not a fabricated obligation, but a
    // slightly-reworded one that reads true. ~1 statement in 6 from an
    // extractor is unsupported, and they look like this.
    const { validateCapture } = await loadLib()
    const result: { ok: boolean; error?: string; nearest?: string } = validateCapture(
      capture({ quote: 'We will remove the duplicate tasks from all of your matters' }),
      text
    )
    expect(result.ok).toBe(false)
    expect(result.error).toBe('quote_not_found')
    // The nearest-window hint is part of the contract: a refusal the agent
    // cannot act on gets worked around rather than fixed.
    expect(result.nearest).toBeTruthy()
  })

  it('refuses a quote too short to mean anything', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(capture({ quote: 'we will' }), text)
    expect(result.ok).toBe(false)
    expect(result.error).toBe('quote_too_short')
  })

  it('refuses a source that is missing or that nothing can open, rather than skipping the check', async () => {
    const { validateCapture } = await loadLib()
    expect(validateCapture(capture({ source: 'git:HEAD:no/such/file.md' })).ok).toBe(false)
    // What a letter path used to be: refused, with the way to cite an email.
    const path = validateCapture(capture({ source: 'some/folder/01_letter.md' }))
    expect(path.error).toBe('unsupported_source')
    expect(path.detail).toMatch(/--from, --sent, --subject/)
  })
})

describe('an email is the source', () => {
  const email = (over: Record<string, unknown> = {}) =>
    capture({ source: undefined, ...EMAIL, ...over })

  it('accepts sender, date, subject and a quote, and stores them as the reference', async () => {
    const { validateCapture } = await loadLib()
    expect(validateCapture(email())).toEqual({
      ok: true,
      sourceKind: 'letter',
      sourceRef: EMAIL_REF,
    })
  })

  it('refuses a missing sender, date or subject, each by name', async () => {
    const { validateCapture } = await loadLib()
    for (const [field, bad, error] of [
      ['from', undefined, 'email_needs_a_sender'],
      ['from', 'Pat Example', 'email_needs_a_sender'],
      ['from', true, 'email_needs_a_sender'],
      ['sent', undefined, 'email_needs_a_date'],
      ['sent', 'last Friday', 'email_needs_a_date'],
      ['sent', '2026-02-30', 'email_needs_a_date'],
      ['sent', '2026-13-01', 'email_needs_a_date'],
      ['sent', '2026-08-14 25:00', 'email_needs_a_date'],
      ['subject', undefined, 'email_needs_a_subject'],
      ['subject', '  ', 'email_needs_a_subject'],
      ['subject', true, 'email_needs_a_subject'],
    ] as const) {
      expect(validateCapture(email({ [field]: bad })).error, `${field}=${bad}`).toBe(error)
    }
  })

  it('tells two same-day emails under one subject apart by their time', async () => {
    const { emailRef } = await loadLib()
    const morning = emailRef({ ...EMAIL, sent: '2026-08-14 09:05' })
    const evening = emailRef({ ...EMAIL, sent: '2026-08-14 17:40' })
    expect([morning.ok, evening.ok]).toEqual([true, true])
    expect(morning).not.toEqual(evening)
  })

  it('holds the quote to a length and nothing more: it cannot be compared to the email', async () => {
    const { validateCapture } = await loadLib()
    expect(validateCapture(email({ quote: 'we will' })).error).toBe('quote_too_short')
    expect(validateCapture(email({ quote: 'words that no email anywhere has said' })).ok).toBe(true)
  })

  it('still wants a due date anchored in its own quote', async () => {
    const { validateCapture } = await loadLib()
    const due = { due: '2026-09-01', 'date-quote': 'you will have it by September 1 at noon' }
    expect(validateCapture(email(due)).ok).toBe(true)
    expect(validateCapture(email({ ...due, due: '2026-09-02' })).error).toBe(
      'date_quote_lacks_date'
    )
  })

  it('says in the usage that a client or matter name is never typed and the quote is unchecked', async () => {
    const { main } = await loadLib()
    const lines: string[] = []
    const [log, error] = [console.log, console.error]
    console.log = console.error = (...a: unknown[]) => void lines.push(a.join(' '))
    await main(['help'])
    console.log = log
    console.error = error
    expect(lines.join('\n')).toMatch(/Never type the name of a client or matter/)
    expect(lines.join('\n')).toMatch(/NOT checked by code/)
  })
})

describe('dated obligations', () => {
  it('refuses a due date with no date quote', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(capture({ due: '2026-10-15' }), text)
    expect(result.ok).toBe(false)
    expect(result.error).toBe('due_without_date_quote')
  })

  it('refuses a date quote that does not contain the date', async () => {
    // The interpretation gap: the quote is real, the date is invented. Only
    // dated rows alarm, so this is the path that would otherwise email the
    // Captain about work nobody owes.
    const { validateCapture } = await loadLib()
    const result = validateCapture(
      capture({
        due: '2026-11-30',
        'date-quote': 'We will clean up the duplicated task set on your matters',
      }),
      text
    )
    expect(result.ok).toBe(false)
    expect(result.error).toBe('date_quote_lacks_date')
  })

  it('accepts a date quote that states the recurring anchor', async () => {
    const { validateCapture } = await loadLib()
    const result = validateCapture(
      capture({
        kind: 'recurring',
        key: 'chronology-cycle',
        due: 'the 15th',
        'date-quote': 'runs once per billing cycle from the 15th',
        // A recurring row needs its window (2026-10-20); this case is about
        // the date quote, so it supplies one.
        'window-start': '2026-10-15',
        'window-end': '2026-11-14',
      }),
      text
    )
    expect(result.ok).toBe(true)
  })
})

describe('validation', () => {
  it('refuses an unknown kind', async () => {
    const { validateCapture } = await loadLib()
    expect(validateCapture(capture({ kind: 'todo' })).error).toBe('unknown_kind')
  })

  it('names the missing field', async () => {
    const { validateCapture } = await loadLib()
    expect(validateCapture(capture({ key: undefined })).error).toBe('missing_key')
  })
})

describe('the journal', () => {
  it('records the considered pass so a deliberate nothing is not a silent miss', async () => {
    const { main } = await loadLib()
    const code = await main([
      'add',
      '--kind',
      'none',
      '--client',
      'ashton-price',
      '--why',
      'letter was a status update',
    ])
    expect(code).toBe(0)

    const files = readdirSync(journal)
    const lines = readFileSync(join(journal, files[0]), 'utf8').trim().split('\n')
    const entry = JSON.parse(lines[0])
    expect(entry.kind).toBe('none')
    expect(entry.why).toBe('letter was a status update')
  })

  it('refuses a considered pass with no reason', async () => {
    const { main } = await loadLib()
    expect(await main(['add', '--kind', 'none', '--client', 'ashton-price'])).toBe(1)
  })

  it('journals before the remote write, so an unreachable D1 loses nothing', async () => {
    // The whole reason the journal exists. With no D1 command available the
    // add still exits 0 and the row is on disk, recoverable by `register sync`.
    const { main, unsyncedEntries } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = join(dir, 'no-such-binary')
    const code = await main([
      'add',
      '--client',
      'ashton-price',
      '--kind',
      'deliverable',
      '--key',
      'smokeball-task-cleanup',
      '--what',
      'Clean up the duplicated task set.',
      ...emailFlags,
      '--quote',
      'We will clean up the duplicated task set on your matters',
    ])
    delete process.env.SS_REGISTER_D1_CMD

    expect(code).toBe(0)
    const pending = unsyncedEntries()
    expect(pending).toHaveLength(1)
    expect(pending[0].key).toBe('smokeball-task-cleanup')
  })
})

/**
 * What the CLI WRITES, observed in a real SQLite database built from the
 * migration that owns the table. Until 2026-09-25 this file asserted on the
 * text of a string-built INSERT; the CLI now writes through the console's own
 * upsertObligation, so the assertions are on the row that lands.
 */
// Each `add` spawns the SQLite stand-in once per statement (entity lookup,
// upsert, read-back), a node process apiece: well under a second idle, and
// past the 5 s unit default on a loaded machine. An integration budget, as in
// tests/obligation-reconcile.test.ts.
describe('writing through the console upsert', { timeout: 30_000 }, () => {
  /** A wrangler stand-in that executes each statement against a SQLite file. */
  const SQLITE_STUB = `#!/usr/bin/env -S node --no-warnings
const { DatabaseSync } = require('node:sqlite')
const fs = require('fs')
const db = new DatabaseSync(process.env.REGISTER_SQLITE)
const sql = process.argv[3] || ''
if (process.env.REGISTER_SQL_LOG) fs.appendFileSync(process.env.REGISTER_SQL_LOG, JSON.stringify(sql) + '\\n')
const results = /^\\s*SELECT/i.test(sql) ? db.prepare(sql).all() : (db.exec(sql), [])
process.stdout.write(JSON.stringify([{ results, success: true }]))
`

  let dbFile: string
  let sqlLog: string

  beforeEach(async () => {
    const { DatabaseSync } = await import('node:sqlite')
    dbFile = join(dir, 'register.sqlite')
    sqlLog = join(dir, 'sql.log')
    const db = new DatabaseSync(dbFile)
    // The two tables 0117 reads or references, reduced to the columns in play.
    db.exec('CREATE TABLE entities (id TEXT PRIMARY KEY)')
    db.exec("INSERT INTO entities VALUES ('entity-ap')")
    db.exec('CREATE TABLE customer_configs (customer_slug TEXT PRIMARY KEY, entity_id TEXT)')
    db.exec(readFileSync(join(process.cwd(), 'migrations/0117_client_obligations.sql'), 'utf8'))
    db.exec("INSERT INTO customer_configs VALUES ('ashton-price', 'entity-ap')")
    db.close()
    const stub = join(dir, 'd1-sqlite.cjs')
    writeFileSync(stub, SQLITE_STUB)
    chmodSync(stub, 0o755)
    process.env.SS_REGISTER_D1_CMD = stub
    process.env.REGISTER_SQLITE = dbFile
    process.env.REGISTER_SQL_LOG = sqlLog
  })

  afterEach(() => {
    delete process.env.SS_REGISTER_D1_CMD
    delete process.env.REGISTER_SQLITE
    delete process.env.REGISTER_SQL_LOG
  })

  async function rows(): Promise<Record<string, unknown>[]> {
    const { DatabaseSync } = await import('node:sqlite')
    const db = new DatabaseSync(dbFile)
    const out = db.prepare('SELECT * FROM client_obligations').all()
    db.close()
    return out
  }

  const addArgs = (what: string) => [
    'add',
    '--client',
    'ashton-price',
    '--kind',
    'deliverable',
    '--key',
    'smokeball-task-cleanup',
    '--what',
    what,
    ...emailFlags,
    '--quote',
    'We will clean up the duplicated task set on your matters',
  ]

  it('lands one captured row with the seat entity, the quote, and the session', async () => {
    const { main } = await loadLib()
    process.env.CLAUDE_CODE_SESSION_ID = 'sess-write'
    expect(await main(addArgs("Clean up the firm's duplicated task set."))).toBe(0)
    delete process.env.CLAUDE_CODE_SESSION_ID

    const [row] = await rows()
    expect(row).toMatchObject({
      customer_slug: 'ashton-price',
      entity_id: 'entity-ap',
      kind: 'deliverable',
      origin: 'captured',
      origin_source: 'letter',
      source_ref: EMAIL_REF,
      source_quote: 'We will clean up the duplicated task set on your matters',
      state: 'open',
      created_by_session: 'sess-write',
    })
    // An apostrophe in client prose round-trips instead of breaking the statement.
    expect(row.what).toBe("Clean up the firm's duplicated task set.")
  })

  it('refreshes the sentence on a re-capture without resetting a moved state', async () => {
    const { main } = await loadLib()
    await main(addArgs('First wording.'))
    const [first] = await rows()
    const { DatabaseSync } = await import('node:sqlite')
    const db = new DatabaseSync(dbFile)
    db.exec("UPDATE client_obligations SET state = 'active'")
    db.close()

    expect(await main(addArgs('Corrected wording.'))).toBe(0)
    const after = await rows()
    expect(after).toHaveLength(1)
    expect(after[0].obligation_id).toBe(first.obligation_id)
    expect(after[0].what).toBe('Corrected wording.')
    expect(after[0].state).toBe('active')
  })

  it('writes exactly the column set the reconciler writes (parity)', async () => {
    // Both callers now reach upsertObligation. This pins that the CLI's INSERT
    // names the same columns as the module's, so a second writer cannot come
    // back with its own list, which is how the two had already drifted.
    const { main } = await loadLib()
    await main(addArgs('Parity wording.'))
    const cliInsert = readFileSync(sqlLog, 'utf8')
      .trim()
      .split('\n')
      .map((l) => JSON.parse(l) as string)
      .find((q) => /^INSERT INTO client_obligations/.test(q))

    const { wranglerD1 } = await import('../scripts/lib/wrangler-d1')
    const { upsertObligation } = await import('../src/lib/db/obligations')
    writeFileSync(sqlLog, '')
    const handle = wranglerD1({ database: 'x', commandOverride: process.env.SS_REGISTER_D1_CMD })
    await upsertObligation(handle as never, {
      customer_slug: 'ashton-price',
      entity_id: 'entity-ap',
      stable_key: 'github:venturecrane/ss-console#1',
      kind: 'request',
      what: 'An imported row, the way the reconciler writes one.',
      origin: 'imported',
      origin_source: 'github',
      source_kind: 'github',
      source_ref: 'venturecrane/ss-console#1',
      evidence_class: 'probeable',
    })
    const reconcilerInsert = readFileSync(sqlLog, 'utf8')
      .trim()
      .split('\n')
      .map((l) => JSON.parse(l) as string)
      .find((q) => /^INSERT INTO client_obligations/.test(q))

    const columns = (sql: string | undefined) =>
      (/INSERT INTO client_obligations \(([^)]*)\)/.exec(sql ?? '')?.[1] ?? '')
        .split(',')
        .map((c) => c.trim())
        .filter(Boolean)
    expect(columns(cliInsert).length).toBeGreaterThan(15)
    expect(columns(cliInsert)).toEqual(columns(reconcilerInsert))
  })

  it('neither caller carries its own SQL for the table', () => {
    const cli = readFileSync(join(process.cwd(), '.claude/hooks/lib/register.mjs'), 'utf8')
    const reconciler = readFileSync(
      join(process.cwd(), 'scripts/ci-reconcile-obligations.ts'),
      'utf8'
    )
    for (const source of [cli, reconciler]) {
      expect(source).not.toMatch(/INSERT INTO client_obligations|UPDATE client_obligations/)
      expect(source).toMatch(/upsertObligation/)
    }
    expect(cli).not.toMatch(/sqlLiteral|buildUpsertSql/)
  })
})

describe('regressions found in review', () => {
  it('syncs the LATEST unsynced write for a key, not the first', async () => {
    // An append-only journal means last-wins. The original dedupe only accepted
    // an overwrite when the incoming entry was synced, so correcting an
    // obligation while still offline silently lost the correction: sync wrote
    // the stale row and then marked the key done.
    const { journalAppend, unsyncedEntries } = await loadLib()
    const base = { client: 'ashton-price', kind: 'deliverable', key: 'k', synced: false }
    journalAppend({ ...base, ts: '2026-09-17T01:00:00Z', row: { what: 'Old text' } })
    journalAppend({ ...base, ts: '2026-09-17T02:00:00Z', row: { what: 'Corrected text' } })

    const pending = unsyncedEntries()
    expect(pending).toHaveLength(1)
    expect(pending[0].row.what).toBe('Corrected text')
  })

  it('stops reporting a key once its sync is journaled', async () => {
    // Falsifier for the rule above: if last-wins ignored the synced marker,
    // every key would look pending forever.
    const { journalAppend, unsyncedEntries } = await loadLib()
    const base = { client: 'ashton-price', kind: 'deliverable', key: 'k' }
    journalAppend({ ...base, ts: '2026-09-17T01:00:00Z', synced: false, row: { what: 'x' } })
    journalAppend({ ...base, ts: '2026-09-17T02:00:00Z', synced: true, row: { what: 'x' } })

    expect(unsyncedEntries()).toHaveLength(0)
  })

  it('accepts a letter that states the due date in ordinary English', async () => {
    // The gate must be strict about whether the date is ANCHORED in the source,
    // never about the client's formatting. Requiring the ISO string verbatim
    // refused exactly the well-grounded rows this exists to admit.
    const { dateQuoteAnchorsDate } = await loadLib()
    for (const quote of [
      'we will file before October 15th',
      'due October 15, 2026',
      'by 15 October',
      'on 10/15/2026',
      'the deadline is 2026-10-15',
    ]) {
      expect(dateQuoteAnchorsDate(quote, '2026-10-15')).toBe(true)
    }
  })

  it('still refuses a date quote that anchors a different date', async () => {
    // Falsifier: if the forms matched loosely, an invented date would pass and
    // the Captain would be paged about work nobody owes.
    const { dateQuoteAnchorsDate } = await loadLib()
    expect(dateQuoteAnchorsDate('we will file before October 15th', '2026-11-30')).toBe(false)
    expect(dateQuoteAnchorsDate('no date at all in this sentence', '2026-10-15')).toBe(false)
  })

  it('refuses a day number that is only a prefix of the stated day (review 2026-10-06 N7)', async () => {
    // Substring containment let "october 1" anchor inside "october 15", so a
    // row due the 1st was "grounded" by a letter about the 15th.
    const { dateQuoteAnchorsDate } = await loadLib()
    expect(dateQuoteAnchorsDate('done by October 15, 2026.', '2026-10-01')).toBe(false)
    expect(dateQuoteAnchorsDate('we will file before October 15th', '2026-10-01')).toBe(false)
    expect(dateQuoteAnchorsDate('by 15 October', '2026-10-01')).toBe(false)
    expect(dateQuoteAnchorsDate('on 10/15/2026', '2026-10-01')).toBe(false)
    expect(dateQuoteAnchorsDate('the deadline is 2026-10-150', '2026-10-15')).toBe(false)
    // The true day still anchors, with or without an ordinal suffix.
    expect(dateQuoteAnchorsDate('done by October 1, 2026.', '2026-10-01')).toBe(true)
    expect(dateQuoteAnchorsDate('due October 1st', '2026-10-01')).toBe(true)
  })

  it('refuses a quote whose stated year is not the due year (review 2026-10-06 N7)', async () => {
    const { dateQuoteAnchorsDate } = await loadLib()
    // Adjacent year disagrees.
    expect(dateQuoteAnchorsDate('due October 15, 2025', '2026-10-15')).toBe(false)
    expect(dateQuoteAnchorsDate('due October 15th, 2025', '2026-10-15')).toBe(false)
    expect(dateQuoteAnchorsDate('by 15 October 2025', '2026-10-15')).toBe(false)
    expect(dateQuoteAnchorsDate('on 10/15/2025', '2026-10-15')).toBe(false)
    // A conflicting year named elsewhere in the quote, none matching.
    expect(dateQuoteAnchorsDate('for the 2025 tax year, file by October 15', '2026-10-15')).toBe(
      false
    )
    // Adjacent year agrees, or the quote names the due year somewhere.
    expect(dateQuoteAnchorsDate('due October 15, 2026', '2026-10-15')).toBe(true)
    expect(dateQuoteAnchorsDate('by 15 October 2026', '2026-10-15')).toBe(true)
    expect(dateQuoteAnchorsDate('in 2026, file by October 15', '2026-10-15')).toBe(true)
    // No year at all still anchors: letters routinely omit the current year.
    expect(dateQuoteAnchorsDate('please send it by October 15', '2026-10-15')).toBe(true)
  })
})

/**
 * Reading the register (2026-09-17).
 *
 * `list` had no test at all until now: it echoed wrangler's raw stdout, so there
 * was nothing to assert beyond "a subprocess ran". It now parses and projects,
 * and the projection is a CONFIDENTIALITY BOUNDARY rather than a formatting
 * choice -- `--json` feeds /sos, whose output lands in a session transcript, and
 * transcripts persist under ~/.claude and go to model providers while this repo
 * is public. The allowlist test is the guard; adding `what` to the projection is
 * the mutation that must break it.
 */
describe('reading the register', () => {
  /** A wrangler stand-in that prints a canned envelope, ignoring its argv. */
  function successStub(rows: Record<string, unknown>[], shape: 'array' | 'bare' = 'array'): string {
    const envelope =
      shape === 'array'
        ? JSON.stringify([{ results: rows, success: true, meta: { served_by: 'test' } }])
        : JSON.stringify({ results: rows, success: true })
    const path = join(dir, shape === 'array' ? 'd1-ok-array.cjs' : 'd1-ok-bare.cjs')
    writeFileSync(path, `#!/usr/bin/env node\nprocess.stdout.write(${JSON.stringify(envelope)})\n`)
    chmodSync(path, 0o755)
    return path
  }

  const row = (over: Record<string, unknown> = {}) => ({
    obligation_id: 'o1',
    customer_slug: 'ashton-price',
    kind: 'deliverable',
    stable_key: 'legacy-migration-quote',
    state: 'open',
    due_at: null,
    created_at: new Date(Date.now() - 12 * 86400000).toISOString().replace('T', ' ').slice(0, 19),
    what: 'Reconcile the synthetic widget ledger for the fixture firm',
    ...over,
  })

  function capture(): { lines: string[]; restore: () => void } {
    const lines: string[] = []
    const original = console.log
    console.log = (...args: unknown[]) => void lines.push(args.join(' '))
    return { lines, restore: () => void (console.log = original) }
  }

  it('--json emits only allowlisted fields, never the obligation text', async () => {
    const { main, JSON_FIELDS } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = successStub([row()])
    const out = capture()
    const code = await main(['list', '--json'])
    out.restore()
    delete process.env.SS_REGISTER_D1_CMD

    expect(code).toBe(0)
    const parsed = JSON.parse(out.lines.join('')) as Record<string, unknown>[]
    expect(parsed).toHaveLength(1)
    // The mutation this catches: adding `what` to projectRow.
    expect(Object.keys(parsed[0]).sort()).toEqual([...JSON_FIELDS].sort())
    expect(out.lines.join('')).not.toContain('synthetic widget ledger')
  })

  it('--json rolls an SMD-owned seat up to the smd-services client', async () => {
    const { main } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = successStub([row({ customer_slug: 'pilot-smokeball' })])
    const out = capture()
    await main(['list', '--json'])
    out.restore()
    delete process.env.SS_REGISTER_D1_CMD

    const parsed = JSON.parse(out.lines.join('')) as Record<string, unknown>[]
    expect(parsed[0].client).toBe('smd-services')
    expect(parsed[0].customer_slug).toBe('pilot-smokeball')
  })

  it('reads the bare-object envelope as well as the array-wrapped one', async () => {
    // Wrangler emits both shapes. Before the parser was shared, lookupEntityId
    // handled both and cmdList handled neither; re-forking the parse fails here.
    const { main } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = successStub([row()], 'bare')
    const out = capture()
    const code = await main(['list', '--json'])
    out.restore()
    delete process.env.SS_REGISTER_D1_CMD

    expect(code).toBe(0)
    expect(JSON.parse(out.lines.join(''))).toHaveLength(1)
  })

  it('says "nothing open" rather than printing an empty table', async () => {
    // A broken selector and a clean register look identical in a zero-row
    // table. That confusion is why the cadence engine sat at 7 of 16 overdue
    // behind a green report.
    const { main } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = successStub([])
    const out = capture()
    const code = await main(['list'])
    out.restore()
    delete process.env.SS_REGISTER_D1_CMD

    expect(code).toBe(0)
    expect(out.lines.join('\n')).toMatch(/nothing open/)
  })

  it('the table groups by client, dates the age, and flags an all-undated register', async () => {
    const { renderTable } = await loadLib()
    const text = renderTable([row(), row({ obligation_id: 'o2', customer_slug: 'ap-staging' })])
    expect(text).toMatch(/ashton-price\s+\(1\)/)
    expect(text).toMatch(/smd-services\s+\(1\)/)
    expect(text).toMatch(/12d old/)
    expect(text).toMatch(
      /2 open across 2 clients: 2 ours, 0 waiting on the client or a vendor, 0 delivered; 0 dated/
    )
    // Only a dated row can go overdue, so an all-undated register cannot alarm
    // through that path. Saying so is the point.
    expect(text).toMatch(/none can go overdue/)
  })

  it('separates our rows from rows waiting on the client, in the table and in --json', async () => {
    // 2026-10-22: the session-start line read "50 open" for Ashton & Price when
    // 15 were ours; every row waiting on the firm counted as work SMD owed.
    const { main, renderTable } = await loadLib()
    const rows = [
      row(),
      row({ obligation_id: 'o2', stable_key: 'firm-answer', state: 'awaiting_external' }),
      row({ obligation_id: 'o3', stable_key: 'vendor-gate', kind: 'external_dependency' }),
      row({ obligation_id: 'o4', stable_key: 'sent-letter', state: 'delivered' }),
    ]
    const text = renderTable(rows)
    expect(text).toMatch(/^ {2}ours \(1\)$/m)
    expect(text).toMatch(/^ {2}waiting on the client or a vendor \(2\)$/m)
    expect(text).toMatch(/^ {2}delivered, certifies on the nightly run \(1\)$/m)
    expect(text).toMatch(/1 ours, 2 waiting on the client or a vendor, 1 delivered/)
    // Our rows print first: they are the ones the reader acts on.
    expect(text.indexOf('legacy-migration-quote')).toBeLessThan(text.indexOf('firm-answer'))

    process.env.SS_REGISTER_D1_CMD = successStub(rows)
    const out = capture()
    await main(['list', '--json'])
    out.restore()
    delete process.env.SS_REGISTER_D1_CMD
    const parsed = JSON.parse(out.lines.join('')) as { stable_key: string; move: string }[]
    expect(Object.fromEntries(parsed.map((r) => [r.stable_key, r.move]))).toEqual({
      'legacy-migration-quote': 'ours',
      'firm-answer': 'theirs',
      'vendor-gate': 'theirs',
      'sent-letter': 'delivered',
    })
  })

  it('never reports a row as younger than new', async () => {
    // SQLite writes UTC without a zone marker; JS parses that as local, which
    // printed "-1d old" for a row created minutes earlier on a UTC-7 machine.
    const { renderTable } = await loadLib()
    const justNow = new Date().toISOString().replace('T', ' ').slice(0, 19)
    expect(renderTable([row({ created_at: justNow })])).toMatch(/0d old/)
  })

  it('reports WHY the register could not be read', async () => {
    // "cannot read" with no reason is indistinguishable from an empty register
    // at a glance, and /sos has to tell the two apart.
    const { main } = await loadLib()
    process.env.SS_REGISTER_D1_CMD = join(dir, 'no-such-binary')
    const errs: string[] = []
    const original = console.error
    console.error = (...args: unknown[]) => void errs.push(args.join(' '))
    const code = await main(['list'])
    console.error = original
    delete process.env.SS_REGISTER_D1_CMD

    expect(code).toBe(1)
    expect(errs.join(' ')).toMatch(/cannot read the register \(.+\)/)
  })

  it('attributes a capture to the session the harness actually names', async () => {
    // register.mjs read CLAUDE_SESSION_ID, which is never set; the harness
    // exports CLAUDE_CODE_SESSION_ID. Every one of the register's first eleven
    // production rows carries created_by_session = NULL because of it.
    const { sessionId } = await loadLib()
    const prior = process.env.CLAUDE_CODE_SESSION_ID
    process.env.CLAUDE_CODE_SESSION_ID = 'sess-abc'
    expect(sessionId()).toBe('sess-abc')
    if (prior === undefined) delete process.env.CLAUDE_CODE_SESSION_ID
    else process.env.CLAUDE_CODE_SESSION_ID = prior
  })
})
