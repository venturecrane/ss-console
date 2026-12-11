/**
 * The finisher's ops-machine side (docs/runbooks/operator/finisher.md).
 *
 * A drafting job that stops on SMD's side is finished by a bounded Claude
 * session on the client's ops workspace. These tests run the real scripts
 * against temporary homes, with `fly`, `ss-env` and the seat replaced by
 * shims, and invented values only:
 *
 *  - finisher/candidates.py picks ended, SMD-owned, switched-on jobs only;
 *  - bin/ops-finisher-claim claims once (O_EXCL), expires, caps at two
 *    attempts, honours the disk floor and reports held claims once;
 *  - bin/finisher-seat refuses anything but its two subcommands on a running
 *    claim, checks the edits' shape before anything leaves, and counts submits;
 *  - bin/ops-finisher-tick wakes a stopped workspace, hands each candidate to
 *    the claim, and mails a held claim once through ops-triage's sender.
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
const SEAT = join(BIN, 'finisher-seat')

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

const JOB_A = '01M9AAAAAAAAAAAAAAAAAAAAAA'
const JOB_B = '01M9BBBBBBBBBBBBBBBBBBBBBB'
const JOB_C = '01M9CCCCCCCCCCCCCCCCCCCCCC'
const JOB_D = '01M9DDDDDDDDDDDDDDDDDDDDDD'
const JOB_E = '01M9EEEEEEEEEEEEEEEEEEEEEE'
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
      finisher: { enabled_kinds: kinds },
    },
  },
})

const row = (ts: string, state: string, md: Record<string, unknown>) => ({
  ts,
  action_type: `DRAFTING_JOB_${state}`,
  metadata: JSON.stringify(md),
})

/** A ledger: A held on an SMD-owned code (revise), B failed on a firm-told
 *  code, C held then resumed and delivered, D held on an SMD-owned code but a
 *  kind not switched on, E held long ago. */
const ROWS = [
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: JOB_A,
    document_class: 'discovery_response',
    mode: 'revise',
  }),
  row('2031-03-04T09:10:00Z', 'HELD', { job_id: JOB_A, reason: 'revise_unchecked: words' }),
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: JOB_B,
    document_class: 'discovery_response',
    mode: 'draft',
  }),
  row('2031-03-04T09:20:00Z', 'FAILED', { job_id: JOB_B, reason: 'destination_mismatch' }),
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: JOB_C,
    document_class: 'discovery_response',
    mode: 'draft',
  }),
  row('2031-03-04T09:30:00Z', 'HELD', { job_id: JOB_C, reason: 'review_held' }),
  row('2031-03-04T10:30:00Z', 'DELIVERED', { job_id: JOB_C }),
  row('2031-03-04T09:00:00Z', 'SUBMITTED', {
    job_id: JOB_D,
    document_class: 'memo',
    mode: 'draft',
  }),
  row('2031-03-04T09:40:00Z', 'FAILED', { job_id: JOB_D, reason: 'unexpected' }),
  row('2031-02-20T09:00:00Z', 'SUBMITTED', {
    job_id: JOB_E,
    document_class: 'discovery_response',
    mode: 'draft',
  }),
  row('2031-02-20T09:40:00Z', 'HELD', { job_id: JOB_E, reason: 'review_held' }),
]

function candidates(kinds: string[], rows: unknown[] = ROWS): string {
  const d = tmp('fin-cand-')
  writeFileSync(join(d, 'ws.json'), JSON.stringify(workspaces(kinds)))
  mkdirSync(join(d, 'rows'))
  writeFileSync(join(d, 'rows', 'acme-law.json'), JSON.stringify(rows))
  return execFileSync(
    'python3',
    [CANDIDATES, '--workspaces', join(d, 'ws.json'), '--rows-dir', join(d, 'rows'), '--now', NOW],
    { encoding: 'utf8' }
  )
}

describe('finisher candidates', () => {
  it('takes only ended, SMD-owned jobs of a switched-on kind inside the window', () => {
    const out = candidates(['revise_discovery_response', 'discovery_response'])
    expect(out.trim().split('\n')).toEqual([
      `CAND\tacme-law\tops-acme-law\t${JOB_A}\trevise_discovery_response\trevise_unchecked`,
    ])
  })

  it('a revise job and a draft job are different kinds', () => {
    expect(candidates(['discovery_response'])).toBe('')
    expect(candidates(['memo'])).toContain(`${JOB_D}\tmemo\tunexpected`)
  })

  it('no kind switched on: nothing, and the seat is not read', () => {
    expect(candidates([])).toBe('')
  })

  it('an unreadable seat is a line, never silence', () => {
    const d = tmp('fin-cand-')
    writeFileSync(join(d, 'ws.json'), JSON.stringify(workspaces(['memo'])))
    mkdirSync(join(d, 'rows'))
    const out = execFileSync(
      'python3',
      [CANDIDATES, '--workspaces', join(d, 'ws.json'), '--rows-dir', join(d, 'rows'), '--now', NOW],
      { encoding: 'utf8' }
    )
    expect(out).toMatch(/^UNREAD\tacme-law\t/)
  })
})

interface ClaimEnv {
  now?: number
  free?: number
}

function claimHome(): string {
  const home = tmp('fin-claim-')
  // The launch seam records what would have started.
  writeFileSync(join(home, 'launch'), '#!/bin/bash\necho "$1 $2" >> "$HOME/launched"\n')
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

const launched = (home: string) =>
  existsSync(join(home, 'launched'))
    ? readFileSync(join(home, 'launched'), 'utf8').trim().split('\n')
    : []

/** The wall clock plus the grace: the pull (900 s), the kill-after (30 s), a
 * submit still asking the seat after the kill (1200 s) and a minute more. */
const WALL = 2700
const EXPIRY = WALL + 900 + 30 + 1200 + 60

describe('ops-finisher-claim', () => {
  it('a claim is never expired while its attempt can still be alive', () => {
    // MUTATION: GRACE=900 (the old value) and the claim is taken again mid-submit.
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    const longest = 1_000_000 + 900 + WALL + 30 + 1200 // pull + wall + kill-after + submit tail
    expect(claim(h, ['start', JOB_A, 'memo'], { now: longest }).out).toBe(`BUSY ${JOB_A} attempt 1`)
    expect(claim(h, ['start', JOB_A, 'memo'], { now: 1_000_000 + EXPIRY + 1 }).out).toBe(
      `STARTED ${JOB_A} attempt 2`
    )
  })

  it('claims and starts once; a second start while it runs is refused', () => {
    const h = claimHome()
    expect(claim(h, ['start', JOB_A, 'memo']).out).toBe(`STARTED ${JOB_A} attempt 1`)
    expect(claim(h, ['start', JOB_A, 'memo'], { now: 1_000_600 }).out).toBe(
      `BUSY ${JOB_A} attempt 1`
    )
    expect(launched(h)).toEqual([`${JOB_A} 1`])
  })

  it('a tick that loses the race for the attempt marker starts nothing', () => {
    const h = claimHome()
    mkdirSync(join(h, 'finisher', 'claims'), { recursive: true })
    writeFileSync(join(h, 'finisher', 'claims', `${JOB_A}.attempt1`), '1000000\n')
    expect(claim(h, ['start', JOB_A, 'memo']).out).toBe(`BUSY ${JOB_A} attempt 1`)
    expect(launched(h)).toEqual([])
  })

  it('the attempt marker is created exclusively: a tick that finds it taken starts nothing', () => {
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    // Another tick took attempt 2 of the expired claim and has not written the record yet.
    writeFileSync(join(h, 'finisher', 'claims', `${JOB_A}.attempt2`), '1004000\n')
    const later = 1_000_000 + EXPIRY + 1
    expect(claim(h, ['start', JOB_A, 'memo'], { now: later }).out).toBe(
      `BUSY ${JOB_A} attempt 2 (claimed by another tick)`
    )
    expect(launched(h)).toEqual([`${JOB_A} 1`])
  })

  it('an expired claim is taken again once, and after the second it ends held', () => {
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    const later = 1_000_000 + EXPIRY + 1
    expect(claim(h, ['start', JOB_A, 'memo'], { now: later }).out).toBe(
      `STARTED ${JOB_A} attempt 2`
    )
    expect(claim(h, ['start', JOB_A, 'memo'], { now: later + EXPIRY + 1 }).out).toBe(
      `ENDED ${JOB_A} held expired`
    )
    expect(claim(h, ['start', JOB_A, 'memo'], { now: later + 9999 }).out).toBe(
      `HELD ${JOB_A} expired`
    )
    expect(launched(h)).toEqual([`${JOB_A} 1`, `${JOB_A} 2`])
    expect(claim(h, ['report']).out).toBe(`HELD ${JOB_A} memo 2 expired`)
  })

  it('below the disk floor it skips with one line and claims nothing', () => {
    const h = claimHome()
    expect(claim(h, ['start', JOB_A, 'memo'], { free: 100 }).out).toBe(
      `SKIP ${JOB_A} disk 100MB free, floor 4096MB`
    )
    expect(existsSync(join(h, 'finisher', 'claims', `${JOB_A}.attempt1`))).toBe(false)
    expect(launched(h)).toEqual([])
  })

  it('a done claim is never started again; a held one is reported until acknowledged', () => {
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    claim(h, ['start', JOB_B, 'memo'])
    expect(claim(h, ['end', JOB_A, '1', 'done', 'accepted']).out).toBe(
      `ENDED ${JOB_A} done accepted`
    )
    expect(claim(h, ['end', JOB_B, '1', 'held', 'refused_twice:old_not_found']).out).toContain(
      'held'
    )
    expect(claim(h, ['start', JOB_A, 'memo'], { now: 9_999_999 }).out).toBe(`DONE ${JOB_A}`)
    expect(claim(h, ['report']).out).toBe(`HELD ${JOB_B} memo 1 refused_twice:old_not_found`)
    expect(claim(h, ['ack', JOB_B]).out).toBe(`ACKED ${JOB_B}`)
    expect(claim(h, ['report']).out).toBe('')
  })

  it('only the attempt holding the claim may end it', () => {
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    expect(claim(h, ['end', JOB_A, '2', 'done', 'accepted']).out).toBe(`STALE ${JOB_A} attempt 2`)
  })

  it('a pending claim never expires; settle ends it from the seat, freeing attempt 2', () => {
    // MUTATION: let a pending claim expire and a filing still running is started over;
    // end it done and a filing the reader refused is never tried again.
    const settleWith = (h: string, line: string) => {
      writeFileSync(join(h, 'settle'), `#!/bin/bash\necho "noise"\necho "${line}"\n`)
      chmodSync(join(h, 'settle'), 0o755)
      const r = spawnSync('bash', [CLAIM, 'settle'], {
        encoding: 'utf8',
        env: {
          PATH: process.env.PATH ?? '/usr/bin:/bin',
          HOME: h,
          OPS_FINISHER_NOW: '1100000',
          OPS_FINISHER_SETTLE: join(h, 'settle'),
        },
      })
      return r.stdout.trim()
    }
    const h = claimHome()
    claim(h, ['start', JOB_A, 'memo'])
    expect(claim(h, ['end', JOB_A, '1', 'pending', 'filing_pending']).out).toBe(
      `ENDED ${JOB_A} pending filing_pending`
    )
    expect(claim(h, ['start', JOB_A, 'memo'], { now: 9_999_999 }).out).toBe(`PENDING ${JOB_A}`)
    expect(settleWith(h, 'SETTLED in_flight')).toBe(`SETTLED ${JOB_A} pending`)
    expect(settleWith(h, 'SETTLED unfiled')).toBe(`SETTLED ${JOB_A} retry pending_unfiled`)
    expect(claim(h, ['report']).out).toBe('')
    expect(claim(h, ['start', JOB_A, 'memo'], { now: 1_100_060 }).out).toBe(
      `STARTED ${JOB_A} attempt 2`
    )
    expect(launched(h)).toEqual([`${JOB_A} 1`, `${JOB_A} 2`])
    // After the last attempt, a filing that did not land is held and mailed.
    claim(h, ['end', JOB_A, '2', 'pending', 'filing_pending'])
    expect(settleWith(h, 'SETTLED unfiled')).toBe(`SETTLED ${JOB_A} held pending_unfiled`)
    expect(claim(h, ['report']).out).toBe(`HELD ${JOB_A} memo 2 pending_unfiled`)
    // A delivered one ends done.
    const g = claimHome()
    claim(g, ['start', JOB_B, 'memo'])
    claim(g, ['end', JOB_B, '1', 'pending', 'filing_pending'])
    expect(settleWith(g, 'SETTLED delivered')).toBe(`SETTLED ${JOB_B} done accepted_after_pending`)
  })

  it('refuses a malformed job id or kind', () => {
    const h = claimHome()
    expect(claim(h, ['start', 'not-a-job', 'memo']).status).toBe(2)
    expect(claim(h, ['start', JOB_A, 'Memo;rm']).status).toBe(2)
    expect(claim(h, ['end', JOB_A, '1', 'held', 'two words']).status).toBe(2)
  })
})

function seatRoot(claimState: string | null): string {
  const root = tmp('fin-seat-')
  mkdirSync(join(root, 'home', 'finisher', 'jobs'), { recursive: true })
  mkdirSync(join(root, 'home', 'ops', 'finisher', 'claims'), { recursive: true })
  if (claimState)
    writeFileSync(
      join(root, 'home', 'ops', 'finisher', 'claims', `${JOB_A}.json`),
      JSON.stringify({ job: JOB_A, state: claimState })
    )
  // The fake seat: logs each request, answers from answer-<n>.json in turn.
  writeFileSync(
    join(root, 'fake-seat'),
    `#!/bin/bash
n=$(( $(cat "${root}/calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "${root}/calls"
cat > "${root}/request-$n.json"
echo "noise before the line"
printf 'FINISHER_RESULT %s\\n' "$(cat "${root}/answer-$n.json")"
`
  )
  chmodSync(join(root, 'fake-seat'), 0o755)
  return root
}

function seat(root: string, args: string[], extra: Record<string, string> = {}) {
  const r = spawnSync('python3', ['-I', SEAT, ...args], {
    encoding: 'utf8',
    env: {
      PATH: process.env.PATH ?? '/usr/bin:/bin',
      FINISHER_SEAT_ROOT: root,
      FINISHER_SEAT_FAKE: join(root, 'fake-seat'),
      FINISHER_SEAT_NO_MOUNT: '1',
      FINISHER_SEAT_POLL_PAUSE: '0',
      ...extra,
    },
  })
  return { out: r.stdout.trim(), status: r.status }
}

const jobDir = (root: string) => join(root, 'home', 'finisher', 'jobs', JOB_A)
const ROW_OK = { ask: 1, region: 'block:3', old: 'thirty days', new: 'forty-five days' }

describe('finisher-seat', () => {
  it('has two subcommands and takes a job id, never a path', () => {
    const root = seatRoot('running')
    expect(seat(root, ['status', JOB_A]).status).toBe(2)
    expect(seat(root, ['pull', '../../etc']).status).toBe(2)
    expect(seat(root, ['pull', JOB_A, 'extra']).status).toBe(2)
    expect(existsSync(join(root, 'calls'))).toBe(false)
  })

  it('refuses a job whose claim is not running', () => {
    expect(seat(seatRoot(null), ['pull', JOB_A]).out).toMatch(/^REFUSED_HERE no claim/)
    expect(seat(seatRoot('held'), ['pull', JOB_A]).out).toMatch(
      /^REFUSED_HERE the claim .* is not running/
    )
  })

  it('pull writes the inputs into the job dir and asks for the job, not a matter', () => {
    const root = seatRoot('running')
    writeFileSync(
      join(root, 'answer-1.json'),
      JSON.stringify({
        ok: true,
        kind: 'revise_memo',
        request_text: 'Please change thirty days to forty-five days.',
        asks: [{ i: 0, text: 'change the deadline' }],
        base: { name: 'Memo.docx', docx_b64: Buffer.from('PK fake docx').toString('base64') },
        blocks: [{ n: 3, text: 'Due within thirty days.' }],
        sources: [{ file: 'Letter 2031-01-02.pdf', text: 'extended to forty-five days' }],
      })
    )
    const r = seat(root, ['pull', JOB_A])
    expect(r.out).toBe(`PULLED ${JOB_A} asks=1 blocks=1 sources=1`)
    expect(JSON.parse(readFileSync(join(root, 'request-1.json'), 'utf8'))).toEqual({
      action: 'drafting_job_finish_inputs',
      job_id: JOB_A,
    })
    const d = jobDir(root)
    expect(readFileSync(join(d, 'base-blocks.txt'), 'utf8')).toBe(
      '[block 3] Due within thirty days.\n'
    )
    expect(JSON.parse(readFileSync(join(d, 'inputs.json'), 'utf8')).sources).toEqual([
      { file: 'Letter 2031-01-02.pdf', path: 'sources/1.txt' },
    ])
    expect(readFileSync(join(d, 'base.docx'), 'utf8')).toBe('PK fake docx')
  })

  it('submit checks the shape before anything leaves', () => {
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    const f = join(jobDir(root), 'edits.json')
    for (const bad of [
      [],
      [{ region: 'block:1', old: 'a', new: 'b' }],
      [{ ask: 1, none: '' }],
      [{ ...ROW_OK, ask: 0 }],
      [{ ...ROW_OK, extra: 1 }],
    ]) {
      writeFileSync(f, JSON.stringify(bad))
      const r = seat(root, ['submit', JOB_A, f])
      expect(r.status).toBe(2)
      expect(r.out).toMatch(/^REFUSED_SHAPE/)
    }
    expect(existsSync(join(root, 'calls'))).toBe(false)
  })

  it('submit takes only a file inside the job dir, never a link out of it', () => {
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    writeFileSync(join(root, 'outside.json'), JSON.stringify([ROW_OK]))
    expect(seat(root, ['submit', JOB_A, join(root, 'outside.json')]).out).toMatch(
      /not in this job's dir/
    )
    symlinkSync(join(root, 'outside.json'), join(jobDir(root), 'link.json'))
    expect(seat(root, ['submit', JOB_A, join(jobDir(root), 'link.json')]).status).toBe(2)
  })

  it('a refusal is printed for one more round; a second refusal ends the submits', () => {
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    const f = join(jobDir(root), 'edits.json')
    writeFileSync(f, JSON.stringify([ROW_OK, { ask: 2, none: 'nothing in the files supports it' }]))
    const refused = JSON.stringify({
      ok: true,
      accepted: false,
      reasons: [{ code: 'old_not_found', edit: 0, detail: 'not in block 3' }],
    })
    writeFileSync(join(root, 'answer-1.json'), refused)
    writeFileSync(join(root, 'answer-2.json'), refused)
    const first = seat(root, ['submit', JOB_A, f])
    expect(first.out).toContain('REFUSED (1 submit left)')
    expect(first.out).toContain('- old_not_found row 0: not in block 3')
    const sent = JSON.parse(readFileSync(join(root, 'request-1.json'), 'utf8'))
    expect(sent.action).toBe('drafting_job_finish')
    expect(sent.job_id).toBe(JOB_A)
    expect(sent.edits).toHaveLength(2)
    seat(root, ['submit', JOB_A, f])
    expect(seat(root, ['submit', JOB_A, f]).out).toMatch(/had its 2 submits/)
    const status = JSON.parse(
      readFileSync(join(root, 'var', 'lib', 'smd-finisher', `${JOB_A}.json`), 'utf8')
    )
    expect(status).toMatchObject({ submits: 2, accepted: false, codes: ['old_not_found'] })
  })

  it('an accepted submit is recorded root-side and is final', () => {
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    const f = join(jobDir(root), 'edits.json')
    writeFileSync(f, JSON.stringify([ROW_OK]))
    writeFileSync(join(root, 'answer-1.json'), JSON.stringify({ ok: true, accepted: true }))
    expect(seat(root, ['submit', JOB_A, f]).out).toBe('ACCEPTED')
    expect(seat(root, ['submit', JOB_A, f]).out).toMatch(/already accepted/)
  })

  it('a seat that answers no result line exits 3', () => {
    const root = seatRoot('running')
    writeFileSync(join(root, 'answer-1.json'), '')
    writeFileSync(
      join(root, 'fake-seat'),
      '#!/bin/bash\ncat >/dev/null; echo "Error: ssh failed"\n'
    )
    expect(seat(root, ['pull', JOB_A]).status).toBe(3)
  })

  const status = (root: string) =>
    JSON.parse(readFileSync(join(root, 'var', 'lib', 'smd-finisher', `${JOB_A}.json`), 'utf8'))
  const ready = (answers: object[]) => {
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    const f = join(jobDir(root), 'edits.json')
    writeFileSync(f, JSON.stringify([ROW_OK]))
    answers.forEach((a, i) => writeFileSync(join(root, `answer-${i + 1}.json`), JSON.stringify(a)))
    return { root, f }
  }

  it('accepted means filed: rows that passed and a filing that did not happen are held by code', () => {
    // MUTATION: accepted = resp.accepted alone, and the attempt ends done with nothing filed.
    const { root, f } = ready([
      { ok: true, accepted: true, filed: false, reason: 'finisher_unfiled' },
    ])
    expect(seat(root, ['submit', JOB_A, f]).out).toMatch(/^NOT_FILED finisher_unfiled/)
    expect(status(root)).toMatchObject({ submits: 1, accepted: false, codes: ['finisher_unfiled'] })
  })

  it('a "still on it" answer is asked again by the wrapper with the same rows, within a bound', () => {
    // MUTATION: drop the poll loop and the first pending answer ends the submit.
    const pending = { ok: false, error: 'finish_pending', message: 'call again' }
    const { root, f } = ready([
      pending,
      { ...pending, error: 'finish_underway' },
      { ok: true, accepted: true },
    ])
    expect(seat(root, ['submit', JOB_A, f]).out).toBe('ACCEPTED')
    expect(readFileSync(join(root, 'calls'), 'utf8').trim()).toBe('3')
    expect(readFileSync(join(root, 'request-3.json'), 'utf8')).toBe(
      readFileSync(join(root, 'request-1.json'), 'utf8')
    )
    expect(status(root)).toMatchObject({ submits: 1, accepted: true })
    // Pending past the bound: the daemon finishes a filing it started from its own record,
    // so it is recorded as filing_pending (never a hold, never a mail). One submit.
    // MUTATION: end it as a seat error and the attempt is held and SMD mailed while it files.
    const late = ready([pending, pending, pending, pending, pending])
    const r = seat(late.root, ['submit', JOB_A, late.f])
    expect(r.status).toBe(0)
    expect(r.out).toMatch(/^FILING_PENDING/)
    expect(readFileSync(join(late.root, 'calls'), 'utf8').trim()).toBe('4')
    expect(status(late.root)).toMatchObject({
      submits: 1,
      accepted: false,
      pending: true,
      codes: ['filing_pending'],
    })
  })

  it('submit takes the asks beside the rows and sends them', () => {
    const asks = [{ i: 1, quote: 'Please change thirty days to forty-five days.' }]
    const root = seatRoot('running')
    mkdirSync(jobDir(root))
    const f = join(jobDir(root), 'edits.json')
    writeFileSync(join(root, 'answer-1.json'), JSON.stringify({ ok: true, accepted: true }))
    writeFileSync(f, JSON.stringify({ asks, rows: [ROW_OK] }))
    expect(seat(root, ['submit', JOB_A, f]).out).toBe('ACCEPTED')
    const sent = JSON.parse(readFileSync(join(root, 'request-1.json'), 'utf8'))
    expect(sent).toMatchObject({ action: 'drafting_job_finish', asks, edits: [ROW_OK] })
    // A malformed ask never leaves.
    const bad = seatRoot('running')
    mkdirSync(jobDir(bad))
    const g = join(jobDir(bad), 'edits.json')
    for (const a of [
      [],
      [{ i: 0, quote: 'x' }],
      [{ i: 1, text: 'x' }],
      [{ i: 1, quote: ' ' }],
      'x',
    ]) {
      writeFileSync(g, JSON.stringify({ asks: a, rows: [ROW_OK] }))
      expect(seat(bad, ['submit', JOB_A, g]).out).toMatch(/^REFUSED_SHAPE/)
    }
    expect(existsSync(join(bad, 'calls'))).toBe(false)
  })

  it('a job already delivered is the end the finisher exists for', () => {
    // MUTATION: treat every ok:false as a seat error and the attempt ends held.
    const { root, f } = ready([{ ok: false, error: 'already_delivered', message: 'delivered' }])
    expect(seat(root, ['submit', JOB_A, f]).out).toBe('ACCEPTED (already delivered)')
    expect(status(root)).toMatchObject({ accepted: true, codes: ['already_delivered'] })
  })

  it('a second submit while one is in flight is refused and not counted', () => {
    // MUTATION: drop the per-job flock and the nested submit is sent too.
    const { root, f } = ready([
      { ok: true, accepted: false, reasons: [{ code: 'old_not_found', edit: 0 }] },
    ])
    writeFileSync(
      join(root, 'fake-seat'),
      `#!/bin/bash
echo 1 > "${root}/calls"
cat > /dev/null
python3 -I "${SEAT}" submit ${JOB_A} "${f}" > "${root}/nested.out"
printf 'FINISHER_RESULT %s\\n' "$(cat "${root}/answer-1.json")"
`
    )
    expect(seat(root, ['submit', JOB_A, f]).out).toContain('REFUSED (1 submit left)')
    expect(readFileSync(join(root, 'nested.out'), 'utf8')).toMatch(/submit in flight/)
    expect(status(root)).toMatchObject({ submits: 1 })
  })

  it('a submit is counted before it is sent: a seat lost mid-send is sent_unanswered', () => {
    // MUTATION: save the status only after the answer and a send whose seat went away
    // (exit 3) records no submit: the attempt ends no_submit and is mailed as finish by hand.
    const { root, f } = ready([])
    writeFileSync(
      join(root, 'fake-seat'),
      '#!/bin/bash\ncat >/dev/null; echo "Error: ssh dropped"\n'
    )
    expect(seat(root, ['submit', JOB_A, f]).status).toBe(3)
    expect(status(root)).toMatchObject({
      submits: 1,
      accepted: false,
      pending: 'sent_unanswered',
      codes: ['sent_unanswered'],
    })
  })

  it('a pull the seat refused is recorded by its code, and cleared by a pull that worked', () => {
    // MUTATION: drop _pull_error and a pull refused for a filing in flight ends pull_failed,
    // mailed as finish by hand.
    const root = seatRoot('running')
    writeFileSync(
      join(root, 'answer-1.json'),
      JSON.stringify({ ok: false, error: 'filing_in_flight', message: 'in flight' })
    )
    expect(seat(root, ['pull', JOB_A]).status).toBe(3)
    expect(status(root)).toMatchObject({ pull_error: 'filing_in_flight' })
  })

  it('settle reads where a pending claim stands, and only a pending one', () => {
    // MUTATION: drop settle's state test and ops looks at any job; map an eligible job to
    // in_flight and a filing the reader refused is never retried.
    const answers: [object, string][] = [
      [{ ok: false, error: 'already_delivered' }, 'SETTLED delivered'],
      [{ ok: false, error: 'filing_in_flight' }, 'SETTLED in_flight'],
      [{ ok: false, error: 'finish_underway' }, 'SETTLED in_flight'],
      [{ ok: true, kind: 'revise_memo' }, 'SETTLED unfiled'],
      [{ ok: false, error: 'not_eligible' }, 'SETTLED held not_eligible'],
    ]
    for (const [answer, line] of answers) {
      const root = seatRoot('pending')
      writeFileSync(join(root, 'answer-1.json'), JSON.stringify(answer))
      expect(seat(root, ['settle', JOB_A]).out).toBe(line)
      expect(JSON.parse(readFileSync(join(root, 'request-1.json'), 'utf8'))).toEqual({
        action: 'drafting_job_finish_inputs',
        job_id: JOB_A,
      })
    }
    expect(seat(seatRoot('running'), ['settle', JOB_A]).out).toMatch(/is not pending/)
  })

  it('the job root must be the mounted volume, never a link', () => {
    // MUTATION: drop the mount or the link test in _jobs_root.
    const root = seatRoot('running')
    expect(seat(root, ['pull', JOB_A], { FINISHER_SEAT_NO_MOUNT: '' }).out).toMatch(
      /^REFUSED_HERE the job root is not the mounted volume/
    )
    const real = join(root, 'elsewhere')
    mkdirSync(real)
    rmSync(join(root, 'home', 'finisher', 'jobs'), { recursive: true })
    symlinkSync(real, join(root, 'home', 'finisher', 'jobs'))
    expect(seat(root, ['pull', JOB_A]).out).toMatch(/^REFUSED_HERE the job root is a link/)
  })

  it('no link anywhere on the edits path is followed, even one that stays in the job dir', () => {
    // MUTATION: the old realpath prefix check accepts a linked folder inside the job dir.
    const { root } = ready([{ ok: true, accepted: true }])
    mkdirSync(join(jobDir(root), 'real'))
    writeFileSync(join(jobDir(root), 'real', 'edits.json'), JSON.stringify([ROW_OK]))
    symlinkSync(join(jobDir(root), 'real'), join(jobDir(root), 'linked'))
    const r = seat(root, ['submit', JOB_A, join(jobDir(root), 'linked', 'edits.json')])
    expect(r.out).toMatch(/^REFUSED_HERE cannot open the edits file/)
    expect(seat(root, ['submit', JOB_A, join(jobDir(root), 'real', 'edits.json')]).out).toBe(
      'ACCEPTED'
    )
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
${tokenGate}case "$1 $2" in
  "machine list") ${listBody} ;;
  "machine start") touch "$HOME/started"
    # A command that outlives the tick, as fly's background agent does.
    [ -f "$HOME/spawn-child" ] && { sleep 30 </dev/null >/dev/null 2>&1 & echo $! >> "$HOME/bg-pids"; } ;;
  "ssh console") cmd="\${@: -1}"
    case "$cmd" in
      "echo finisher-awake") echo finisher-awake ;;
      *"ops-finisher-claim start"*) echo "STARTED \${cmd##*start }" ;;
      *"ops-finisher-claim report"*) cat "$HOME/report.txt" ;;
      *"ops-finisher-claim settle"*) echo settle >> "$HOME/settled" ;;
      *"ops-finisher-claim ack"*) echo "$cmd" >> "$HOME/acked" ;;
    esac ;;
esac
`
    )
    for (const f of ['bin/ss-env', 'fakebin/fly']) chmodSync(join(home, f), 0o755)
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
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
      report: '',
      tokenInFile: true,
      cleanEnv: true,
    })
    expect(t.log).not.toContain('cannot list Machines')
    expect(t.log).not.toContain('has no Machine')
    expect(t.read('fly.log')).toContain('machine start m1 -a ops-acme-law')
    expect(t.log).toContain(`acme-law ${JOB_A} memo (unexpected): STARTED`)
  })

  it('while an earlier tick holds the lock it runs nothing and logs who holds it, stuck past 3 hours', async () => {
    const t = setup({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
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
        `previous tick still running: lock held by pid ${holder.pid} since \\S+ \\(240 minutes\\), past the 180-minute bound`
      )
    )
    expect(t.read('fly.log')).toBe('') // nothing woken
  })

  it('a command the tick started that outlives it does not hold the lock', () => {
    // MUTATION: let the tick's commands inherit the lock (fd 9 of the shell, before 2026-12-09) and
    // the leftover child holds it: every later tick logs "previous tick still running" and does nothing.
    const t = setup({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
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
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
      report: '',
      list: 'moved',
    })
    expect(t.read('fly.log')).toContain('machine start m2 -a ops-acme-law')
    expect(t.read('fly.log')).not.toContain('machine start old')
    expect(t.log).toContain(`acme-law ${JOB_A} memo (unexpected): STARTED`)
  })

  it('a failed Machine list says fly failed, masks the token, and wakes nothing', () => {
    for (const list of ['fail', 'garbage'] as const) {
      const t = run({
        cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
        report: `HELD ${JOB_B} memo 1 no_submit\n`,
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
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tx\n`,
      report: '',
      list: 'fail',
    })
    expect(f.log).toContain('rc=1 Error: token FlyV1 <masked> expired')
  })

  it('a successful empty Machine list still says "has no Machine"', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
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
  })

  it('wakes a stopped workspace and hands it each candidate', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
      report: '',
    })
    const fly = t.read('fly.log')
    expect(fly).toContain('machine start m1 -a ops-acme-law')
    expect(fly).toContain(`/opt/ops/bin/ops-finisher-claim start ${JOB_A} memo`)
    expect(t.log).toContain(`acme-law ${JOB_A} memo (unexpected): STARTED`)
  })

  it('refuses a candidate line that is not ids and codes, and wakes nothing for it', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo; rm -rf /\tx\n`,
      report: '',
    })
    expect(t.read('fly.log')).not.toContain('ops-finisher-claim start')
    expect(t.log).toContain('refused a malformed candidate line')
  })

  it('mails each held claim once, then acknowledges it', () => {
    const t = run({ cands: '', report: `HELD ${JOB_B} memo 2 refused_twice:old_not_found\n` })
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
      `[SMD Ops] Finisher held: acme-law drafting job ${JOB_B.slice(-8)}`
    )
    const body = t.read('sent-body')
    expect(body).toContain(`Job: ${JOB_B}`)
    expect(body).toContain('Why it held: refused_twice:old_not_found')
    expect(t.read('acked')).toContain(`ops-finisher-claim ack ${JOB_B}`)
  })

  it('a hold where a filing may be on the matter is mailed "do not finish by hand"', () => {
    // MUTATION: mail every hold as SMD's to finish by hand and SMD files beside the Operator.
    for (const reason of ['finisher_partial', 'filing_in_flight', 'sent_unanswered']) {
      const t = run({ cands: '', report: `HELD ${JOB_B} memo 1 ${reason}\n`, started: true })
      const body = t.read('sent-body')
      expect(body).toContain('Do not finish by hand')
      expect(body).toContain('drafting_job_finish_resume')
      expect(body).not.toContain("SMD's to finish by hand")
      expect(t.read('settled')).not.toBe('') // pending claims are settled first
    }
    const plain = run({ cands: '', report: `HELD ${JOB_B} memo 1 no_submit\n`, started: true })
    expect(plain.read('sent-body')).toContain("SMD's to finish by hand")
  })

  it('a send that fails is not acknowledged, so the next tick mails it', () => {
    const t = run({
      cands: `CAND\tacme-law\tops-acme-law\t${JOB_A}\tmemo\tunexpected\n`,
      report: `HELD ${JOB_B} memo 1 no_submit\n`,
      mailOk: false,
    })
    expect(t.read('sent')).toContain('Finisher held')
    expect(t.read('acked')).toBe('')
    expect(t.log).toContain('mail not sent; tried again next tick')
  })
})

describe('ops-finisher-run', () => {
  /**
   * One attempt with the session faked: `sudo` runs what follows `-u finisher`,
   * the fake session prints its last line, and root's status file is written by
   * the test. The real ops-finisher-claim records the ending.
   */
  function attempt(opts: {
    status?: object
    prior?: object
    line?: string
    rc?: number
    key?: boolean
    second?: boolean
    spend?: string
  }) {
    const home = tmp('fin-run-')
    for (const d of ['fakebin', 'bin', 'status']) mkdirSync(join(home, d))
    symlinkSync(CLAIM, join(home, 'bin', 'ops-finisher-claim'))
    writeFileSync(
      join(home, 'bin', 'finisher-session'),
      `#!/bin/bash\necho "$2" > "$HOME/budget"\n[ -f "$HOME/status-next.json" ] && cp "$HOME/status-next.json" "$HOME/status/$1.json"\necho "FINISHER_SESSION rc=0 cap=budget_cap (model words that must not decide)" >&2\necho "${opts.line ?? 'FINISHER_SESSION rc=0 cap=none'}"\nexit ${opts.rc ?? 0}\n`
    )
    writeFileSync(
      join(home, 'fakebin', 'sudo'),
      '#!/bin/bash\n[ "$1" = -n ] && [ "$2" = -u ] && [ "$3" = finisher ] || exit 1\nshift 3\nexec "$@"\n'
    )
    for (const f of ['bin/finisher-session', 'fakebin/sudo']) chmodSync(join(home, f), 0o755)
    if (opts.key !== false)
      writeFileSync(join(home, '.ops-secrets'), "export ANTHROPIC_API_KEY='invented-key'\n")
    // Root writes the status during the session (the fake session copies it in);
    // `prior` is what an earlier attempt left there before this one started.
    if (opts.status)
      writeFileSync(
        join(home, 'status-next.json'),
        JSON.stringify({ at: 2_000_000, ...opts.status })
      )
    if (opts.prior)
      writeFileSync(
        join(home, 'status', `${JOB_A}.json`),
        JSON.stringify({ at: 1_500_000, ...opts.prior })
      )
    const env = {
      PATH: `${join(home, 'fakebin')}:${process.env.PATH ?? '/usr/bin:/bin'}`,
      HOME: home,
      OPS_FINISHER_BIN: join(home, 'bin'),
      OPS_FINISHER_STATUS_DIR: join(home, 'status'),
      OPS_FINISHER_LAUNCH: 'true',
      OPS_FINISHER_FREE_MB: '50000',
    }
    const claims = join(home, 'finisher', 'claims')
    execFileSync('bash', [CLAIM, 'start', JOB_A, 'memo'], {
      env: { ...env, OPS_FINISHER_NOW: '1000000' },
    })
    if (opts.second) {
      const now = String(1_000_000 + EXPIRY + 1)
      execFileSync('bash', [CLAIM, 'start', JOB_A, 'memo'], {
        env: { ...env, OPS_FINISHER_NOW: now },
      })
    }
    if (opts.spend !== undefined) writeFileSync(join(claims, `${JOB_A}.spend`), opts.spend)
    execFileSync('bash', [join(BIN, 'ops-finisher-run'), JOB_A, opts.second ? '2' : '1'], { env })
    const rec = JSON.parse(readFileSync(join(claims, `${JOB_A}.json`), 'utf8'))
    const budget = existsSync(join(home, 'budget'))
      ? readFileSync(join(home, 'budget'), 'utf8').trim()
      : null
    const spent = existsSync(join(claims, `${JOB_A}.spend`))
      ? readFileSync(join(claims, `${JOB_A}.spend`), 'utf8')
          .trim()
          .split('\n')
      : []
    return { ...rec, budget, spent }
  }

  it('one budget per job: attempt 2 gets the dollars attempt 1 left, from the CLI-reported spend', () => {
    // MUTATION: drop the spend ledger and attempt 2 runs on a fresh $8.
    const first = attempt({ line: 'FINISHER_SESSION rc=0 cap=none cost=3.25' })
    expect(first).toMatchObject({ budget: '8', spent: ['3.25'] })
    expect(attempt({ second: true, spend: '3.25\n' }).budget).toBe('4.75')
    // A spend never reported counts as the whole $8: the job never costs more than $8.
    // MUTATION: give an unknown spend a fixed remainder and the worst case is $12.
    for (const spend of ['unknown\n', '3.25\nunknown\n', undefined]) {
      expect(attempt({ second: true, spend })).toMatchObject({
        state: 'held',
        reason: 'budget_exhausted',
        budget: null,
      })
    }
    const spent = attempt({ second: true, spend: '7.80\n' })
    expect(spent).toMatchObject({ state: 'held', reason: 'budget_exhausted', budget: null })
  })

  it('an accepted submit, as root recorded it, ends the claim done', () => {
    expect(attempt({ status: { submits: 1, accepted: true, codes: [] } })).toMatchObject({
      state: 'done',
      reason: 'accepted',
    })
  })

  it('a filing still pending past the bound of the wrapper ends pending, never held or done', () => {
    // MUTATION: end it done and a filing the reader then refused leaves a done claim and no
    // retry; drop the branch and the claim ends no_submit, held, and SMD is mailed while it files.
    const rec = attempt({
      status: { submits: 1, accepted: false, pending: true, codes: ['filing_pending'] },
    })
    expect(rec).toMatchObject({ state: 'pending', reason: 'filing_pending' })
  })

  it('a filing that may be on the matter ends with its own reason, never a hand-finish one', () => {
    // MUTATION: drop these branches and each ends refused_then_stopped, pull_failed or
    // no_submit, mailed as SMD's to finish by hand while a version may be on the matter.
    const sent = attempt({
      status: {
        submits: 1,
        accepted: false,
        pending: 'sent_unanswered',
        codes: ['sent_unanswered'],
      },
    })
    expect(sent).toMatchObject({ state: 'held', reason: 'sent_unanswered' })
    const partial = attempt({
      status: { submits: 1, accepted: false, codes: ['finisher_partial'] },
    })
    expect(partial).toMatchObject({ state: 'held', reason: 'finisher_partial' })
    const flying = attempt({
      status: { submits: 1, accepted: false, codes: ['x'], pull_error: 'filing_in_flight' },
      line: 'FINISHER_SESSION rc=0 cap=pull_failed',
    })
    expect(flying).toMatchObject({ state: 'held', reason: 'filing_in_flight' })
  })

  it("an earlier attempt's answer is never this attempt's", () => {
    // MUTATION: read the status without checking it moved and attempt 2 with no submit ends
    // refused_then_stopped on attempt 1's codes.
    const rec = attempt({
      second: true,
      spend: '1.00\n',
      prior: { submits: 1, accepted: false, codes: ['old_not_found'] },
    })
    expect(rec).toMatchObject({ state: 'held', reason: 'no_submit' })
  })

  it('two refused submits end it held, with the gate codes', () => {
    const rec = attempt({
      status: { submits: 2, accepted: false, codes: ['old_not_found', 'unsourced_fact'] },
    })
    expect(rec).toMatchObject({
      state: 'held',
      reason: 'refused_twice:old_not_found,unsourced_fact',
    })
  })

  it('a cap the session hit is the reason; no submit and a crash are named too', () => {
    expect(attempt({ line: 'FINISHER_SESSION rc=124 cap=wall_clock' }).reason).toBe('wall_clock')
    expect(attempt({}).reason).toBe('no_submit')
    expect(attempt({ line: 'FINISHER_SESSION rc=1 cap=none', rc: 1 }).reason).toBe('crash_rc1')
  })

  it('the session takes a lower budget from its caller, never a higher one', () => {
    // MUTATION: drop the budget check in finisher-session and $9 or "8; rm" pass.
    for (const bad of ['9', '0', '8; rm', 'x']) {
      const r = spawnSync('bash', [join(BIN, 'finisher-session'), JOB_A, bad], { encoding: 'utf8' })
      expect(r.status).toBe(2)
      expect(r.stderr).toMatch(/budget is a dollar figure/)
    }
  })

  it("the session's own config dir is outside everything it may write, and goes with the job", () => {
    // MUTATION: CLAUDE_CONFIG_DIR="$dir/.claude" (inside the Write/Edit scope) and the session
    // could write the settings it runs under; bare Grep/Glob read outside the job dir.
    const root = tmp('fin-sess-')
    for (const d of ['bin', 'usr/local/bin', 'opt/ops/finisher', 'home/finisher/jobs'])
      mkdirSync(join(root, d), { recursive: true })
    writeFileSync(join(root, 'opt/ops/finisher/BRIEF.md'), 'Finish job {{JOB}}.\n')
    writeFileSync(join(root, 'opt/ops/finisher/settings.json'), '{}\n')
    writeFileSync(
      join(root, 'bin', 'sudo'),
      `#!/bin/bash\n[ "$3" = pull ] && mkdir -p "${root}/home/finisher/jobs/$4"\n`
    )
    writeFileSync(
      join(root, 'usr/local/bin/claude'),
      `#!/bin/bash\nprintf '%s\\n' "$@" > "${root}/claude-args"\n` +
        `{ echo "$CLAUDE_CONFIG_DIR"; [ -d "$CLAUDE_CONFIG_DIR" ] && echo exists; } > "${root}/claude-conf"\n` +
        `echo '{"total_cost_usd": 0.42}'\n`
    )
    // `timeout --kill-after=30 <wall> <cmd...>`: run the command (macOS has no timeout).
    writeFileSync(join(root, 'bin', 'timeout'), '#!/bin/bash\nshift 2\nexec "$@"\n')
    for (const f of ['bin/sudo', 'bin/timeout', 'usr/local/bin/claude'])
      chmodSync(join(root, f), 0o755)
    const r = spawnSync('bash', [join(BIN, 'finisher-session'), JOB_A, '2'], {
      encoding: 'utf8',
      env: { FINISHER_SESSION_ROOT: root, FINISHER_SESSION_NO_MOUNT: '1' },
    })
    expect(r.stdout.trim().split('\n').pop()).toBe('FINISHER_SESSION rc=0 cap=none cost=0.42')
    const jobs = join(root, 'home/finisher/jobs')
    const dir = join(jobs, JOB_A)
    const [conf, made] = readFileSync(join(root, 'claude-conf'), 'utf8').trim().split('\n')
    expect(conf).toBe(join(jobs, `.config-${JOB_A}`))
    expect(made).toBe('exists')
    expect(conf.startsWith(`${dir}/`)).toBe(false)
    const args = readFileSync(join(root, 'claude-args'), 'utf8').trim().split('\n')
    const allowed = args.slice(
      args.indexOf('--allowedTools') + 1,
      args.indexOf('--disallowedTools')
    )
    const denied = args.slice(
      args.indexOf('--disallowedTools') + 1,
      args.indexOf('--output-format')
    )
    for (const tool of ['Read', 'Write', 'Edit', 'Grep', 'Glob'])
      expect(allowed).toContain(`${tool}(/${dir}/**)`)
    expect(allowed).not.toContain('Grep')
    expect(allowed).not.toContain('Glob')
    expect(allowed.some((a) => a.includes('.config-'))).toBe(false)
    for (const tool of ['Write', 'Edit']) {
      expect(denied).toContain(`${tool}(/${conf}/**)`)
      expect(denied).toContain(`${tool}(/${dir}/.claude/**)`)
    }
    // Both go when the session ends: the transcript holds matter text.
    expect(existsSync(dir)).toBe(false)
    expect(existsSync(conf)).toBe(false)
  })

  it('no tool key: held before any session starts', () => {
    expect(attempt({ key: false }).reason).toBe('no_tool_key')
  })
})
