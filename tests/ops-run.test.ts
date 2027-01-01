/**
 * operator/ops-machine/run, the launcher, and what the workspace's image may say about the checkout.
 *
 * The image changes only when it is deployed; the checkout on the volume moves by itself. A script baked into the
 * image that names a module or a folder of the checkout's packages breaks the day that package is renamed, on a
 * Machine nobody redeployed. So the image asks the launcher by a name that stays, and only the launcher, which moves
 * with the packages, says where they are (2026-12-30).
 */
import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  readlinkSync,
  rmSync,
  statSync,
  lstatSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, afterEach, describe, expect, it } from 'vitest'
import { imageBin, oldNames } from './_support/workspace-bin'

const OP = join(fileURLToPath(new URL('..', import.meta.url)), 'operator')
const OPS = join(OP, 'ops-machine')
const BIN = join(OPS, 'bin')
const RUN = join(OPS, 'run')
const DOCKERFILE = readFileSync(join(OPS, 'Dockerfile'), 'utf8')

const dirs: string[] = []
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true })
})

/** Every file the Dockerfile copies into the image, and the Dockerfile. */
function baked(): string[] {
  const copied = [...DOCKERFILE.matchAll(/^COPY\s+(?!--)(\S+)\s+\S+$/gm)].map((m) =>
    join(OPS, m[1])
  )
  const files = copied.flatMap((p) =>
    statSync(p).isDirectory()
      ? readdirSync(p, { recursive: true, withFileTypes: true })
          .filter((e) => e.isFile())
          .map((e) => join(e.parentPath, e.name))
      : [p]
  )
  return [join(OPS, 'Dockerfile'), ...files]
}

/** What names a program of the checkout, read off the tree as it is: a new or a renamed module is covered unasked. */
const SYSTEM = 'document_deliverables'
/** Each name a program of it is called by, and the folder it is in: its own, and the three it had until 2026-12-30. */
const PACKAGES: Record<string, string> = {
  [SYSTEM]: SYSTEM,
  eight: SYSTEM,
  workrunner: `${SYSTEM}/runs`,
  workrunner_adapters: `${SYSTEM}/support`,
}
function forbidden(): RegExp[] {
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const children = (dir: string) =>
    readdirSync(dir, { withFileTypes: true })
      .filter((e) => !/^(__pycache__|\..*)$/.test(e.name))
      .map((e) => e.name)
  const modules = (dir: string): string[] =>
    readdirSync(dir, { recursive: true, withFileTypes: true })
      .filter(
        (e) => e.isFile() && e.name.endsWith('.py') && !/^(__init__|conftest)\.py$/.test(e.name)
      )
      .map((e) => e.name)
  const all = Object.keys(PACKAGES).join('|')
  return [
    // a folder of theirs by its path, or a module as python is told it
    new RegExp(`operator/(?:${all})\\b`),
    new RegExp(`(?:-m|import|from)\\s+["']?(?:${all})\\b(?!\\s*:)`),
    // a child of one of them: eight/pages, workrunner_adapters.seat_task
    ...Object.entries(PACKAGES).map(([pkg, at]) => {
      const names = new Set(children(join(OP, at)).flatMap((n) => [n, n.replace(/\.\w+$/, '')]))
      return new RegExp(`(?<![\\w-])${pkg}[./](?:${[...names].map(esc).join('|')})\\b`)
    }),
    // one of their files by its bare name
    new RegExp(`(?<![\\w-])(?:${[...new Set(modules(join(OP, SYSTEM)))].map(esc).join('|')})\\b`),
    /\b(?:workrunner_adapters|document_deliverables)\b/,
    /\brunners\/(?:jobs|tasks)\b/,
    /\bcandidates\.py\b/,
    /\bpacks\/\w+/,
  ]
}

function named(text: string): string[] {
  const rules = forbidden()
  return text.split('\n').flatMap((line, i) => {
    const hit = rules.map((r) => r.exec(line)?.[0]).find(Boolean)
    return hit ? [`${i + 1}: ${hit}`] : []
  })
}

describe('the image names no module and no folder of the checkout', () => {
  it('no file baked into it does, comments and all', () => {
    const files = baked()
    expect(files.length).toBeGreaterThan(30) // the COPY lines were read
    expect(files.map((f) => relative(OPS, f))).toEqual(
      expect.arrayContaining(['entrypoint.sh', 'crontab', 'bin/ops-supervisor', 'bin/walled-agent'])
    )
    const found = files.flatMap((f) =>
      named(readFileSync(f, 'utf8')).map((hit) => `${relative(OPS, f)}:${hit}`)
    )
    expect(found).toEqual([])
  })

  it.each([
    'exec "$PY" -m eight.supervisor "$@"',
    'exec "$PY" -m document_deliverables.supervisor "$@"',
    '# the roles (document_deliverables/pages) say so',
    'python3 "$REPO/operator/eight/plumbing/take.py"',
    '# the roles (eight/pages) say so',
    'from workrunner.core.declaration import load',
    'PYTHONPATH="$REPO/operator:$REPO/operator/runners/jobs"',
    '"$PY" -m workrunner_adapters.stock_keeper run',
    '# (seat_doorway.py writes it first)',
    'python3 "$REPO/operator/ops-machine/finisher/candidates.py"',
    'load(Path("packs/general/kinds/as_asked/kind.toml"))',
    'cd "$REPO/operator/workrunner" && ls',
  ])('a line that does is found: %s', (line) => {
    expect(named(line)).toHaveLength(1)
  })

  it.each([
    'for l in "$HOME"/state/monitor/eight/*/lock "$HOME"/workrunner/*/ready/lock; do',
    '.eight.ready_made[]? | select(.routine == $k)',
    'needs_smd:workrunner_checkout_stuck',
    'OPS_WORK = "/home/ops/workrunner/"',
    '~/workrunner/<job>/matter',
  ])('a stored name is none of them: %s', (line) => {
    expect(named(line)).toEqual([])
  })
})

describe('the launcher', () => {
  /** `run <args>` with a python that says how it was called. */
  function run(args: string[], env: Record<string, string> = {}) {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-'))
    dirs.push(d)
    const py = join(d, 'python')
    writeFileSync(py, '#!/bin/sh\necho "$PYTHONPATH|$PWD|$*"\n')
    chmodSync(py, 0o755)
    const r = spawnSync(RUN, args, {
      encoding: 'utf8',
      env: { PATH: process.env.PATH, HOME: d, OPS_PY: py, ...env },
    })
    return { rc: r.status, out: r.stdout.trim(), err: r.stderr.trim() }
  }
  const both = `${OP}:${OP}/runners/tasks`

  it.each([
    ['supervisor', 'document_deliverables.supervisor'],
    ['take', 'document_deliverables.plumbing.take'],
    ['task', 'document_deliverables.support.seat_task'],
    ['hand-over', 'document_deliverables.support.handed_stops'],
    ['library-keeper', 'document_deliverables.support.stock_keeper'],
    ['case-class', 'document_deliverables.support.case_class'],
  ])('%s runs its module, which is there, with its words as given', (name, module) => {
    expect(run([name, 'a b', '--x']).out).toBe(`${both}|${OP}|-m ${module} a b --x`)
    expect(existsSync(join(OP, `${module.replaceAll('.', '/')}.py`))).toBe(true)
  })

  it('the kind check sees the operator tree alone, as a step does', () => {
    expect(run(['lane-check', 'memo']).out).toBe(
      `${OP}|${OP}|-m document_deliverables.support.tasks_python --check-kind memo`
    )
  })

  it('a program it does not know is refused, exit 2, and nothing runs', () => {
    for (const args of [[], ['eight.supervisor'], ['path', 'x'], ['says']]) {
      const r = run(args)
      expect([r.rc, r.out]).toEqual([2, ''])
      expect(r.err).not.toBe('')
    }
  })

  it('the exit and the last words of a program are its own', () => {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-rc-'))
    dirs.push(d)
    writeFileSync(join(d, 'python'), '#!/bin/sh\necho ENDED\nexit 7\n')
    chmodSync(join(d, 'python'), 0o755)
    const r = run(['supervisor'], { OPS_PY: join(d, 'python') })
    expect([r.rc, r.out]).toEqual([7, 'ENDED'])
  })

  it('no program under it writes one file without end: it fails by itself, and its caller carries on', () => {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-limit-'))
    dirs.push(d)
    const py = join(d, 'python')
    // The program starts a shell of its own, as an agent does, and that shell starts the one that never stops.
    const inner = `sh -c 'dd if=/dev/zero of="$OUT" bs=1024 count=64' 2>/dev/null; echo "child $?"`
    writeFileSync(
      py,
      `#!/bin/bash\nulimit -f\nbash -c '${inner.replaceAll("'", `'\\''`)}'\necho CARRIED ON\n`
    )
    chmodSync(py, 0o755)
    const out = join(d, 'big')
    const go = (env: Record<string, string>) =>
      run(['supervisor'], { OPS_PY: py, OUT: out, ...env })

    const [limit, child, last] = go({ OPS_FILE_LIMIT_KB: '8' }).out.split('\n')
    expect([limit, last]).toEqual(['8', 'CARRIED ON'])
    expect(child).toMatch(/^child [1-9]/)
    expect(statSync(out).size).toBeLessThanOrEqual(8 * 1024)
    // As it is set for real: over every file our own code makes, and an ordinary one is untouched.
    expect(go({}).out.split('\n')).toEqual([String(1024 * 1024), 'child 0', 'CARRIED ON'])
    expect(statSync(out).size).toBe(64 * 1024)
  })

  it('says where the venv is, in the checkout it is asked about', () => {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-repo-'))
    dirs.push(d)
    const at = (what: string) => run(['path', what], { OPS_REPO: d, OPS_PY: '' }).out
    for (const what of ['python', 'venv', 'lock', 'pins', 'stamp'])
      expect(at(what)).toMatch(`${d}/`)
    expect(at('python').startsWith(at('venv'))).toBe(true)
    expect(at('stamp').startsWith(at('venv'))).toBe(true)
    // what the Supervisor looks for in the process list is in that python's own path
    expect(at('python')).toContain(run(['in-use']).out)
    // and a run begun before the venv moved, which is on the old one until it ends
    expect('/home/ops/dev/ss-console/operator/runners/jobs/.venv/bin/python').toContain(
      run(['in-use']).out
    )
    expect(existsSync(run(['path', 'pins']).out)).toBe(true)
    expect(existsSync(join(OP, '..', run(['says', 'guide']).out))).toBe(true)
  })

  /** A checkout with these venvs, each python saying which it is; a stamp of "" is a venv whose making never ended. */
  function checkout(venvs: Record<string, string>): string {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-venvs-'))
    dirs.push(d)
    mkdirSync(join(d, 'operator', 'requirements'), { recursive: true })
    writeFileSync(join(d, 'operator', 'requirements', 'jobs.txt'), 'invented==2\n')
    for (const [name, stamp] of Object.entries(venvs)) {
      const venv = join(d, 'operator', 'runners', name, '.venv')
      mkdirSync(join(venv, 'bin'), { recursive: true })
      writeFileSync(join(venv, 'bin', 'python'), `#!/bin/sh\necho "${name} $*"\n`)
      chmodSync(join(venv, 'bin', 'python'), 0o755)
      if (stamp)
        writeFileSync(
          join(venv, '.jobs-pins.sha256'),
          createHash('sha256').update(stamp).digest('hex') + '\n'
        )
    }
    return d
  }
  const NOW = 'invented==2\n'
  const BEFORE = 'invented==1\n'

  // MUTATION: choose by whether a python is there, and the first case where a making failed part way is lost.
  it.each([
    [{ tasks: NOW, jobs: NOW }, 'tasks', false],
    [{ tasks: NOW }, 'tasks', false],
    [{ jobs: NOW }, 'jobs', true],
    [{ tasks: '', jobs: NOW }, 'jobs', true],
    [{ tasks: BEFORE, jobs: NOW }, 'jobs', true],
    [{ tasks: BEFORE, jobs: BEFORE }, 'tasks', true],
    [{ tasks: BEFORE }, 'tasks', true],
  ])(
    '%j: the programs run on %s, and it is said when it is not the one made for them: %s',
    (venvs, on, said) => {
      const env = { OPS_REPO: checkout(venvs), OPS_PY: '' }
      for (const name of ['supervisor', 'task', 'library-keeper', 'hand-over', 'take']) {
        const r = run([name, 'x'], env)
        expect(r.out).toMatch(new RegExp(`^${on} -m \\S+ x$`))
        expect(r.err.split('\n').filter(Boolean)).toHaveLength(said ? 1 : 0)
      }
      expect(run(['path', 'python'], env)).toMatchObject({
        out: expect.stringContaining(`/runners/${on}/.venv/bin/python`),
        err: '',
      })
      // the check is of the python the task will run with; where a venv is made is the new place always
      expect(run(['lane-check', 'memo'], env).out).toMatch(
        new RegExp(`^${on} -m \\S+ --check-kind memo$`)
      )
      for (const what of ['venv', 'stamp', 'lock'])
        expect(run(['path', what], env).out).toContain('/runners/tasks/')
    }
  )

  it('a checkout that cannot run a task says why, in one line', () => {
    const d = mkdtempSync(join(tmpdir(), 'ops-run-old-'))
    dirs.push(d)
    expect(run(['ready'])).toMatchObject({ rc: 0, out: '' })
    expect(run(['ready'], { OPS_REPO: d })).toMatchObject({
      rc: 1,
      out: 'checkout has no kind check (older than it)',
    })
  })

  it('says one tool, which is there', () => {
    const [, , module] = run(['says', 'tool']).out.split(' ')
    expect(existsSync(join(OP, `${module.replaceAll('.', '/')}.py`))).toBe(true)
  })

  // MUTATION: drop a name here, or ask in a script for one it does not have: the first image that asks finds out.
  it('knows every name the image asks for', () => {
    const asked = new Set<string>()
    for (const f of baked()) {
      for (const m of readFileSync(f, 'utf8').matchAll(
        /"\$(?:RUN|run)" ("?)([a-z][a-z-]*)\1( [a-z]+)?/g
      ))
        asked.add(m[2] === 'path' || m[2] === 'says' ? `${m[2]}${m[3]}` : m[2])
    }
    for (const w of readFileSync(join(BIN, 'ops-coordinator-run'), 'utf8').matchAll(
      /^\s*driver=(\S+)$/gm
    ))
      asked.add(w[1])
    expect(asked.size).toBeGreaterThan(12)
    // against a checkout with nothing in it: whatever a program then does, its name was known
    const nowhere = mkdtempSync(join(tmpdir(), 'ops-run-none-'))
    dirs.push(nowhere)
    const unknown = [...asked, 'no-such'].filter((name) =>
      /no program is named|^run (?:path|says) /.test(
        run(name.split(' '), { OPS_REPO: nowhere, PATH: '/usr/bin:/bin' }).err
      )
    )
    expect(unknown).toEqual(['no-such'])
  })
})

describe('a script with a new name', () => {
  const image = mkdtempSync(join(tmpdir(), 'ops-image-'))
  const bin = imageBin(image)
  afterAll(() => rmSync(image, { recursive: true, force: true }))

  it.each(oldNames())(
    '%s is a link the image makes to %s, and no file of the checkout',
    (old, now) => {
      expect(lstatSync(join(bin, old)).isSymbolicLink()).toBe(true)
      expect(readlinkSync(join(bin, old))).toBe(now) // beside it, so it holds wherever the folder is
      expect(lstatSync(join(BIN, now)).isFile()).toBe(true) // the real file, never a link to a link
      expect(existsSync(join(BIN, old))).toBe(false)
    }
  )

  it('the seven that were renamed are on the list, and git holds no link', () => {
    expect(oldNames()).toHaveLength(7)
    const links = readdirSync(BIN, { withFileTypes: true }).filter((f) => f.isSymbolicLink())
    expect(links).toEqual([])
  })

  it('a ~/bin copy by an old name is pointed at the image link, and a second boot is quiet', () => {
    const home = join(image, 'home-bin')
    mkdirSync(home)
    writeFileSync(join(home, 'ops-monitor'), 'a copy kept by hand')
    const sync = () =>
      spawnSync('bash', [join(bin, 'ops-home-bin-sync'), bin, home], { encoding: 'utf8' })
    expect(sync().stdout).toContain('ops-monitor now points at')
    expect(readlinkSync(join(home, 'ops-monitor'))).toBe(join(bin, 'ops-monitor'))
    expect(sync().stdout).toBe('')
  })

  /** Every command sudo lets anyone run, as it is typed, and as whom: the image's rules file, parsed. */
  function grants(): string[] {
    const alias: Record<string, string[]> = {}
    const given: string[] = []
    const list = (words: string[]) => words.join(' ').split(', ')
    for (const line of readFileSync(join(OPS, 'finisher', 'sudoers'), 'utf8').split('\n')) {
      const [head, ...rest] = line.trim().split(/\s+/)
      if (!head || head[0] === '#' || head.split('!')[0] === 'Defaults') continue
      if (head === 'Cmnd_Alias') alias[rest[0]] = list(rest.slice(2))
      else {
        const what = rest.slice(rest[1] === 'NOPASSWD:' ? 2 : 1)
        for (const w of list(what))
          for (const c of alias[w] ?? [w]) given.push(`${head} ${rest[0]} ${c}`)
      }
    }
    return given
  }

  // MUTATION: take one spelling of a denied folder out of the walled agent's settings.
  it("the walled agent's settings deny each folder of its own under both its user's names and both words", () => {
    const file = join(OPS, 'finisher', 'settings.json')
    const deny = (JSON.parse(readFileSync(file, 'utf8')) as { permissions: { deny: string[] } })
      .permissions.deny
    const other = (r: string, a: string, b: string) =>
      r.includes(a) ? r.replace(a, b) : r.replace(b, a)
    const own = deny.filter((r) => /\/home\/(walled|finisher)\//.test(r))
    expect(own.length).toBeGreaterThanOrEqual(16)
    for (const rule of own) {
      expect(deny).toContain(other(rule, '/home/walled/', '/home/finisher/'))
      expect(deny).toContain(other(rule, '/jobs/', '/tasks/'))
      expect(deny).toContain(other(rule, 'Write(', 'Edit('))
    }
  })

  // MUTATION: take the old spelling out of its alias. sudo matches the path as typed, never where a link leads.
  it('sudo lets each spelling through, as typed, to the same user, and nothing beside them', () => {
    const given = grants()
    const names = given.map((g) => g.replace(/ \*$/, ''))
    const of = (name: string) =>
      names.filter((g) => basename(g) === name).map((g) => g.slice(0, -name.length))
    // whatever is on the list: an old name has the very grants its script has
    const uneven = oldNames().filter(([old, now]) => of(old).join() !== of(now).join())
    expect({ given, uneven }).toEqual({
      given: [
        'ops ALL=(walled) /opt/ops/bin/walls',
        'ops ALL=(walled) /opt/ops/bin/finisher-walls',
        'ops ALL=(root) /opt/ops/bin/walled-agent *',
        'ops ALL=(root) /opt/ops/bin/workrunner-agent *',
      ],
      uneven: [],
    })
  })

  it("the agent's canary is keyed to real files, never to a link a new image could leave as it was", () => {
    const py = `import importlib.machinery as m, importlib.util as u, json, sys
l = m.SourceFileLoader("agent", sys.argv[1]); mod = u.module_from_spec(u.spec_from_loader("agent", l)); l.exec_module(mod)
print(json.dumps([str(k) for k in mod.KEYED]))`
    const r = spawnSync('python3', ['-B', '-c', py, join(BIN, 'walled-agent')], {
      encoding: 'utf8',
    })
    const keyed = (JSON.parse(r.stdout) as string[]).filter((k) => k.startsWith('/opt/ops/'))
    expect(keyed).toEqual([
      '/opt/ops/bin/walled-agent',
      '/opt/ops/walled/settings.json',
      '/opt/ops/walled/offline',
    ])
    expect(lstatSync(join(BIN, 'walled-agent')).isFile()).toBe(true)
  })
})

describe('the walled user', () => {
  const deny = (
    JSON.parse(readFileSync(join(OPS, 'finisher', 'settings.json'), 'utf8')) as {
      permissions: { deny: string[] }
    }
  ).permissions.deny

  // MUTATION: drop any one of these from settings.json. The paths are the agent's own config, where a run that could
  // write would give itself rights; both spellings, whether or not the old folder is there.
  const guarded = ['jobs/.config-*/**', 'tasks/.config-*/**', '.claude/**', '.claude.json']
  const cases = ['walled', 'finisher'].flatMap((user) =>
    ['Write', 'Edit'].flatMap((tool) => guarded.map((at) => `${tool}(//home/${user}/${at})`))
  )
  it.each(cases)('is refused %s', (rule) => {
    expect(deny.filter((d) => d === rule)).toEqual([rule])
  })

  it.each([
    'WebFetch',
    'WebSearch',
    'NotebookEdit',
    'Task',
    'Agent',
    'Read(//home/ops/**)',
    'Read(//etc/**)',
    'Read(//proc/**)',
    'Read(//var/lib/**)',
    'Read(//opt/**)',
    'Write(**/.claude/**)',
    'Edit(**/.claude/**)',
    'Bash(curl:*)',
    'Bash(wget:*)',
    'Bash(env:*)',
    'Bash(printenv:*)',
  ])('is refused %s, as before', (rule) => {
    expect(deny).toContain(rule)
  })

  it('and by nothing else than these rules', () => {
    expect(deny).toHaveLength(cases.length + 16)
  })

  /** The accounts the image makes: name and uid. */
  const accounts = () =>
    [...DOCKERFILE.matchAll(/useradd --uid (\d+) [^\n&\\]*?(\w+)\s*(?:\\|&|$)/gm)].map((m) => [
      m[2],
      m[1],
    ])

  /** Where a file of the image, or the launcher, still means the account by its old name. */
  const oldAccount = () =>
    [...baked(), RUN]
      .filter((f) => !['settings.json', 'walls'].includes(basename(f))) // the rules, and the check that it is gone
      .flatMap((f) =>
        (
          readFileSync(f, 'utf8').match(
            /\/home\/finisher\b|(?:-u|-o|-g|\bid|user=|group=|getpwnam\()\s*["']?finisher\b/g
          ) ?? []
        ).map((hit) => `${relative(OPS, f)}: ${hit}`)
      )

  it('is uid 1001 as it was, since the files on the volume are that number, and no file means it by its old name', () => {
    expect(accounts()).toContainEqual(['walled', '1001'])
    expect(accounts().map(([name]) => name)).not.toContain('finisher')
    expect(oldAccount()).toEqual([])
  })

  it("its task folder is the volume's, bound once", () => {
    // The entrypoint's own lines, with stand-ins for the programs only root can run.
    const entry = readFileSync(join(OPS, 'entrypoint.sh'), 'utf8')
    const from = entry.indexOf('  if id walled')
    const body = entry.slice(from, entry.indexOf('\n  fi\n', from) + 6)
    const d = mkdtempSync(join(tmpdir(), 'ops-mount-'))
    dirs.push(d)
    for (const name of ['id', 'install', 'mount', 'mountpoint', 'chown']) {
      const rc = name === 'mountpoint' ? `[ -e ${d}/bound ]` : 'exit 0'
      writeFileSync(join(d, name), `#!/bin/sh\necho "${name} $*" >> ${d}/calls\n${rc}\n`)
      chmodSync(join(d, name), 0o755)
    }
    const boot = () => {
      writeFileSync(join(d, 'calls'), '')
      const r = spawnSync('bash', ['-euc', `HOME_DIR=/vol\n${body}`], {
        encoding: 'utf8',
        env: { PATH: `${d}:/usr/bin:/bin` },
      })
      expect(r.status, r.stderr).toBe(0)
      return readFileSync(join(d, 'calls'), 'utf8').split('\n')
    }
    const first = boot()
    expect(first).toContain('install -d -o walled -g walled -m 0700 /vol/finisher-jobs')
    expect(first).toContain('mount --bind /vol/finisher-jobs /home/walled/jobs')
    writeFileSync(join(d, 'bound'), '')
    expect(boot().filter((c) => c.startsWith('mount '))).toEqual([])
  })
})
