/**
 * `register cancel` -- the half of the register that retires a promise the
 * CLIENT released (ADR 0088).
 *
 * Found 2026-09-28: a client withdrew a request two hours after the scope reply
 * went out, and the row it had created could only leave `open` by a reconciler
 * that refuses captured rows or by a hand-written UPDATE. `deliver` records a
 * promise kept; this records one released, on the client's own email, never the
 * email that made the promise. Each refusal below is paired with the acceptance
 * it must not break. All text is invented: this repo is public.
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { VALID_TRANSITIONS } from '../src/lib/db/obligations'

const OLD_LETTER = 'operator/customers/acme-fixture/correspondence/20_promise.md'
const PROMISE = 'email from sender@example.com, 2026-12-01, "The widget terms"'
const WITHDRAWN = {
  from: 'client@example.com',
  sent: '2026-12-03',
  subject: 'Re: The widget terms',
}
const WITHDRAWN_REF = 'email from client@example.com, 2026-12-03, "Re: The widget terms"'
const QUOTE = 'please drop the widget terms for now'

let dir: string
let dbState: string

async function loadLib() {
  return await import('../.claude/hooks/lib/register.mjs')
}

/**
 * A wrangler stand-in backed by a JSON file. It applies whatever `state = '…'`
 * the UPDATE names (unless told to drop the write) so the read-back reads what
 * the SQL actually said, not what the test hopes it said.
 */
const D1_STUB = `#!/usr/bin/env node
const fs = require('fs')
const path = process.env.CANCEL_DB
const db = JSON.parse(fs.readFileSync(path, 'utf8'))
const sql = process.argv[3] || ''
const out = (results) => process.stdout.write(JSON.stringify([{ results, success: true }]))
db.sql.push(sql)
if (/^UPDATE/i.test(sql)) {
  if (process.env.CANCEL_DROP_WRITE !== '1') {
    const state = /SET state = '([a-z_]+)'/.exec(sql)[1]
    const loc = /evidence_locator = '([^']+)'/.exec(sql)[1]
    const disp = /disposition = '([^']+)'/.exec(sql)
    for (const r of db.rows) { r.state = state; r.evidence_locator = loc; if (disp) r.disposition = disp[1] }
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
  obligation_id: 'o-9',
  customer_slug: 'acme-fixture',
  kind: 'deliverable',
  stable_key: 'marketing-terms',
  origin: 'captured',
  state: 'open',
  source_ref: PROMISE,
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
  dir = mkdtempSync(join(tmpdir(), 'register-cancel-'))
  dbState = join(dir, 'db.json')
  const stub = join(dir, 'd1.cjs')
  writeFileSync(stub, D1_STUB)
  chmodSync(stub, 0o755)
  setRows([openRow()])

  process.env.SS_OBLIGATION_JOURNAL_DIR = join(dir, 'journal')
  process.env.SS_REGISTER_D1_CMD = stub
  process.env.CANCEL_DB = dbState
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  for (const k of [
    'SS_OBLIGATION_JOURNAL_DIR',
    'SS_REGISTER_D1_CMD',
    'CANCEL_DB',
    'CANCEL_DROP_WRITE',
  ]) {
    delete process.env[k]
  }
})

const cancelArgs = (over: Record<string, string> = {}) => {
  const a = {
    client: 'acme-fixture',
    key: 'marketing-terms',
    ...WITHDRAWN,
    quote: QUOTE,
    ...over,
  }
  return ['cancel', ...Object.entries(a).flatMap(([k, v]) => [`--${k}`, v])]
}

describe('the states a row can be cancelled from', () => {
  it('matches every state the state machine lets reach cancelled', async () => {
    const { CANCELLABLE_FROM } = await loadLib()
    const fromMachine = Object.entries(VALID_TRANSITIONS)
      .filter(([, to]) => to.includes('cancelled'))
      .map(([from]) => from)
    expect([...CANCELLABLE_FROM].sort()).toEqual(fromMachine.sort())
  })

  it('includes parked, which deliver does not: a stalled promise can be released, not kept', async () => {
    const { CANCELLABLE_FROM, DELIVERABLE_FROM } = await loadLib()
    expect(CANCELLABLE_FROM).toContain('parked')
    expect(DELIVERABLE_FROM).not.toContain('parked')
  })
})

describe('validateCancellation', () => {
  const email = { ok: true, ref: WITHDRAWN_REF }

  it("accepts a captured open row, the client's email, and a quote from it", async () => {
    const { validateCancellation } = await loadLib()
    expect(validateCancellation(openRow(), email, QUOTE)).toEqual({ ok: true })
  })

  it('refuses an imported row: its source withdraws it on the nightly run', async () => {
    const { validateCancellation } = await loadLib()
    expect(validateCancellation(openRow({ origin: 'imported' }), email, QUOTE).error).toBe(
      'imported_rows_close_from_their_source'
    )
  })

  it('refuses a row already settled', async () => {
    const { validateCancellation } = await loadLib()
    for (const state of ['delivered', 'verified', 'closed', 'cancelled', 'void']) {
      expect(validateCancellation(openRow({ state }), email, QUOTE).error).toBe(
        'not_cancellable_from_state'
      )
    }
  })

  it('refuses the email that made the promise as proof it was released', async () => {
    const { validateCancellation } = await loadLib()
    expect(validateCancellation(openRow(), { ok: true, ref: PROMISE }, QUOTE).error).toBe(
      'evidence_is_the_promise'
    )
  })

  it('refuses a quote too short to bind the email to this row', async () => {
    const { validateCancellation } = await loadLib()
    expect(validateCancellation(openRow(), email, 'drop this').error).toBe('quote_too_short')
  })
})

describe('register cancel, end to end', () => {
  it('cancels, names the client email in the disposition, and reads it back', async () => {
    const { main } = await loadLib()
    const { value, out } = await silence(() => main(cancelArgs()))
    expect(value).toBe(0)
    const db = readDb()
    expect(db.rows[0].state).toBe('cancelled')
    expect(db.rows[0].evidence_locator).toBe(WITHDRAWN_REF)
    expect(db.rows[0].disposition).toBe(`client withdrew the ask: ${WITHDRAWN_REF}`)
    const update = db.sql.find((s) => /^UPDATE/i.test(s)) ?? ''
    expect(update).toContain("SET state = 'cancelled'")
    expect(update).not.toContain("'delivered'")
    expect(update).toContain("evidence_class = 'attested'")
    expect(update).toContain("AND state = 'open'")
    expect(out).toContain('cancelled acme-fixture/deliverable/marketing-terms')
  })

  it('fails when the write does not land, even though the UPDATE "succeeded"', async () => {
    const { main } = await loadLib()
    process.env.CANCEL_DROP_WRITE = '1'
    const { value, err } = await silence(() => main(cancelArgs()))
    expect(value).toBe(1)
    expect(err).toMatch(/did not land/)
    expect(readDb().rows[0].state).toBe('open')
  })

  it('cancels a row recorded from a letter file, before emails were cited', async () => {
    const { main } = await loadLib()
    setRows([openRow({ source_ref: OLD_LETTER })])
    expect((await silence(() => main(cancelArgs()))).value).toBe(0)
    expect(readDb().rows[0]).toMatchObject({ state: 'cancelled', source_ref: OLD_LETTER })
  })

  it('refuses an email with no date, and the promise itself, and writes nothing', async () => {
    const { main } = await loadLib()
    const undated = cancelArgs()
    undated.splice(undated.indexOf('--sent'), 2)
    const promise = cancelArgs({
      from: 'sender@example.com',
      sent: '2026-12-01',
      subject: 'The widget terms',
    })
    for (const [args, error] of [
      [undated, /email_needs_a_date/],
      [promise, /evidence_is_the_promise/],
    ] as const) {
      const { value, err } = await silence(() => main([...args]))
      expect(value).toBe(1)
      expect(err).toMatch(error)
    }
    expect(readDb().sql.some((s) => /^UPDATE/i.test(s))).toBe(false)
  })

  it('requires every argument and says which is missing', async () => {
    const { main } = await loadLib()
    const { value, err } = await silence(() =>
      main(['cancel', '--client', 'acme-fixture', '--key', 'marketing-terms'])
    )
    expect(value).toBe(1)
    expect(err).toMatch(/--quote is required/)
  })
})
