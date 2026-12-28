/**
 * `.claude/bin/lanes`, the lane table (scripts/lanes.ts).
 *
 * Every card row here is invented. The cases follow how a request's job
 * endings become one outcome per lane: one ending delivered at attempt 1 is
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
  enabledLanesOf,
  KIND_LINES,
  laneOfKey,
  laneOfTool,
  main,
  outcomeOf,
  parseArgs,
  parseLanes,
  renderTable,
  toRequests,
  type Card,
  type Lane,
  type SeatInfo,
} from '../scripts/lanes'

const LANES: Lane[] = parseLanes(`
lanes:
  medchron: { skill: medical-chronology-maintainer, request_card: true }
  drafting: { skill: document-drafter, request_card: true }
  litigation: { skill: litigation-status, scheduled: true, request_card: true }
  negotiation: { skill: negotiation-watch, scheduled: true }
`)

const SEAT: SeatInfo = { slug: 'test-seat', purpose: 'client', enabledLanes: [] }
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
const ended = (rid: string, lane: string, state: string, attempt: number, at: string) =>
  card(rid, `job_done:${state}-${attempt}`, { work_kind: lane, task_state: state, event_at: at })

function row(cards: Card[], lane: string, seat: SeatInfo = SEAT) {
  const [report] = build({ cards, shortfalls: [] }, [seat], LANES, false)
  return report.lanes.find((l) => l.lane === lane)
}

describe('a request handed to the workspace (0155)', () => {
  it('a handed job request with no ending yet is open, and its workspace ending is counted', () => {
    // FALSIFIER: drop 'handed' from REQUEST_KINDS and the request is not counted at all;
    // drop 'handed_done' from ENDING_KINDS and the delivered request reads open.
    const handed = card(h('k'), 'handed', { work_kind: 'drafting' })
    expect(row([handed], 'drafting')).toMatchObject({ jobs: 1, open: 1 })
    const done = card(h('k'), 'handed_done', {
      work_kind: 'drafting',
      task_state: 'delivered',
      event_at: '2026-11-02T12:00:00Z',
    })
    expect(row([handed, done], 'drafting')).toMatchObject({ jobs: 1, first: 1, open: 0 })
  })

  it('a handed plain question names no lane and counts in none', () => {
    const handed = card(h('m'), 'handed')
    const done = card(h('m'), 'handed_done')
    const lane = row([handed, done], 'drafting')
    expect(lane?.jobs ?? 0).toBe(0)
  })
})

describe('one request, one lane', () => {
  it('one delivered ending at attempt 1 is delivered first time', () => {
    const r = row(
      [replied(h('a'), 'drafting'), ended(h('a'), 'drafting', 'delivered', 1, 'T1')],
      'drafting'
    )
    expect(r).toMatchObject({ jobs: 1, first: 1, after: 0, failed: 0, open: 0 })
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
    expect(r).toMatchObject({ jobs: 1, first: 0, after: 1 })
  })

  it('a last ending that failed is failed', () => {
    const r = row(
      [replied(h('c'), 'medchron'), ended(h('c'), 'medchron', 'failed', 1, 'T1')],
      'medchron'
    )
    expect(r).toMatchObject({ jobs: 1, failed: 1 })
  })

  it('a queued job with no ending yet is open', () => {
    expect(row([replied(h('d'), 'medchron')], 'medchron')).toMatchObject({ jobs: 1, open: 1 })
    expect(outcomeOf([])).toBe('open')
  })

  it('LIMIT: two jobs of one lane from one request collapse into one card and count as one job', () => {
    // Both jobs ended delivered at attempt 1: the same card_key, so D1 holds one row.
    const one = ended(h('e'), 'drafting', 'delivered', 1, 'T1')
    const cards = [replied(h('e'), 'drafting,drafting'), one]
    expect(row(cards, 'drafting')).toMatchObject({ jobs: 1, first: 1 })
  })

  it('a key from before job_done_key reads as attempt 1', () => {
    expect(attemptOf(`${h('f')}:job_done`)).toBe(1)
    expect(attemptOf(`${h('f')}:job_done:delivered-3`)).toBe(3)
  })
})

describe('new kinds of ask', () => {
  it('counts an unproven kind and whether the request later got a job in its lane', () => {
    const cards = [
      card(h('g'), 'lane_unproven:document-drafter.memo', { task_kind: 'document-drafter.memo' }),
      replied(h('g'), 'drafting'),
      card(h('i'), 'lane_unproven:document-drafter.memo', { task_kind: 'document-drafter.memo' }),
      replied(h('i'), ''),
      card(h('j'), 'lane_unproven:no-such-skill', { task_kind: 'no-such-skill' }),
    ]
    expect(row(cards, 'drafting')).toMatchObject({ unproven: 2, unprovenGotJob: 1, jobs: 1 })
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    expect(report.unprovenNoLane).toBe(1)
    expect(laneOfKey('litigation-status.deadlines', LANES)).toBe('litigation')
  })
})

describe('seat lines', () => {
  it('counts answered with no job and replies that said it could not', () => {
    const cards = [replied(h('k'), ''), replied(h('l'), '', { could_not: 'cannot_find' })]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    expect(report).toMatchObject({ requests: 2, answeredNoJob: 2, couldNot: 1 })
  })

  it('a job ending alone (no request card) is not a request', () => {
    expect(toRequests([ended(h('m'), 'drafting', 'delivered', 1, 'T1')])).toEqual([])
  })

  it('default view shows client seats; --all shows every seat', () => {
    const twin: SeatInfo = { slug: 'twin-seat', purpose: 'release-twin', enabledLanes: [] }
    expect(build({ cards: [], shortfalls: [] }, [SEAT, twin], LANES, false)).toHaveLength(1)
    expect(build({ cards: [], shortfalls: [] }, [SEAT, twin], LANES, true)).toHaveLength(2)
  })

  it('reads enabled lanes from skill name lines', () => {
    const yaml = '    skills:\n      - name: document-drafter # on\n      - name: other-skill\n'
    expect(enabledLanesOf(yaml, LANES)).toEqual(['drafting'])
  })
})

describe('scheduled lanes and failure codes', () => {
  const seat: SeatInfo = { ...SEAT, enabledLanes: ['litigation', 'negotiation'] }

  it('a scheduled lane with no requests says not visible instead of 0', () => {
    const [report] = build({ cards: [], shortfalls: [] }, [seat], LANES, false)
    const text = renderTable([report], 'then')
    expect(text).toMatch(/litigation\*\s+not visible: scheduled runs post no card/)
    expect(text).toMatch(/negotiation\s+not visible: scheduled runs post no card/)
    expect(text).toContain('Delivered first time is an upper bound')
    expect(text).toContain('Who stepped in (finisher, workspace or a person) is not recorded')
  })

  it('names the most common failure code of the lane tools', () => {
    const shortfalls = [
      { customer_slug: 'test-seat', tool: 'drafting_job', code: 'proof:x', n: 3 },
      { customer_slug: 'test-seat', tool: 'drafting_job_status', code: 'y_failed', n: 5 },
      { customer_slug: 'test-seat', tool: 'reply_relay', code: 'z', n: 9 },
    ]
    const cards = [replied(h('n'), 'drafting')]
    const [report] = build({ cards, shortfalls }, [SEAT], LANES, false)
    expect(report.lanes[0].topFailure).toEqual({ code: 'y_failed', n: 5 })
    expect(laneOfTool('reply_relay', LANES)).toBeNull()
  })

  it('keeps every line within 100 characters', () => {
    const cards = [replied(h('o'), 'drafting')]
    const [report] = build({ cards, shortfalls: [] }, [seat], LANES, false)
    for (const line of renderTable([report], 'then').split('\n')) {
      expect(line.length).toBeLessThanOrEqual(100)
    }
  })
})

// A request ending in a lane, carrying the request kind its seat named (2026-12-01).
const endedAs = (
  rid: string,
  lane: string,
  state: string,
  attempt: number,
  at: string,
  kind: string | null
) => ({
  ...ended(rid, lane, state, attempt, at),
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

// renderTable's output for noKindCards, captured from scripts/lanes.ts BEFORE
// request kinds existed (main at 101b05f33). No ending carries a kind, so the
// table must be byte-for-byte what it was.
const BEFORE_KINDS =
  "Lanes since then: requests per seat and job lane, and how each ended.\n\ntest-seat (client): 6 requests, 1 answered with no job, 1 said it could not\n  lane          jobs  first  after  failed  open  new kind     top failure\n  medchron         2      1      0       0     1  -            -\n  drafting         3      1      1       0     1  1 (1 job)    y_failed x2\n  litigation*   not visible: scheduled runs post no card\n\nfirst: one ending, delivered at attempt 1. after: delivered after a step-in or retry.\nopen: held, or no ending carded yet. new kind: asks of an unproven kind (later got a job).\n* also runs on a schedule; scheduled runs post no card and are not counted.\nDelivered first time is an upper bound: a hand fix during a run is not recorded.\nWho stepped in (finisher, workspace or a person) is not recorded outside chronology.\nTwo jobs of one lane from one request share a card key and count as one job.\nA request handed to the firm's workspace (chronology, demand, drafting) posts no job ending here:\nit shows as answered with no job. Its ending is its hand-over row on the seat."

describe('request kinds on job endings (2026-12-01)', () => {
  const seat: SeatInfo = { ...SEAT, enabledLanes: ['litigation'] }
  const shortfalls = [
    { customer_slug: 'test-seat', tool: 'drafting_job_status', code: 'y_failed', n: 2 },
  ]
  const DISC = 'document-drafter.discovery_response'
  const REVISE = 'document-drafter.revise_mediation_brief'

  it('with no kind on any ending, the table is byte-identical to before', () => {
    const reports = build({ cards: noKindCards(), shortfalls }, [seat], LANES, false)
    expect(renderTable(reports, 'then')).toBe(BEFORE_KINDS)
    expect(reports[0].lanes.every((l) => l.kinds.length === 0)).toBe(true)
  })

  it('counts each kind under its lane, with first judged per request', () => {
    const cards = [
      // (1) discovery responses delivered first time
      replied(h('a'), 'drafting'),
      endedAs(h('a'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z', DISC),
      // (2) a revision that failed, then delivered at attempt 2
      replied(h('b'), 'drafting'),
      endedAs(h('b'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', REVISE),
      endedAs(h('b'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z', REVISE),
      // (3) a chronology with no kind: the medchron line as today, no kind lines
      replied(h('c'), 'medchron'),
      ended(h('c'), 'medchron', 'delivered', 1, '2026-11-02T11:00:00Z'),
      // (4) an older seat's ending with no kind, in a lane that has kinds
      replied(h('d'), 'drafting'),
      ended(h('d'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z'),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    const drafting = report.lanes.find((l) => l.lane === 'drafting')
    expect(drafting).toMatchObject({ jobs: 3, first: 2, after: 1 })
    expect(drafting?.kinds).toEqual([
      { kind: DISC, jobs: 1, first: 1, after: 0, failed: 0, open: 0, proof: 0 },
      { kind: REVISE, jobs: 1, first: 0, after: 1, failed: 0, open: 0, proof: 0 },
      { kind: null, jobs: 1, first: 1, after: 0, failed: 0, open: 0, proof: 0 },
    ])
    expect(report.lanes.find((l) => l.lane === 'medchron')?.kinds).toEqual([])
    const text = renderTable([report], 'then')
    expect(text).toMatch(/\n {4}document-drafter\.discovery_response\s+1\s+1\s+0\s+0\s+0\n/)
    expect(text).toMatch(/\n {4}document-drafter\.revise_mediation_brief\s+1\s+0\s+1\s+0\s+0\n/)
    expect(text).toMatch(/\n {4}kind not recorded\s+1\s+1\s+0\s+0\s+0\n/)
    expect(text).toContain('Indented: the request kind on its latest ending')
    for (const line of text.split('\n')) expect(line.length).toBeLessThanOrEqual(100)
  })

  it('a retry under the same kind is after, never first, even when each ending is its own job', () => {
    // FALSIFIER: count first per ending or per kind line and the attempt-2
    // delivery reads as a first-time delivery.
    const cards = [
      replied(h('e'), 'drafting'),
      endedAs(h('e'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', REVISE),
      endedAs(h('e'), 'drafting', 'delivered', 1, '2026-11-02T12:00:00Z', REVISE),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    expect(report.lanes[0].kinds).toEqual([
      { kind: REVISE, jobs: 1, first: 0, after: 1, failed: 0, open: 0, proof: 0 },
    ])
  })

  it('counts a request under the kind of its latest ending only', () => {
    const cards = [
      replied(h('f'), 'drafting'),
      endedAs(h('f'), 'drafting', 'failed', 1, '2026-11-02T11:00:00Z', DISC),
      endedAs(h('f'), 'drafting', 'delivered', 2, '2026-11-02T12:00:00Z', REVISE),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    expect(report.lanes[0].kinds.map((k) => [k.kind, k.jobs])).toEqual([[REVISE, 1]])
  })

  it('marks proof when the same request also raised a new-kind card for the key', () => {
    const memo = 'document-drafter.memo'
    const cards = [
      card(h('p'), `lane_unproven:${memo}`, { task_kind: memo }),
      replied(h('p'), 'drafting'),
      endedAs(h('p'), 'drafting', 'delivered', 1, '2026-11-02T11:00:00Z', memo),
    ]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    expect(report.lanes[0]).toMatchObject({ unproven: 1, unprovenGotJob: 1 })
    expect(report.lanes[0].kinds[0]).toMatchObject({ kind: memo, proof: 1 })
    expect(renderTable([report], 'then')).toMatch(/document-drafter\.memo .* {2}proof 1\n/)
  })

  it(`shows at most ${KIND_LINES} kinds per lane, then how many more`, () => {
    const cards: Card[] = []
    for (let i = 0; i < KIND_LINES + 3; i++) {
      const rid = i.toString(16).padStart(64, '0')
      cards.push(
        replied(rid, 'drafting'),
        endedAs(rid, 'drafting', 'delivered', 1, 'T1', `document-drafter.kind_${i}`)
      )
    }
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
    const text = renderTable([report], 'then')
    expect(text.match(/\n {4}document-drafter\.kind_/g)).toHaveLength(KIND_LINES)
    expect(text).toContain('\n    3 more kinds (3 jobs)\n')
    for (const line of text.split('\n')) expect(line.length).toBeLessThanOrEqual(100)
  })

  it('a kind as long as the column allows still fits a phone', () => {
    const long = `${'a'.repeat(64)}.${'b'.repeat(40)}`
    const cards = [replied(h('q'), 'drafting'), endedAs(h('q'), 'drafting', 'held', 1, 'T1', long)]
    const [report] = build({ cards, shortfalls: [] }, [SEAT], LANES, false)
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
    expect(err).toHaveBeenCalledWith('lanes: unreachable: fetch failed')
    expect(log).not.toHaveBeenCalled()
    err.mockRestore()
    log.mockRestore()
  })

  it('the wrapper exits 1 when wrangler cannot run', { timeout: 30_000 }, () => {
    let out = ''
    let status = 0
    try {
      execFileSync(resolve('.claude/bin/lanes'), [], {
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
    expect(out).toMatch(/^lanes: unreachable: /)
  })
})
