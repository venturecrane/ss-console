/**
 * `register reopen` -- take back a recorded delivery that did not hold
 * (ADR 0088). `delivered -> active`, and no other edge.
 *
 * Found 2026-10-13: a captured row was marked delivered on a sent email, the
 * thing delivered was then withdrawn, and the row had no way back. `cancel`
 * refuses from `delivered`, and the nightly reconcile would have certified it
 * `verified`. Each refusal below is paired with the acceptance it must not
 * break. All text is synthetic: this repo is public.
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { VALID_TRANSITIONS, type ObligationState } from '../src/lib/db/obligations'

const PROMISE = 'email from sender@example.com, 2026-10-01, "The widget letter"'
const DELIVERY = 'email from sender@example.com, 2026-10-08, "The widget letter"'
const WITHDRAWN = { from: 'client@example.com', sent: '2026-10-12', subject: 'We wrote our own' }
const WITHDRAWN_REF = 'email from client@example.com, 2026-10-12, "We wrote our own"'

const QUOTE = 'we went ahead and wrote our own widget letter'
const WHY = 'The draft was withdrawn; the client wrote their own.'

let dir: string
let dbState: string

async function loadLib() {
  return await import('../.claude/hooks/lib/register.mjs')
}
async function loadClose() {
  return await import('../.claude/hooks/lib/register-close.mjs')
}

/**
 * A wrangler stand-in backed by a JSON file. It applies the state, evidence
 * and disposition the UPDATE actually names (unless told to drop the write),
 * so the read-back reads what the SQL said, not what the test hopes it said.
 */
const D1_STUB = `#!/usr/bin/env node
const fs = require('fs')
const path = process.env.REOPEN_DB
const db = JSON.parse(fs.readFileSync(path, 'utf8'))
const sql = process.argv[3] || ''
const out = (results) => process.stdout.write(JSON.stringify([{ results, success: true }]))
db.sql.push(sql)
if (/^UPDATE/i.test(sql)) {
  if (process.env.REOPEN_DROP_WRITE !== '1') {
    const state = /SET state = '([a-z_]+)'/.exec(sql)[1]
    const loc = /evidence_locator = (NULL|'[^']+')/.exec(sql)[1]
    const disp = /disposition = '((?:[^']|'')+)'/.exec(sql)
    for (const r of db.rows) {
      r.state = state
      r.evidence_locator = loc === 'NULL' ? null : loc.slice(1, -1)
      if (/evidence_last_verified_at = NULL/.test(sql)) r.evidence_last_verified_at = null
      if (disp) r.disposition = disp[1].replace(/''/g, "'")
    }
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

const deliveredRow = (over: Record<string, unknown> = {}) => ({
  obligation_id: 'o-7',
  customer_slug: 'acme-fixture',
  kind: 'deliverable',
  stable_key: 'widget-letter',
  origin: 'captured',
  state: 'delivered',
  source_ref: PROMISE,
  evidence_class: 'attested',
  evidence_surface: 'email',
  evidence_locator: DELIVERY,
  evidence_last_verified_at: '2026-10-12 00:00:00',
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
  dir = mkdtempSync(join(tmpdir(), 'register-reopen-'))
  dbState = join(dir, 'db.json')
  const stub = join(dir, 'd1.cjs')
  writeFileSync(stub, D1_STUB)
  chmodSync(stub, 0o755)
  setRows([deliveredRow()])

  process.env.SS_OBLIGATION_JOURNAL_DIR = join(dir, 'journal')
  process.env.SS_REGISTER_D1_CMD = stub
  process.env.REOPEN_DB = dbState
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
  for (const k of [
    'SS_OBLIGATION_JOURNAL_DIR',
    'SS_REGISTER_D1_CMD',
    'REOPEN_DB',
    'REOPEN_DROP_WRITE',
  ]) {
    delete process.env[k]
  }
})

const reopenArgs = (over: Record<string, string> = {}) => {
  const a = {
    client: 'acme-fixture',
    key: 'widget-letter',
    ...WITHDRAWN,
    quote: QUOTE,
    why: WHY,
    ...over,
  }
  return ['reopen', ...Object.entries(a).flatMap(([k, v]) => [`--${k}`, v])]
}

const ALL_STATES = Object.keys(VALID_TRANSITIONS) as ObligationState[]

describe('the states a row can be reopened from', () => {
  it('is delivered alone, and the state machine allows delivered -> active', async () => {
    const { REOPENABLE_FROM } = await loadClose()
    expect(REOPENABLE_FROM).toEqual(['delivered'])
    expect(VALID_TRANSITIONS.delivered).toContain('active')
  })
})

describe('validateReopen', () => {
  const email = { ok: true, ref: WITHDRAWN_REF }

  it('accepts a captured delivered row, an email, a quote from it and a reason', async () => {
    const { validateReopen } = await loadClose()
    expect(validateReopen(deliveredRow(), email, QUOTE, WHY)).toEqual({ ok: true })
  })

  it('refuses from EVERY state other than delivered (falsifier: walks the whole machine)', async () => {
    const { validateReopen } = await loadClose()
    const others = ALL_STATES.filter((s) => s !== 'delivered')
    // The walk must cover something, or "refused from all" is vacuous.
    expect(others.length).toBe(ALL_STATES.length - 1)
    expect(others).toEqual(expect.arrayContaining(['verified', 'closed', 'active', 'open']))
    for (const state of others) {
      const r = validateReopen(deliveredRow({ state }), email, QUOTE, WHY)
      expect(r, state).toMatchObject({ ok: false, error: 'not_reopenable_from_state', state })
    }
  })

  it('refuses an imported row: its source settles it on the nightly run', async () => {
    const { validateReopen } = await loadClose()
    expect(validateReopen(deliveredRow({ origin: 'imported' }), email, QUOTE, WHY).error).toBe(
      'imported_rows_close_from_their_source'
    )
  })

  it('refuses a quote of a few words, and the email that made the promise', async () => {
    const { validateReopen } = await loadClose()
    expect(validateReopen(deliveredRow(), email, 'wrote our own', WHY).error).toBe(
      'quote_too_short'
    )
    expect(validateReopen(deliveredRow(), { ok: true, ref: PROMISE }, QUOTE, WHY).error).toBe(
      'evidence_is_the_promise'
    )
  })

  it('refuses a reopen with no reason', async () => {
    const { validateReopen } = await loadClose()
    expect(validateReopen(deliveredRow(), email, QUOTE, '   ').error).toBe('reopen_needs_a_reason')
  })
})

describe('register reopen, end to end', () => {
  it('moves delivered -> active, clears the delivery receipt, names the email and the reason', async () => {
    const { main } = await loadLib()
    const { value, out } = await silence(() => main(reopenArgs()))
    expect(value).toBe(0)
    const db = readDb()
    expect(db.rows[0].state).toBe('active')
    // The receipt is gone, so the reconciler probes `absent` (owed) rather than
    // `present` (and refusing to certify an active row every night).
    expect(db.rows[0].evidence_locator).toBeNull()
    expect(db.rows[0].evidence_last_verified_at).toBeNull()
    expect(db.rows[0].disposition).toBe(`delivery reopened: ${WHY} (${WITHDRAWN_REF})`)
    const update = db.sql.find((s) => /^UPDATE/i.test(s)) ?? ''
    expect(update).toContain("SET state = 'active'")
    expect(update).toContain("AND state = 'delivered'")
    expect(update).not.toContain("'verified'")
    expect(out).toContain('reopened acme-fixture/deliverable/widget-letter')
  })

  it('then cancels on the same email: the full path the Captain runs', async () => {
    const { main } = await loadLib()
    expect((await silence(() => main(reopenArgs()))).value).toBe(0)
    const cancel = reopenArgs().filter((_, i, a) => a[i] !== '--why' && a[i - 1] !== '--why')
    cancel[0] = 'cancel'
    const { value } = await silence(() => main(cancel))
    expect(value).toBe(0)
    expect(readDb().rows[0].state).toBe('cancelled')
  })

  it('refuses a verified row end to end and writes nothing', async () => {
    const { main } = await loadLib()
    setRows([deliveredRow({ state: 'verified' })])
    const { value, err } = await silence(() => main(reopenArgs()))
    expect(value).toBe(1)
    expect(err).toMatch(/not_reopenable_from_state/)
    expect(readDb().sql.some((s) => /^UPDATE/i.test(s))).toBe(false)
  })

  it('refuses an email with no sender and writes nothing', async () => {
    const { main } = await loadLib()
    const args = reopenArgs()
    args.splice(args.indexOf('--from'), 2)
    const { value, err } = await silence(() => main(args))
    expect(value).toBe(1)
    expect(err).toMatch(/email_needs_a_sender/)
    expect(readDb().rows[0].state).toBe('delivered')
    expect(readDb().sql.some((s) => /^UPDATE/i.test(s))).toBe(false)
  })

  it('fails when the write does not land, even though the UPDATE "succeeded"', async () => {
    const { main } = await loadLib()
    process.env.REOPEN_DROP_WRITE = '1'
    const { value, err } = await silence(() => main(reopenArgs()))
    expect(value).toBe(1)
    expect(err).toMatch(/did not land/)
    expect(readDb().rows[0].state).toBe('delivered')
  })

  it('requires --why and says so', async () => {
    const { main } = await loadLib()
    const args = reopenArgs().slice(0, -2)
    const { value, err } = await silence(() => main(args))
    expect(value).toBe(1)
    expect(err).toMatch(/--why is required/)
  })
})
