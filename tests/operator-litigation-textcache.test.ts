import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { readSeatScript } from './_support/seat-layout'

/**
 * The litigation text cache can be written on a real seat (2026-10-24 review
 * of #3473). The runner child (uid tasks) cannot make the cache dir itself:
 * its parent, ${TASKS_DATA_DIR}/litigation, is root:tasks 0750. Without
 * the boot making the dir and the kind of work handing its path to the child, every
 * cache write fails and the cache goes quiet on every task, which no unit test
 * of the Python cache could see. This pins the three halves of the wire:
 * the boot makes the dir child-only and exports its path, the kind of work passes
 * that env var to the child, and the boot smoke checks the dir's owner/mode.
 */
const entry = readFileSync(resolve('operator/templates/entrypoint-litigation.sh'), 'utf8')
const checks = readSeatScript('operator/templates/seat-checks.sh')
const boot = readFileSync(resolve('operator/templates/entrypoint-work-kinds.sh'), 'utf8')
const host = readFileSync(resolve('operator/runners/tasks/tasks/daemon.py'), 'utf8')
const store = readFileSync(
  resolve('operator/document_deliverables/matter_file/papers/store.py'),
  'utf8'
)
/**
 * What the REAL task host launched for an ordinary litigation task: the host
 * matrix golden (operator/runners/tasks/tests/test_host_matrix_goldens.py)
 * records each child's argv and env exactly as the kind of work built them, and CI's
 * goldens job holds that file to the code's behaviour. So this reads what the
 * child got, not where in the source the line that sets it happens to live.
 */
interface MatrixStep {
  children: { argv: string[]; env: Record<string, string> }[]
}
const matrix: MatrixStep[] = JSON.parse(
  readFileSync(
    resolve('operator/runners/tasks/tests/goldens/host_matrix/litigation__delivered.json'),
    'utf8'
  )
)
const launched = matrix.flatMap((step) => step.children)

describe('litigation text cache wiring', () => {
  it('the boot makes the cache dir owned by the child, 0700, and exports its path', () => {
    expect(entry).toMatch(
      /^install -d -o tasks -g tasks -m 0700 "\$\{TASKS_DATA_DIR\}\/litigation\/textcache"$/m
    )
    expect(boot).toMatch(
      /^ {2}export TASKS_TEXTCACHE_DIR="\$\{TASKS_RUN_DIR\}\/litigation\/textcache"$/m
    )
  })

  it('the kind of work hands that env var to the child, under the name the cache reads', () => {
    expect(store).toMatch(/^ENV = "TASKS_TEXTCACHE_DIR"$/m)
    // The task host passes the variable on to every child it starts, and it started one.
    expect(host).toMatch(/^CHILD_ENV_PASS = \([\s\S]*?^ {4}PAGE_STORE_ENV,$/ms)
    expect(launched).toHaveLength(1)
    expect(launched[0].argv).toContain('litigate')
  })

  it('the boot smoke checks the dir is the child alone', () => {
    expect(checks).toContain(
      'check "litigation-textcache-dir-child-only" "[ \\"\\$(stat -c %U:%G:%a ${SEAT_ROOT}/run/smd-tasks/litigation/textcache)\\" = tasks:tasks:700 ]"'
    )
  })
})
