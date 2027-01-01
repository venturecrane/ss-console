/**
 * `.claude/bin/kinds`, the kinds table (scripts/kinds.ts).
 *
 * Every card row here is invented. The cases follow how a request's task
 * endings become one outcome per kind of work: one ending delivered at attempt 1 is
 * "first", anything else delivered is "after", a last ending that failed is
 * "failed", and a held ending or none yet is "open". An unreachable database
 * must exit 1 with one line, never print an empty table.
 */

import { describe, expect, it, vi } from 'vitest'
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import {
  attemptOf,
  build,
  enabledWorkKindsOf,
  KIND_LINES,
  workKindOfKey,
  workKindOfTool,
  main,
  outcomeOf,
  parseArgs,
  parseWorkKinds,
  renderTable,
  toRequests,
  type Card,
  type WorkKind,
  type SeatInfo,
} from '../scripts/kinds'

const WORK_KINDS: WorkKind[] = parseWorkKinds(`
work_kinds:
  medchron: { skill: medical-chronology-maintainer, request_card: true }
  drafting: { skill: document-drafter, request_card: true }
  litigation: { skill: litigation-status, scheduled: true, request_card: true }
  negotiation: { skill: negotiation-watch, scheduled: true }
`)

const SEAT: SeatInfo = { slug: 'test-seat', purpose: 'client', enabledWorkKinds: [] }
const h = (c: string) => c.repeat(64)

function card(rid: string, suffix: string, over: Partial<Card> = {}): Card {
  return {
    customer_slug: 'test-seat',
    card_key: `${rid}:${suffix}`,
    kind: suffix.split(':')[0],
    received_at: '2026-11-02T10:00:00.000Z',
    event_at: '2026-11-02T10:05:00.000Z',
    work_kind: null,
    task_state: null,
    task_kind: null,
    tasks_queued: null,
    could_not: null,
    ...over,
  }
}

const replied = (rid: string, queued: string | null, over: Partial<Card> = {}) =>
  card(rid, 'replied', { tasks_queued: queued, ...over })
const ended = (rid: string, workKind: string, state: string, attempt: number, at: string) =>
  card(rid, `job_done:${state}-${attempt}`, {
    work_kind: workKind,
    task_state: state,
    event_at: at,
  })

function row(cards: Card[], workKind: string, seat: SeatInfo = SEAT) {
  const [report] = build({ cards, shortfalls: [] }, [seat], WORK_KINDS, false)
  return report.workKinds.find((w) => w.workKind === workKind)
}

describe("a card stored in the Product Definition's words (0161)", () => {
  // FALSIFIER: take `task_done` or `task_for_workspace` out of scripts/request-cards.ts, or out of
  // attemptOf, and the second table differs from the first.
  const KEY = 'medical-chronology-maintainer'
  const table = (done: string, waits: string) =>
    row(
      [
        card(h('a'), `${waits}:${KEY}`, { task_kind: KEY, work_kind: 'medchron' }),
        {
          ...ended(h('a'), 'medchron', 'delivered', 1, '2026-11-02T11:00:00.000Z'),
          kind: done,
          card_key: `${h('a')}:${done}:delivered-1`,
        },
        card(h('b'), `${waits}:${KEY}`, { task_kind: KEY, work_kind: 'medchron' }),
      ],
      'medchron'
    )

  it('counts the same', () => {
    const old = table('job_done', 'lane_unproven')
    expect(old).toMatchObject({ first: 1, unproven: 2 })
    expect(table('task_done', 'task_for_workspace')).toEqual(old)
    expect(attemptOf(`${h('a')}:task_done:delivered-2`)).toBe(2)
  })

  it("a shortfall's tool names its kind of work either way", () => {
    for (const tool of [
      'drafting_job',
      'drafting_task',
      'drafting_job_status',
      'drafting_task_status',
    ])
      expect(workKindOfTool(tool, WORK_KINDS)).toBe('drafting')
    expect(workKindOfTool('drafting_tasks', WORK_KINDS)).toBeNull()
  })
})

describe('a request handed to the workspace (0155)', () => {
  it('a handed request with no ending yet is open, and its workspace ending is counted', () => {
    // FALSIFIER: drop 'handed' from REQUEST_KINDS and the request is not counted at all;
    // drop 'handed_done' from ENDING_KINDS and the delivered request reads open.
    const handed = card(h('k'), 'handed', { work_kind: 'drafting' })
    expect(row([handed], 'drafting')).toMatchObject({ tasks: 1, open: 1 })
    const done = card(h('k'), 'handed_done', {
      work_kind: 'drafting',
      task_state: 'delivered',
      event_at: '2026-11-02T12:00:00Z',
    })
    expect(row([handed, done], 'drafting')).toMatchObject({ tasks: 1, first: 1, open: 0 })
  })

  it('a handed plain question names no kind of work and counts in none', () => {
    const handed = card(h('m'), 'handed')
    const done = card(h('m'), 'handed_done')
    const workKind = row([handed, done], 'drafting')
    expect(workKind?.tasks ?? 0).toBe(0)
  })
})

describe('one request, one kind of work', () => {
  it('one delivered ending at attempt 1 is delivered first time', () => {
    const r = row(
      [replied(h('a'), 'drafting'), ended(h('a'), 'drafting', 'delivered', 1, 'T1')],
      'drafting'
    )
    expect(r).toMatchObject({ tasks: 1, first: 1, after: 0, failed: 0, open: 0 })
  })

  it('delivered after a failed attempt is delivered after a step-in', () => {
    const r = row(
      [
        replied(h('b'), 'drafting'),
        ended(h('b'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z'),
        ended(h('b'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z'),
      ],
      'drafting'
    )
    expect(r).toMatchObject({ tasks: 1, first: 0, after: 1 })
  })

  it('a last ending that failed is failed', () => {
    const r = row(
      [replied(h('c'), 'medchron'), ended(h('c'), 'medchron', 'failed', 1, 'T1')],
      'medchron'
    )
    expect(r).toMatchObject({ tasks: 1, failed: 1 })
  })

  it('a queued task with no ending yet is open', () => {
    expect(row([replied(h('d'), 'medchron')], 'medchron')).toMatchObject({ tasks: 1, open: 1 })
    expect(outcomeOf([])).toBe('open')
  })

  it('LIMIT: two tasks of one kind from one request collapse into one card and count as one task', () => {
    // Both tasks ended delivered at attempt 1: the same card_key, so D1 holds one row.
    const one = ended(h('e'), 'drafting', 'delivered', 1, 'T1')
    const cards = [replied(h('e'), 'drafting,drafting'), one]
    expect(row(cards, 'drafting')).toMatchObject({ tasks: 1, first: 1 })
  })

  it('a key from before job_done_key reads as attempt 1', () => {
    expect(attemptOf(`${h('f')}:job_done`)).toBe(1)
    expect(attemptOf(`${h('f')}:job_done:delivered-3`)).toBe(3)
  })
})

describe('new kinds of ask', () => {
  it('counts an unproven kind and whether the request later got a task of its kind', () => {
    const cards = [
      card(h('g'), 'lane_unproven:document-drafter.memo', { task_kind: 'document-drafter.memo' }),
      replied(h('g'), 'drafting'),
      card(h('i'), 'lane_unproven:document-drafter.memo', { task_kind: 'document-drafter.memo' }),
      replied(h('i'), ''),
      card(h('j'), 'lane_unproven:no-such-skill', { task_kind: 'no-such-skill' }),
    ]
    expect(row(cards, 'drafting')).toMatchObject({ unproven: 2, unprovenGotTask: 1, tasks: 1 })
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    expect(report.unprovenNoWorkKind).toBe(1)
    expect(workKindOfKey('litigation-status.deadlines', WORK_KINDS)).toBe('litigation')
  })
})

describe('seat lines', () => {
  it('counts answered with no task and replies that said it could not', () => {
    const cards = [replied(h('k'), ''), replied(h('l'), '', { could_not: 'cannot_find' })]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    expect(report).toMatchObject({ requests: 2, answeredNoTask: 2, couldNot: 1 })
  })

  it('a task ending alone (no request card) is not a request', () => {
    expect(toRequests([ended(h('m'), 'drafting', 'delivered', 1, 'T1')])).toEqual([])
  })

  it('default view shows client seats; --all shows every seat', () => {
    const twin: SeatInfo = { slug: 'twin-seat', purpose: 'release-twin', enabledWorkKinds: [] }
    expect(build({ cards: [], shortfalls: [] }, [SEAT, twin], WORK_KINDS, false)).toHaveLength(1)
    expect(build({ cards: [], shortfalls: [] }, [SEAT, twin], WORK_KINDS, true)).toHaveLength(2)
  })

  it('reads enabled kinds of work from skill name lines', () => {
    const yaml = '    skills:\n      - name: document-drafter # on\n      - name: other-skill\n'
    expect(enabledWorkKindsOf(yaml, WORK_KINDS)).toEqual(['drafting'])
  })
})

describe('scheduled kinds of work and failure codes', () => {
  const seat: SeatInfo = { ...SEAT, enabledWorkKinds: ['litigation', 'negotiation'] }

  it('a scheduled kind with no requests says not visible instead of 0', () => {
    const [report] = build({ cards: [], shortfalls: [] }, [seat], WORK_KINDS, false)
    const text = renderTable([report], 'then')
    expect(text).toMatch(/litigation\*\s+not visible: scheduled runs post no card/)
    expect(text).toMatch(/negotiation\s+not visible: scheduled runs post no card/)
    expect(text).toContain('Delivered first time is an upper bound')
    expect(text).toContain('Who stepped in (the workspace, or a person by hand) is not recorded')
  })

  it('names the most common failure code of a kind of work', () => {
    const shortfalls = [
      { customer_slug: 'test-seat', tool: 'drafting_job', code: 'proof:x', n: 3 },
      { customer_slug: 'test-seat', tool: 'drafting_job_status', code: 'y_failed', n: 5 },
      { customer_slug: 'test-seat', tool: 'reply_relay', code: 'z', n: 9 },
    ]
    const cards = [replied(h('n'), 'drafting')]
    const [report] = build({ cards, shortfalls }, [SEAT], WORK_KINDS, false)
    expect(report.workKinds[0].topFailure).toEqual({ code: 'y_failed', n: 5 })
    expect(workKindOfTool('reply_relay', WORK_KINDS)).toBeNull()
  })

  it('keeps every line within 100 characters', () => {
    const cards = [replied(h('o'), 'drafting')]
    const [report] = build({ cards, shortfalls: [] }, [seat], WORK_KINDS, false)
    for (const line of renderTable([report], 'then').split('\n')) {
      expect(line.length).toBeLessThanOrEqual(100)
    }
  })
})

// A request ending in a kind of work, carrying the request kind its seat named (2026-12-01).
const endedAs = (
  rid: string,
  workKind: string,
  state: string,
  attempt: number,
  at: string,
  kind: string | null
) => ({
  ...ended(rid, workKind, state, attempt, at),
  task_kind: kind,
})

function noKindCards(): Card[] {
  return [
    replied(h('a'), 'drafting'),
    ended(h('a'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z'),
    replied(h('b'), 'drafting'),
    ended(h('b'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z'),
    ended(h('b'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z'),
    replied(h('c'), 'medchron'),
    ended(h('c'), 'medchron', 'delivered', 1, '2026-11-02T11:00:00Z'),
    replied(h('d'), 'medchron'),
    card(h('g'), 'lane_unproven:document-drafter.memo', { task_kind: 'document-drafter.memo' }),
    replied(h('g'), 'drafting'),
    replied(h('k'), '', { could_not: 'cannot_find' }),
  ]
}

// renderTable's output for noKindCards, captured BEFORE request
// kinds existed (main at 101b05f33), its words since moved to the Product
// Definition's. No ending carries a request kind, so the table must be
// byte-for-byte this.
const BEFORE_KINDS =
  "Kinds of work since then: requests per seat, and how each ended.\n\ntest-seat (client): 6 requests, 1 answered with no task, 1 said it could not\n  kind of work tasks  first  after  failed  open  new kind     top failure\n  medchron         2      1      0       0     1  -            -\n  drafting         3      1      1       0     1  1 (1 task)   y_failed x2\n  litigation*   not visible: scheduled runs post no card\n\nfirst: one ending, delivered at attempt 1. after: delivered after a step-in or retry.\nopen: held, or no ending carded yet. new kind: asks of an unproven kind (later got a task).\n* also runs on a schedule; scheduled runs post no card and are not counted.\nDelivered first time is an upper bound: a hand fix during a run is not recorded.\nWho stepped in (the workspace, or a person by hand) is not recorded outside chronology.\nTwo tasks of one kind from one request share a card key and count as one task.\nA request handed to the firm's workspace (chronology, demand, drafting) posts no task ending here:\nit shows as answered with no task. Its ending is on its handed row on the seat."

describe('request kinds on task endings (2026-12-01)', () => {
  const seat: SeatInfo = { ...SEAT, enabledWorkKinds: ['litigation'] }
  const shortfalls = [
    { customer_slug: 'test-seat', tool: 'drafting_job_status', code: 'y_failed', n: 2 },
  ]
  const DISC = 'document-drafter.discovery_response'
  const REVISE = 'document-drafter.revise_mediation_brief'

  it('with no kind on any ending, the table is byte-identical to before', () => {
    const reports = build({ cards: noKindCards(), shortfalls }, [seat], WORK_KINDS, false)
    expect(renderTable(reports, 'then')).toBe(BEFORE_KINDS)
    expect(reports[0].workKinds.every((w) => w.kinds.length === 0)).toBe(true)
  })

  it('counts each request kind under its kind of work, with first judged per request', () => {
    const cards = [
      // (1) discovery responses delivered first time
      replied(h('a'), 'drafting'),
      endedAs(h('a'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z', DISC),
      // (2) a revision that failed, then delivered at attempt 2
      replied(h('b'), 'drafting'),
      endedAs(h('b'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', REVISE),
      endedAs(h('b'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z', REVISE),
      // (3) a chronology with no kind: the medchron line as today, no request-kind lines
      replied(h('c'), 'medchron'),
      ended(h('c'), 'medchron', 'delivered', 1, '2026-11-02T11:00:00Z'),
      // (4) an older seat's ending with no kind, in a kind of work that has request kinds
      replied(h('d'), 'drafting'),
      ended(h('d'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z'),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    const drafting = report.workKinds.find((w) => w.workKind === 'drafting')
    expect(drafting).toMatchObject({ tasks: 3, first: 2, after: 1 })
    expect(drafting?.kinds).toEqual([
      { kind: DISC, tasks: 1, first: 1, after: 0, failed: 0, open: 0, proof: 0 },
      { kind: REVISE, tasks: 1, first: 0, after: 1, failed: 0, open: 0, proof: 0 },
      { kind: null, tasks: 1, first: 1, after: 0, failed: 0, open: 0, proof: 0 },
    ])
    expect(report.workKinds.find((w) => w.workKind === 'medchron')?.kinds).toEqual([])
    const text = renderTable([report], 'then')
    expect(text).toMatch(/\n {4}document-drafter\.discovery_response\s+1\s+1\s+0\s+0\s+0\n/)
    expect(text).toMatch(/\n {4}document-drafter\.revise_mediation_brief\s+1\s+0\s+1\s+0\s+0\n/)
    expect(text).toMatch(/\n {4}kind not recorded\s+1\s+1\s+0\s+0\s+0\n/)
    expect(text).toContain('Indented: the request kind on its latest ending')
    for (const line of text.split('\n')) expect(line.length).toBeLessThanOrEqual(100)
  })

  it('a retry under the same kind is after, never first, even when each ending is its own task', () => {
    // FALSIFIER: count first per ending or per kind line and the attempt-2
    // delivery reads as a first-time delivery.
    const cards = [
      replied(h('e'), 'drafting'),
      endedAs(h('e'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', REVISE),
      endedAs(h('e'), 'drafting', 'delivered', 1, '2026-11-02T12:00:00Z', REVISE),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    expect(report.workKinds[0].kinds).toEqual([
      { kind: REVISE, tasks: 1, first: 0, after: 1, failed: 0, open: 0, proof: 0 },
    ])
  })

  it('counts a request under the kind of its latest ending only', () => {
    const cards = [
      replied(h('f'), 'drafting'),
      endedAs(h('f'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', DISC),
      endedAs(h('f'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z', REVISE),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    expect(report.workKinds[0].kinds.map((k) => [k.kind, k.tasks])).toEqual([[REVISE, 1]])
  })

  it('marks proof when the same request also raised a new-kind card for the key', () => {
    const memo = 'document-drafter.memo'
    const cards = [
      card(h('p'), `lane_unproven:${memo}`, { task_kind: memo }),
      replied(h('p'), 'drafting'),
      endedAs(h('p'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z', memo),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    expect(report.workKinds[0]).toMatchObject({ unproven: 1, unprovenGotTask: 1 })
    expect(report.workKinds[0].kinds[0]).toMatchObject({ kind: memo, proof: 1 })
    expect(renderTable([report], 'then')).toMatch(/document-drafter\.memo .* {2}proof 1\n/)
  })

  it(`shows at most ${KIND_LINES} request kinds per kind of work, then how many more`, () => {
    const cards: Card[] = []
    for (let i = 0; i < KIND_LINES + 3; i++) {
      const rid = i.toString(16).padStart(64, '0')
      cards.push(
        replied(rid, 'drafting'),
        endedAs(rid, 'drafting', 'delivered', 1, 'T1', `document-drafter.kind_${i}`)
      )
    }
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    const text = renderTable([report], 'then')
    expect(text.match(/\n {4}document-drafter\.kind_/g)).toHaveLength(KIND_LINES)
    expect(text).toContain('\n    3 more kinds (3 tasks)\n')
    for (const line of text.split('\n')) expect(line.length).toBeLessThanOrEqual(100)
  })

  it('a kind as long as the column allows still fits a phone', () => {
    const long = `${'a'.repeat(64)}.${'b'.repeat(40)}`
    const cards = [replied(h('q'), 'drafting'), endedAs(h('q'), 'drafting', 'held', 1, 'T1', long)]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], WORK_KINDS, false)
    for (const line of renderTable([report], 'then').split('\n')) {
      expect(line.length).toBeLessThanOrEqual(100)
    }
  })
})

describe('arguments and failure', () => {
  it('reads since, all and json, and refuses the rest', () => {
    expect(parseArgs(['--since', '7d', '--all', '--json'])).toEqual({
      sinceMs: 7 * 86_400_000,
      all: true,
      json: true,
    })
    expect(parseArgs(['--since', 'forever'])).toHaveProperty('error')
    expect(parseArgs(['--client'])).toHaveProperty('error')
  })

  it('an unreachable database prints one line and exits 1', async () => {
    const err = vi.spyOn(console, 'error').mockImplementation(() => {})
    const log = vi.spyOn(console, 'log').mockImplementation(() => {})
    const code = await main([], Date.now(), {
      root: resolve('.'),
      read: () => Promise.reject(new Error('fetch failed\nstack')),
    })
    expect(code).toBe(1)
    expect(err).toHaveBeenCalledWith('kinds: unreachable: fetch failed')
    expect(log).not.toHaveBeenCalled()
    err.mockRestore()
    log.mockRestore()
  })

  it('the wrapper exits 1 when wrangler cannot run', { timeout: 30_000 }, () => {
    let out = ''
    let status = 0
    try {
      execFileSync(resolve('.claude/bin/kinds'), [], {
        encoding: 'utf8',
        env: { ...process.env, SS_REQUESTS_D1_CMD: '/nonexistent/d1-stub' },
        stdio: ['ignore', 'pipe', 'pipe'],
      })
    } catch (e) {
      const x = e as { status?: number; stderr?: string }
      status = x.status ?? -1
      out = x.stderr ?? ''
    }
    expect(status).toBe(1)
    expect(out).toMatch(/^kinds: unreachable: /)
  })
})
