/**
 * `register deliver` -- the half of the obligation register that closes a
 * promise made in writing (ADR 0088).
 *
 * Found 2026-09-19: every captured row in production had a NULL evidence
 * pointer and no command could set one, so a promise kept in writing
 * stayed `open` forever. The command's job is to let exactly the right proof
 * through, so each refusal below is paired with the acceptance it must not
 * break: a gate that refused everything would pass every refusal test.
 *
 * The evidence is an email, cited by sender, date sent and subject. It stays in
 * the mailbox, so nothing here compares the quote to it. `openRow()` cites a
 * letter file, the shape of every row recorded before 2026-12-30; the same
 * command must still close it. All text is invented: this repo is public.
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { VALID_TRANSITIONS } from '../src/lib/db/obligations'

const OLD_LETTER = 'operator/customers/acme-fixture/correspondence/10_promise.md'
const KEPT = { from: 'sender@example.com', sent: '2026-12-30', subject: 'The widget test results' }
const KEPT_REF = 'email from sender@example.com, 2026-12-30, "The widget test results"'
const QUOTE = 'Here are the results: all five cases passed'

let dir: string
let dbState: string

async function loadLib() {
  return await import('../.claude/hooks/lib/register.mjs')
}

/**
 * A wrangler stand-in backed by a JSON file: answers the row lookup, APPLIES
 * the delivery UPDATE (unless told to drop it), and answers the read-back from
 * what it holds. That last part is what lets a test prove the read-back reads.
 */
const D1_STUB = `#!/usr/bin/env node
const fs = require('fs')
const path = process.env.DELIVER_DB
const db = JSON.parse(fs.readFileSync(path, 'utf8'))
const sql = process.argv[3] || ''
const out = (results) => process.stdout.write(JSON.stringify([{ results, success: true }]))
db.sql.push(sql)
if (/^UPDATE/i.test(sql)) {
  if (process.env.DELIVER_DROP_WRITE !== '1') {
    const loc = /evidence_locator = '([^']+)'/.exec(sql)[1]
    for (const r of db.rows) { r.state = 'delivered'; r.evidence_locator = loc }
  }
  fs.writeFileSync(path, JSON.stringify(db))
  return out([])
}
fs.writeFileSync(path, JSON.stringify(db))
out(db.rows)
`

function setRows(rows: Record<string, unknown>[]) {
  writeFileSync(dbState, JSON.stringify({ rows, sql: [] }))
}
const readDb = () =>
  JSON.parse(readFileSync(dbState, 'utf8')) as { rows: Record<string, unknown>[]; sql: string[] }

const openRow = (over: Record<string, unknown> = {}) => ({
  obligation_id: 'o-1',
  customer_slug: 'acme-fixture',
  kind: 'deliverable',
  stable_key: 'widget-test-results',
  origin: 'captured',
  state: 'open',
  source_ref: OLD_LETTER,
  ...over,
})

async function silence<T>(fn: () => Promise<T>): Promise<{ value: T; out: string; err: string }> {
  const out: string[] = []
  const err: string[] = []
  const [log, error] = [console.log, console.error]
  console.log = (...a: unknown[]) => void out.push(a.join(' '))
  console.error = (...a: unknown[]) => void err.push(a.join(' '))
  try {
    const value = await fn()
    return { value, out: out.join('\n'), err: err.join('\n') }
  } finally {
    console.log = log
    console.error = error
  }
}

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'register-deliver-'))
  dbState = join(dir, 'db.json')
  const stub = join(dir, 'd1.cjs')
  writeFileSync(stub, D1_STUB)
  chmodSync(stub, 0o755)
  setRows([openRow()])

  process.env.SS_OBLIGATION_JOURNAL_DIR = join(dir, 'journal')
  process.env.SS_REGISTER_D1_CMD = stub
  process.env.DELIVER_DB = dbState
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  for (const k of [
    'SS_OBLIGATION_JOURNAL_DIR',
    'SS_REGISTER_D1_CMD',
    'DELIVER_DB',
    'DELIVER_DROP_WRITE',
  ]) {
    delete process.env[k]
  }
})

const deliverArgs = (over: Record<string, string> = {}) => {
  const a = {
    client: 'acme-fixture',
    key: 'widget-test-results',
    ...KEPT,
    quote: QUOTE,
    ...over,
  }
  return ['deliver', ...Object.entries(a).flatMap(([k, v]) => [`--${k}`, v])]
}

describe('the states a row can be delivered from', () => {
  it('matches every state the state machine lets reach delivered', async () => {
    const { DELIVERABLE_FROM } = await loadLib()
    const fromMachine = Object.entries(VALID_TRANSITIONS)
      .filter(([, to]) => to.includes('delivered'))
      .map(([from]) => from)
    expect([...DELIVERABLE_FROM].sort()).toEqual(fromMachine.sort())
  })
})

describe('validateDelivery', () => {
  const email = { ok: true, ref: KEPT_REF }

  it('accepts a captured open row, an email that is not the promise, and a quote', async () => {
    const { validateDelivery } = await loadLib()
    expect(validateDelivery(openRow(), email, QUOTE)).toEqual({ ok: true })
  })

  it('refuses an imported row: those close from their own source', async () => {
    const { validateDelivery } = await loadLib()
    expect(validateDelivery(openRow({ origin: 'imported' }), email, QUOTE).error).toBe(
      'imported_rows_close_from_their_source'
    )
  })

  it('refuses a row that is not in a working state', async () => {
    const { validateDelivery } = await loadLib()
    for (const state of ['delivered', 'verified', 'parked']) {
      expect(validateDelivery(openRow({ state }), email, QUOTE).error).toBe(
        'not_deliverable_from_state'
      )
    }
  })

  it('refuses the email that made the promise as proof it was kept, however it is typed', async () => {
    const { emailRef, validateDelivery } = await loadLib()
    const row = openRow({ source_ref: KEPT_REF })
    const same = emailRef({
      from: ' Sender@Example.com',
      sent: '2026-12-30',
      subject: 'The  widget test results ',
    })
    expect(validateDelivery(row, same, QUOTE).error).toBe('evidence_is_the_promise')
    // A later email in the same thread on the same day is told apart by its time.
    const later = emailRef({ ...KEPT, sent: '2026-12-30 16:20' })
    expect(validateDelivery(row, later, QUOTE)).toEqual({ ok: true })
  })

  it('refuses a missing quote and one too short to bind the email to this row', async () => {
    const { validateDelivery } = await loadLib()
    expect(validateDelivery(openRow(), email, 'all passed').error).toBe('quote_too_short')
    expect(validateDelivery(openRow(), email, undefined).error).toBe('quote_too_short')
  })
})

describe('register deliver, end to end', () => {
  it('delivers an old letter row on an email, writes the receipt, and reads it back', async () => {
    const { main } = await loadLib()
    const { value, out } = await silence(() => main(deliverArgs()))
    expect(value).toBe(0)
    const db = readDb()
    expect(db.rows[0].state).toBe('delivered')
    expect(db.rows[0].evidence_locator).toBe(KEPT_REF)
    const update = db.sql.find((s) => /^UPDATE/i.test(s)) ?? ''
    expect(update).toContain("evidence_class = 'attested'")
    expect(update).toContain("evidence_surface = 'email'")
    // Guarded on the state that was read, so a concurrent move is not clobbered.
    expect(update).toContain("AND state = 'open'")
    expect(out).toContain('delivered acme-fixture/deliverable/widget-test-results')
  })

  it('fails when the write does not land, even though the UPDATE "succeeded"', async () => {
    // An UPDATE matching nothing exits 0. Without the read-back this printed
    // "delivered" over a row that still read open.
    const { main } = await loadLib()
    process.env.DELIVER_DROP_WRITE = '1'
    const { value, err } = await silence(() => main(deliverArgs()))
    expect(value).toBe(1)
    expect(err).toMatch(/did not land/)
    expect(readDb().rows[0].state).toBe('open')
  })

  it('delivers a row whose promise is itself an email', async () => {
    const { main } = await loadLib()
    setRows([openRow({ source_ref: 'email from sender@example.com, 2026-12-02, "Widget test"' })])
    expect((await silence(() => main(deliverArgs()))).value).toBe(0)
    expect(readDb().rows[0].state).toBe('delivered')
  })

  it('refuses an email with no sender or no date, says so, and writes nothing', async () => {
    const { main } = await loadLib()
    for (const [flag, error] of [
      ['--from', /email_needs_a_sender/],
      ['--sent', /email_needs_a_date/],
    ] as const) {
      const args = deliverArgs()
      args.splice(args.indexOf(flag), 2)
      const { value, err } = await silence(() => main(args))
      expect(value).toBe(1)
      expect(err).toMatch(error)
    }
    expect(readDb().sql.some((s) => /^UPDATE/i.test(s))).toBe(false)
  })

  it('refuses a key that names more than one row', async () => {
    const { main } = await loadLib()
    setRows([openRow(), openRow({ obligation_id: 'o-2', kind: 'request' })])
    const { value, err } = await silence(() => main(deliverArgs()))
    expect(value).toBe(1)
    expect(err).toMatch(/ambiguous_key/)
  })
})

describe('register list', () => {
  it('no longer counts a verified row as owed', async () => {
    const { main } = await loadLib()
    setRows([])
    await silence(() => main(['list', '--json']))
    expect(readDb().sql[0]).toMatch(/state NOT IN \('verified','closed','cancelled','void'\)/)
  })
})
