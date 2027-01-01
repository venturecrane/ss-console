/** Every file path a current document, list, baseline or root test names exists (scripts/lib/doc-paths.ts says why and how). */
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { deadNamedPaths, deadPaths, isCurrentDoc, isRailed, treeOf } from '../scripts/lib/doc-paths'

const tracked = new Set(
  execFileSync('git', ['ls-files'], { encoding: 'utf8', maxBuffer: 64 << 20 }).split('\n')
)

describe('current documents name files that exist', () => {
  const docs = [...tracked].filter(isCurrentDoc)

  it('finds the current documents', () => {
    expect(docs.length).toBeGreaterThan(60)
  })

  it('no current document points at a file that is gone', () => {
    const dead = docs.flatMap((d) =>
      deadPaths(readFileSync(d, 'utf8'), tracked).map((hit) => `${d}:${hit}`)
    )
    expect(dead, dead.join('\n')).toEqual([])
  })

  it('catches a dead path, and lets a document say a file was removed', () => {
    const tree = new Set(['src/a.ts', 'docs/runbooks/operator/b.md'])
    expect(deadPaths('Run `src/a.ts:12`, then `operator/b.md`.', tree)).toEqual([])
    expect(deadPaths('ok\nRun `src/gone.ts`.', tree)).toEqual(['2: src/gone.ts'])
    expect(deadPaths('`src/gone.ts` was removed in May.', tree)).toEqual([])
    expect(deadPaths('# T\n\n> **Archived 2026-12-15.** Old.\n\n`src/gone.ts`', tree)).toEqual([])
  })
})

/**
 * Dead when the rail was built (2027-01-01). Add nothing here: fix the path, or
 * say "past" or "made up" on its line. Drop an entry when its file is fixed.
 */
const KNOWN_DEAD: Readonly<Record<string, string>> = {
  '.github/operator-artifact-paths.txt':
    'operator/runners/medchron operator/runners/medchron/** operator/requirements/medchron.txt',
  '.github/operator-bundle-paths.txt':
    'operator/runners/medchron operator/runners/medchron/** operator/requirements/medchron.txt',
  'knip.jsonc': 'src/index.ts',
  'operator/contracts/env-consumption.yaml': 'operator/SMD-owned operator/bin/connect-smokeball.sh',
  'operator/contracts/overlay-hook-surface.json': 'operator/adapter/hermes_hook.py',
  'operator/templates/Dockerfile': 'operator/runners/tasks/tasks/casefile/book.py',
  'scripts/sprawl/analyze.ts': 'operator/tests/test_escalation_ledger_sync.py',
  'tests/_stubs/cloudflare-workers.ts': 'src/lib/enrichment/workflow.ts',
  'tests/builder-go-gate.test.ts': 'operator/new',
  'tests/captain-approval-proof.test.ts':
    'operator/runners/tasks/tasks/drafting/revise.py operator/runners/tasks/tests/test_revise.py operator/packs/law_ca/kinds/demand_letter/kind.toml',
  'tests/client-data-guard.test.ts': 'operator/customers/ashton-price/tools/medchron/download.py',
  'tests/config-publish-guards.test.ts': 'operator/customers/seat-alpha/customer.yaml',
  'tests/connector-observability.test.ts': 'src/token-expiry.ts',
  'tests/customer-commitments.test.ts': 'operator/adapter/trust_ceiling.py',
  'tests/customer-slug-pattern.test.ts':
    'operator/customers/pilot-law operator/customers/smd operator/customers/smd-staging operator/customers/scott',
  'tests/fix-kind-proof.test.ts':
    'operator/runners/tasks/tasks/medchron/exhibits.py operator/runners/tasks/tests/test_exhibits.py operator/runners/tasks/tests/test_other.py',
  'tests/invoices.test.ts': 'src/components/portal/InvoicePaymentDetails.astro',
  'tests/landing-page.test.ts': 'src/pages/why.astro src/pages/consulting.astro src/pages/ai.astro',
  'tests/medchron-skill-update-into-delivered.test.ts':
    'operator/runners/tasks/tasks/medchron/update',
  'tests/obligations-register.test.ts': 'operator/customers/ashton-price/correspondence/26_x.md',
  'tests/operator-action-class-parity.test.ts': 'operator/adapter/trust_ceiling.py',
  'tests/operator-module-size.test.ts':
    'operator/hermes-smd-overlay/build operator/hermes-smd-overlay/shared/grown.py operator/hermes-smd-overlay/shared/fresh.py operator/hermes-smd-overlay/shared/new_big.py operator/hermes-smd-overlay/bootstrap/long.sh',
  'tests/operator-taint-gate.test.ts': 'operator/adapter/trust_ceiling.py',
  'tests/plan-premise-gate.test.ts':
    'operator/runners/tasks/tasks/records_lane.py operator/customers/template',
  'tests/provisioner-firm-config-currency.test.ts': 'operator/customers/other/medchron/firm.yaml',
  'tests/rework-link.test.ts': 'src/lane.ts src/lane-util.ts src/board.ts src/old.ts src/other.ts',
  'tests/runtime-ac-proof.test.ts':
    'src/lib/entitlements.ts src/lib/thing.ts operator/runners/medchron/medchron/records/run.py',
  'tests/shipped-runtime-paths.test.ts':
    'operator/skills/conflict-intake-router/references/output-format.md operator/skills/conflict-intake-router/references/test-cases.md operator/skills/document-receipt-logger/references/output-format.md operator/skills/document-receipt-logger/references/test-cases.md operator/skills/matter-status-digest/references/output-format.md operator/skills/matter-status-digest/references/test-cases.md',
  'tests/single-owner-registry.test.ts':
    'operator/runners/tasks/tasks/briefs/house.py operator/runners/tasks/tasks/briefs/firm.py',
  'tests/sprawl-analyze.test.ts':
    'src/lib/audit.ts operator/bin/nope.py operator/templates/gate.py operator/overlay/shared/rule.py operator/connector/rule.py operator/skills/alpha/pre_run.py operator/skills/beta/pre_run.py',
  'tests/sprawl-concepts.test.ts': 'src/workers operator/bin/notify',
  'tests/tier.test.ts':
    'operator/runners/tasks/tasks/drafting/served_find.py operator/templates/demand/letter.md',
  'tests/touch-map.test.ts':
    'operator/connectors/msgraph-mail/msgraph_mail_connector/send.py operator/runners/tasks/tasks/drafting/run.py operator/ops-machine/bin/tests/test_ops_monitor.py operator/customers/_template/customer.yaml operator/runners/medchron/tests/test_records_run.py operator/runners/medchron/tests/records_testkit.py',
}

describe('the path rail: lists, baselines, rules, configs and root tests', () => {
  const tree = treeOf(tracked)
  const railed = [...tree.files].filter(isRailed)

  it('reads every kind of file it is for', () => {
    for (const f of [
      '.github/operator-substrate-paths.txt',
      '.github/workflows/deploy.yml',
      'operator/contracts/operator-function-size.json',
      'operator/contracts/seat-config-callers.json',
      'scripts/sprawl/text-pin-baseline.json',
      'operator/templates/Dockerfile',
      'operator/CLAUDE.md',
      '.claude/rules/web-app.md',
      'tests/forbidden-strings.test.ts',
    ])
      expect(railed).toContain(f)
  })

  it('names no operator/ or src/ path that is gone', () => {
    const dead = railed.flatMap((f) => {
      const known = (KNOWN_DEAD[f] ?? '').split(' ')
      return deadNamedPaths(f, readFileSync(f, 'utf8'), tree)
        .filter((hit) => !known.includes(hit.split(': ')[1]))
        .map((hit) => `${f}:${hit}`)
    })
    const fix =
      'Moved it? npx tsx scripts/move-paths.ts. Gone or made up? Say "past" or "made up" on the line.'
    expect(dead, `${dead.join('\n')}\n${fix}`).toEqual([])
  })

  const small = treeOf(['src/lib/forms/b.ts', 'operator/bin/run.py', 'operator/core/index.ts'])
  const dead = (file: string, text: string) => deadNamedPaths(file, text, small)

  it('catches a dead path, glob, import, baseline key and run-time name', () => {
    expect(dead('.github/w.yml', 'ok\n- operator/gone/**')).toEqual(['2: operator/gone/**'])
    expect(dead('CLAUDE.md', 'operator/bin/*.sh')).toEqual(['1: operator/bin/*.sh'])
    expect(dead('tests/t.ts', "from '../src/lib/forms/gone'")).toEqual(['1: src/lib/forms/gone'])
    expect(dead('tests/t.ts', '`operator/gone/${kind}.sh`')).toEqual(['1: operator/gone'])
    expect(
      dead('operator/contracts/operator-function-size.json', '  "bin/gone.py::f": 80,')
    ).toEqual(['1: operator/bin/gone.py'])
  })

  it('passes what exists, a site route, a longer path, and a path marked past', () => {
    const live = `[operator/bin/] operator/bin/** operator/bin/*.py ../src/lib/forms/b' ./operator/core. "\${ROOT}/operator/bin/run.py:12"`
    expect(dead('CLAUDE.md', live)).toEqual([])
    expect(dead('CLAUDE.md', '/operator/gone docs/runbooks/operator/gone.md')).toEqual([])
    expect(dead('.github/x-paths.txt', '# past: moved\noperator/gone/**\n')).toEqual([])
    expect(dead('.github/x-paths.txt', '# past\n\noperator/gone/**')).toEqual([
      '3: operator/gone/**',
    ])
    expect(dead('tests/t.ts', "'operator/gone.py' // made up")).toEqual([])
  })
})
