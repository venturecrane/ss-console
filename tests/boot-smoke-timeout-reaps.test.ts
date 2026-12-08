/**
 * boot-smoke-test.sh: with_timeout leaves no process behind.
 *
 * WHY THIS EXISTS (2026-12-07). with_timeout bounds each ssh check with a
 * watcher subshell that sleeps for the budget and then kills the check. When
 * the check finished first, the script killed the watcher, but not the `sleep`
 * inside it, so every check left one `sleep <budget>` running until the budget
 * ran out: 90 seconds each on a seat, and on a laptop running the whole test
 * suite over 1,500 at once, until new processes could not be started.
 *
 * Each case runs in its own process group (job control on in the harness), so
 * anything it leaves running is counted by group, whatever its command line.
 */

import { describe, it, expect, beforeAll, afterAll } from 'vitest'
import { execFileSync } from 'child_process'
import { mkdtempSync, writeFileSync, rmSync, readFileSync } from 'fs'
import { tmpdir } from 'os'
import { join, resolve } from 'path'

const SCRIPT = resolve('operator/bin/boot-smoke-test.sh')
const TRANSPORT_LIB = resolve('operator/bin/lib/fly-transport.sh')

let dir: string

/**
 * Source the script's helpers (everything above the first "---------- Step"
 * banner), run `body` as a background job in its own process group, wait for
 * it, and print how many processes of that group are still running. Whatever
 * is left is killed before the harness exits, so a failing run cleans up too.
 */
function leftAfter(body: string): { out: string; left: number } {
  const full = readFileSync(SCRIPT, 'utf-8')
  const cut = full.indexOf('# ---------- Step 1')
  if (cut <= 0) throw new Error('the Step 1 banner is missing from boot-smoke-test.sh')
  const harness = join(dir, 'harness.sh')
  writeFileSync(
    harness,
    `APP_NAME=stub-app
FAILED_CHECKS=()
summarize() { :; }
source "${TRANSPORT_LIB}"
${full.slice(0, cut)}
trap - EXIT
set +e
set -m
( ${body} ) &
job=$!
wait "$job"
sleep 0.5
echo "LEFT=$(pgrep -g "$job" | wc -l | tr -d ' ')"
pkill -KILL -g "$job" 2>/dev/null
exit 0
`
  )
  const out = execFileSync('bash', [harness, 'pilot-smokeball'], {
    encoding: 'utf-8',
    timeout: 30_000,
    killSignal: 'SIGKILL',
  })
  const m = /LEFT=(\d+)/.exec(out)
  if (!m) throw new Error(`no LEFT= line in the harness output:\n${out}`)
  return { out, left: Number(m[1]) }
}

beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), 'bootsmoke-reap-'))
})
afterAll(() => {
  rmSync(dir, { recursive: true, force: true })
})

describe('boot smoke: with_timeout leaves no process behind', () => {
  it('a check that finishes inside its budget leaves nothing running, call after call', () => {
    const { out, left } = leftAfter(
      'for _ in 1 2 3 4 5 6 7 8; do with_timeout 30 sleep 0.1 || echo BAD_RC; done'
    )
    expect(out).not.toContain('BAD_RC')
    expect(left).toBe(0)
  })

  it('a check that overruns its budget is ended, says so, and leaves nothing running', () => {
    const { out, left } = leftAfter('with_timeout 1 sleep 20; echo "RC=$?"')
    expect(out).toContain('RC=124')
    expect(out).toContain('SMD_SSH_TIMEOUT')
    expect(left).toBe(0)
  })
})
