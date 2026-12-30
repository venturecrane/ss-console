/**
 * The Coordinator's claims on a client ops workspace, and the tick that hands
 * them out (docs/runbooks/operator/finisher.md). The scripts keep the drafting
 * finisher's names; the finisher itself (finisher-seat, finisher-session,
 * ops-finisher-run, its pending/settle claims and its candidates branch) was
 * removed 2026-12-12, and its tests went with it. These run the real scripts
 * against temporary homes, with `fly`, `ss-env` and the seat replaced by shims,
 * and invented values only:
 *
 *  - finisher/candidates.py reads only workspaces with `workrunner.enabled_kinds`,
 *    and an unreadable seat is a line (its work-runner branches are tested in
 *    operator/ops-machine/finisher/tests/);
 *  - bin/ops-finisher-claim claims once (O_EXCL), expires, caps at two
 *    attempts, honours the disk floor, starts the Document Deliverables System, keeps the
 *    one-at-a-time groups, and reports held claims once;
 *  - bin/finisher-walls prints a PASS or FAIL line per wall and fails off the
 *    finisher user;
 *  - bin/ops-finisher-tick wakes a stopped workspace, hands each candidate to
 *    the claim as a work-runner start, and mails a held claim once through
 *    ops-triage's sender.
 */
import { type ChildProcess, execFileSync, spawn, spawnSync } from 'node:child_process'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const OPS = join(REPO_ROOT, 'operator', 'ops-machine')
const BIN = join(OPS, 'bin')
const CANDIDATES = join(OPS, 'finisher', 'candidates.py')
const CLAIM = join(BIN, 'ops-finisher-claim')
const WALLS = join(BIN, 'finisher-walls')

const dirs: string[] = []
const holders: ChildProcess[] = []
afterEach(() => {
  while (holders.length) holders.pop()!.kill('SIGKILL')
  for (const d of dirs)
    for (const pid of existsSync(join(d, 'bg-pids'))
      ? readFileSync(join(d, 'bg-pids'), 'utf8').trim().split('\n')
      : [])
      try {
        process.kill(Number(pid), 'SIGKILL')
      } catch {
        // already gone
      }
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})
const tmp = (p: string) => {
  const d = mkdtempSync(join(tmpdir(), p))
  dirs.push(d)
  return d
}

const TASK_A = '01M9AAAAAAAAAAAAAAAAAAAAAA'
const TASK_B = '01M9BBBBBBBBBBBBBBBBBBBBBB'
const TASK_C = '01M9CCCCCCCCCCCCCCCCCCCCCC'
const NOW = '2031-03-04T12:00:00Z'

const workspaces = (kinds: string[]) => ({
  workspaces: {
    'acme-law': {
      app: 'ops-acme-law',
      seat_app: 'hermes-acme-law',
      region: 'sjc',
      volume_gb: 10,
      vm_size: 'shared-cpu-1x',
      memory_mb: 1024,
      workrunner: { enabled_kinds: kinds },
    },
  },
})

const row = (ts: string, state: string, md: Record<string, unknown>) => ({
  ts,
  action_type: `DRAFTING_JOB_${state}`,
  metadata: JSON.stringify(md),
})

/** A ledger: A a memo still waiting on the seat, B a memo the seat failed. */
const ROWS = [
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: TASK_A,
    document_class: 'memo',
    mode: 'draft',
  }),
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: TASK_B,
    document_class: 'memo',
    mode: 'draft',
  }),
  row('2031-03-04T09:40:00Z', 'FAILED', { job_id: TASK_B, reason: 'unexpected' }),
]

/** candidates.py on one workspace; `rows` null leaves the seat unreadable (no rows file). */
function candidates(kinds: string[], rows: unknown[] | null = ROWS): string {
  const d = tmp('fin-cand-')
  writeFileSync(join(d, 'ws.json'), JSON.stringify(workspaces(kinds)))
  mkdirSync(join(d, 'rows'))
  if (rows) writeFileSync(join(d, 'rows', 'acme-law.json'), JSON.stringify(rows))
  return execFileSync(
    'python3',
    [CANDIDATES, '--workspaces', join(d, 'ws.json'), '--rows-dir', join(d, 'rows'), '--now', NOW],
    { encoding: 'utf8' }
  )
}

describe('finisher candidates', () => {
  it("a task still waiting on the seat, of a kind in workrunner.enabled_kinds, is the Coordinator's", () => {
    expect(candidates(['memo']).trim().split('\n')).toEqual([
      `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued`,
    ])
    expect(candidates(['discovery_response'])).toBe('')
  })

  it('no kind switched on: nothing, and the seat is not read', () => {
    // No rows file: a seat that was read would print UNREAD.
    expect(candidates([], null)).toBe('')
  })

  it('an unreadable seat is a line, never silence', () => {
    expect(candidates(['memo'], null)).toMatch(/^UNREAD\tacme-law\t/)
  })
})

interface ClaimEnv {
  now?: number
  free?: number
}

function claimHome(): string {
  const home = tmp('fin-claim-')
  // The launch seam records what would have started: task, attempt and mode.
  writeFileSync(join(home, 'launch'), '#!/bin/bash\necho "$1 $2 $3" >> "$HOME/launched"\n')
  chmodSync(join(home, 'launch'), 0o755)
  return home
}

function claim(home: string, args: string[], e: ClaimEnv = {}) {
  const r = spawnSync('bash', [CLAIM, ...args], {
    encoding: 'utf8',
    env: {
      PATH: process.env.PATH ?? '/usr/bin:/bin',
      HOME: home,
      OPS_FINISHER_NOW: String(e.now ?? 1_000_000),
      OPS_FINISHER_FREE_MB: String(e.free ?? 50_000),
      OPS_FINISHER_LAUNCH: join(home, 'launch'),
    },
  })
  return { out: r.stdout.trim(), err: r.stderr.trim(), status: r.status }
}

/** Wait for <cond>, however slow the machine; fails after 45 seconds. */
async function until(cond: () => boolean): Promise<void> {
  const end = Date.now() + 45_000
  while (!cond()) {
    if (Date.now() > end) throw new Error(`never true: ${cond}`)
    await new Promise((resolve) => setTimeout(resolve, 25))
  }
}

const launched = (home: string) =>
  existsSync(join(home, 'launched'))
    ? readFileSync(join(home, 'launched'), 'utf8').trim().split('\n')
    : []

/** The Coordinator's wall clock (OPS_WORKRUNNER_WALL_SECONDS, default 25200; the
 * finisher's 2700 s wall went with the finisher) plus the grace: a seat call still
 * running at the wall (900 s), the kill-after (30 s), a filing still asking the
 * seat (1200 s) and a minute more. */
const WALL = 25200
const EXPIRY = WALL + 900 + 30 + 1200 + 60

describe('ops-finisher-claim', () => {
  it('a claim is never expired while its attempt can still be alive', () => {
    // MUTATION: GRACE=900 (the old value) and the claim is taken again mid-filing.
    const h = claimHome()
    claim(h, ['start', TASK_A, 'memo'])
    const longest = 1_000_000 + 900 + WALL + 30 + 1200 // seat call + wall + kill-after + filing tail
    expect(claim(h, ['start', TASK_A, 'memo'], { now: longest }).out).toBe(
      `BUSY ${TASK_A} attempt 1`
    )
    expect(claim(h, ['start', TASK_A, 'memo'], { now: 1_000_000 + EXPIRY + 1 }).out).toBe(
      `STARTED ${TASK_A} attempt 2`
    )
  })

  it('claims and starts once; a second start while it runs is refused', () => {
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'memo']).out).toBe(`STARTED ${TASK_A} attempt 1`)
    expect(claim(h, ['start', TASK_A, 'memo'], { now: 1_000_600 }).out).toBe(
      `BUSY ${TASK_A} attempt 1`
    )
    expect(launched(h)).toEqual([`${TASK_A} 1 workrunner`])
  })

  it('a start whose caller is killed between the claim and the launch still launches, once', async () => {
    // MUTATION: run cmd_start in the caller's own session and the task stands claimed with nothing running.
    const home = claimHome()
    // The launch holds until the caller is dead, so the cut always lands between the two.
    writeFileSync(
      join(home, 'launch'),
      '#!/bin/bash\ntouch "$HOME/launching"\nuntil [ -e "$HOME/cut" ]; do sleep 0.05; done\necho "$1 $2 $3" >> "$HOME/launched"\n'
    )
    const caller = spawn('bash', [CLAIM, 'start', TASK_A, 'memo'], {
      detached: true, // its own process group, as a connection's commands are, so all of it can be killed
      stdio: 'ignore',
      env: {
        PATH: process.env.PATH ?? '/usr/bin:/bin',
        HOME: home,
        OPS_FINISHER_NOW: '1000000',
        OPS_FINISHER_FREE_MB: '50000',
        OPS_FINISHER_LAUNCH: join(home, 'launch'),
      },
    })
    holders.push(caller)
    const gone = new Promise((resolve) => caller.once('exit', resolve))
    await until(() => existsSync(join(home, 'launching')))
    process.kill(-caller.pid!, 'SIGKILL')
    await gone
    writeFileSync(join(home, 'cut'), '')
    await until(() => launched(home).length > 0)
    expect(claim(home, ['start', TASK_A, 'memo'], { now: 1_000_120 }).out).toBe(
      `BUSY ${TASK_A} attempt 1`
    )
    expect(launched(home)).toEqual([`${TASK_A} 1 workrunner`])
  }, 60_000)

  it('a tick that loses the race for the attempt marker starts nothing', () => {
    const h = claimHome()
    mkdirSync(join(h, 'finisher', 'claims'), { recursive: true })
    writeFileSync(join(h, 'finisher', 'claims', `${TASK_A}.attempt1`), '1000000\n')
    expect(claim(h, ['start', TASK_A, 'memo']).out).toBe(`BUSY ${TASK_A} attempt 1`)
    expect(launched(h)).toEqual([])
  })

  it('the attempt marker is created exclusively: a tick that finds it taken starts nothing', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'memo'])
    // Another tick took attempt 2 of the expired claim and has not written the record yet.
    writeFileSync(join(h, 'finisher', 'claims', `${TASK_A}.attempt2`), '1004000\n')
    const later = 1_000_000 + EXPIRY + 1
    expect(claim(h, ['start', TASK_A, 'memo'], { now: later }).out).toBe(
      `BUSY ${TASK_A} attempt 2 (claimed by another tick)`
    )
    expect(launched(h)).toEqual([`${TASK_A} 1 workrunner`])
  })

  it('an expired claim is taken again once, and after the second it ends held', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'memo'])
    const later = 1_000_000 + EXPIRY + 1
    expect(claim(h, ['start', TASK_A, 'memo'], { now: later }).out).toBe(
      `STARTED ${TASK_A} attempt 2`
    )
    expect(claim(h, ['start', TASK_A, 'memo'], { now: later + EXPIRY + 1 }).out).toBe(
      `ENDED ${TASK_A} held expired`
    )
    expect(claim(h, ['start', TASK_A, 'memo'], { now: later + 9999 }).out).toBe(
      `HELD ${TASK_A} expired`
    )
    expect(launched(h)).toEqual([`${TASK_A} 1 workrunner`, `${TASK_A} 2 workrunner`])
    expect(claim(h, ['report']).out).toBe(`HELD ${TASK_A} memo 2 expired`)
  })

  it('below the disk floor it skips with one line and claims nothing', () => {
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'memo'], { free: 100 }).out).toBe(
      `SKIP ${TASK_A} disk 100MB free, floor 4096MB`
    )
    expect(existsSync(join(h, 'finisher', 'claims', `${TASK_A}.attempt1`))).toBe(false)
    expect(launched(h)).toEqual([])
  })

  it('a done claim is never started again; a held one is reported until acknowledged', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'memo'])
    claim(h, ['start', TASK_B, 'memo'])
    expect(claim(h, ['end', TASK_A, '1', 'done', 'accepted']).out).toBe(
      `ENDED ${TASK_A} done accepted`
    )
    expect(claim(h, ['end', TASK_B, '1', 'held', 'refused_twice:old_not_found']).out).toContain(
      'held'
    )
    expect(claim(h, ['start', TASK_A, 'memo'], { now: 9_999_999 }).out).toBe(`DONE ${TASK_A}`)
    expect(claim(h, ['report']).out).toBe(`HELD ${TASK_B} memo 1 refused_twice:old_not_found`)
    expect(claim(h, ['ack', TASK_B]).out).toBe(`ACKED ${TASK_B}`)
    expect(claim(h, ['report']).out).toBe('')
  })

  it('only the attempt holding the claim may end it', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'memo'])
    expect(claim(h, ['end', TASK_A, '2', 'done', 'accepted']).out).toBe(`STALE ${TASK_A} attempt 2`)
  })

  it('refuses a malformed task id or kind', () => {
    const h = claimHome()
    expect(claim(h, ['start', 'not-a-job', 'memo']).status).toBe(2)
    expect(claim(h, ['start', TASK_A, 'Memo;rm']).status).toBe(2)
    expect(claim(h, ['end', TASK_A, '1', 'held', 'two words']).status).toBe(2)
  })

  it('every start is the Coordinator: `workrunner` or no mode launches it, any other mode is refused', () => {
    // MUTATION: let another mode through and a claim starts a runner that no longer exists.
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'memo', 'workrunner']).out).toBe(
      `STARTED ${TASK_A} attempt 1`
    )
    expect(claim(h, ['start', TASK_B, 'memo']).out).toBe(`STARTED ${TASK_B} attempt 1`)
    const refused = claim(h, ['start', TASK_C, 'memo', 'finisher'])
    expect(refused.status).toBe(2)
    expect(existsSync(join(h, 'finisher', 'claims', `${TASK_C}.json`))).toBe(false)
    expect(launched(h)).toEqual([`${TASK_A} 1 workrunner`, `${TASK_B} 1 workrunner`])
  })

  it('one at a time: recipe documents run beside each other, a live handed request or negotiation slot makes the next WAIT', () => {
    // MUTATION: drop the documents group and a recipe task takes the account a handed request is using;
    // drop the negotiation group and two slots read and enter the same offers.
    const side = claimHome()
    expect(claim(side, ['start', TASK_A, 'memo', 'workrunner']).out).toBe(
      `STARTED ${TASK_A} attempt 1`
    )
    expect(claim(side, ['start', TASK_B, 'discovery_response', 'workrunner']).out).toBe(
      `STARTED ${TASK_B} attempt 1`
    )

    const handed = claimHome()
    expect(claim(handed, ['start', TASK_C, 'as_asked', 'workrunner']).out).toBe(
      `STARTED ${TASK_C} attempt 1`
    )
    expect(claim(handed, ['start', TASK_A, 'discovery_response', 'workrunner']).out).toBe(
      `WAIT ${TASK_A} documents ${TASK_C}`
    )
    expect(existsSync(join(handed, 'finisher', 'claims', `${TASK_A}.json`))).toBe(false)

    const slots = claimHome()
    expect(claim(slots, ['start', TASK_A, 'negotiation_offers', 'workrunner']).out).toBe(
      `STARTED ${TASK_A} attempt 1`
    )
    expect(claim(slots, ['start', TASK_B, 'negotiation_offers', 'workrunner']).out).toBe(
      `WAIT ${TASK_B} negotiation ${TASK_A}`
    )
    claim(slots, ['end', TASK_A, '1', 'done', 'entered'])
    expect(claim(slots, ['start', TASK_B, 'negotiation_offers', 'workrunner']).out).toBe(
      `STARTED ${TASK_B} attempt 1`
    )
    expect(launched(slots)).toEqual([`${TASK_A} 1 workrunner`, `${TASK_B} 1 workrunner`])
  })

  /** A handed request's keys as candidates.py prints them: m<hex> its matter, t<hex> its thread (invented). */
  const MATTER_X = 'm0123456789abcdef'
  const MATTER_Y = 'mfedcba9876543210'
  const thread = (n: number) => `t${String(n).repeat(16)}`

  it('three requests opened together, two on one matter and one on another: the one on its own matter starts at once', () => {
    // MUTATION: let a handed request wait on any live claim of the documents group (before 2026-12-15) and the
    // third waits behind the first though it files on another matter.
    const h = claimHome()
    expect(
      claim(h, ['start', TASK_A, 'as_asked', 'workrunner', `${MATTER_X},${thread(1)}`]).out
    ).toBe(`STARTED ${TASK_A} attempt 1`)
    expect(
      claim(h, ['start', TASK_B, 'as_asked', 'workrunner', `${MATTER_X},${thread(2)}`]).out
    ).toBe(`WAIT ${TASK_B} documents ${TASK_A}`)
    expect(
      claim(h, ['start', TASK_C, 'as_asked', 'workrunner', `${MATTER_Y},${thread(3)}`]).out
    ).toBe(`STARTED ${TASK_C} attempt 1`)
    // The first ends: the second, on its matter, starts on the next offer.
    claim(h, ['end', TASK_A, '1', 'done', 'to_monitor'])
    expect(
      claim(h, ['start', TASK_B, 'as_asked', 'workrunner', `${MATTER_X},${thread(2)}`]).out
    ).toBe(`STARTED ${TASK_B} attempt 1`)
    expect(launched(h)).toEqual([
      `${TASK_A} 1 workrunner`,
      `${TASK_C} 1 workrunner`,
      `${TASK_B} 1 workrunner`,
    ])
  })

  it('two handed requests on different matters both start in one pass', () => {
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'as_asked', 'workrunner', MATTER_X]).out).toBe(
      `STARTED ${TASK_A} attempt 1`
    )
    expect(claim(h, ['start', TASK_B, 'as_asked', 'workrunner', MATTER_Y]).out).toBe(
      `STARTED ${TASK_B} attempt 1`
    )
  })

  it('a handed request waits on another in its thread, whatever the matter', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', `${MATTER_X},${thread(4)}`])
    expect(
      claim(h, ['start', TASK_B, 'as_asked', 'workrunner', `${MATTER_Y},${thread(4)}`]).out
    ).toBe(`WAIT ${TASK_B} documents ${TASK_A}`)
  })

  it('a handed request whose matter is not known starts beside a live one on some matter', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', `${MATTER_X},${thread(5)}`])
    expect(claim(h, ['start', TASK_B, 'as_asked', 'workrunner', thread(6)]).out).toBe(
      `STARTED ${TASK_B} attempt 1`
    )
    expect(claim(h, ['start', TASK_C, 'as_asked', 'workrunner', '-']).out).toBe(
      `STARTED ${TASK_C} attempt 1`
    )
  })

  it("a start never rewrites a running claim's record, so it cannot undo the run's own ending", () => {
    // MUTATION: write the tick's keys into the record on every start (unlocked read, then rename) and a start
    // racing the run's `end` puts a finished claim back to running.
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', thread(7)])
    const rec = join(h, 'finisher', 'claims', `${TASK_A}.json`)
    const before = readFileSync(rec)
    expect(
      claim(h, ['start', TASK_A, 'as_asked', 'workrunner', `${MATTER_X},${thread(7)}`], {
        now: 1_000_600,
      }).out
    ).toBe(`BUSY ${TASK_A} attempt 1`)
    expect(readFileSync(rec).equals(before)).toBe(true)
  })

  it('a matter the seat settles while a handed request is between runs is kept on its next start', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', thread(8)])
    claim(h, ['end', TASK_A, '1', 'continue', 'continue:prepare.40.1'], { now: 1_000_100 })
    expect(
      claim(h, ['start', TASK_A, 'as_asked', 'workrunner', `${MATTER_X},${thread(8)}`], {
        now: 1_000_200,
      }).out
    ).toBe(`STARTED ${TASK_A} attempt 1 (continue)`)
    expect(
      claim(h, ['start', TASK_B, 'as_asked', 'workrunner', MATTER_X], { now: 1_000_201 }).out
    ).toBe(`WAIT ${TASK_B} documents ${TASK_A}`)
  })

  it('a start given no keys at all (a tick from before 2026-12-15) waits on any live documents claim', () => {
    // MUTATION: read "no keys argument" as "keys given, none known" and, while smd-ops still runs the old
    // tick, two handed requests on one matter start together.
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', MATTER_X])
    expect(claim(h, ['start', TASK_B, 'as_asked', 'workrunner']).out).toBe(
      `WAIT ${TASK_B} documents ${TASK_A}`
    )
    // And the other way: a live handed request the old tick started has no keys, its matter not known, so a
    // keyed one waits on it.
    const old = claimHome()
    claim(old, ['start', TASK_A, 'as_asked', 'workrunner'])
    expect(claim(old, ['start', TASK_B, 'as_asked', 'workrunner', MATTER_Y]).out).toBe(
      `WAIT ${TASK_B} documents ${TASK_A}`
    )
  })

  it('a handed request waits on any live recipe document task, whatever its keys: both could file on one matter', () => {
    // MUTATION: let the keys decide between a handed request and a recipe task (whose claim has no keys) and a
    // handed request runs beside a recipe task on its matter, both filing a revision.
    const h = claimHome()
    claim(h, ['start', TASK_A, 'mediation_brief', 'workrunner'])
    expect(claim(h, ['start', TASK_B, 'as_asked', 'workrunner', MATTER_X]).out).toBe(
      `WAIT ${TASK_B} documents ${TASK_A}`
    )
    expect(claim(h, ['start', TASK_C, 'as_asked', 'workrunner', '-']).out).toBe(
      `WAIT ${TASK_C} documents ${TASK_A}`
    )
  })

  it('a handed request still waits while any document task waits on a usage limit, whatever its matter', () => {
    const h = claimHome()
    claim(h, ['start', TASK_A, 'as_asked', 'workrunner', MATTER_X])
    claim(h, ['end', TASK_A, '1', 'waiting', 'waiting_usage:draft'])
    expect(claim(h, ['start', TASK_B, 'as_asked', 'workrunner', MATTER_Y]).out).toBe(
      `WAIT ${TASK_B} documents ${TASK_A}`
    )
    expect(claim(h, ['start', TASK_C, 'as_asked', 'workrunner', '-']).out).toBe(
      `WAIT ${TASK_C} documents ${TASK_A}`
    )
  })

  it('recipe document tasks are as before: beside each other, and each waits on any live handed request', () => {
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'memo', 'workrunner']).out).toBe(
      `STARTED ${TASK_A} attempt 1`
    )
    expect(claim(h, ['start', TASK_B, 'discovery_response', 'workrunner']).out).toBe(
      `STARTED ${TASK_B} attempt 1`
    )
    const other = claimHome()
    claim(other, ['start', TASK_C, 'as_asked', 'workrunner', MATTER_Y])
    expect(claim(other, ['start', TASK_A, 'memo', 'workrunner']).out).toBe(
      `WAIT ${TASK_A} documents ${TASK_C}`
    )
  })

  it('refuses keys that are not hashes', () => {
    const h = claimHome()
    expect(claim(h, ['start', TASK_A, 'as_asked', 'workrunner', 'M-7']).status).toBe(2)
    expect(claim(h, ['start', TASK_A, 'as_asked', 'workrunner', '']).status).toBe(2)
    expect(existsSync(join(h, 'finisher', 'claims', `${TASK_A}.json`))).toBe(false)
  })
})

describe('finisher-walls', () => {
  it('prints a PASS or FAIL line per wall, and fails when it does not run as finisher', () => {
    // MUTATION: drop the user check and walls proven as ops would pass as the finisher's.
    const root = tmp('fin-walls-')
    mkdirSync(join(root, 'home', 'finisher', 'jobs'), { recursive: true })
    const r = spawnSync('bash', [WALLS], {
      encoding: 'utf8',
      env: { PATH: '/usr/bin:/bin', HOME: root, FINISHER_WALLS_ROOT: root },
    })
    const lines = r.stdout.trim().split('\n')
    expect(lines.length).toBeGreaterThan(1)
    for (const l of lines) expect(l).toMatch(/^(PASS|FAIL) finisher: /)
    expect(r.stdout).toMatch(/^FAIL finisher: runs as \S+, not finisher$/m)
    expect(r.status).not.toBe(0)
  })
})

describe('ops-finisher-tick', () => {
  /**
   * A fake smd-ops home: ss-env runs candidates (canned output) and the mail
   * send; fly reports the workspace stopped until `machine start`, then
   * answers ssh with canned claim output. Every fly call is logged.
   */
  type TickOpts = {
    cands: string
    report: string
    mailOk?: boolean
    started?: boolean
    /** The workspace token sits only in ~/.fly-tokens, and fly refuses without it. */
    tokenInFile?: boolean
    /** The environment cron gives: HOME, PATH and the test seams, nothing else. */
    cleanEnv?: boolean
    /** `fly machine list` fails ("fail"), prints no JSON ("garbage") or an empty list ("empty"). */
    list?: 'fail' | 'garbage' | 'empty' | 'moved'
    args?: string[]
    /** A fly call holding this text never returns, and ignores being asked to stop. */
    hangs?: string
  }
  function setup(opts: TickOpts) {
    const home = tmp('fin-tick-')
    for (const d of ['bin', 'fakebin', 'opsbin']) mkdirSync(join(home, d))
    if (opts.started) writeFileSync(join(home, 'started'), '')
    // No `export`: the tick hands the workspace token to fly itself.
    if (opts.tokenInFile)
      writeFileSync(join(home, '.fly-tokens'), 'OPS_FLY_TOKEN__ACME_LAW=fake-ws-token\n')
    const tokenGate = opts.tokenInFile
      ? `[ "\${FLY_API_TOKEN:-}" = fake-ws-token ] || { echo "Error: no access token available. Please login with 'flyctl auth login'" >&2; exit 1; }\n`
      : ''
    const listBody =
      opts.list === 'fail'
        ? `echo "Error: token FlyV1 fm2_SeCrEtVaLuE,fm2_MoRe expired" >&2; exit 1`
        : opts.list === 'garbage'
          ? `echo "<html>bad gateway</html>"`
          : opts.list === 'empty'
            ? `echo "[]"`
            : opts.list === 'moved'
              ? `if [ -f "$HOME/started" ]; then s=started; else s=stopped; fi
    echo "[{\\"id\\":\\"old\\",\\"state\\":\\"stopped\\",\\"created_at\\":\\"2026-10-17T18:47:49Z\\"},{\\"id\\":\\"m2\\",\\"state\\":\\"$s\\",\\"created_at\\":\\"2026-12-02T14:39:26Z\\"}]"`
              : `if [ -f "$HOME/started" ]; then s=started; else s=stopped; fi
    echo "[{\\"id\\":\\"m1\\",\\"state\\":\\"$s\\"}]"`
    writeFileSync(join(home, 'ws.json'), JSON.stringify(workspaces(['memo'])))
    writeFileSync(join(home, 'cands.txt'), opts.cands)
    writeFileSync(join(home, 'report.txt'), opts.report)
    writeFileSync(
      join(home, 'bin', 'ss-env'),
      `#!/bin/bash
if [ "$1" = python3 ] && [ "\${2##*/}" = candidates.py ]; then cat "$HOME/cands.txt"; exit 0; fi
if [ "$1" = python3 ] && [ "$2" = - ]; then cat >/dev/null; printf '%s\\n' "$3" >> "$HOME/sent"; cp "$4" "$HOME/sent-body"; exit ${opts.mailOk === false ? 1 : 0}; fi
exit 99
`
    )
    writeFileSync(
      join(home, 'fakebin', 'fly'),
      `#!/bin/bash
echo "$*" >> "$HOME/fly.log"
${tokenGate}hang() { [[ "$cmd" == *finisher-awake ]] || trap '' TERM; echo $$ >> "$HOME/bg-pids"; while :; do sleep 1; done; }
cmd="\${@: -1}"
hangs=${JSON.stringify(opts.hangs ?? '')}
[ -n "$hangs" ] && [[ "$*" == *"$hangs"* && "$*" != *"ops-finisher-claim start"* ]] && hang
case "$1 $2" in
  "machine list") ${listBody} ;;
  "machine start") touch "$HOME/started"
    # A command that outlives the tick, as fly's background agent does.
    [ -f "$HOME/spawn-child" ] && { sleep 30 </dev/null >/dev/null 2>&1 & echo $! >> "$HOME/bg-pids"; } ;;
  "ssh console") cmd="\${@: -1}"
    case "$cmd" in
      "echo finisher-awake") echo finisher-awake ;;
      *"ops-finisher-claim start"*)
        # With ~/workspace, the workspace's real claim answers (its own home, nothing launched).
        if [ -d "$HOME/workspace" ]; then
          set -- env HOME="$HOME/workspace" OPS_FINISHER_LAUNCH="$HOME/launch" OPS_FINISHER_FREE_MB=99999 bash "${CLAIM}" \${cmd#/opt/ops/bin/ops-finisher-claim }
          [ -z "$hangs" ] && exec "$@"
          # A hung start has still run on the workspace, out of the reach of the bound on this side: only its answer is lost.
          python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" </dev/null >/dev/null 2>&1 &
          hang
        else echo "STARTED \${cmd##*start }"; fi ;;
      *"ops-finisher-claim report"*) cat "$HOME/report.txt" ;;
      *"ops-finisher-claim ack"*) echo "$cmd" >> "$HOME/acked" ;;
    esac ;;
esac
`
    )
    writeFileSync(
      join(home, 'launch'),
      `#!/bin/bash\necho "$*" >> "\${HOME%/workspace}/launched"\n`
    )
    for (const f of ['bin/ss-env', 'fakebin/fly', 'launch']) chmodSync(join(home, f), 0o755)
    // ops-triage --mail sends through ss-env; the tick finds it beside itself.
    for (const s of ['ops-finisher-tick', 'ops-checkout-lib.sh', 'ops-triage'])
      symlinkSync(join(BIN, s), join(home, 'opsbin', s))
    const env: Record<string, string> = {}
    if (!opts.cleanEnv)
      for (const [k, v] of Object.entries(process.env))
        if (
          v !== undefined &&
          !k.startsWith('GIT_') &&
          !k.startsWith('OPS_FLY_TOKEN') &&
          k !== 'FLY_API_TOKEN'
        )
          env[k] = v
    Object.assign(env, {
      HOME: home,
      PATH: `${join(home, 'fakebin')}:${process.env.PATH ?? '/usr/bin:/bin'}`,
      OPS_WORKSPACES_JSON: join(home, 'ws.json'),
      // Not the repo the test runs in: the tick brings OPS_REPO's checkout to origin's main.
      OPS_REPO: join(home, 'repo'),
      OPS_FINISHER_SLEEP: '0',
      ...(opts.hangs ? { OPS_FLY_SECONDS: '5', OPS_FLY_PROBE_SECONDS: '1' } : {}),
    })
    const read = (f: string) =>
      existsSync(join(home, f)) ? readFileSync(join(home, f), 'utf8') : ''
    return { home, env, read }
  }
  function run(opts: TickOpts) {
    const t = setup(opts)
    execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick'), ...(opts.args ?? [])], {
      env: t.env,
      stdio: 'pipe',
    })
    return { ...t, log: t.read('logs/finisher-tick.log') }
  }

  it('under cron, with the token only in ~/.fly-tokens, it reaches the workspace', () => {
    // MUTATION: drop the ~/.fly-tokens line and fly refuses, so nothing is started.
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
      tokenInFile: true,
      cleanEnv: true,
    })
    expect(t.log).not.toContain('cannot list Machines')
    expect(t.log).not.toContain('has no Machine')
    expect(t.read('fly.log')).toContain('machine start m1 -a ops-acme-law')
    expect(t.log).toContain(`acme-law ${TASK_A} memo (workrunner_queued): STARTED`)
  })

  it('while an earlier tick holds the lock it runs nothing and logs who holds it, stuck past its bound', async () => {
    const t = setup({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
    })
    mkdirSync(join(t.home, 'state'))
    const code = [
      'import fcntl, os, sys, time',
      'fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)',
      'fcntl.flock(fd, fcntl.LOCK_EX)',
      'os.write(fd, f"{os.getpid()} {int(time.time()) - 4 * 3600}\\n".encode())',
      'print("ready", flush=True)',
      'time.sleep(60)',
    ].join('\n')
    const holder = spawn('python3', ['-c', code, join(t.home, 'state', 'finisher-tick.lock')], {
      stdio: ['ignore', 'pipe', 'inherit'],
    })
    holders.push(holder)
    await new Promise<void>((resolve) => holder.stdout.once('data', () => resolve()))
    execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick')], {
      env: t.env,
      stdio: 'pipe',
    })
    expect(t.read('logs/finisher-tick.log')).toMatch(
      new RegExp(
        `previous tick still running: lock held by pid ${holder.pid} since \\S+ \\(240 minutes\\), past the 45-minute bound`
      )
    )
    expect(t.read('fly.log')).toBe('') // nothing woken
  })

  // MUTATION: call fly without bin/ops-bounded and each of these never ends.
  it.each([
    ['orphans', 'ops-finisher-claim orphans'],
    ['report', 'ops-finisher-claim report'],
    ['the Machine list', 'machine list'],
    ['the wake probe', 'echo finisher-awake'],
  ])(
    'a fly call that never returns (%s) is stopped, and the tick ends with its lock free',
    (_name, hangs) => {
      const t = run({
        cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
        report: '',
        started: true,
        hangs,
      })
      expect(t.read('fly.log')).toContain(hangs)
      for (const pid of t.read('bg-pids').trim().split('\n'))
        expect(() => process.kill(Number(pid), 0)).toThrow() // nothing left behind, though it ignored TERM
      const stuck = spawnSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick'), '--stuck'], {
        env: t.env,
        encoding: 'utf8',
      })
      expect([stuck.status, stuck.stdout]).toEqual([1, ''])
      expect(t.log).not.toContain('still running')
    },
    120_000
  )

  it('a start whose answer never comes is not started again: the next tick finds the claim BUSY', async () => {
    const cands =
      `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n` +
      `CAND\tacme-law\tops-acme-law\t${TASK_B}\tmemo\tworkrunner_queued\n`
    const t = setup({ cands, report: '', started: true, hangs: 'ops-finisher-claim start' })
    mkdirSync(join(t.home, 'workspace'))
    const tick = (env = t.env) =>
      execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick')], { env, stdio: 'pipe' })
    tick()
    await until(() => t.read('launched') !== '') // claimed and launched, though nothing was heard
    expect(t.read('launched')).toMatch(new RegExp(`^${TASK_A} .*\\n$`))
    expect(t.read('logs/finisher-tick.log')).toContain(
      'acme-law: no answer in 5s; not asked again until the next tick'
    )
    expect(t.read('fly.log')).not.toContain(`start ${TASK_B}`) // down for the rest of this tick
    // The workspace answers again.
    const fly = join(t.home, 'fakebin', 'fly')
    writeFileSync(fly, readFileSync(fly, 'utf8').replace(/^hangs=.*$/m, 'hangs='))
    tick({ ...t.env, OPS_FLY_SECONDS: '60' })
    expect(t.read('logs/finisher-tick.log')).toContain(`${TASK_A} memo (workrunner_queued): BUSY`)
    const launched = t.read('launched').trim().split('\n')
    expect(launched.filter((l) => l.includes(TASK_A))).toHaveLength(1)
    expect(launched.filter((l) => l.includes(TASK_B))).toHaveLength(1)
  }, 120_000)

  it('a command the tick started that outlives it does not hold the lock', () => {
    // MUTATION: let the tick's commands inherit the lock (fd 9 of the shell, before 2026-12-09) and
    // the leftover child holds it: every later tick logs "previous tick still running" and does nothing.
    const t = setup({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
    })
    writeFileSync(join(t.home, 'spawn-child'), '')
    const tick = () =>
      execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick')], {
        env: t.env,
        stdio: 'pipe',
      })
    tick()
    expect(t.read('bg-pids').trim()).not.toBe('') // the child is still running
    rmSync(join(t.home, 'started')) // stopped again, so the next tick starts it again
    tick()
    expect(t.read('logs/finisher-tick.log')).not.toContain('still running')
    expect(t.read('fly.log').match(/machine start/g)).toHaveLength(2)
  })

  it('wakes the newest Machine, not the first listed (the workspace moved Machines 2026-12-02)', () => {
    // MUTATION: pick the first listed and it starts "old", which Fly cannot place.
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
      list: 'moved',
    })
    expect(t.read('fly.log')).toContain('machine start m2 -a ops-acme-law')
    expect(t.read('fly.log')).not.toContain('machine start old')
    expect(t.log).toContain(`acme-law ${TASK_A} memo (workrunner_queued): STARTED`)
  })

  it('a failed Machine list says fly failed, masks the token, and wakes nothing', () => {
    for (const list of ['fail', 'garbage'] as const) {
      const t = run({
        cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
        report: `HELD ${TASK_B} memo 1 no_submit\n`,
        list,
      })
      expect(t.log).toContain('acme-law: cannot list Machines for ops-acme-law (fly failed:')
      expect(t.log).not.toContain('has no Machine')
      expect(t.log).not.toContain('SeCrEtVaLuE')
      expect(t.log).not.toContain('fm2_')
      // Counted down: no start, no ssh, no report read, and listed once, not twice.
      expect(t.read('fly.log')).not.toContain('machine start')
      expect(t.read('fly.log')).not.toContain('ssh console')
      expect(t.log.match(/cannot list Machines/g)).toHaveLength(1)
    }
    const f = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tx\n`,
      report: '',
      list: 'fail',
    })
    expect(f.log).toContain('rc=1 Error: token FlyV1 <masked> expired')
  })

  it('a successful empty Machine list still says "has no Machine"', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
      list: 'empty',
    })
    expect(t.log).toContain('acme-law: ops-acme-law has no Machine')
    expect(t.log).not.toContain('cannot list Machines')
  })

  it('--probe lists each enabled workspace under a cron environment, FAIL when fly fails', () => {
    const ok = setup({ cands: '', report: '', tokenInFile: true, cleanEnv: true })
    const pass = spawnSync('bash', [join(ok.home, 'opsbin', 'ops-finisher-tick'), '--probe'], {
      env: ok.env,
      encoding: 'utf8',
    })
    expect(pass.status).toBe(0)
    expect(pass.stdout.trim()).toBe('PASS finisher lists Machines for ops-acme-law')
    expect(ok.read('logs/finisher-tick.log')).toBe('') // a probe is not a tick
    expect(ok.read('fly.log')).not.toContain('ssh console')

    const bad = setup({ cands: '', report: '', cleanEnv: true, list: 'fail' })
    const fail = spawnSync('bash', [join(bad.home, 'opsbin', 'ops-finisher-tick'), '--probe'], {
      env: bad.env,
      encoding: 'utf8',
    })
    expect(fail.status).toBe(1)
    expect(fail.stdout).toContain(
      'FAIL finisher acme-law: cannot list Machines for ops-acme-law (fly failed: rc=1'
    )
    expect(fail.stdout).not.toContain('fm2_')

    // Only workrunner.enabled_kinds switches a workspace on: the finisher's old key does nothing.
    const old = setup({ cands: '', report: '', cleanEnv: true })
    const ws = workspaces([]) as { workspaces: Record<string, Record<string, unknown>> }
    ws.workspaces['acme-law'].finisher = { enabled_kinds: ['memo'] }
    writeFileSync(join(old.home, 'ws.json'), JSON.stringify(ws))
    const none = spawnSync('bash', [join(old.home, 'opsbin', 'ops-finisher-tick'), '--probe'], {
      env: old.env,
      encoding: 'utf8',
    })
    expect(none.status).toBe(0)
    expect(none.stdout.trim()).toBe('PASS finisher: no workspace has a kind switched on')
  })

  it('wakes a stopped workspace and hands it each candidate', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: '',
    })
    const fly = t.read('fly.log')
    expect(fly).toContain('machine start m1 -a ops-acme-law')
    expect(fly).toContain(`/opt/ops/bin/ops-finisher-claim start ${TASK_A} memo workrunner`)
    expect(t.log).toContain(`acme-law ${TASK_A} memo (workrunner_queued): STARTED`)
  })

  it('refuses a candidate line that is not ids and codes, and wakes nothing for it', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo; rm -rf /\tx\n`,
      report: '',
    })
    expect(t.read('fly.log')).not.toContain('ops-finisher-claim start')
    expect(t.log).toContain('refused a malformed candidate line')
  })

  it('mails each held claim once, then acknowledges it', () => {
    const t = run({ cands: '', report: `HELD ${TASK_B} memo 2 refused_twice:old_not_found\n` })
    // Not woken for a report: it reads only a running workspace.
    expect(t.read('sent')).toBe('')
    writeFileSync(join(t.home, 'started'), '')
    execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick')], {
      env: {
        ...process.env,
        HOME: t.home,
        PATH: `${join(t.home, 'fakebin')}:${process.env.PATH ?? '/usr/bin:/bin'}`,
        OPS_WORKSPACES_JSON: join(t.home, 'ws.json'),
        OPS_REPO: join(t.home, 'repo'),
        OPS_FINISHER_SLEEP: '0',
      },
      stdio: 'pipe',
    })
    expect(t.read('sent').trim()).toBe(
      `[SMD Ops] Finisher held: acme-law drafting job ${TASK_B.slice(-8)}`
    )
    const body = t.read('sent-body')
    expect(body).toContain(`Job: ${TASK_B}`)
    expect(body).toContain('Why it held: refused_twice:old_not_found')
    expect(t.read('acked')).toContain(`ops-finisher-claim ack ${TASK_B}`)
  })

  it.each(['finisher_partial', 'filing_in_flight', 'sent_unanswered'])(
    'a hold where a filing may be on the matter is mailed "do not finish by hand": %s',
    (reason) => {
      // MUTATION: mail every hold as SMD's to finish by hand and SMD files beside the Operator.
      const t = run({ cands: '', report: `HELD ${TASK_B} memo 1 ${reason}\n`, started: true })
      const body = t.read('sent-body')
      expect(body).toContain('Do not finish by hand')
      expect(body).toContain('drafting_job_finish_resume')
      expect(body).not.toContain("SMD's to finish by hand")
      // The finisher's pending claims, and the settle that ended them, are gone.
      expect(t.read('fly.log')).not.toContain('ops-finisher-claim settle')
    }
  )

  it("any other hold is mailed as SMD's to finish by hand", () => {
    const plain = run({ cands: '', report: `HELD ${TASK_B} memo 1 no_submit\n`, started: true })
    expect(plain.read('sent-body')).toContain("SMD's to finish by hand")
  })

  it('a send that fails is not acknowledged, so the next tick mails it', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${TASK_A}\tmemo\tworkrunner_queued\n`,
      report: `HELD ${TASK_B} memo 1 no_submit\n`,
      mailOk: false,
    })
    expect(t.read('sent')).toContain('Finisher held')
    expect(t.read('acked')).toBe('')
    expect(t.log).toContain('mail not sent; tried again next tick')
  })

  it('a handed request with no keys known passes "-", so the claim knows the tick gave it keys; other kinds pass none', () => {
    const t = run({
      cands:
        `CAND\tacme-law\tops-acme-law\t${TASK_A}\tas_asked\thandover\n` +
        `CAND\tacme-law\tops-acme-law\t${TASK_B}\tmemo\tworkrunner_queued\n`,
      report: '',
    })
    const fly = t.read('fly.log')
    expect(fly).toContain(`/opt/ops/bin/ops-finisher-claim start ${TASK_A} as_asked workrunner -`)
    expect(fly).toMatch(new RegExp(`ops-finisher-claim start ${TASK_B} memo workrunner(?! )`))
  })

  it("two requests on different matters start in the same pass; a second on the first one's matter waits", () => {
    // MUTATION: drop the keys column (or let the claim ignore it) and the second row on another matter
    // waits for the next pass behind the first (2026-12-15).
    const mx = 'm0123456789abcdef'
    const my = 'mfedcba9876543210'
    const t = setup({
      cands:
        `CAND\tacme-law\tops-acme-law\t${TASK_A}\tas_asked\thandover\t${mx},t1111111111111111\n` +
        `CAND\tacme-law\tops-acme-law\t${TASK_B}\tas_asked\thandover\t${my},t2222222222222222\n` +
        `CAND\tacme-law\tops-acme-law\t${TASK_C}\tas_asked\thandover\t${mx},t3333333333333333\n`,
      report: '',
    })
    mkdirSync(join(t.home, 'workspace'))
    execFileSync('bash', [join(t.home, 'opsbin', 'ops-finisher-tick')], {
      env: t.env,
      stdio: 'pipe',
    })
    const log = t.read('logs/finisher-tick.log')
    expect(log).toContain(`acme-law ${TASK_A} as_asked (handover): STARTED ${TASK_A} attempt 1`)
    expect(log).toContain(`acme-law ${TASK_B} as_asked (handover): STARTED ${TASK_B} attempt 1`)
    expect(log).toContain(
      `acme-law ${TASK_C} as_asked (handover): WAIT ${TASK_C} documents ${TASK_A}`
    )
  })

  it("the tick's schedule has one home: smd-ops's crontab, which the entrypoint copies into the volume", () => {
    // MUTATION: write a schedule into the entrypoint again and a volume keeps the old every-10-minutes line;
    // put the line back to every 10 minutes and a held request waits up to 10 minutes after the one ahead.
    // The entrypoint's own rewrite, run with the image's real crontab on an old volume crontab: the old line
    // replaced by the image's, every 2 minutes, and nothing else touched.
    const cron = readFileSync(join(OPS, 'crontab'), 'utf8')
    const entry = readFileSync(join(OPS, 'entrypoint.sh'), 'utf8')
    const from = entry.indexOf('tick_line=$(')
    const body = entry.slice(from, entry.indexOf('\n    fi\n', from) + '\n    fi\n'.length)
    const rewrite = (volume: string): string => {
      const d = tmp('fin-cron-')
      writeFileSync(join(d, 'image-crontab'), cron)
      writeFileSync(join(d, '.crontab'), volume)
      const script = body
        .replaceAll('/opt/ops/crontab', join(d, 'image-crontab'))
        .replace(/^\s*chown .*$/gm, '')
      execFileSync('bash', ['-c', `HOME_DIR=${d}\n${script}`])
      return readFileSync(join(d, '.crontab'), 'utf8')
    }
    const failover = '# keep\n* * * * * /opt/ops/bin/ops-claude-failover\n'
    expect(rewrite(`${failover}*/10 * * * * /opt/ops/bin/ops-finisher-tick\n`)).toBe(
      `${failover}*/2 * * * * /opt/ops/bin/ops-finisher-tick\n`
    )
    // A volume with no tick line at all gets the image's.
    expect(rewrite(failover).split('\n')).toContain('*/2 * * * * /opt/ops/bin/ops-finisher-tick')
    // MUTATION: count only a live line as present and a reboot undoes the emergency stop.
    // The tick commented out (finisher.md "Stop it") stays commented across the rewrite, byte for byte.
    const stopped = `${failover}#*/10 * * * * /opt/ops/bin/ops-finisher-tick\n`
    expect(rewrite(stopped)).toBe(stopped)
  })
})
