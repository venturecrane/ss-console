/**
 * bin/ops-schedule: a Machine's cron schedule is the image's file, written whole to ~/.crontab at every boot, less
 * the lines a person switched off (2026-12-30; before it the entrypoint added five lines by name and rewrote a sixth).
 *
 * The real script on a temp home, with the real crontab files and the image's bin/ (its old-name links with it); only
 * the `crontab` command is a stand-in, first on PATH, which keeps the file it was given. The old image's own entrypoint rules are
 * run too, as they were, since a rollback puts them back over a file this script wrote.
 */
import { execFileSync, spawnSync } from 'node:child_process'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, afterEach, describe, expect, it } from 'vitest'
import { imageBin } from './_support/workspace-bin'

const OPS = join(fileURLToPath(new URL('..', import.meta.url)), 'operator', 'ops-machine')
const WORKSPACE = join(OPS, 'crontab-workspace')
const SMD_OPS = join(OPS, 'crontab')
const TICK = 'ops-supervisor'

const image = mkdtempSync(join(tmpdir(), 'ops-image-'))
const SCRIPT = join(imageBin(image), 'ops-schedule')
afterAll(() => rmSync(image, { recursive: true, force: true }))

const dirs: string[] = []
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})

/** Today's workspace volume, as the image before this one left it, its keeper line pointed by hand at the checkout. */
const OLD_VOLUME = `# A client ops workspace's schedule (smd-ops has its own, ./crontab).
PATH=/home/ops/bin:/opt/ops/bin:/usr/local/bin:/usr/bin:/bin
HOME=/home/ops
TZ=America/Phoenix
# Stop the Machine when nobody is attached and no job is running (see the script).
*/10 * * * * /opt/ops/bin/ops-idle-stop >> /home/ops/logs/idle-stop.log 2>&1
# Move a Claude session stuck at its account's usage limit to the other account.
* * * * * /opt/ops/bin/ops-claude-failover >> /home/ops/logs/claude-failover.log 2>&1
# Tell a handed-off task's session that stopped at its prompt with no outcome to carry on.
*/5 * * * * /opt/ops/bin/ops-task-nudge >> /home/ops/logs/task-nudge.log 2>&1
# The lead of a firm request, one look a tick.
*/5 * * * * /opt/ops/bin/ops-monitor >> /home/ops/logs/monitor.log 2>&1
23 * * * * /bin/bash /home/ops/dev/ss-console/operator/ops-machine/bin/ops-library-keeper >> /home/ops/logs/library-keeper.log 2>&1
`

function machine(volume: string | null, image = WORKSPACE) {
  const home = mkdtempSync(join(tmpdir(), 'ops-schedule-'))
  dirs.push(home)
  mkdirSync(join(home, 'fake'))
  const load = join(home, 'fake', 'crontab')
  writeFileSync(load, `#!/bin/sh\n[ ! -e "${home}/refuse" ] || exit 1\ncp "$1" "${home}/loaded"\n`)
  chmodSync(load, 0o755)
  if (volume !== null) writeFileSync(join(home, '.crontab'), volume)
  const run = (...args: string[]) => {
    const r = spawnSync('python3', [SCRIPT, ...args], {
      encoding: 'utf8',
      env: {
        PATH: `${join(home, 'fake')}:${process.env.PATH}`,
        HOME: home,
        OPS_SCHEDULE_FILE: image,
        PYTHONDONTWRITEBYTECODE: '1',
      },
    })
    return { rc: r.status, out: r.stdout + r.stderr }
  }
  const file = (name: string) =>
    existsSync(join(home, name)) ? readFileSync(join(home, name), 'utf8') : ''
  return { home, run, file }
}

/** The lines cron would run. */
const live = (text: string) => text.split('\n').filter((l) => /^[*0-9]/.test(l))
const imageLines = (image = WORKSPACE) => live(readFileSync(image, 'utf8'))
const kept = (home: string) => readdirSync(home).filter((f) => f.startsWith('.crontab.old-'))

describe('ops-schedule install', () => {
  it.each([
    ['a client workspace', WORKSPACE],
    ['smd-ops', SMD_OPS],
  ])('a fresh volume gets the whole of the image: %s', (_what, image) => {
    const m = machine(null, image)
    expect(m.run('install').rc).toBe(0)
    expect(live(m.file('.crontab'))).toEqual(imageLines(image))
    expect(m.file('loaded')).toBe(m.file('.crontab'))
    expect(statSync(join(m.home, '.crontab')).mode & 0o777).toBe(0o600)
    expect(kept(m.home)).toEqual([])
    expect(m.file('schedules-off')).toBe('')
  })

  it("today's volume becomes the image's schedule, its hand-pointed line with it, and the old file is kept", () => {
    const m = machine(OLD_VOLUME)
    expect(m.run('install').rc).toBe(0)
    expect(live(m.file('.crontab'))).toEqual(imageLines())
    expect(m.file('.crontab')).not.toContain('/home/ops/dev/ss-console')
    expect(kept(m.home).map((f) => m.file(f))).toEqual([OLD_VOLUME])
    expect(m.file('schedules-off')).toBe('')
  })

  it('a second boot changes nothing and keeps no second copy', () => {
    const m = machine(OLD_VOLUME)
    m.run('install')
    const first = m.file('.crontab')
    expect(m.run('install').rc).toBe(0)
    expect(m.file('.crontab')).toBe(first)
    expect(kept(m.home)).toHaveLength(1)
  })

  // MUTATION: drop the carry-over, and the deploy that brings this script starts what a person had stopped.
  it.each(['#', '# ', '## ', '  # '])(
    'a tick commented out in the old volume (%j) stays off, over this boot and the next',
    (mark) => {
      const m = machine(OLD_VOLUME.replace(/^(.*ops-monitor.*)$/m, `${mark}$1`))
      for (let boot = 0; boot < 3; boot++) {
        const r = m.run('install')
        expect(r.rc).toBe(0)
        expect(live(m.file('.crontab'))).toEqual(imageLines().filter((l) => !l.includes(TICK)))
      }
      expect(m.run('list').out).toMatch(/^off\tops-supervisor\t/m)
    }
  )

  // MUTATION: read a stop only where the five fields begin the comment. The old image kept each of these off.
  it.each([
    ['a note and a date before it', (l: string) => `# OFF 12-20: ${l}`],
    ['a note and a date with no colon', (l: string) => `# OFF 12-20 ${l}`],
    ['one word against the mark', (l: string) => `#off ${l}`],
    [
      'a command that starts with something else',
      (l: string) => `# ${l.replace('/opt/ops/bin/', 'cd /home/ops && /opt/ops/bin/')}`,
    ],
    ['days by name', (l: string) => `# paused ${l.replace('* * * /', '* * mon-fri /')}`],
  ])(
    'a stop written with %s holds, for every schedule of both Machines',
    (_what, stop) => {
      for (const image of [WORKSPACE, SMD_OPS]) {
        for (const line of imageLines(image)) {
          const m = machine(readFileSync(image, 'utf8').replace(line, stop(line)), image)
          for (let boot = 0; boot < 2; boot++) {
            m.run('install')
            expect(live(m.file('.crontab'))).toEqual(imageLines(image).filter((l) => l !== line))
          }
        }
      }
    },
    30_000
  )

  // MUTATION: read this script's own off lines as stops too.
  it('a name taken out of ~/schedules-off by hand is on again at the next boot', () => {
    const m = machine(null)
    m.run('install')
    m.run('off', TICK)
    writeFileSync(join(m.home, 'schedules-off'), '')
    m.run('install')
    expect(live(m.file('.crontab'))).toEqual(imageLines())
  })

  it('a live line that reaches its script another way is that schedule, so an old stop beside it is none', () => {
    const m = machine(
      `*/5 * * * * cd /home/ops && /opt/ops/bin/ops-monitor\n# old: */9 * * * * /opt/ops/bin/ops-monitor\n`
    )
    m.run('install')
    expect(live(m.file('.crontab'))).toEqual(imageLines())
  })

  it('every schedule can be stopped so, on both Machines, and only that one is off', () => {
    for (const image of [WORKSPACE, SMD_OPS]) {
      for (const line of imageLines(image)) {
        const m = machine(readFileSync(image, 'utf8').replace(line, `#${line}`), image)
        m.run('install')
        expect(live(m.file('.crontab'))).toEqual(imageLines(image).filter((l) => l !== line))
      }
    }
  }, 30_000)

  it('a note in words, a line of somebody else, and a stopped copy beside a live line are not stops', () => {
    const m = machine(
      `${OLD_VOLUME}# 5 to 10 minutes after ops-monitor ends, look at ops-idle-stop\n` +
        `#0 1 * * * /home/ops/own-script\n#*/9 * * * * /opt/ops/bin/ops-idle-stop\n`
    )
    m.run('install')
    expect(live(m.file('.crontab'))).toEqual(imageLines())
  })

  it('a live line that is no schedule of the image is said, not run', () => {
    const m = machine(`${OLD_VOLUME}0 1 * * * /home/ops/own-script\n`)
    expect(m.run('install').out).toContain('not carried over, no schedule of this image: 0 1 * * *')
    expect(m.file('.crontab')).not.toContain('own-script')
  })

  it('an image with no schedule in it, or a crontab that is refused, is an error, and nothing is lost', () => {
    const empty = machine(OLD_VOLUME, join(OPS, 'finisher', 'offline'))
    expect(empty.run('install').rc).toBe(1)
    expect(empty.file('.crontab')).toBe(OLD_VOLUME)
    const refused = machine(OLD_VOLUME)
    writeFileSync(join(refused.home, 'refuse'), '')
    expect(refused.run('install').rc).toBe(1)
    expect(kept(refused.home)).toHaveLength(1)
  })
})

describe('ops-schedule off and on', () => {
  it.each(['ops-supervisor', 'ops-monitor'])(
    'off takes effect at once and holds over reboots; on takes it back: %s',
    (name) => {
      const m = machine(null)
      m.run('install')
      expect(m.run('off', name)).toEqual({ rc: 0, out: `${TICK} is off\n` })
      expect(live(m.file('loaded')).some((l) => l.includes(TICK))).toBe(false)
      m.run('install')
      m.run('install')
      expect(live(m.file('loaded'))).toEqual(imageLines().filter((l) => !l.includes(TICK)))
      expect(m.run('ticks').out).not.toContain(TICK)
      expect(m.run('on', name)).toEqual({ rc: 0, out: `${TICK} is on\n` })
      m.run('install')
      expect(live(m.file('loaded'))).toEqual(imageLines())
    }
  )

  it('on clears a stop that was made by hand in the crontab, too', () => {
    const m = machine(null)
    m.run('install')
    writeFileSync(
      join(m.home, '.crontab'),
      m.file('.crontab').replace(/^(.*bin\/ops-task-nudge.*)$/m, '#$1')
    )
    expect(m.run('on', 'ops-task-nudge').rc).toBe(0)
    expect(live(m.file('loaded'))).toEqual(imageLines())
  })

  it('off by hand in the file, after a word and a comment, reads as written', () => {
    const m = machine(null)
    writeFileSync(join(m.home, 'schedules-off'), '# why\n\nops-monitor  # until the fix\nno-such\n')
    expect(m.run('install').out).toContain('names no-such, which this Machine does not schedule')
    expect(live(m.file('.crontab')).some((l) => l.includes(TICK))).toBe(false)
  })

  it('a name no schedule has is refused, and nothing changes', () => {
    const m = machine(null)
    m.run('install')
    const before = m.file('.crontab')
    expect(m.run('off', 'ops-supervisr').rc).toBe(2)
    expect(m.file('.crontab')).toBe(before)
    expect(existsSync(join(m.home, 'schedules-off'))).toBe(false)
  })

  it('every schedule has its own name', () => {
    for (const image of [WORKSPACE, SMD_OPS]) {
      const m = machine(null, image)
      m.run('install')
      const names = m
        .run('list')
        .out.trim()
        .split('\n')
        .map((l) => l.split('\t').slice(0, 2))
      expect(names).toHaveLength(imageLines(image).length)
      expect(names.every(([state]) => state === 'on')).toBe(true)
    }
  })

  it('ticks names the scheduled scripts by both names, and never a general program', () => {
    const at = (image: string) => {
      const m = machine(null, image)
      m.run('install')
      return m.run('ticks').out.trim().split('\n')
    }
    expect(at(WORKSPACE)).toEqual(
      expect.arrayContaining(['ops-supervisor', 'ops-monitor', 'ops-idle-stop'])
    )
    const smd = at(SMD_OPS)
    expect(smd).toEqual(expect.arrayContaining(['ops-coordinator-tick', 'ops-finisher-tick']))
    expect(smd).not.toContain('find')
  })
})

describe('a rollback to the image before', () => {
  /** That image's entrypoint, its rules for a volume crontab that already exists, as they were (paths aside). */
  const oldEntrypoint = (home: string, workspace: boolean) => {
    const add = (name: string, line: string) =>
      `grep -q ${name} "$T" || printf '%s\\n' '${line}' >> "$T"`
    const script = workspace
      ? add(
          'ops-monitor',
          '*/5 * * * * /opt/ops/bin/ops-monitor >> /home/ops/logs/monitor.log 2>&1'
        )
      : add('ops-finisher-tick', '*/2 * * * * /opt/ops/bin/ops-finisher-tick')
    execFileSync('bash', ['-c', script], {
      env: { T: join(home, '.crontab'), PATH: process.env.PATH },
    })
  }

  it.each([
    [WORKSPACE, 'ops-monitor', 'ops-supervisor'],
    [SMD_OPS, 'ops-finisher-tick', 'ops-coordinator-tick'],
  ])('its tick runs when it was on, and stays stopped when it was off (%s)', (image, old, name) => {
    const on = machine(null, image)
    on.run('install')
    oldEntrypoint(on.home, image === WORKSPACE)
    expect(live(on.file('.crontab')).filter((l) => l.includes(`/opt/ops/bin/${old}`))).toHaveLength(
      1
    )
    // and forward again: one line, by its new name
    on.run('install')
    expect(live(on.file('.crontab'))).toEqual(imageLines(image))

    const off = machine(null, image)
    off.run('off', name)
    oldEntrypoint(off.home, image === WORKSPACE)
    expect(live(off.file('.crontab')).some((l) => l.includes(old) || l.includes(name))).toBe(false)
  })
})

describe('the entrypoint', () => {
  const entry = readFileSync(join(OPS, 'entrypoint.sh'), 'utf8')

  it('installs the schedule as ops, with an empty environment, and boots on when it fails', () => {
    // Its own lines, run with stand-ins for the three programs they call. MUTATION: let a failure end the boot
    // (set -e), or leave the old crontab unloaded, and a Machine boots with no schedule or not at all.
    const from = entry.indexOf('rc=0\nrunuser -u ops -- env -i')
    const body = entry.slice(from, entry.indexOf('\nfi\n', from) + 4)
    const home = mkdtempSync(join(tmpdir(), 'ops-entry-'))
    dirs.push(home)
    for (const [name, rc] of [
      ['runuser', 7],
      ['crontab', 0],
    ] as const) {
      writeFileSync(
        join(home, name),
        `#!/bin/sh\necho "${name} $*" >> "${home}/calls"\nexit ${rc}\n`
      )
      chmodSync(join(home, name), 0o755)
    }
    writeFileSync(join(home, '.crontab'), OLD_VOLUME)
    const boot = spawnSync('bash', ['-euc', `HOME_DIR=${home}\n${body}\necho booted`], {
      encoding: 'utf8',
      env: { PATH: `${home}:${process.env.PATH}` },
    })
    expect(boot.stdout).toBe('booted\n')
    expect(boot.stderr).toContain('(exit 7)') // its own exit code, not that of the test on it
    expect(readFileSync(join(home, 'calls'), 'utf8').split('\n')).toEqual([
      `runuser -u ops -- env -i HOME=${home} PATH=/opt/ops/bin:/usr/bin:/bin /opt/ops/bin/ops-schedule install`,
      `crontab -u ops ${home}/.crontab`,
      '',
    ])
  })
})
