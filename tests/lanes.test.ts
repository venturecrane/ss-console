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
    job_lane: null,
    job_state: null,
    lane_key: null,
    jobs_queued: null,
    could_not: null,
    ...over,
  }
}

const replied = (rid: string, queued: string | null, over: Partial<Card> = {}) =>
  card(rid, 'replied', { jobs_queued: queued, ...over })
const ended = (rid: string, lane: string, state: string, attempt: number, at: string) =>
  card(rid, `job_done:${state}-${attempt}`, { job_lane: lane, job_state: state, event_at: at })

function row(cards: Card[], lane: string, seat: SeatInfo = SEAT) {
  const [report] = build({ cards, shortfalls: [] }, [seat], LANES, false)
  return report.lanes.find((l) => l.lane === lane)
}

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
      card(h('g'), 'lane_unproven:document-drafter.memo', { lane_key: 'document-drafter.memo' }),
      replied(h('g'), 'drafting'),
      card(h('i'), 'lane_unproven:document-drafter.memo', { lane_key: 'document-drafter.memo' }),
      replied(h('i'), ''),
      card(h('j'), 'lane_unproven:no-such-skill', { lane_key: 'no-such-skill' }),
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
