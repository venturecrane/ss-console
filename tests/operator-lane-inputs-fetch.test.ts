/**
 * The firm inputs of each kind of work reach the seat, or the boot says loudly that they did
 * not (2026-10-14, A&P v141).
 *
 * The litigation inputs were in the vault (uploaded 13:32Z) and the 13:43Z
 * boot's single `aws s3 cp` failed with its stderr thrown away. The kind of work
 * logged "No litigation firm inputs in the vault", which was false, boot smoke
 * ran 75 PASS, and every litigation task then stopped at config_missing until
 * a restart of the same image fetched them. Three things pinned here:
 *
 *  1. the demand, drafting and litigation kinds of work fetch through ONE helper
 *     (entrypoint-fetch-inputs.sh) that retries and tells absence from an
 *     unreachable vault, sourced before the kind-of-work files;
 *  2. no kind-of-work file keeps a raw single-shot copy of its inputs;
 *  3. boot smoke asserts each authored kind of work's inputs are on the seat, gated on
 *     the engagements checkout the way the medchron firm config already is.
 *
 * FALSIFIER: put the raw `aws s3 cp` back in a kind-of-work file, drop the helper from
 * the source loop or the Dockerfile, or delete the smoke loop, and the matching
 * assertion fails.
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { resolve } from 'path'
import { readSeatScript } from './_support/seat-layout'
import { FIRM_INPUT_FILE_KINDS, FIRM_INPUT_KINDS } from '../src/lib/operator/work-kinds.generated'

const code = (s: string) =>
  s
    .split('\n')
    .filter((l) => !/^\s*#/.test(l))
    .join('\n')

const HELPER = readSeatScript('operator/templates/entrypoint-fetch-inputs.sh')
const ENTRYPOINT = code(readSeatScript('operator/templates/entrypoint.sh'))
const DOCKERFILE = code(readFileSync(resolve('operator/templates/Dockerfile'), 'utf8'))
const SMOKE = code(readFileSync(resolve('operator/bin/boot-smoke-test.sh'), 'utf8'))
// The check list both the laptop smoke and the in-image self-test run.
const CHECKS = code(readSeatScript('operator/templates/seat-checks.sh'))
// Literal paths, one per kind of work: the file set is fixed and named here.
const KIND_FILES = {
  demand: code(readFileSync(resolve('operator/templates/entrypoint-demand.sh'), 'utf8')),
  drafting: code(readFileSync(resolve('operator/templates/entrypoint-drafting.sh'), 'utf8')),
  litigation: code(readFileSync(resolve('operator/templates/entrypoint-litigation.sh'), 'utf8')),
} as const
const KINDS = ['demand', 'drafting', 'litigation'] as const
// The env each kind-of-work file exports its inputs dir under (the runner reads it).
const INPUTS_ENV: Record<(typeof KINDS)[number], string> = {
  demand: 'TASKS_DEMAND_INPUTS',
  drafting: 'TASKS_DRAFTING_INPUTS',
  litigation: 'TASKS_LITIGATION_INPUTS',
}
const PROVISION = code(readFileSync(resolve('operator/bin/provision-customer.sh'), 'utf8'))
const STAGE_FILES = {
  litigation: code(readFileSync(resolve('operator/bin/lib/stage-litigation-inputs.sh'), 'utf8')),
} as const

describe('firm inputs per kind of work: one retrying fetch, a loud failure, a smoke check', () => {
  it('the helper retries the copy and distinguishes an absent prefix from an unreachable vault', () => {
    const h = code(HELPER)
    expect(h).toMatch(/_fetch_kind_inputs\(\)\s*\{/)
    expect(h).toMatch(/for attempt in 1 2 3; do/)
    // The marker file must have ARRIVED; a copy that exits 0 with nothing in it is a failure.
    expect(h).toMatch(
      /&& \[ -f "\$\{dest\}\.r2\.tmp\/\$\{marker\}" \]; then\n\s*_record_kind_inputs_state "\$\{prefix\}" fetched [^\n]*\n\s*return 0/
    )
    // The verdict the in-image self-test narrows on (selftest.sh kind_authored;
    // behavior pinned in operator/templates/tests/test_fetch_inputs_state.py):
    // the old file goes first, so a failed write never leaves a stale "absent".
    expect(h).toMatch(
      /rm -f "\$\{SMD_KIND_INPUTS_STATE_DIR:-\/run\/smd-kinds\}\/\$\{prefix\}\.inputs"/
    )
    expect(h).toMatch(/_record_kind_inputs_state "\$\{prefix\}" "\$\{state\}"/)
    // stderr is kept and logged, never thrown away.
    expect(h).toMatch(/err=\$\(/)
    expect(h).not.toMatch(/2>\/dev\/null\s*\\?\n?\s*&& \[ -f/)
    expect(h).toMatch(/_FETCH_INPUTS_STATE="unreachable"/)
    expect(h).toMatch(/_FETCH_INPUTS_STATE="absent"/)
    // Absence is proven only by a clean listing of the vault, never by a failed one.
    expect(h.indexOf('_FETCH_INPUTS_STATE="absent"')).toBeGreaterThan(h.indexOf('aws s3 ls'))
  })

  it('is sourced before the kind-of-work files and shipped in the image', () => {
    expect(ENTRYPOINT).toMatch(
      /for _kind in fetch-inputs demand drafting litigation [a-z -]*; do (case .*; esac; )?\. "\/app\/entrypoint-\$\{_kind\}\.sh"; done/
    )
    // ADR 0100: a kind of work's boot tree and fetch run only on a seat that authors the kind of work.
    expect(ENTRYPOINT).toMatch(
      /case "\$\{_kind\}" in demand\|drafting\|litigation\|negotiation\) kind_on "\$\{_kind\}" \|\| continue ;; esac;/
    )
    expect(DOCKERFILE).toContain(
      'COPY operator/templates/entrypoint-fetch-inputs.sh /app/entrypoint-fetch-inputs.sh'
    )
    expect(DOCKERFILE.indexOf('entrypoint-fetch-inputs.sh')).toBeLessThan(
      DOCKERFILE.indexOf('COPY operator/templates/entrypoint-demand.sh')
    )
  })

  for (const kind of KINDS) {
    it(`the ${kind} kind of work fetches through the helper and names an unfetchable vault as an error`, () => {
      const f = KIND_FILES[kind]
      const V = `\\$\\{${INPUTS_ENV[kind]}\\}`
      expect(f).toMatch(
        new RegExp(`if _fetch_kind_inputs ${kind} "${V}" ${kind}-firm\\.yaml; then`)
      )
      // No single-shot copy of the inputs remains in the kind-of-work file.
      expect(f).not.toMatch(new RegExp(`aws s3 cp[\\s\\S]*?vaults/\\$\\{CUSTOMER_SLUG\\}/${kind}/`))
      // "none in the vault" is said only when the vault was listed and had none.
      expect(f).toMatch(/elif \[ "\$\{_FETCH_INPUTS_STATE\}" = absent \]; then/)
      expect(f).toMatch(new RegExp(`ERROR: the ${kind} firm inputs could not be fetched`))
    })
  }

  it('the provisioner stages the litigation inputs right after the drafting inputs', () => {
    // FALSIFIER: drop litigation from the stage loop (now: from the declaration's
    // directory-shaped kinds of work, which the loop walks in declared order), or let the block
    // upload unreviewed or unvalidated inputs, and this fails.
    expect(PROVISION).toMatch(
      /for _stage in \$\{SMD_FIRM_INPUT_DIR_KINDS\} [a-z -]*; do source "\$\{BIN_DIR\}\/lib\/stage-\$\{_stage\}-inputs\.sh"; done/
    )
    const dirKinds = FIRM_INPUT_KINDS.filter((l) => !FIRM_INPUT_FILE_KINDS.includes(l))
    expect(dirKinds.slice(-2)).toEqual(['drafting', 'litigation'])
    for (const [kind, f] of Object.entries(STAGE_FILES)) {
      expect(f).toMatch(new RegExp(`/operator/customers/\\$\\{SLUG\\}/${kind}"`))
      expect(f).toMatch(
        new RegExp(
          `_rel="operator/customers/\\$\\{SLUG\\}/${kind}/${kind}-firm\\.yaml"[\\s\\S]*show "origin/main:\\$\\{_rel\\}"`
        )
      )
      // Validation and the --delete sync are the one publisher's (2026-11-05,
      // lib/publish-firm-inputs.sh, driven in publish-firm-inputs.test.ts),
      // run against THIS checkout's runner.
      expect(f).toMatch(
        new RegExp(
          `lib/publish-firm-inputs\\.sh" "\\$\\{SLUG\\}" ${kind} "\\$\\{[A-Z]+_INPUTS_DIR\\}" --runner-checkout "\\$\\{REPO_ROOT\\}"`
        )
      )
      expect(f).toMatch(
        new RegExp(
          `assert_kind_not_on_main "operator/customers/\\$\\{SLUG\\}/${kind}/${kind}-firm\\.yaml"`
        )
      )
    }
  })

  it('boot smoke asserts each authored kind of work has its inputs on the seat, gated on the engagements checkout', () => {
    expect(CHECKS).toMatch(/for _kind in demand drafting litigation; do/)
    // The expectation source is the transport's kind_authored. Over ssh it is
    // the working tree OR engagements origin/main (a stale shared checkout must
    // not turn a kind of work "absent"); behavior is pinned in
    // boot-smoke-collects-failures.test.ts.
    expect(CHECKS).toMatch(/if kind_authored "\$\{_kind\}"; then/)
    expect(SMOKE).toMatch(/authored "operator\/customers\/\$\{SLUG\}\/\$1\/\$1-firm\.yaml"/)
    expect(SMOKE).toMatch(/cat-file -e "origin\/main:\$1"/)
    expect(CHECKS).toMatch(
      /check "\$\{_kind\}-firm-inputs-present" "\[ \\"\\\$\(stat -c %U:%G:%a \$\{SEAT_ROOT\}\/var\/lib\/smd-config\/\$\{_kind\}\/\$\{_kind\}-firm\.yaml\)\\" = root:tasks:640 \]"/
    )
    // The expectation source is defined before the list that reads it runs.
    expect(SMOKE.indexOf('ENGAGEMENTS_DIR="${SS_ENGAGEMENTS_DIR:-')).toBeLessThan(
      SMOKE.indexOf('\nseat_checks\n')
    )
  })

  it('a marketing seat fetches its advertising-gate registers through the helper, root:hermes 0640 (ADR 0098)', () => {
    const f = code(readSeatScript('operator/templates/entrypoint-marketing.sh'))
    expect(ENTRYPOINT).toMatch(/for _kind in fetch-inputs [a-z -]*\bmarketing\b[a-z -]*; do/)
    expect(DOCKERFILE).toContain(
      'COPY operator/templates/entrypoint-marketing.sh /app/entrypoint-marketing.sh'
    )
    // The path the gate reads by default (advertising_gate.py, wordpress gate.py).
    expect(f).toMatch(/SMD_MARKETING_INPUTS="\$\{CONFIG_DIR\}\/marketing"/)
    expect(f).toMatch(
      /elif _fetch_kind_inputs marketing "\$\{SMD_MARKETING_INPUTS\}" marketing-firm\.yaml; then/
    )
    expect(f).not.toMatch(/aws s3 cp/)
    expect(f).toMatch(/elif \[ "\$\{_FETCH_INPUTS_STATE\}" = absent \]; then/)
    expect(f).toMatch(/ERROR: the marketing registers could not be fetched/)
    // Both readers are the hermes uid; group tasks would lock the gate out.
    expect(f).toMatch(/chown -R root:hermes "\$\{SMD_MARKETING_INPUTS\}"/)
    expect(f).toMatch(/-type f -exec chmod 0640/)
    expect(f).not.toMatch(/root:tasks/)
    // Only a marketing seat pays the fetch; cannot-evaluate still fetches.
    expect(f).toMatch(/if \[ "\$\{_marketing_rc\}" = 3 \]; then/)
    // The smoke expects exactly that ownership on a seat that authors registers.
    expect(CHECKS).toMatch(/if kind_authored marketing; then/)
    expect(CHECKS).toContain('marketing/marketing-firm.yaml)\\" = root:hermes:640 ]')
  })

  it('provisioning stages the registers from engagements origin/main, validated by the gate loader', () => {
    const provision = code(readFileSync(resolve('operator/bin/provision-customer.sh'), 'utf8'))
    const stage = code(readFileSync(resolve('operator/bin/lib/stage-marketing-inputs.sh'), 'utf8'))
    expect(provision).toMatch(/for _stage in [${}A-Z_ ]*\bmarketing\b[a-z -]*; do source/)
    expect(stage).toMatch(/show "origin\/main:\$\{_rel\}"/)
    expect(stage).toContain('operator/bin/lib/check-marketing-registers.py')
    expect(stage).toMatch(/r2_uri "vaults\/\$\{SLUG\}\/marketing\/"\)" --delete/)
    expect(stage.indexOf('check-marketing-registers.py')).toBeLessThan(stage.indexOf('r2 s3 sync'))
  })
})
