import { describe, it, expect } from 'vitest'
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve, join, relative } from 'node:path'

/**
 * Module-size ratchet for the Python operator tree, and (since 2026-09-11,
 * second half of this file) for its shell scripts.
 *
 * WHY THIS LIVES IN THE TYPESCRIPT SUITE AND NOT IN RUFF. Two reasons, both
 * probed rather than assumed:
 *
 *   1. Ruff has no file-length rule. Every size setting it exposes is
 *      `line-length` — the per-line character width behind E501. There is no
 *      equivalent of eslint's `max-lines`, so the ceiling cannot be expressed
 *      as a ruff rule at all.
 *   2. When this file was written, `.github/workflows/operator-substrate.yml`
 *      was NOT a required status check: on 2026-08-21 PR #2526 merged with
 *      the substrate suite red, so a ceiling placed there would not have
 *      gated. `substrate` has since become a required context in ruleset
 *      15555219 (probed 2026-09-25 with `gh api .../rulesets/15555219`), but
 *      the ceiling stays here, in "Typecheck, Lint, Format, Test" via
 *      `npm run verify`, because this suite owns the counter and the baseline
 *      it regenerates (see ONE COUNTER, ONE ARTIFACT below).
 *
 * WHAT IT COUNTS. Logical lines: blanks, comment-only lines, and docstring
 * bodies excluded. That matches what `eslint.config.js:20` already does for
 * TypeScript (`max-lines` with `skipBlankLines: true, skipComments: true`), so
 * the two halves of the codebase are held to the same yardstick. Counting raw
 * `wc -l` would hold Python to a stricter standard than TypeScript and would
 * charge the tree for its comments — `establishment.py` carried 489 comment
 * lines and 80 docstring lines out of 3,509. Documentation is not debt.
 *
 * ONE COUNTER, ONE ARTIFACT. This test both ENFORCES and REGENERATES the
 * baseline, following the `tests/gate-coverage-snapshot.test.ts` idiom. That is
 * deliberate: if the baseline were produced by one counter (say a Python
 * tokenizer) and enforced by another (this file), the two could disagree and
 * the gate would fire on the disagreement rather than on real growth. Sharing
 * the counter makes that class of failure structurally impossible instead of
 * merely unlikely.
 *
 * REGENERATE:
 *
 *   UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 npx vitest run tests/operator-module-size.test.ts
 *
 * THE RATCHET ONLY TIGHTENS. A baselined file that grows fails. A baselined
 * file that shrinks also fails, with a message telling you to regenerate — so
 * the recorded number tracks reality downward and never drifts up. A file not
 * in the baseline fails the moment it crosses the ceiling.
 *
 * WHY IT EXISTS. The 2026-08-23 code review found the count of oversized
 * operator modules had gone 15 -> 20 in nine days, with
 * `workspace_broker/establishment.py` going 692 -> 2,752 logical lines over the
 * same window. Nothing in CI could see that happening. This is the thing that
 * can.
 */

const REPO_ROOT = resolve(__dirname, '..')
const OPERATOR_DIR = join(REPO_ROOT, 'operator')
const BASELINE_FILE = join(OPERATOR_DIR, 'contracts', 'operator-module-size.json')

/** Logical-line ceiling for a non-test operator module. Mirrors eslint.config.js:20. */
const CEILING = 500

/**
 * What is measured: the files git tracks, the way the sprawl ratchets read the
 * tree (scripts/sprawl/sources.ts), never a directory walk. Until 2026-11-18
 * this walked the working tree with a skip list, so the untracked
 * `operator/hermes-smd-overlay/build/` a pip install leaves behind (54 of 154
 * hook-running worktrees had one, files of thousands of lines) failed a check
 * that the commit being tested did not contain, which mattered once the
 * pre-push hook ran this test. Venvs, caches and build output are untracked,
 * so no skip list is needed. The seat runtime (operator/hermes-smd-overlay,
 * in-tree since the 2026-10-22 fold, ADR 0095) is measured like the rest, its
 * over-ceiling files recorded at the 2026-11-10 sizes, so none can grow.
 */

interface Baseline {
  _comment: string
  ceiling: number
  modules: Record<string, number>
}

/**
 * A file is a test file if pytest would collect it, or if it sits in a tests/
 * directory. Test modules are exempt from the ceiling for the same reason
 * eslint.config.js:83-92 exempts them on the TypeScript side: a long table of
 * cases is not the complexity the ceiling is aimed at.
 */
function isTestFile(relPath: string): boolean {
  const base = relPath.split('/').pop() ?? ''
  if (base.startsWith('test_') || base.endsWith('_test.py')) return true
  const parts = relPath.split('/')
  return parts.includes('tests') || parts.includes('tests_e2e')
}

/** Absolute paths of the tracked files under `dir` ending in `suffix` that exist on disk. */
function trackedFiles(dir: string, suffix: string, repoRoot = REPO_ROOT): string[] {
  // A scratch tree's census must read the scratch repo, not the hook's GIT_DIR.
  const env = repoRoot === REPO_ROOT ? process.env : SCRATCH_GIT_ENV
  const raw = execFileSync('git', ['ls-files', '-z', '--', relative(repoRoot, dir)], {
    cwd: repoRoot,
    env,
    encoding: 'utf8',
    maxBuffer: 1 << 28,
  })
  return raw
    .split('\0')
    .filter((p) => p.endsWith(suffix))
    .map((p) => join(repoRoot, p))
    .filter((abs) => existsSync(abs)) // tracked but deleted in this tree
}

/**
 * Count logical lines: exclude blanks, comment-only lines, and the contents of
 * triple-quoted strings.
 *
 * THE RULE. A line counts when it carries code OUTSIDE any triple-quoted string.
 * So a bare docstring contributes nothing (opener, body, and closer all sit
 * inside the string), while `SQL = """` counts once for the assignment and its
 * body counts for nothing. That treats a long embedded SQL or prose literal as
 * one statement rather than as N lines of logic, which is the honest reading —
 * the ceiling is aimed at complexity, and a 40-line string constant is not
 * complexity.
 *
 * WHY THE CHARACTER WALK RATHER THAN startsWith. The first version of this
 * function tested whether a trimmed line STARTED with a triple quote. Its own
 * unit test below caught the flaw: the CLOSING `"""` of a `SQL = """` block also
 * starts with a triple quote, so it was read as OPENING a new docstring and
 * silently swallowed every following line until the next quote. Tracking
 * delimiter state across the line is what makes the counter correct rather than
 * plausible.
 *
 * Escaped quotes and `#` inside string bodies are not modelled. They do not need
 * to be: the same function produces and checks the baseline, so only
 * self-consistency matters, and no real module in this tree depends on the
 * difference.
 */
export function countLogicalLines(source: string): number {
  let count = 0
  let inTriple = false
  let delim = ''

  for (const line of source.split('\n')) {
    let outside = ''
    let i = 0

    while (i < line.length) {
      if (inTriple) {
        if (line.startsWith(delim, i)) {
          inTriple = false
          i += 3
        } else {
          i += 1
        }
        continue
      }
      if (line.startsWith('"""', i) || line.startsWith("'''", i)) {
        delim = line.slice(i, i + 3)
        inTriple = true
        i += 3
        continue
      }
      outside += line[i]
      i += 1
    }

    const trimmed = outside.trim()
    if (trimmed === '') continue
    if (trimmed.startsWith('#')) continue
    count += 1
  }

  return count
}

function loadBaseline(): Baseline {
  return JSON.parse(readFileSync(BASELINE_FILE, 'utf8')) as Baseline
}

function measureTree(operatorDir = OPERATOR_DIR, repoRoot = REPO_ROOT): Record<string, number> {
  const measured: Record<string, number> = {}
  for (const abs of trackedFiles(operatorDir, '.py', repoRoot)) {
    const rel = relative(repoRoot, abs)
    if (isTestFile(rel)) continue
    const lines = countLogicalLines(readFileSync(abs, 'utf8'))
    if (lines > CEILING) measured[rel] = lines
  }
  return measured
}

/**
 * The Python half's verdict: over the ceiling and unrecorded fails, growth
 * fails (with the pre_run split advice), and shrinkage fails until the baseline
 * is regenerated so the recorded number tracks reality downward.
 */
function pythonRatchetProblems(
  measured: Record<string, number>,
  recorded: Record<string, number>,
  repoRoot = REPO_ROOT
): string[] {
  const problems: string[] = []

  for (const [path, lines] of Object.entries(measured)) {
    const was = recorded[path]
    if (was === undefined) {
      problems.push(
        `${path}: ${lines} logical lines, over the ${CEILING} ceiling and not in the baseline. ` +
          `Split it below the ceiling. The baseline is not a remedy: it records only files that ` +
          `were already over, and is regenerated only after one shrinks.`
      )
    } else if (lines > was) {
      problems.push(growthProblem(path, was, lines, repoRoot))
    }
  }

  for (const [path, was] of Object.entries(recorded)) {
    const now = measured[path]
    if (now === undefined) {
      problems.push(
        `${path}: no longer over the ceiling (was ${was}). Regenerate the baseline with ` +
          `UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 so the ratchet keeps its new, tighter position.`
      )
    } else if (now < was) {
      problems.push(
        `${path}: shrank ${was} -> ${now} logical lines. Regenerate the baseline with ` +
          `UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 so the ratchet keeps its new, tighter position.`
      )
    }
  }
  return problems
}

function growthProblem(path: string, was: number, lines: number, repoRoot: string): string {
  // A naive split BREAKS THE RUNTIME for a skills/<name>/pre_run.py that
  // has no sibling loader. The Hermes scheduler stages that one file to
  // <profile>/scripts/<skill>/pre_run.py and runs it there
  // (operator/templates/pre_run_gate.py:35); a sibling module extracted
  // next to it is simply not staged, so a bare import fails on a live
  // client seat. A skill that carries `_load_sibling_module` (or the
  // `_load_skill_helpers` bootstrap) resolves siblings from the synced
  // skill dir and /app/skills, so for it the advice is the opposite:
  // extract, the way escalation_ledger.py and skill_helpers.py are
  // vendored. The review of 2026-09-10 found the old unconditional NOTE
  // steering exactly the skills that should split away from splitting.
  const isPreRun = /skills\/[^/]+\/pre_run\.py$/.test(path)
  const hasSiblingLoader =
    isPreRun &&
    /_load_sibling_module|_load_skill_helpers/.test(readFileSync(join(repoRoot, path), 'utf8'))
  return (
    `${path}: grew ${was} -> ${lines} logical lines. The ratchet only tightens — ` +
    `split the module rather than raising its baseline.` +
    (isPreRun && !hasSiblingLoader
      ? ` NOTE: the scheduler stages this file ALONE (see operator/templates/pre_run_gate.py:35), ` +
        `so a naive split breaks the runtime — give it a sibling loader first (see ` +
        `_load_sibling_module in skills/client-verification-tracker/pre_run.py), then extract.`
      : '') +
    (isPreRun && hasSiblingLoader
      ? ` This skill resolves siblings at run time, so extract into a sibling module the way ` +
        `skill_helpers.py is vendored (operator/tests/test_skill_helpers_sync.py gates the copies).`
      : '')
  )
}

const REGENERATE = process.env.UPDATE_OPERATOR_MODULE_SIZE_BASELINE === '1'

/**
 * Git in a scratch tree, with GIT_* stripped and hooks off. Under `git push`
 * the pre-push hook exports GIT_DIR and GIT_INDEX_FILE for the repo being
 * pushed, and they win over `cwd`: until 2026-11-21 `track` below ran
 * `git add -A` into the REAL index, replacing all ~6,800 entries with the one
 * fixture file `bootstrap/long.sh`, so the census tests that ran next read an
 * empty tree and every push failed. tests/hook-env-isolation.test.ts runs this
 * file under a throwaway GIT_DIR and fails if its index changes.
 */
const SCRATCH_GIT_ENV = Object.fromEntries(
  Object.entries({ ...process.env, HUSKY: '0' }).filter(([k]) => !k.startsWith('GIT_'))
)
function scratchGit(root: string, ...args: string[]): void {
  execFileSync('git', ['-c', 'core.hooksPath=/dev/null', ...args], {
    cwd: root,
    env: SCRATCH_GIT_ENV,
  })
}

/** Make a scratch tree a git repo with every file in it tracked. */
function track(root: string): void {
  scratchGit(root, 'init', '-q')
  scratchGit(root, 'add', '-A')
}

// ---------------------------------------------------------------------------
// Shell scripts: the same ratchet, its own counter and its own baseline.
//
// WHY. The 2026-09-10 review (Architecture 6) found the four largest files
// under operator/ that no ceiling could see were shell: provision-customer.sh
// (1,410 raw lines), entrypoint.sh (1,309), bootstrap.sh (917) and
// boot-smoke-test.sh (577). ShellCheck has no file-length rule any more than
// ruff does, so the ceiling lives here, beside the Python one, counted the
// same way: blanks and comment-only lines excluded. Heredoc bodies are not
// modelled, for the reason the Python counter gives about its own string
// bodies: one counter produces and checks the baseline, so only
// self-consistency matters.
//
// SEPARATE BASELINE, SAME RULES. A script that grows fails; one that shrinks
// fails until regenerated; one not in the baseline fails the moment it
// crosses the ceiling. Regenerate with the same variable as the Python half.
// ---------------------------------------------------------------------------

const SHELL_BASELINE_FILE = join(OPERATOR_DIR, 'contracts', 'operator-shell-size.json')

interface ShellBaseline {
  _comment: string
  ceiling: number
  scripts: Record<string, number>
}

export function countShellLogicalLines(source: string): number {
  let count = 0
  for (const line of source.split('\n')) {
    const trimmed = line.trim()
    if (trimmed === '') continue
    if (trimmed.startsWith('#')) continue
    count += 1
  }
  return count
}

function loadShellBaseline(): ShellBaseline {
  return JSON.parse(readFileSync(SHELL_BASELINE_FILE, 'utf8')) as ShellBaseline
}

function measureShellTree(
  operatorDir = OPERATOR_DIR,
  repoRoot = REPO_ROOT
): Record<string, number> {
  const measured: Record<string, number> = {}
  for (const abs of trackedFiles(operatorDir, '.sh', repoRoot)) {
    const rel = relative(repoRoot, abs)
    if (isTestFile(rel)) continue
    const lines = countShellLogicalLines(readFileSync(abs, 'utf8'))
    if (lines > CEILING) measured[rel] = lines
  }
  return measured
}

/**
 * The only-tightening comparison, shared by any ratchet of this shape: over
 * the ceiling and unrecorded fails, growth fails, and shrinkage fails until
 * the baseline is regenerated so the recorded number tracks reality downward.
 */
function ratchetProblems(
  measured: Record<string, number>,
  recorded: Record<string, number>,
  regenerateHint: string
): string[] {
  const problems: string[] = []
  for (const [path, lines] of Object.entries(measured)) {
    const was = recorded[path]
    if (was === undefined) {
      problems.push(
        `${path}: ${lines} logical lines, over the ${CEILING} ceiling and not in the baseline. ` +
          `Split it below the ceiling. The baseline is not a remedy: it records only files that ` +
          `were already over, and is regenerated only after one shrinks.`
      )
    } else if (lines > was) {
      problems.push(
        `${path}: grew ${was} -> ${lines} logical lines. The ratchet only tightens: ` +
          `split the script rather than raising its baseline.`
      )
    }
  }
  for (const [path, was] of Object.entries(recorded)) {
    const now = measured[path]
    if (now === undefined) {
      problems.push(`${path}: no longer over the ceiling (was ${was}). ${regenerateHint}`)
    } else if (now < was) {
      problems.push(`${path}: shrank ${was} -> ${now} logical lines. ${regenerateHint}`)
    }
  }
  return problems
}

describe('operator module-size ratchet', () => {
  it('the counter can distinguish code from comments and docstrings', () => {
    // Law 12: a counter that returned the raw line count would pass every
    // assertion below about growth while measuring nothing about code. Prove
    // the instrument discriminates before trusting what it reports.
    const sample = [
      'import os', //      counts (1)
      '', //               blank
      '# a comment', //    comment only
      '"""', //            opens a bare docstring
      'docstring body', // inside the string
      '"""', //            closes it
      'X = 1', //          counts (2)
      'SQL = """', //      counts (3) — code outside the quote
      'SELECT 1', //       inside the string
      '"""', //            closes it
      'Y = 2', //          counts (4)
    ].join('\n')
    expect(countLogicalLines(sample)).toBe(4)
    expect(countLogicalLines('')).toBe(0)
    expect(countLogicalLines('# only a comment')).toBe(0)

    // The regression that the first draft of this counter actually had: the
    // closing quote of an assignment block was read as opening a docstring, so
    // everything after it vanished. `Y = 2` above is the line that caught it —
    // if this counter breaks that way again, the sample drops to 3.
    expect(countLogicalLines(['A = """', 'body', '"""', 'B = 1'].join('\n'))).toBe(2)

    // A single-line triple-quoted docstring must not leave the scanner stuck
    // inside a string for the rest of the file.
    expect(countLogicalLines(['"""one liner."""', 'C = 1'].join('\n'))).toBe(1)
  })

  it('baseline is well-formed and matches the enforced ceiling', () => {
    const baseline = loadBaseline()
    expect(baseline.ceiling).toBe(CEILING)
    for (const [path, lines] of Object.entries(baseline.modules)) {
      expect(lines, `${path} baselined below the ceiling`).toBeGreaterThan(CEILING)
    }
  })

  it('no operator module has grown past its baseline, and no new module is over the ceiling', () => {
    const measured = measureTree()

    if (REGENERATE) {
      const modules: Record<string, number> = {}
      for (const key of Object.keys(measured).sort()) modules[key] = measured[key]
      const next: Baseline = {
        _comment:
          'Logical-line census of non-test operator/**/*.py modules over the ceiling. ' +
          'Generated and enforced by tests/operator-module-size.test.ts — do not hand-edit. ' +
          'Regenerate with UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 npx vitest run tests/operator-module-size.test.ts. ' +
          'A module leaves this file by getting smaller; nothing may enter it by getting bigger.',
        ceiling: CEILING,
        modules,
      }
      writeFileSync(BASELINE_FILE, JSON.stringify(next, null, 2) + '\n', 'utf8')
      return
    }

    const problems = pythonRatchetProblems(measured, loadBaseline().modules)
    expect(problems, problems.join('\n')).toEqual([])
    // Reads the whole operator tree; on a busy laptop that can pass the 5 s default.
  }, 60_000)

  it('walks the seat runtime: a grown baselined overlay module and a new over-ceiling one both fail', () => {
    // Law 12: the overlay was skipped by name until 2026-11-10 while the skip's
    // comment promised a baseline that did not exist. Prove the walk reaches it
    // and the verdict rejects both kinds of growth there.
    const root = mkdtempSync(join(tmpdir(), 'module-size-overlay-'))
    try {
      const shared = join(root, 'operator', 'hermes-smd-overlay', 'shared')
      mkdirSync(shared, { recursive: true })
      const body = (n: number) => Array.from({ length: n }, (_, i) => `x${i} = ${i}`).join('\n')
      writeFileSync(join(shared, 'grown.py'), body(CEILING + 20))
      writeFileSync(join(shared, 'fresh.py'), body(CEILING + 1))
      mkdirSync(join(root, 'operator', 'hermes-smd-overlay', 'tests_e2e'))
      writeFileSync(join(root, 'operator', 'hermes-smd-overlay', 'tests_e2e', 'big.py'), body(900))
      track(root)

      const measured = measureTree(join(root, 'operator'), root)
      expect(measured).toEqual({
        'operator/hermes-smd-overlay/shared/grown.py': CEILING + 20,
        'operator/hermes-smd-overlay/shared/fresh.py': CEILING + 1,
      })
      const problems = pythonRatchetProblems(
        measured,
        { 'operator/hermes-smd-overlay/shared/grown.py': CEILING + 10 },
        root
      )
      expect([...problems].sort()).toEqual([
        'operator/hermes-smd-overlay/shared/fresh.py: 501 logical lines, over the 500 ceiling and not in the baseline. ' +
          'Split it below the ceiling. The baseline is not a remedy: it records only files that ' +
          'were already over, and is regenerated only after one shrinks.',
        'operator/hermes-smd-overlay/shared/grown.py: grew 510 -> 520 logical lines. The ratchet only tightens — ' +
          'split the module rather than raising its baseline.',
      ])
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})

describe('only tracked files are measured', () => {
  it('an untracked oversized file under the overlay build output is ignored; a tracked one fails', () => {
    // 2026-11-18: the walk counted pip's untracked build/ copy, so a push was
    // refused for files the commit did not hold. Prove the census skips it, and
    // that tracking the same kind of file still fails it.
    const root = mkdtempSync(join(tmpdir(), 'module-size-tracked-'))
    try {
      const body = (n: number) => Array.from({ length: n }, (_, i) => `x${i} = ${i}`).join('\n')
      const build = join(root, 'operator', 'hermes-smd-overlay', 'build', 'lib', 'shared')
      mkdirSync(build, { recursive: true })
      const shared = join(root, 'operator', 'hermes-smd-overlay', 'shared')
      mkdirSync(shared, { recursive: true })
      writeFileSync(join(shared, 'small.py'), body(10))
      track(root)
      writeFileSync(join(build, 'huge.py'), body(4000)) // untracked, as pip leaves it
      expect(measureTree(join(root, 'operator'), root)).toEqual({})

      writeFileSync(join(shared, 'new_big.py'), body(CEILING + 1))
      scratchGit(root, 'add', 'operator/hermes-smd-overlay/shared/new_big.py')
      const measured = measureTree(join(root, 'operator'), root)
      expect(measured).toEqual({ 'operator/hermes-smd-overlay/shared/new_big.py': CEILING + 1 })
      expect(pythonRatchetProblems(measured, {}, root)).toHaveLength(1)
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})

describe('operator shell-script size ratchet', () => {
  it('the shell counter excludes blanks and comment-only lines and nothing else', () => {
    // Law 12, same as the Python counter: prove the instrument discriminates
    // before trusting the numbers it reports.
    const sample = [
      '#!/usr/bin/env bash', // shebang is a comment line
      'set -euo pipefail', //   counts (1)
      '', //                    blank
      '# a comment', //         comment only
      '  # indented comment', // comment only
      'echo "x" # trailing', // counts (2): code outside the comment
      'if [ -n "$X" ]; then', // counts (3)
      '  exit 1', //            counts (4)
      'fi', //                  counts (5)
    ].join('\n')
    expect(countShellLogicalLines(sample)).toBe(5)
    expect(countShellLogicalLines('')).toBe(0)
    expect(countShellLogicalLines('# only a comment')).toBe(0)
  })

  it('shell baseline is well-formed and matches the enforced ceiling', () => {
    const baseline = loadShellBaseline()
    expect(baseline.ceiling).toBe(CEILING)
    for (const [path, lines] of Object.entries(baseline.scripts)) {
      expect(lines, `${path} baselined below the ceiling`).toBeGreaterThan(CEILING)
    }
  })

  it('no operator shell script has grown past its baseline, and no new script is over the ceiling', () => {
    const measured = measureShellTree()

    if (REGENERATE) {
      const scripts: Record<string, number> = {}
      for (const key of Object.keys(measured).sort()) scripts[key] = measured[key]
      const next: ShellBaseline = {
        _comment:
          'Logical-line census of non-test operator/**/*.sh scripts over the ceiling. ' +
          'Generated and enforced by tests/operator-module-size.test.ts (the shell half); do not hand-edit. ' +
          'Regenerate with UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 npx vitest run tests/operator-module-size.test.ts. ' +
          'A script leaves this file by getting smaller; nothing may enter it by getting bigger.',
        ceiling: CEILING,
        scripts,
      }
      writeFileSync(SHELL_BASELINE_FILE, JSON.stringify(next, null, 2) + '\n', 'utf8')
      return
    }

    const problems = ratchetProblems(
      measured,
      loadShellBaseline().scripts,
      'Regenerate the baseline with UPDATE_OPERATOR_MODULE_SIZE_BASELINE=1 so the ratchet keeps its new, tighter position.'
    )
    expect(problems, problems.join('\n')).toEqual([])
    // Reads the whole operator tree; on a busy laptop that can pass the 5 s default.
  }, 60_000)

  it('walks the seat runtime: an over-ceiling overlay script is measured and fails unrecorded', () => {
    const root = mkdtempSync(join(tmpdir(), 'shell-size-overlay-'))
    try {
      const dir = join(root, 'operator', 'hermes-smd-overlay', 'bootstrap')
      mkdirSync(dir, { recursive: true })
      writeFileSync(
        join(dir, 'long.sh'),
        Array.from({ length: CEILING + 3 }, () => 'true').join('\n')
      )
      track(root)
      const measured = measureShellTree(join(root, 'operator'), root)
      expect(measured).toEqual({ 'operator/hermes-smd-overlay/bootstrap/long.sh': CEILING + 3 })
      expect(ratchetProblems(measured, {}, 'regenerate')).toHaveLength(1)
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
