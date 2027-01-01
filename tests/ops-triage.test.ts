/**
 * ops-triage emails the agent's own Subject line, not whatever ss-env printed.
 *
 * `operator/ops-machine/bin/ops-triage` runs the triage agent through
 * `ss-env`, which wraps `infisical run`. Infisical writes
 * `INF Injecting N Infisical secrets into your application process` to STDERR
 * even under `--silent`. The first version captured the agent with `2>&1`, so
 * that line became line 1 of the report, `head -1` never matched
 * "[SMD Ops] Triage", and from at least 2026-10-17 every triage email went out
 * titled "report (format not followed)", hiding "N need you" from the subject
 * the Captain reads. These tests run the real script against a fake HOME whose
 * `ss-env` reproduces that stderr line, and read what would have been sent.
 *
 * GIT_* IS STRIPPED and `git` is a stub: the script fetches and detaches its
 * repo clone, and this fixture must never touch the real repository.
 */
import { type ChildProcess, execFileSync, spawn, spawnSync } from 'node:child_process'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const SCRIPT = join(REPO_ROOT, 'operator', 'ops-machine', 'bin', 'ops-triage')

const INFISICAL_LINE =
  '\u001b[90m3:47PM\u001b[0m \u001b[32mINF\u001b[0m Injecting 93 Infisical secrets into your application process'

const WORK_HEALTH_BODY = `Subject: [SMD Work] 2 need attention (1 new)

- smd-staging: something new
`

const homes: string[] = []
const holders: ChildProcess[] = []
afterEach(() => {
  while (holders.length) holders.pop()!.kill('SIGKILL')
  for (const home of homes)
    for (const pid of existsSync(join(home, 'bg-pids'))
      ? readFileSync(join(home, 'bg-pids'), 'utf8').trim().split('\n')
      : [])
      try {
        process.kill(Number(pid), 'SIGKILL')
      } catch {
        // already gone
      }
  while (homes.length) rmSync(homes.pop()!, { recursive: true, force: true })
})

/** Hold <lock> as a stuck earlier run would, saying it has held it since <since> (epoch seconds). */
async function holdLock(lock: string, since: number): Promise<ChildProcess> {
  const code = [
    'import fcntl, os, sys, time',
    'fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)',
    'fcntl.flock(fd, fcntl.LOCK_EX)',
    'os.ftruncate(fd, 0)',
    'os.write(fd, f"{os.getpid()} {sys.argv[2]}\\n".encode())',
    'print("ready", flush=True)',
    'time.sleep(60)',
  ].join('\n')
  const holder = spawn('python3', ['-c', code, lock, String(since)], {
    stdio: ['ignore', 'pipe', 'inherit'],
  })
  holders.push(holder)
  await new Promise<void>((resolve, reject) => {
    holder.stdout.once('data', () => resolve())
    holder.once('exit', () => reject(new Error('the lock holder exited')))
  })
  return holder
}

/** Run ops-triage once against a fake HOME. `agentOut`/`agentErr` are what the
 *  fake `claude` prints. Returns the fake HOME, whether or not anything was sent. */
/** What the fake workspace size check prints and its exit status. */
interface SizeCheck {
  out: string
  rc: number
}
const SIZE_OK: SizeCheck = {
  out: 'PASS size ops-x m1 (started): performance-8x, 16384 MB as authored',
  rc: 0,
}

function runTriageSilently(
  agentOut: string,
  agentErr = '',
  opts: {
    size?: SizeCheck
    home?: string
    miss?: { out: string; rc: number }
    agentRc?: number
    expectExit?: number
  } = {}
): string {
  const home = opts.home ?? mkdtempSync(join(tmpdir(), 'ops-triage-'))
  if (!opts.home) homes.push(home)
  for (const d of ['bin', 'fakebin', 'dev/ss-console/operator'])
    mkdirSync(join(home, d), { recursive: true })
  writeFileSync(join(home, 'wh-body.txt'), WORK_HEALTH_BODY)
  writeFileSync(join(home, 'agent-out.txt'), agentOut)
  writeFileSync(join(home, 'agent-err.txt'), agentErr)
  writeFileSync(join(home, 'agent-rc.txt'), String(opts.agentRc ?? 0))
  const size = opts.size ?? SIZE_OK
  writeFileSync(join(home, 'size-out.txt'), size.out)
  writeFileSync(join(home, 'size-rc.txt'), String(size.rc))
  const miss = opts.miss ?? { out: 'COLLECTED nothing new', rc: 0 }
  writeFileSync(join(home, 'miss-out.txt'), miss.out)
  writeFileSync(join(home, 'miss-rc.txt'), String(miss.rc))

  // ss-env: infisical's stderr line first, then the wrapped command, faked.
  // Every send appends its subject to sent-all; sent-subject is the last one.
  const ssEnv = `#!/bin/bash
printf '%s\\n' "$(cat "$HOME/infisical-line")" >&2
if [ "$1" = python3 ] && [ "$2" = bin/work-health.py ]; then
  echo work-health >> "$HOME/order-log"
  # A command that outlives the run, as fly's background agent does.
  [ -f "$HOME/spawn-child" ] && { sleep 30 </dev/null >/dev/null 2>&1 & echo $! >> "$HOME/bg-pids"; }
  cat "$HOME/wh-body.txt"; exit 0
fi
if [ "$1" = bash ] && [ "\${2##*/}" = ops-workspace-size ] && [ "$3" = check ]; then
  cat "$HOME/size-out.txt"; exit "$(cat "$HOME/size-rc.txt")"
fi
if [ "$1" = python3 ] && [ "$2" = bin/miss-collect.py ]; then cat "$HOME/miss-out.txt"; exit "$(cat "$HOME/miss-rc.txt")"; fi
if [ "$1" = claude ]; then printf '%s\\n' "$#" > "$HOME/agent-argc"; cat > "$HOME/agent-stdin"; cat "$HOME/agent-out.txt"; cat "$HOME/agent-err.txt" >&2; exit "$(cat "$HOME/agent-rc.txt")"; fi
if [ "$1" = python3 ] && [ "$2" = - ]; then
  cat >/dev/null
  printf '%s' "$3" > "$HOME/sent-subject"; cp "$4" "$HOME/sent-body"; printf '%s\\n' "$3" >> "$HOME/sent-all"
  echo "resend 200"; exit 0
fi
echo "fake ss-env: unexpected $*" >&2; exit 99
`
  writeFileSync(join(home, 'infisical-line'), INFISICAL_LINE)
  writeFileSync(join(home, 'bin', 'ss-env'), ssEnv)
  chmodSync(join(home, 'bin', 'ss-env'), 0o755)
  writeFileSync(join(home, 'fakebin', 'git'), '#!/bin/bash\nexit 0\n')
  chmodSync(join(home, 'fakebin', 'git'), 0o755)
  // curl records every heartbeat ping; fly answers from files the test writes.
  writeFileSync(
    join(home, 'fakebin', 'curl'),
    '#!/bin/bash\nprintf "%s\\n" "$*" >> "$HOME/curl-log"\n'
  )
  chmodSync(join(home, 'fakebin', 'curl'), 0o755)
  writeFileSync(
    join(home, 'fakebin', 'fly'),
    `#!/bin/bash
case "$1 $2" in
  "machine list") printf '[{"state":"%s"}]' "$(cat "$HOME/fly-state" 2>/dev/null || echo stopped)" ;;
  "ssh console") printf '%s\\n' "$*" >> "$HOME/fly-ssh-log"; echo ssh >> "$HOME/order-log"; cat "$HOME/fly-ssh-out.txt" 2>/dev/null ;;
esac
`
  )
  chmodSync(join(home, 'fakebin', 'fly'), 0o755)

  const env: Record<string, string> = {}
  for (const [k, v] of Object.entries(process.env))
    if (v !== undefined && !k.startsWith('GIT_')) env[k] = v
  env.HOME = home
  env.PATH = `${join(home, 'fakebin')}:${process.env.PATH ?? '/usr/bin:/bin'}`
  const run = spawnSync('bash', [SCRIPT], { env, stdio: 'pipe' })
  if (run.status !== (opts.expectExit ?? 0)) {
    throw new Error(
      `ops-triage exited ${run.status}, expected ${opts.expectExit ?? 0}; log:\n` +
        execFileSync('bash', ['-c', 'cat "$1"/logs/*', '_', home]).toString()
    )
  }
  return home
}

/** Run ops-triage and return the subject and body handed to the sender. */
function runTriage(
  agentOut: string,
  agentErr = ''
): { subject: string; body: string; home: string } {
  const home = runTriageSilently(agentOut, agentErr)
  const subjectPath = join(home, 'sent-subject')
  if (!existsSync(subjectPath)) {
    throw new Error(
      `nothing sent; log:\n${execFileSync('bash', ['-c', 'cat "$1"/logs/*', '_', home]).toString()}`
    )
  }
  return {
    subject: readFileSync(subjectPath, 'utf8'),
    body: readFileSync(join(home, 'sent-body'), 'utf8'),
    home,
  }
}

const REPORT = `Subject: [SMD Ops] Triage: 1 handled, 2 need you

NEEDS YOU (2)
- a&p: one.
`

describe('ops-triage report subject', () => {
  it('uses the agent Subject line even though ss-env writes to stderr', () => {
    const { subject, body } = runTriage(REPORT)
    expect(subject).toBe('[SMD Ops] Triage: 1 handled, 2 need you')
    expect(body).not.toContain('Infisical')
    expect(body).not.toContain('\u001b[')
    expect(body).not.toMatch(/^Subject:/m)
    expect(body.startsWith('NEEDS YOU (2)')).toBe(true)
  })

  it('finds the Subject line when the agent prints something before it', () => {
    const { subject, body } = runTriage(`Done investigating.\n\n${REPORT}`)
    expect(subject).toBe('[SMD Ops] Triage: 1 handled, 2 need you')
    expect(body).toContain('NEEDS YOU (2)')
    expect(body).not.toMatch(/^Subject:/m)
  })

  it('emails only NEEDS YOU and keeps FIXES for a session', () => {
    const report = [
      'Subject: [SMD Ops] Triage: 1 handled, 1 need you',
      '',
      'NEEDS YOU (1)',
      '- a&p: should we tell the firm.',
      '',
      'HANDLED (1)',
      '- a&p: nothing to do.',
      '',
      'FIXES (1)',
      '- change a file.',
      '  second line of it.',
      '',
    ].join('\n')
    const { subject, body, home } = runTriage(report)
    expect(subject).toBe('[SMD Ops] Triage: 1 handled, 1 need you')
    expect(body).toContain('should we tell the firm')
    expect(body).not.toContain('nothing to do')
    expect(body).not.toContain('change a file')
    const dir = join(home, 'state', 'fixes')
    const saved = readdirSync(dir).filter((f) => f.endsWith('.txt'))
    expect(saved).toHaveLength(1)
    expect(readFileSync(join(dir, saved[0]), 'utf8')).toContain('second line of it')
  })

  it.each(['0 need you', '0 needs you'])('sends nothing when the subject says %s', (count) => {
    const report = `Subject: [SMD Ops] Triage: 4 handled, ${count}\n\nHANDLED (4)\n- done.\n\nFIXES (1)\n- a fix.\n`
    const home = runTriageSilently(report)
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(readdirSync(join(home, 'state', 'fixes'))).toHaveLength(1)
    expect(readFileSync(join(home, 'state', 'triage-since'), 'utf8')).toMatch(/^20/)
  })

  it('sends nothing and commits the window when the subject omits the count and the body has no NEEDS YOU', () => {
    const report = 'Subject: [SMD Ops] Triage: 2 handled\n\nHANDLED (2)\n- one.\n- two.\n'
    const home = runTriageSilently(report)
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(readFileSync(join(home, 'state', 'triage-since'), 'utf8')).toMatch(/^20/)
  })

  it('reads the count from the NEEDS YOU heading when the subject omits it', () => {
    const report =
      'Subject: [SMD Ops] Triage: 2 handled\n\nNEEDS YOU (1)\n- seat: should we tell them.\n\nHANDLED (2)\n- one.\n'
    const { subject, body } = runTriage(report)
    expect(subject).toBe('[SMD Ops] Triage: 2 handled')
    expect(body).toContain('should we tell them')
  })

  it('skips an email whose body would be empty, and commits the window', () => {
    const report = 'Subject: [SMD Ops] Triage: 1 handled, 1 need you\n\nHANDLED (1)\n- one.\n'
    const home = runTriageSilently(report)
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(readFileSync(join(home, 'state', 'triage-since'), 'utf8')).toMatch(/^20/)
  })

  it('does not read 10 need you as 0', () => {
    const report = 'Subject: [SMD Ops] Triage: 0 handled, 10 need you\n\nNEEDS YOU (10)\n- x.\n'
    expect(runTriage(report).subject).toContain('10 need you')
  })

  it('still flags a report with no Subject line, and keeps the whole text', () => {
    const { subject, body } = runTriage('I could not finish.\n')
    expect(subject).toBe('[SMD Ops] Triage: report (format not followed)')
    expect(body).toContain('I could not finish.')
  })

  // 2026-12-04 review: a failed agent with empty stdout and only infisical's
  // banner on stderr used to fall to an empty email, commit the window and
  // ping healthy, so the new items were never triaged.
  it('keeps the window and fails when the agent exits non-zero without a report', () => {
    const home = mkdtempSync(join(tmpdir(), 'ops-triage-'))
    homes.push(home)
    writeFileSync(join(home, '.ops-hc-url'), 'https://hc.invalid/x')
    runTriageSilently('', '', { home, agentRc: 1, expectExit: 1 })
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(existsSync(join(home, 'state', 'triage-since'))).toBe(false)
    const pinged = readFileSync(join(home, 'curl-log'), 'utf8')
    expect(pinged).toContain('https://hc.invalid/x/fail')
    expect(pinged).not.toMatch(/hc\.invalid\/x\s*$/m)
  })

  // 2026-12-05: 141 KB of waiting fixes went to the agent as one argument, past the kernel's 128 KB cap
  // on a single argument; every run ended "Argument list too long" before the agent started and nothing
  // was triaged for over a day. The prompt now goes in on stdin.
  it('hands the agent its prompt on stdin, however many fixes are waiting', () => {
    const home = mkdtempSync(join(tmpdir(), 'ops-triage-'))
    homes.push(home)
    mkdirSync(join(home, 'state', 'fixes'), { recursive: true })
    const waiting = ('- WAITING-FIX-MARKER ' + 'x'.repeat(180) + '\n').repeat(1000)
    writeFileSync(join(home, 'state', 'fixes', 'old.txt'), waiting)
    runTriageSilently(REPORT, '', { home })
    const stdin = readFileSync(join(home, 'agent-stdin'), 'utf8')
    expect(stdin.length).toBeGreaterThan(128 * 1024)
    expect(stdin).toContain('WAITING-FIX-MARKER')
    expect(stdin).toContain("You are SMD's ops triage agent")
    // No argument carries the prompt: every argument is a short flag or tool name.
    expect(Number(readFileSync(join(home, 'agent-argc'), 'utf8'))).toBeLessThan(40)
    expect(readFileSync(join(home, 'sent-subject'), 'utf8')).toBe(
      '[SMD Ops] Triage: 1 handled, 2 need you'
    )
  })

  it('keeps the window when the agent exits non-zero with text but no Subject line', () => {
    const home = runTriageSilently('Stopped: budget reached.\n', '', {
      agentRc: 1,
      expectExit: 1,
    })
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(existsSync(join(home, 'state', 'triage-since'))).toBe(false)
  })

  it('handles a well-formed report as before even when the agent exits non-zero', () => {
    const home = runTriageSilently(REPORT, '', { agentRc: 1 })
    expect(readFileSync(join(home, 'sent-subject'), 'utf8')).toBe(
      '[SMD Ops] Triage: 1 handled, 2 need you'
    )
    expect(readFileSync(join(home, 'state', 'triage-since'), 'utf8')).toMatch(/^20/)
  })

  it('does not commit an empty-body report from an agent that exited non-zero', () => {
    const report = 'Subject: [SMD Ops] Triage: 1 handled, 1 need you\n\nHANDLED (1)\n- one.\n'
    const home = runTriageSilently(report, '', { agentRc: 1, expectExit: 1 })
    expect(existsSync(join(home, 'sent-subject'))).toBe(false)
    expect(existsSync(join(home, 'state', 'triage-since'))).toBe(false)
  })

  it('keeps agent stderr out of the email, naming the file only when it holds more than infisical', () => {
    const quiet = runTriage(REPORT)
    expect(quiet.body).not.toContain('agent stderr')
    const noisy = runTriage(REPORT, 'Error: tool budget exceeded\n')
    expect(noisy.subject).toBe('[SMD Ops] Triage: 1 handled, 2 need you')
    expect(noisy.body).not.toContain('tool budget exceeded')
    expect(noisy.body).toMatch(/agent stderr: 1 line\(s\) in .*triage-report-.*\.err/)
  })
})

// 2026-11-24: the A&P workspace ran at 2 shared CPUs and 4 GB all afternoon,
// authored 8 performance CPUs and 16 GB, and nothing said so. The triage runs
// bin/ops-workspace-size every hour and emails a wrong or unreadable size once.
describe('ops-triage workspace size', () => {
  const QUIET = 'Subject: [SMD Ops] Triage: 1 handled, 0 need you\n\nHANDLED (1)\n- one.\n'
  const WRONG: SizeCheck = {
    out:
      'FAIL size ops-x m1 (started): runs shared/2 CPU/4096 MB, authored performance-8x/16384 MB ' +
      '(performance/8 CPU); fix: operator/ops-machine/bin/ops-workspace resize x',
    rc: 1,
  }
  const sentAll = (home: string) =>
    existsSync(join(home, 'sent-all'))
      ? readFileSync(join(home, 'sent-all'), 'utf8').trim().split('\n')
      : []

  it('sends nothing when every workspace is at its authored size', () => {
    expect(sentAll(runTriageSilently(QUIET))).toEqual([])
  })

  it('emails a wrong size once, with the fix line, and not again while it stays the same', () => {
    const home = runTriageSilently(QUIET, '', { size: WRONG })
    expect(sentAll(home)).toEqual(['[SMD Ops] Workspace size or uptime: 1 wrong or unread'])
    expect(readFileSync(join(home, 'sent-body'), 'utf8')).toContain('ops-workspace resize x')
    runTriageSilently(QUIET, '', { size: WRONG, home })
    expect(sentAll(home)).toHaveLength(1)
  })

  it('emails again after the size was fixed and went wrong again', () => {
    const home = runTriageSilently(QUIET, '', { size: WRONG })
    runTriageSilently(QUIET, '', { home })
    expect(existsSync(join(home, 'state', 'workspace-size-reported'))).toBe(false)
    runTriageSilently(QUIET, '', { size: WRONG, home })
    expect(sentAll(home)).toHaveLength(2)
  })

  it('treats a check that fails without a FAIL line as unread, never as all clear', () => {
    const home = runTriageSilently(QUIET, '', { size: { out: '', rc: 2 } })
    expect(sentAll(home)).toEqual(['[SMD Ops] Workspace size or uptime: 1 wrong or unread'])
    expect(readFileSync(join(home, 'sent-body'), 'utf8')).toContain('exited 2 and said nothing')
  })

  it('still runs and emails the work-health triage beside a size email', () => {
    const home = runTriageSilently(REPORT, '', { size: WRONG })
    expect(sentAll(home)).toEqual([
      '[SMD Ops] Workspace size or uptime: 1 wrong or unread',
      '[SMD Ops] Triage: 1 handled, 2 need you',
    ])
  })
})

describe('ops-triage miss collector step', () => {
  const QUIET = 'Subject: [SMD Ops] Triage: 1 handled, 0 need you\n\nHANDLED (1)\n- one.\n'
  const TASK = '01KTJ0BX0000000000000000A1'
  const ITEM = JSON.stringify({
    op: 'save',
    seat: 'x',
    lane: 'drafting',
    job: TASK,
    kind: 'discovery_response',
    stage: 'find',
    code: 'served_none',
    sub: 'none_found',
    release: 'unknown',
  })
  const REPLAY = JSON.stringify({ op: 'replay', seat: 'x', lane: 'drafting', job: TASK })

  /** A fake HOME with a heartbeat URL, one workspace, and a queue. */
  function seeded(queue: string[], state: 'started' | 'stopped'): string {
    const home = mkdtempSync(join(tmpdir(), 'ops-triage-'))
    homes.push(home)
    mkdirSync(join(home, 'state'), { recursive: true })
    mkdirSync(join(home, 'dev/ss-console/operator/ops-machine'), { recursive: true })
    writeFileSync(join(home, '.ops-hc-url'), 'https://hc.invalid/x')
    writeFileSync(
      join(home, 'dev/ss-console/operator/ops-machine/workspaces.json'),
      JSON.stringify({ workspaces: { x: { app: 'ops-x', seat_app: 'hermes-x' } } })
    )
    writeFileSync(join(home, 'state', 'miss-queue.jsonl'), queue.map((q) => q + '\n').join(''))
    writeFileSync(join(home, 'fly-state'), state)
    return home
  }
  const pings = (home: string) => readFileSync(join(home, 'curl-log'), 'utf8')

  it('runs the collector every hour and a failed collector pings the heartbeat /fail', () => {
    const ok = runTriageSilently(QUIET, '', { home: seeded([], 'stopped') })
    expect(pings(ok)).not.toContain('/fail')
    expect(readFileSync(join(ok, 'state', 'miss-collect.out'), 'utf8')).toContain('COLLECTED')
    const bad = runTriageSilently(QUIET, '', {
      home: seeded([], 'stopped'),
      miss: { out: '', rc: 1 },
    })
    expect(pings(bad)).toContain('https://hc.invalid/x/fail')
  })

  it('never wakes a stopped workspace: its queued work stays queued', () => {
    const home = runTriageSilently(QUIET, '', { home: seeded([ITEM, REPLAY], 'stopped') })
    expect(existsSync(join(home, 'fly-ssh-log'))).toBe(false)
    const left = readFileSync(join(home, 'state', 'miss-queue.jsonl'), 'utf8')
      .trim()
      .split('\n')
    expect(left).toHaveLength(2)
  })

  it('hands queued work to a running workspace and keeps each replay result', () => {
    const home = seeded([ITEM, REPLAY], 'started')
    writeFileSync(
      join(home, 'fly-ssh-out.txt'),
      `SAVED drafting ${TASK} job=no final=no\n` +
        `REPLAY drafting ${TASK} exit=2 release=img:abc1234 why=no_job_copy\n`
    )
    runTriageSilently(QUIET, '', { home })
    expect(readFileSync(join(home, 'state', 'miss-queue.jsonl'), 'utf8')).toBe('')
    const log = readFileSync(join(home, 'fly-ssh-log'), 'utf8')
    expect(log).toContain(`ops-case-save save drafting ${TASK} kind=discovery_response`)
    expect(readFileSync(join(home, 'state', 'miss-results.jsonl'), 'utf8')).toContain(
      `{"job":"${TASK}","exit":2,"release":"img:abc1234"}`
    )
  })

  it('runs at most one replay a run, after work-health, and keeps the rest queued', () => {
    const other = JSON.stringify({ op: 'replay', seat: 'x', lane: 'drafting', job: `${TASK}B` })
    const home = seeded([REPLAY, other, ITEM], 'started')
    writeFileSync(
      join(home, 'fly-ssh-out.txt'),
      `REPLAY drafting ${TASK} exit=0 release=img:abc1234\n`
    )
    runTriageSilently(QUIET, '', { home })
    const log = readFileSync(join(home, 'fly-ssh-log'), 'utf8')
    expect(log.match(/ops-case-replay/g)).toHaveLength(1)
    expect(log).toContain('ops-case-save save drafting')
    expect(readFileSync(join(home, 'state', 'miss-queue.jsonl'), 'utf8').trim()).toBe(other)
    const order = readFileSync(join(home, 'order-log'), 'utf8').trim().split('\n')
    expect(order[0]).toBe('work-health')
  })

  const triageLog = (home: string) =>
    readdirSync(join(home, 'logs'))
      .filter((f) => f.startsWith('triage-'))
      .map((f) => readFileSync(join(home, 'logs', f), 'utf8'))
      .join('')

  it('does nothing while an earlier run holds the triage lock, and says so: a /fail ping and a log line', async () => {
    // MUTATION: exit on a busy lock without the ping (as before 2026-12-09) and nobody is told.
    const home = seeded([REPLAY], 'started')
    const holder = await holdLock(
      join(home, 'state', 'triage.lock'),
      Math.floor(Date.now() / 1000) - 120
    )
    runTriageSilently(QUIET, '', { home })
    expect(existsSync(join(home, 'order-log'))).toBe(false)
    expect(existsSync(join(home, 'fly-ssh-log'))).toBe(false)
    expect(readFileSync(join(home, 'state', 'miss-queue.jsonl'), 'utf8').trim()).toBe(REPLAY)
    const held = `previous triage still running: lock held by pid ${holder.pid} since`
    expect(triageLog(home)).toContain(held)
    expect(pings(home)).toContain(`--data-raw ${held}`)
    expect(pings(home)).toContain('https://hc.invalid/x/fail')
    expect(pings(home)).not.toContain('past the')
  })

  it('says a lock held past 3 hours is stuck', async () => {
    const home = seeded([], 'stopped')
    await holdLock(join(home, 'state', 'triage.lock'), Math.floor(Date.now() / 1000) - 4 * 3600)
    runTriageSilently(QUIET, '', { home })
    expect(pings(home)).toMatch(
      /held by pid \d+ since \S+ \(240 minutes\), past the 180-minute bound/
    )
  })

  it('a command the run started that outlives it does not hold the lock', () => {
    // MUTATION: let the script's commands inherit the lock (fd 9 of the shell, before 2026-12-09)
    // and the leftover child holds it: the next hour finds it busy and runs nothing.
    const home = seeded([], 'stopped')
    writeFileSync(join(home, 'spawn-child'), '')
    runTriageSilently(QUIET, '', { home })
    expect(readFileSync(join(home, 'bg-pids'), 'utf8').trim()).not.toBe('') // the child is still running
    rmSync(join(home, 'order-log'))
    runTriageSilently(QUIET, '', { home })
    expect(readFileSync(join(home, 'order-log'), 'utf8')).toContain('work-health') // the next run ran
    expect(triageLog(home)).not.toContain('still running')
    expect(pings(home)).not.toContain('/fail')
  })

  it('emails once for a Coordinator tick stuck on its lock, again for the next one, and not for a slow one', async () => {
    // MUTATION: drop the --stuck step and only the tick's own log says client requests are not started.
    const home = seeded([], 'stopped')
    const lock = join(home, 'state', 'finisher-tick.lock')
    const hoursAgo = (h: number) => Math.floor(Date.now() / 1000) - h * 3600
    const SUBJECT = '[SMD Ops] Waiting client requests are not being started'
    const told = () =>
      (existsSync(join(home, 'sent-all')) ? readFileSync(join(home, 'sent-all'), 'utf8') : '')
        .split('\n')
        .filter((s) => s === SUBJECT).length

    const slow = await holdLock(lock, hoursAgo(0) - 600)
    runTriageSilently(QUIET, '', { home })
    expect(told()).toBe(0)
    slow.kill('SIGKILL')
    await new Promise((resolve) => slow.once('exit', resolve))

    const stuck = await holdLock(lock, hoursAgo(5))
    runTriageSilently(QUIET, '', { home })
    runTriageSilently(QUIET, '', { home })
    expect(told()).toBe(1)
    stuck.kill('SIGKILL')
    await new Promise((resolve) => stuck.once('exit', resolve))
    // A killed tick leaves its words in the lock file and holds nothing: not stuck.
    runTriageSilently(QUIET, '', { home })
    expect(told()).toBe(1)

    await holdLock(lock, hoursAgo(2))
    runTriageSilently(QUIET, '', { home })
    expect(told()).toBe(2)
  }, 60_000)

  it('drops a queued item whose ids are not plain tokens instead of running it', () => {
    const bad = JSON.stringify({ op: 'replay', seat: 'x', lane: 'drafting', job: "a'; touch x; '" })
    const home = runTriageSilently(QUIET, '', { home: seeded([bad], 'started') })
    expect(existsSync(join(home, 'fly-ssh-log'))).toBe(false)
  })
})
