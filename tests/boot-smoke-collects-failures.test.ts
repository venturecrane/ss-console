/**
 * boot-smoke-test.sh runs EVERY check and reports all of them (ss#2487).
 *
 * The script used to `exit 1` on the first red. On hermes-ashton-price, the
 * paying client's seat, check 6 sampled a directory property while the
 * provisioner was still writing to that directory. A race: a manual re-run
 * passed 42/42 four minutes later. But the abort meant checks 7 through 42 never
 * ran, and those include `matter-mixing-fence`, the three credential-stripping
 * assertions, and the four medchron gate-refusal probes. The operator saw
 * "FATAL: dependency chain is unhealthy", which reads identically whether the
 * seat is healthy or genuinely compromised.
 *
 * WHY THIS TEST EXISTS AT ALL. The defect being fixed is that a gate was not
 * trustworthy. Shipping the fix on a syntax check would be the same mistake in a
 * smaller package, so the script is EXECUTED here against a stubbed `fly`: one
 * named check is made to fail and the rest succeed, and the assertions are that
 * the run reached the far end, that the summary names exactly the failure, and
 * that the exit code is still non-zero. A fix that reported green on a red check
 * would be worse than the abort it replaced.
 *
 * The stub is a real executable on PATH, not a mock: the script shells out to
 * `fly`, so anything less would test a different program.
 */

import { execFileSync } from 'node:child_process'
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'

const SCRIPT = resolve('operator/bin/boot-smoke-test.sh')
// Literal path constants (never interpolated). The demo seat is the default
// subject; the client seat is the one case that needs lane skills enabled.
const SEAT_YAMLS = {
  'pilot-smokeball': resolve('operator/customers/pilot-smokeball/customer.yaml'),
  'ashton-price': resolve('operator/customers/ashton-price/customer.yaml'),
} as const
type Slug = keyof typeof SEAT_YAMLS

/**
 * The `machine.memory_mb` pilot-smokeball authors, for the `fly status` stub.
 *
 * Deliberately the same shape the smoke script itself uses (the first
 * `memory_mb:` inside the `machine:` block) rather than a YAML parse, so the two
 * readers cannot disagree about which key they mean. Throws rather than
 * defaulting: a silent fallback would make the stub agree with the script by
 * accident and this file would stop testing the comparison at all.
 */
function authoredSeatMemoryMb(slug: Slug): number {
  const SEAT_YAML = SEAT_YAMLS[slug]
  const lines = readFileSync(SEAT_YAML, 'utf8').split('\n')
  let inMachine = false
  for (const line of lines) {
    if (/^machine:/.test(line)) {
      inMachine = true
      continue
    }
    if (!inMachine) continue
    if (/^[^ \t#]/.test(line)) break
    const m = /^\s+memory_mb:\s*(\d+)/.exec(line)
    if (m) return Number(m[1])
  }
  throw new Error(`no machine.memory_mb found in ${SEAT_YAML}`)
}

/**
 * The vCPU count pilot-smokeball's authored `machine.size` names
 * (`shared-cpu-<N>x`), for the same stub and for the same reason as the memory:
 * the seat moved from shared-cpu-1x to shared-cpu-2x (2026-10-13) and a literal
 * 1 here would turn this file red for a reason that is not its own.
 */
function authoredSeatCpus(slug: Slug): number {
  const SEAT_YAML = SEAT_YAMLS[slug]
  const m = /^machine:[\s\S]*?^\s+size:\s*shared-cpu-(\d+)x/m.exec(readFileSync(SEAT_YAML, 'utf8'))
  if (!m) throw new Error(`no machine.size shared-cpu-<N>x found in ${SEAT_YAML}`)
  return Number(m[1])
}

/**
 * The stub dir plus a bare system PATH, and nothing else.
 *
 * Inheriting `process.env.PATH` would leave the developer's real `uv` reachable
 * behind the stub, so a local pass would say nothing about a runner that has no
 * `uv` at all. That is precisely the gap that let the first version of this file
 * pass here and fail all three cases in CI. Pinning the PATH makes the local run
 * the same run.
 */
function hermeticPath(stub: string): string {
  return [stub, '/usr/bin', '/bin', '/usr/sbin', '/sbin'].join(':')
}

// `SS_ENGAGEMENTS_DIR` is pointed at the stub dir on every run below.
//
// Step 14 reads the engagements checkout to decide whether the seat authors a
// medchron firm config, and a MISSING checkout is a precondition abort by
// design: Law 2's fail-closed rule applied to the expectation source, so that
// "cannot evaluate" never reads as "not expected". CI has no clone of a private
// repo, so without this the run FATALs at step 14 and never reaches the end --
// which is what it did on the second CI attempt.
//
// The stub dir exists and contains no medchron config, so the check evaluates
// honestly to "this seat does not author one" and the four gate probes are
// skipped. That is a real answer, not a bypass: the same branch a seat with no
// medchron authored would take.
const scratch: string[] = []
afterEach(() => {
  while (scratch.length) rmSync(scratch.pop() as string, { recursive: true, force: true })
})

/**
 * A `fly` on PATH that reports the Machine started and fails exactly the checks
 * whose command contains one of `failOn`.
 */
function stubDir(failOn: string[], slug: Slug): string {
  const dir = mkdtempSync(join(tmpdir(), 'boot-smoke-stub-'))
  scratch.push(dir)
  // Needles go in a FILE, read by `grep -F -f`, never interpolated into the
  // stub's source. The check commands contain both quote characters, and an
  // earlier version pasted them into a double-quoted bash test: the embedded
  // `"` closed the quote, the stub became a syntax error, and it exited
  // non-zero for every check -- which presented as "the script failed all 36",
  // a far more alarming and completely wrong result. Fixed data, not code.
  writeFileSync(join(dir, 'needles.txt'), failOn.join('\n'))
  // `fly status --json` answers two questions here: is the Machine started, and
  // what guest is it running. The stub satisfies both, or
  // `guest-matches-authored-size` fails for a reason unrelated to what is under
  // test.
  //
  // The size is READ from pilot-smokeball's customer.yaml rather than written
  // here. It used to be the literal 1024, and raising the seat's authored floor
  // to 2048 (the 2026-09-01 crash-loop fix) turned all three cases in this file
  // red for a reason that had nothing to do with what they assert. A fixture
  // that has to be edited whenever an unrelated authored value moves is a
  // tripwire on the wrong thing; deriving it means this file only ever fails for
  // its own reason. Reading it also proves the check is REAL: if
  // `guest-matches-authored-size` compared nothing, this stub could report any
  // number and the suite would not notice.
  const authoredMemoryMb = authoredSeatMemoryMb(slug)
  const authoredCpus = authoredSeatCpus(slug)
  const fly = `#!/usr/bin/env bash
for a in "$@"; do
  [ "$a" = "status" ] && {
    echo '{"Machines":[{"state":"started","config":{"guest":{"cpu_kind":"shared","cpus":${authoredCpus},"memory_mb":${authoredMemoryMb}}}}]}'
    exit 0
  }
done
# The identifier-gate lever probe (step 13b) reads a VERDICT from stdout, so
# the stub answers it from lever.txt when present (SMD_LEVER=set|unset).
LEVER="$(dirname "$0")/lever.txt"
case "$*" in *SMD_IDENTIFIER_GATE_MODE*) [ -f "$LEVER" ] && cat "$LEVER" ;; esac
NEEDLES="$(dirname "$0")/needles.txt"
if [ -s "$NEEDLES" ] && printf '%s' "$*" | grep -qFf "$NEEDLES"; then exit 1; fi
exit 0
`
  writeFileSync(join(dir, 'fly'), fly)
  chmodSync(join(dir, 'fly'), 0o755)

  // A `uv` stub, and the reason it has to exist is itself the point.
  //
  // Step 1b refuses to run without `uv` on PATH, deliberately: the workstation
  // python3 has no pyyaml, and an earlier version swallowed that ImportError
  // into empty authored values and FATALed a healthy seat with nonsense. That
  // refusal is a PRECONDITION, so on a runner without `uv` the script aborts
  // before a single ssh check - which is exactly what happened when this test
  // passed locally and failed in CI on all three cases. A test that only runs
  // where uv happens to be installed is a test that does not run.
  //
  // The stub answers the two questions step 1b asks, by grepping the authored
  // file rather than parsing it. Narrow on purpose: it recognises only the two
  // programs the script sends, and exits non-zero on anything else, so a future
  // third parse cannot be silently answered with a wrong value.
  const uv = `#!/usr/bin/env bash
prog=""; file=""
for a in "$@"; do
  # The file pattern is tested FIRST: the yaml path itself can contain the
  # word "machine" (a worktree named machine-credentials did, 2026-09-10),
  # and with the program pattern first that path was taken as the program,
  # the file was never set, and every case in this file went red for a
  # reason unrelated to what it asserts.
  case "$a" in
    */customer.yaml) file="$a" ;;
    *machine*|*personas*) prog="$a" ;;
  esac
done
[ -n "$file" ] || exit 1
case "$prog" in
  # lane_skill_enabled (2026-10-23): is <skill> enabled in the seat file? Read
  # from the authored file like the two machine answers: the skill's own
  # "enabled:" line decides, and an absent skill is "not enabled" (exit 1).
  *personas*)
    skill="\${@: -1}"
    awk -v s="$skill" '$0 ~ "name: "s"( |$)" {f=1; next} f && /enabled:/ {exit ($2=="false")} f && /- name:/ {exit 1} END {if (!f) exit 1}' "$file"
    exit $? ;;
  *memory_mb*)  awk '/^machine:/{m=1;next} m&&/memory_mb:/{print $2;exit} m&&/^[^ ]/{exit}' "$file" ;;
  *size*)       awk '/^machine:/{m=1;next} m&&/size:/{print $2;exit} m&&/^[^ ]/{exit}' "$file" ;;
  *)            exit 1 ;;
esac
`
  writeFileSync(join(dir, 'uv'), uv)
  chmodSync(join(dir, 'uv'), 0o755)
  return dir
}

// The process env with every GIT_* stripped: under a pre-push hook GIT_DIR and
// friends point at ss-console and beat `git -C`, so a fixture repo (and the
// script's own `git -C "$ENGAGEMENTS_DIR"`) would read the wrong repository.
function cleanEnv(): NodeJS.ProcessEnv {
  return Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('GIT_')))
}

/**
 * Make `dir` an engagements checkout whose working tree is STALE: `rel` exists
 * on origin/main but not in the tree (the shared ~/dev/engagements, 2026-10-15).
 */
function staleCheckout(dir: string, rel: string): void {
  const git = (...args: string[]) =>
    execFileSync('git', ['-C', dir, ...args], { env: cleanEnv(), stdio: 'ignore' })
  git('init', '-q')
  mkdirSync(join(dir, rel, '..'), { recursive: true })
  writeFileSync(join(dir, rel), '')
  git('add', rel)
  git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'lane')
  git('update-ref', 'refs/remotes/origin/main', 'HEAD')
  rmSync(join(dir, rel))
}

function run(
  failOn: string[],
  opts: {
    medchronAuthored?: boolean
    staleLane?: string
    lever?: 'set' | 'unset'
    slug?: Slug
  } = {}
): { out: string; code: number } {
  const slug: Slug = opts.slug ?? 'pilot-smokeball'
  const dir = stubDir(failOn, slug)
  if (opts.lever) writeFileSync(join(dir, 'lever.txt'), `SMD_LEVER=${opts.lever}\n`)
  if (opts.staleLane) {
    const l = opts.staleLane
    staleCheckout(dir, `operator/customers/pilot-smokeball/${l}/${l}-firm.yaml`)
  }
  if (opts.medchronAuthored) {
    // The other branch of step 14: the seat authors a medchron firm config, so
    // the config-perm, token, controls, and gate-refusal checks are EXPECTED
    // to run. An empty file is enough; the script only tests for presence.
    const firm = join(dir, 'operator', 'customers', 'pilot-smokeball', 'medchron')
    mkdirSync(firm, { recursive: true })
    writeFileSync(join(firm, 'firm.yaml'), '')
  }
  try {
    const out = execFileSync('bash', [SCRIPT, slug], {
      encoding: 'utf8',
      // A short ssh budget: the stubbed checks answer at once, and the production
      // 90s would only bound a hang (boot-smoke-retry.test.ts does the same).
      env: {
        ...cleanEnv(),
        PATH: hermeticPath(dir),
        SS_ENGAGEMENTS_DIR: dir,
        BOOT_SMOKE_SSH_TIMEOUT_S: '10',
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    return { out, code: 0 }
  } catch (err) {
    const e = err as { stdout?: string; stderr?: string; status?: number }
    return { out: `${e.stdout ?? ''}${e.stderr ?? ''}`, code: e.status ?? -1 }
  }
}

describe('boot smoke reports every check, not just the first red (ss#2487)', () => {
  it('a failing early check does not hide the later ones', () => {
    // `customer-yaml-dir-not-agent-writable` is check 6, the one that raced on
    // the client seat. The needle ends at the closing quote so it cannot also
    // match check 5's `/var/lib/smd-config/customer.yaml` -- an early version
    // did, and turned a one-failure assertion into a two-failure run.
    const { out, code } = run(['test -w /var/lib/smd-config"'])
    expect(out).toContain('FAIL: customer-yaml-dir-not-agent-writable')
    // The far end of the run: this line only prints after the last check.
    expect(out).toContain('All checks executed')
    // Checks that live AFTER the failure must have run.
    expect(out).toMatch(/(PASS|FAIL): hermes-plugins-installed/)
    expect(out).toMatch(/(PASS|FAIL): matter-mixing-fence/)
    expect(out).toMatch(/(PASS|FAIL): msgraph-send-credential-stripped-from-agent/)
    // And it is still a failure.
    expect(code).not.toBe(0)
    expect(out).toContain('checks failed: 1')
  }, 90_000)

  it('the summary names every failure, not just a count', () => {
    const { out } = run(['test -w /var/lib/smd-config"', 'curator'])
    expect(out).toContain('checks failed: 2')
    expect(out).toContain('FAILED: customer-yaml-dir-not-agent-writable')
    expect(out).toContain('FAILED: curator-disabled')
  }, 90_000)

  // 2026-09-04: a seat that authors a medchron firm config must carry the
  // install-level controls tree the entrypoint seeds from the vault (the
  // classifier's falsifier and the ICD tables); without it every job refuses
  // at classify_scanned. The check is gated on the SAME authored expectation
  // as the firm-config checks, so it is invisible in the runs above (no
  // medchron authored). This case authors one, proves the three controls
  // checks run, and that the presence check can go red.
  it('a seat that authors medchron must carry the seeded controls tree, and the check can fail', () => {
    const { out, code } = run(['/run/smd-jobs/controls/controls.json'], {
      medchronAuthored: true,
    })
    expect(out).toContain('FAIL: medchron-controls-present')
    expect(out).toContain('FAIL: jobs-uid-reads-controls-cannot-write')
    expect(out).toMatch(/(PASS|FAIL): medchron-icd-tables-present/)
    expect(out).toMatch(/(PASS|FAIL): medchron-gate-claim-audit-refuses/)
    expect(out).not.toContain('medchron-firm-config-absent')
    expect(code).not.toBe(0)
    expect(out).toContain('checks failed: 2')
    // The control: authored, seeded, green.
    const clean = run([], { medchronAuthored: true })
    expect(clean.code).toBe(0)
    expect(clean.out).toContain('PASS: medchron-controls-present')
    expect(clean.out).toContain('PASS: medchron-icd-tables-present')
  }, 90_000)

  // 2026-10-15: the shared ~/dev/engagements tree predated A&P's lane dirs, and
  // this smoke reported demand/drafting/litigation "absent, by design" on a seat
  // that authors all three, skipping the presence checks. A lane that
  // origin/main authors must be checked even when the working tree lacks it.
  it('a lane authored on engagements origin/main is checked even when the tree is stale', () => {
    const { out, code } = run(['/var/lib/smd-config/litigation/'], { staleLane: 'litigation' })
    expect(out).toContain('FAIL: litigation-firm-inputs-present')
    expect(out).not.toContain('litigation-firm-inputs-absent')
    expect(code).not.toBe(0)
    // The control: drafting is authored nowhere (no engagements file, and the
    // pilot does not enable document-drafter), so it still skips.
    expect(out).toContain('drafting-firm-inputs-absent')
  }, 90_000)

  // 2026-10-23: the in-image self-test failed demand-firm-inputs-present on the
  // pilot while this smoke pass-skipped it, because this smoke asked only the
  // engagements checkout. A lane is now authored when engagements authors it OR
  // the seat's customer.yaml enables the lane's skill. The stub dir holds no
  // engagements files at all, so the client seat's enabled chronology and demand
  // skills alone must make medchron and demand authored, and marketing, whose
  // skill it does not enable, must stay absent. FALSIFIER: with the customer.yaml
  // branch removed, medchron reads absent here. (Run on ashton-price since
  // 2026-11-10: the demo seat enables no lane skill, the case below.)
  it("a lane whose skill the seat's customer.yaml enables is checked with no engagements file", () => {
    const { out } = run([], { slug: 'ashton-price' })
    expect(out).not.toContain('medchron-firm-config-absent')
    expect(out).toMatch(/(PASS|FAIL): medchron-controls-present/)
    // The client seat enables demand-letter-drafter, so demand is checked too...
    expect(out).not.toContain('demand-firm-inputs-absent')
    expect(out).toMatch(/(PASS|FAIL): demand-firm-inputs-present/)
    // ...and marketing, whose skill it does not enable, still skips.
    expect(out).toContain('marketing-firm-inputs-absent')
  }, 90_000)

  // The demo seat (2026-11-10) queues no job of any kind, so with no engagements
  // file every lane reads absent: the demo can never wait on an unproven lane.
  it('the demo seat enables no lane skill, so every lane reads absent', () => {
    const { out } = run([])
    expect(out).toContain('medchron-firm-config-absent')
    for (const lane of ['demand', 'drafting', 'litigation', 'casefile', 'records']) {
      expect(out).toContain(`${lane}-firm-inputs-absent`)
    }
  }, 90_000)

  it('a clean run still exits zero', () => {
    // The control. Without it, every assertion above would pass on a script that
    // failed everything, and "reports all failures" would be trivially true.
    const { out, code } = run([])
    expect(code).toBe(0)
    expect(out).toContain('checks failed: 0')
    expect(out).not.toContain('FAIL:')
  }, 90_000)

  // ADR 0093: SMD_IDENTIFIER_GATE_MODE is an incident-only rollback. A seat
  // where it is set is WARNED in the summary on every run, and never fails it,
  // because during an incident the lever is the right tool.
  it('the identifier-gate lever is warned in the summary when set, and never fails the run', () => {
    const set = run([], { lever: 'set' })
    expect(set.code).toBe(0)
    expect(set.out).toContain('checks failed: 0')
    expect(set.out).toContain('warnings: 1')
    expect(set.out).toContain('WARNING: identifier-gate-lever-set')
    // The control: unset is a pass and no warning.
    const unset = run([], { lever: 'unset' })
    expect(unset.code).toBe(0)
    expect(unset.out).toContain('PASS: identifier-gate-lever-unset')
    expect(unset.out).toContain('warnings: 0')
    // No verdict is never read as unset.
    const silent = run([])
    expect(silent.out).toContain('WARNING: identifier-gate-lever-unknown')
    expect(silent.out).not.toContain('PASS: identifier-gate-lever-unset')
  }, 180_000)

  it('a precondition abort still summarizes what had run', () => {
    // The Machine never reaching `started` is not a check result: every ssh
    // check after it would fail for one reason, which is a different way of
    // hiding the answer. It aborts, but not silently.
    const dir = mkdtempSync(join(tmpdir(), 'boot-smoke-stub-'))
    scratch.push(dir)
    writeFileSync(
      join(dir, 'fly'),
      `#!/usr/bin/env bash
for a in "$@"; do [ "$a" = "status" ] && { echo '{"Machines":[{"state":"stopped"}]}'; exit 0; }; done
exit 0
`
    )
    chmodSync(join(dir, 'fly'), 0o755)
    let out: string
    let code = 0
    try {
      out = execFileSync('bash', [SCRIPT, 'pilot-smokeball'], {
        encoding: 'utf8',
        // A short ssh budget: the stubbed checks answer at once, and the production
        // 90s would only bound a hang (boot-smoke-retry.test.ts does the same).
        env: {
          ...process.env,
          PATH: hermeticPath(dir),
          SS_ENGAGEMENTS_DIR: dir,
          BOOT_SMOKE_SSH_TIMEOUT_S: '10',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      })
    } catch (err) {
      const e = err as { stdout?: string; stderr?: string; status?: number }
      out = `${e.stdout ?? ''}${e.stderr ?? ''}`
      code = e.status ?? -1
    }
    expect(code).not.toBe(0)
    expect(out).toContain('FATAL: machine-state-started')
    expect(out).toContain('boot smoke summary')
  }, 90_000)
})
