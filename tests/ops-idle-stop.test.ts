/**
 * ops-idle-stop stops a client ops workspace after IDLE_MINUTES of idle, and
 * must never stop it under running work.
 *
 * On 2026-11-20 the A&P workspace had not stopped since 2026-10-22: every run
 * ended "busy: tmux client attached" because a terminal left open on a laptop
 * (last keystroke 688 minutes earlier) counted as busy forever. Removing that
 * rule alone would let the Machine stop under a Claude session that is working
 * with no child process, so a window that printed recently is busy too.
 *
 * These tests run the real script with `tmux` and `ps` replaced by PATH shims,
 * a fake HOME, and a fake uptime file, and read the line it logs and whether it
 * wrote state/stop-requested.
 */
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterAll, afterEach, describe, expect, it } from 'vitest'
import { imageBin } from './_support/workspace-bin'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const rulesDigest = () =>
  createHash('sha256')
    .update(readFileSync(join(REPO_ROOT, 'operator/runners/tasks/tasks/firmbase/hunt_rules.py')))
    .digest('hex')
    .slice(0, 16)
const image = mkdtempSync(join(tmpdir(), 'ops-image-'))
const SCRIPT = join(imageBin(image), 'ops-idle-stop')
afterAll(() => rmSync(image, { recursive: true, force: true }))
const KEEPER = join(REPO_ROOT, 'operator', 'ops-machine', 'bin', 'ops-library-keeper')

const dirs: string[] = []
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})

const MIN = 60
const now = () => Math.floor(Date.now() / 1000)

// An idle Machine's process list: shells, tmux, cron, and Claude at its prompt.
const IDLE_PS = [
  '10 1 bash bash',
  '11 1 tmux: tmux: server',
  '12 11 bash -bash',
  '13 12 claude /usr/local/bin/node /usr/local/lib/node_modules/@anthropic-ai/claude-code/cli.js',
  '14 1 cron cron -f',
]

// The A&P workspace's real idle process table, 2026-12-02 07:55Z, one of each
// kind (`ps -u ops -o comm=,args=`: 82 claude, 41 ops-start, 41 node-MainThread,
// 1 flyctl). The list above was invented, and the idle rules passed against it
// while these three kept the real Machine up from 2026-10-22 to 2026-12-01.
const REAL_IDLE_PS = [
  '20 1 tmux: tmux: server',
  '21 20 bash -bash',
  '22 21 ops-start /bin/bash /opt/ops/bin/ops-start /home/ops/inbox/pending-20261201T175402-a1.md',
  '23 22 claude /opt/ops/bin/claude --name ops-ashton-price-a1 --remote-control ops-ashton-price-a1',
  '24 23 claude claude',
  '25 24 node-MainThread node /home/ops/.npm-global/bin/crane-mcp',
  '26 1 flyctl /usr/local/bin/flyctl agent run /home/ops/.fly/agent-logs/4132361791.log',
  '27 1 sleep sleep 60',
  '28 1 cat cat',
]

interface Setup {
  clients?: string[] // "<tty> <client_activity epoch>"
  windows?: string[] // "<session:index> <window_activity epoch>"
  tmux?: 'ok' | 'noserver' | 'error'
  ps?: string[]
  uptimeSec?: number
  lastBusyAgoSec?: number
  livePidLock?: boolean
  ages?: Record<string, number> // pid -> seconds running; a process not named has run for hours
  inbox?: string[]
  heldRows?: string[] // rows a person's folder holds
  stopped?: Record<string, string> // row -> the word its record says it stopped with
  crontab?: string | null // the volume's ~/.crontab; null for none
  image?: 'crontab' | 'crontab-workspace' // whose schedule it is, when no crontab is given
  off?: string // a schedule commented out of it
}

// A client workspace's own schedule, as ops-schedule installs it.
/** The schedule an image puts on its volume, less one a person switched off. */
const schedule = (image = 'crontab-workspace', off = '(none)') =>
  readFileSync(join(REPO_ROOT, 'operator/ops-machine', image), 'utf8')
    .split('\n')
    .map((l) => (l.includes(off) ? `# ${l}` : l))
    .join('\n')

function run(s: Setup): { out: string; stopRequested: boolean } {
  const root = mkdtempSync(join(tmpdir(), 'ops-idle-'))
  dirs.push(root)
  const home = join(root, 'home')
  const shims = join(root, 'shims')
  mkdirSync(join(home, 'state'), { recursive: true })
  mkdirSync(shims)
  writeFileSync(
    join(root, 'clients'),
    (s.clients ?? []).join('\n') + (s.clients?.length ? '\n' : '')
  )
  writeFileSync(
    join(root, 'windows'),
    (s.windows ?? []).join('\n') + (s.windows?.length ? '\n' : '')
  )
  // The script asks for pid, ppid, etimes, comm, args; the lists above carry no age.
  const ps = (s.ps ?? IDLE_PS).map((line) =>
    line.replace(/^(\d+) (\d+) /, (_m, pid, ppid) => `${pid} ${ppid} ${s.ages?.[pid] ?? 9999} `)
  )
  writeFileSync(join(root, 'ps'), ps.join('\n') + '\n')
  if (s.crontab !== null)
    writeFileSync(join(home, '.crontab'), s.crontab ?? schedule(s.image, s.off))
  mkdirSync(join(home, 'inbox'))
  for (const name of s.inbox ?? []) writeFileSync(join(home, 'inbox', name), 'task')
  for (const row of s.heldRows ?? [])
    mkdirSync(join(home, 'work', 'x', 'seat', row), { recursive: true })
  for (const [row, word] of Object.entries(s.stopped ?? {})) {
    const record = join(home, 'state', 'monitor', 'eight', row)
    mkdirSync(record, { recursive: true })
    writeFileSync(join(record, 'state.json'), JSON.stringify({ stopped: word }, null, 1))
  }
  writeFileSync(join(root, 'uptime'), `${s.uptimeSec ?? 10 * 24 * 3600}.42 1234.5\n`)
  const mode = s.tmux ?? 'ok'
  writeFileSync(
    join(shims, 'tmux'),
    [
      '#!/bin/bash',
      `case "${mode}" in`,
      '  noserver) echo "no server running on /tmp/tmux-1000/default" >&2; exit 1;;',
      '  error) echo "lost server" >&2; exit 1;;',
      'esac',
      'case "$1" in',
      `  list-clients) cat "${join(root, 'clients')}";;`,
      `  list-windows) cat "${join(root, 'windows')}";;`,
      '  *) exit 1;;',
      'esac',
    ].join('\n') + '\n'
  )
  writeFileSync(join(shims, 'ps'), `#!/bin/bash\ncat "${join(root, 'ps')}"\n`)
  chmodSync(join(shims, 'tmux'), 0o755)
  chmodSync(join(shims, 'ps'), 0o755)
  if (s.lastBusyAgoSec !== undefined) {
    writeFileSync(join(home, 'state', 'last-busy'), `${now() - s.lastBusyAgoSec}\n`)
  }
  if (s.livePidLock) {
    mkdirSync(join(home, 'locks'))
    writeFileSync(join(home, 'locks', 'chronology.lock'), `${process.pid}\n`)
  }
  const out = execFileSync('bash', [SCRIPT], {
    env: {
      PATH: `${shims}:${process.env.PATH}`,
      HOME: home,
      IDLE_MINUTES: '60',
      OPS_WORKSPACE_SLUG: 'x',
      OPS_IDLE_UPTIME_FILE: join(root, 'uptime'),
    },
    encoding: 'utf8',
    // The script calls /opt/ops/bin/ops-reap-tasks, absent here; its error is noise.
    stdio: ['ignore', 'pipe', 'ignore'],
  })
  return { out, stopRequested: existsSync(join(home, 'state', 'stop-requested')) }
}

describe('ops-idle-stop', () => {
  it('an attached terminal typed in 5 minutes ago is busy', () => {
    const r = run({ clients: [`/dev/pts/0 ${now() - 5 * MIN}`], lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain('busy: terminal input 5m ago')
    expect(r.stopRequested).toBe(false)
  })

  it('a terminal attached but untouched for 700 minutes does not keep the Machine up', () => {
    const r = run({
      clients: [`/dev/pts/0 ${now() - 700 * MIN}`],
      windows: [`main:0 ${now() - 700 * MIN}`],
      lastBusyAgoSec: 70 * MIN,
    })
    expect(r.out).toContain('idle 70m; requesting stop (terminal attached, last input 700m ago)')
    expect(r.stopRequested).toBe(true)
  })

  it('an untouched terminal counts toward the stop but does not stop before IDLE_MINUTES', () => {
    const r = run({
      clients: [`/dev/pts/0 ${now() - 700 * MIN}`],
      windows: [`main:0 ${now() - 700 * MIN}`],
      lastBusyAgoSec: 40 * MIN,
    })
    expect(r.out).toContain('idle 40m of 60')
    expect(r.stopRequested).toBe(false)
  })

  it('a window that printed 2 minutes ago is busy with nobody attached (a working Claude)', () => {
    const r = run({
      windows: [`main:0 ${now() - 300 * MIN}`, `main:7 ${now() - 2 * MIN}`],
      lastBusyAgoSec: 70 * MIN,
    })
    expect(r.out).toContain('busy: window main:7 output 2m ago')
    expect(r.stopRequested).toBe(false)
  })

  it("the real workspace's idle processes are idle: a finished task's wrapper, its MCP server, Fly's agent", () => {
    const r = run({
      windows: [`main:1 ${now() - 300 * MIN}`],
      ps: REAL_IDLE_PS,
      lastBusyAgoSec: 70 * MIN,
    })
    expect(r.out).toContain('requesting stop')
    expect(r.stopRequested).toBe(true)
  })

  it.each([
    [
      'a fly command that is working',
      '30 21 flyctl /usr/local/bin/flyctl ssh console -a hermes-x',
      '30 flyctl',
    ],
    [
      'a node program that is not Claude',
      '31 21 node-MainThread node /home/ops/work/convert.js',
      '31 node-MainThread',
    ],
  ])('%s is still busy', (_what, line, said) => {
    const r = run({ ps: [...REAL_IDLE_PS, line], lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain(`busy: task running: ${said}`)
    expect(r.stopRequested).toBe(false)
  })

  it('a process not on the idle list is busy, as before', () => {
    const r = run({
      clients: [`/dev/pts/0 ${now() - 700 * MIN}`],
      ps: [...IDLE_PS, '99 12 sha256sum sha256sum -c manifest'],
      lastBusyAgoSec: 70 * MIN,
    })
    expect(r.out).toContain('busy: task running: 99 sha256sum')
    expect(r.stopRequested).toBe(false)
  })

  // 2026-12-16 to 12-23: the Supervisor's 5-minute tick starts in the same second as this script, was called a task
  // every time, and the Machine never stopped.
  const TICK_PS = [
    ...REAL_IDLE_PS,
    '50 1 sh /bin/sh -c /opt/ops/bin/ops-supervisor >> /home/ops/logs/monitor.log 2>&1',
    '51 50 ops-supervisor /bin/bash /opt/ops/bin/ops-supervisor',
    '52 51 python python -m document_deliverables.support.still_ours held ROW',
    '53 51 git git fetch origin main',
    '54 1 ops-claude-fail /bin/bash /opt/ops/bin/ops-claude-failover',
  ]
  const quiet = { windows: [`main:0 ${now() - 300 * MIN}`], lastBusyAgoSec: 70 * MIN }
  const YOUNG = { 50: 1, 51: 1, 52: 0, 53: 0, 54: 1 }

  it('a cron tick that just started, and what it started, does not keep the Machine up', () => {
    const r = run({ ...quiet, ps: TICK_PS, ages: YOUNG })
    expect(r.out).toContain('idle 70m; requesting stop')
    expect(r.stopRequested).toBe(true)
  })

  it('a Supervisor still running after a minute is work: a lead, or an install', () => {
    const r = run({ ...quiet, ps: TICK_PS, ages: { ...YOUNG, 51: 300 } })
    expect(r.out).toContain('busy: task running: 51 ops-supervisor')
    expect(r.stopRequested).toBe(false)
  })

  // Every script the workspace schedules, by each name it has, told by the crontab and never by a list in the script.
  it.each([
    ['ops-monitor', 'ops-monitor'],
    ['ops-supervisor', 'ops-supervisor'],
    ['ops-task-nudge', 'ops-task-nudge'],
    ['ops-library-kee', 'ops-library-keeper'],
    ['ops-idle-stop', 'ops-idle-stop'],
  ])('a young %s started by the schedule is a tick', (comm, name) => {
    const ps = [...REAL_IDLE_PS, `51 1 ${comm} /bin/bash /opt/ops/bin/${name}`]
    expect(run({ ...quiet, ps, ages: { 51: 1 } }).stopRequested).toBe(true)
    expect(run({ ...quiet, ps, ages: { 51: 61 } }).stopRequested).toBe(false)
  })

  // MUTATION: tell a tick by the 15 characters of ps alone. On smd-ops's schedule ops-coordinator-tick is one, and a
  // client's request a second old, ops-coordinator-run, shows the same 15.
  it.each(['ops-coordinator-run', 'ops-coordinator-take', 'ops-workrunner-run'])(
    'a running request is never taken for the tick whose first 15 characters it shares: %s',
    (name) => {
      const at = (script: string) => [
        ...REAL_IDLE_PS,
        `51 1 ${script.slice(0, 15)} /bin/bash /opt/ops/bin/${script} ROW 1`,
      ]
      const said = run({ ...quiet, image: 'crontab', ps: at(name), ages: { 51: 1 } })
      expect(said.out).toContain(`busy: task running: 51 ${name.slice(0, 15)}`)
      expect(said.stopRequested).toBe(false)
      const tick = run({
        ...quiet,
        image: 'crontab',
        ps: at('ops-coordinator-tick'),
        ages: { 51: 1 },
      })
      expect(tick.stopRequested).toBe(true)
    }
  )

  it('with no crontab to read, or a schedule switched off, nothing is a tick: the Machine stays up', () => {
    expect(run({ ...quiet, crontab: null, ps: TICK_PS, ages: YOUNG }).out).toContain('task running')
    const r = run({ ...quiet, off: 'ops-supervisor', ps: TICK_PS, ages: YOUNG })
    expect(r.out).toContain('busy: task running: 51 ops-supervisor')
  })

  // MUTATION: tell a tick by a script's path among the words alone, not by the process's own name too.
  it('a program that is handed a tick as a file is work, not the tick', () => {
    const ps = [...REAL_IDLE_PS, '51 1 vim vim /opt/ops/bin/ops-supervisor']
    expect(run({ ...quiet, ps, ages: { 51: 1 } }).out).toContain('busy: task running: 51 vim')
  })

  it('a program a schedule only happens to run is no tick of ours', () => {
    const crontab = `${schedule()}23 3 * * * find /home/ops/archive -delete\n`
    const ps = [...REAL_IDLE_PS, '70 1 find find /home/ops/work -name x']
    expect(run({ ...quiet, crontab, ps, ages: { 70: 1 } }).stopRequested).toBe(false)
  })

  it('work beside a young tick is still busy', () => {
    const r = run({ ...quiet, ps: [...TICK_PS, '60 1 loop.sh /bin/bash loop.sh'], ages: YOUNG })
    expect(r.out).toContain('busy: task running: 60 loop.sh')
    expect(r.stopRequested).toBe(false)
  })

  it.each(['monitor-20270101T000000-1-ROWA.md', 'task-monitor-20270101T000000-1-ROWA.md'])(
    'an open firm request keeps the Machine up between its lead runs: %s',
    (name) => {
      const r = run({ ...quiet, inbox: [name], heldRows: ['ROWB'] })
      expect(r.out).toContain('busy: firm request open ROWA')
      expect(r.stopRequested).toBe(false)
    }
  )

  it('a request a person holds does not: the Supervisor does nothing for it', () => {
    const r = run({
      ...quiet,
      inbox: ['task-monitor-20270101T000000-1-ROWA.md', 'task-20270101T000000-1.md'],
      heldRows: ['ROWA'],
    })
    expect(r.stopRequested).toBe(true)
  })

  it('a request waiting for the firm to approve more drafting does not; one its seat paused does', () => {
    const inbox = ['monitor-20270101T000000-1-ROWA.md']
    expect(run({ ...quiet, inbox, stopped: { ROWA: 'awaiting_approval' } }).stopRequested).toBe(
      true
    )
    const paused = run({ ...quiet, inbox, stopped: { ROWA: 'seat_paused' } })
    expect(paused.out).toContain('busy: firm request open ROWA')
    expect(paused.stopRequested).toBe(false)
  })

  it('a live lock is busy, as before', () => {
    const r = run({ livePidLock: true, lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain('busy: lock chronology.lock')
    expect(r.stopRequested).toBe(false)
  })

  it('a Machine up less than IDLE_MINUTES is busy, as before', () => {
    const r = run({ uptimeSec: 20 * MIN, lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain('busy: up 1200s')
    expect(r.stopRequested).toBe(false)
  })

  it('tmux running but failing to answer is busy: cannot evaluate is never idle', () => {
    const r = run({ tmux: 'error', lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain('busy: tmux cannot be queried')
    expect(r.stopRequested).toBe(false)
  })

  it('no tmux server leaves the decision to the other rules, as before', () => {
    const busy = run({
      tmux: 'noserver',
      ps: [...IDLE_PS, '99 12 sha256sum sha256sum -c manifest'],
      lastBusyAgoSec: 70 * MIN,
    })
    expect(busy.out).toContain('busy: task running: 99 sha256sum')
    const idle = run({ tmux: 'noserver', lastBusyAgoSec: 70 * MIN })
    expect(idle.out).toContain('idle 70m; requesting stop')
    expect(idle.stopRequested).toBe(true)
  })

  it('writes stop-requested only after a full IDLE_MINUTES of idle runs', () => {
    const quiet = { windows: [`main:0 ${now() - 300 * MIN}`] }
    expect(run({ ...quiet, lastBusyAgoSec: 50 * MIN }).stopRequested).toBe(false)
    expect(run({ ...quiet, lastBusyAgoSec: 59 * MIN + 30 }).stopRequested).toBe(false)
    const r = run({ ...quiet, lastBusyAgoSec: 60 * MIN + 5 })
    expect(r.out).toContain('idle 60m; requesting stop')
    expect(r.stopRequested).toBe(true)
  })

  // The library keeper (bin/ops-library-keeper, hourly): a pass runs up to 20 minutes an invocation, and a
  // workspace whose first pass is not done keeps waking for it. Measured 2026-12-21 on a firm of 880 matters:
  // listing 22 minutes, judging about 1,800 candidates 13 minutes, each submit about 35 seconds.
  it('a library keeper mid-pass is busy: the Machine never stops under it', () => {
    const r = run({
      windows: [`main:0 ${now() - 300 * MIN}`],
      ps: [
        ...IDLE_PS,
        '40 14 ops-library-kee /bin/bash /opt/ops/bin/ops-library-keeper',
        '41 40 python /home/ops/dev/ss-console/operator/runners/tasks/.venv/bin/python -m document_deliverables.support.stock_keeper run /home/ops/workrunner',
      ],
      lastBusyAgoSec: 70 * MIN,
    })
    expect(r.out).toContain('busy: task running: 40 ops-library-kee')
    expect(r.stopRequested).toBe(false)
  })

  it('a library keeper whose pass is fresh exits at once, so it does not keep the Machine up', () => {
    const root = mkdtempSync(join(tmpdir(), 'ops-keeper-'))
    dirs.push(root)
    const home = join(root, 'home')
    const reg = join(root, 'repo', 'operator', 'ops-machine')
    mkdirSync(reg, { recursive: true })
    mkdirSync(join(home, 'workrunner', 'library-keeper'), { recursive: true })
    const ws = { app: 'ops-x', seat_app: 'hermes-x', workrunner: { stock_keeper: true } }
    writeFileSync(join(reg, 'workspaces.json'), JSON.stringify({ workspaces: { x: ws } }))
    writeFileSync(
      join(home, 'workrunner', 'library-keeper', 'pass.json'),
      // A pass of every kind under the rules as they are (the rules file's digest, read with no import).
      JSON.stringify({ complete_at: now() - 3600, started: 0, whole: true, rules: rulesDigest() })
    )
    // The checkout's code, with the contract package the task venv installs; the switch from the fake registry.
    const op = join(REPO_ROOT, 'operator')
    const py = join(root, 'python')
    writeFileSync(
      py,
      `#!/bin/bash\nexport PYTHONPATH="${op}:${op}/runners/tasks:${op}/connectors/_contract"\ncd "${op}"\nexec python3 "$@"\n`
    )
    chmodSync(py, 0o755)
    const started = Date.now()
    const out = execFileSync('bash', [KEEPER], {
      env: {
        PATH: process.env.PATH,
        HOME: home,
        OPS_REPO: join(root, 'repo'),
        OPS_RUN: join(REPO_ROOT, 'operator', 'ops-machine', 'run'),
        OPS_PY: py,
        OPS_SEAT_APP: 'hermes-x',
      },
      encoding: 'utf8',
    })
    expect(out).toContain('rc=0 stock keeper: fresh')
    expect(Date.now() - started).toBeLessThan(5000)
    expect(readFileSync(join(home, 'workrunner', 'library-keeper', 'pass.json'), 'utf8')).toContain(
      'complete_at'
    )
    // It has exited: nothing of it is in the process table, and the idle hour runs out as before.
    const r = run({ windows: [`main:0 ${now() - 300 * MIN}`], lastBusyAgoSec: 70 * MIN })
    expect(r.out).toContain('idle 70m; requesting stop')
    expect(r.stopRequested).toBe(true)
  })
})
