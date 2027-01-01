/**
 * Guard coverage for the git -> R2 config publisher (ss #2082).
 *
 * `scripts/ci-publish-customer-configs.sh` writes the object a running Machine
 * boots from. Two of its behaviors are load-bearing enough that a regression
 * would be silent and expensive, so they are exercised here rather than trusted:
 *
 *  1. NEVER CREATE. A merge must not conjure config for a seat nobody
 *     provisioned, and "I could not tell whether an object exists" must not
 *     collapse into "there is none". Only a 404 is a skip.
 *  2. ONE KEY SPACE. The publisher writes `vaults/<slug>/customer.yaml` and
 *     nothing else. The `output-classes.json` key beside it belongs to the
 *     portal (ADR 0083).
 *
 * Plus the boot half: `operator/templates/entrypoint.sh` must validate the
 * fetched candidate BEFORE it becomes the live config.
 *
 * No live R2. The `aws` and `npx` the script invokes are replaced by stubs on
 * PATH, backed by a directory that stands in for the bucket, so the read-back
 * verification is a real byte comparison against what the script actually
 * uploaded.
 */
import { execFileSync } from 'node:child_process'
import { createHash, createPublicKey, verify } from 'node:crypto'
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

import { afterEach, describe, expect, it, vi } from 'vitest'
import { parse as parseYaml } from 'yaml'

import { testSigningEnv } from './fixtures/fake-r2'

// Each publisher or reconciler run spawns the spec compiler (tsx) once per
// seat, so a run takes seconds, not milliseconds, under a parallel suite.
vi.setConfig({ testTimeout: 60_000 })

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const PUBLISHER = join(REPO_ROOT, 'scripts', 'ci-publish-customer-configs.sh')
const ENTRYPOINT = join(REPO_ROOT, 'operator', 'templates', 'entrypoint.sh')

/** Minimal well-formed config body. The stub validator decides pass/fail. */
function configBody(slug: string): string {
  return `customer_id: ${slug}\nvertical: law-firm\n`
}

const FAKE_AWS = `#!/usr/bin/env bash
# Stand-in for the aws CLI. Logs every invocation, and backs s3 cp with a
# directory so the publisher's read-back comparison is a real one.
echo "$*" >> "\${FAKE_AWS_LOG}"
BUCKET_DIR="\${FAKE_AWS_BUCKET_DIR}"

if [ "$1" = "s3api" ] && [ "$2" = "head-object" ]; then
  key=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --key) key="$2"; shift 2 ;;
      *) shift ;;
    esac
  done
  if [ -n "\${FAKE_AWS_HEAD_ERROR:-}" ]; then
    echo "An error occurred (403) when calling the HeadObject operation: Forbidden" >&2
    exit 254
  fi
  if [ -f "\${BUCKET_DIR}/\${key}" ]; then exit 0; fi
  echo "An error occurred (404) when calling the HeadObject operation: Not Found" >&2
  exit 254
fi

if [ "$1" = "s3" ] && [ "$2" = "cp" ]; then
  src="$3"; dst="$4"
  case "\${dst}" in
    s3://*)
      key="\${dst#s3://}"; key="\${key#*/}"
      mkdir -p "$(dirname "\${BUCKET_DIR}/\${key}")"
      cp "\${src}" "\${BUCKET_DIR}/\${key}"
      # FAKE_AWS_READBACK_FAIL_KEY: the upload of that key lands, and every
      # read of it after the upload fails (a read-back that cannot verify).
      if [ "\${key}" = "\${FAKE_AWS_READBACK_FAIL_KEY:-}" ]; then touch "\${BUCKET_DIR}/.readback-fail"; fi
      exit 0
      ;;
    *)
      key="\${src#s3://}"; key="\${key#*/}"
      if [ "\${key}" = "\${FAKE_AWS_READBACK_FAIL_KEY:-}" ] && [ -f "\${BUCKET_DIR}/.readback-fail" ]; then
        echo "read timed out" >&2; exit 254
      fi
      [ -f "\${BUCKET_DIR}/\${key}" ] || { echo "no such object" >&2; exit 254; }
      cp "\${BUCKET_DIR}/\${key}" "\${dst}"
      exit 0
      ;;
  esac
fi

if [ "$1" = "s3" ] && [ "$2" = "rm" ]; then
  key="\${3#s3://}"; key="\${key#*/}"
  rm -f "\${BUCKET_DIR}/\${key}"
  exit 0
fi

echo "unexpected aws invocation: $*" >&2
exit 99
`

// Stand-in for `uv run ... python3 -m tasks.work_kind_proof <file>` (the kind-proofs
// validator, scripts/lib/kind-proofs-publish.sh). The real validator has its
// own suite (operator/runners/tasks/tests/test_work_kind_proof.py); here what matters
// is that the publisher gates the upload on its exit code. A file holding the
// word INVALID is refused, as the real one refuses a bad kind key.
const FAKE_UV = `#!/usr/bin/env bash
echo "$*" >> "\${FAKE_UV_LOG}"
while [ "$1" != tasks.work_kind_proof ]; do shift; done
file="$2"
if grep -q INVALID "\${file}"; then echo "\${file}: lane key 'INVALID' is not a kind key" >&2; exit 1; fi
if [ -n "\${3:-}" ]; then { cat "\${file}"; echo "# the older switch keys too"; } > "$3"; fi
exit 0
`

const FAKE_NPX = `#!/usr/bin/env bash
# Stand-in for the validator invocation. The real validator has its own suite;
# what matters here is that the publisher gates the upload on its exit code.
# \`npx --quiet wrangler d1 execute\` answers one fleet_status column, the first
# word after SELECT, from FAKE_D1_<column>; unset is a seat with no row.
if [ "$2" = "wrangler" ]; then
  sql=""; for a in "$@"; do sql="$a"; done
  col="$(echo "$sql" | awk '{print $2}')"; name="FAKE_D1_\${col}"
  VALUE="\${!name:-}" node -e 'const v=process.env.VALUE;process.stdout.write(JSON.stringify([{results:v?[{v}]:[]}]))'
  exit 0
fi
cfg=""
for a in "$@"; do cfg="$a"; done
echo "\${cfg}" >> "\${FAKE_NPX_LOG}"
case " \${FAKE_VALIDATOR_FAIL:-} " in
  *" \${cfg} "*) echo "validation failed" >&2; exit 1 ;;
esac
exit 0
`

interface Fixture {
  root: string
  binDir: string
  bucketDir: string
  awsLog: string
  npxLog: string
  uvLog: string
  before: string
  after: string
}

const fixtures: string[] = []

function git(root: string, args: string[]): string {
  return execFileSync(
    'git',
    [
      '-c',
      'user.email=t@example.com',
      '-c',
      'user.name=t',
      // Fixture repos must not inherit this repo's hooks: husky points
      // core.hooksPath at .husky/, and it is inherited, so a fixture commit
      // would run the real pre-commit hook against a temp dir with none of its
      // tooling installed.
      '-c',
      'core.hooksPath=/dev/null',
      ...args,
    ],
    {
      cwd: root,
      encoding: 'utf8',
      // The load-bearing half. `cwd` does NOT make a git invocation
      // self-contained: GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE win over it,
      // and git EXPORTS them to every hook it runs. So under `git push` these
      // fixtures were committing into the parent repository's git dir rather
      // than their own, and all eight assertions failed on a truncated
      // "Command failed: git commit" that named neither the cause nor the repo.
      //
      // The tell was that they passed standalone and failed only inside a hook.
      // A test whose result depends on who invoked it is measuring its
      // environment rather than its subject; stripping GIT_* is what makes the
      // fixture actually throwaway.
      env: Object.fromEntries(
        Object.entries({ ...process.env, HUSKY: '0' }).filter(([k]) => !k.startsWith('GIT_'))
      ),
    }
  )
}

/**
 * A throwaway repo whose HEAD commit changes `customer.yaml` for each of
 * `slugs`, so the publisher's push-range diff has something to find.
 */
function makeFixture(
  slugs: string[],
  opts: { deleted?: string[]; unchanged?: string[]; laneProofs?: Record<string, string> } = {}
): Fixture {
  const root = mkdtempSync(join(tmpdir(), 'config-publish-'))
  fixtures.push(root)

  git(root, ['init', '-q', '-b', 'main'])
  // The publisher confirms its commit is still origin/main's head before each
  // upload (the stale-run guard); the fixture is its own origin.
  git(root, ['remote', 'add', 'origin', root])
  // A baseline commit so BEFORE..AFTER is a real range. Pre-create any config
  // the test wants DELETED in the second commit, or left UNCHANGED by it.
  writeFileSync(join(root, 'README.md'), 'fixture\n')
  for (const slug of [...(opts.deleted ?? []), ...(opts.unchanged ?? [])]) {
    mkdirSync(join(root, 'operator', 'customers', slug), { recursive: true })
    writeFileSync(join(root, 'operator', 'customers', slug, 'customer.yaml'), configBody(slug))
  }
  git(root, ['add', '-A'])
  git(root, ['commit', '-q', '-m', 'baseline'])
  const before = git(root, ['rev-parse', 'HEAD']).trim()

  for (const slug of slugs) {
    mkdirSync(join(root, 'operator', 'customers', slug), { recursive: true })
    writeFileSync(join(root, 'operator', 'customers', slug, 'customer.yaml'), configBody(slug))
  }
  for (const slug of opts.deleted ?? []) {
    rmSync(join(root, 'operator', 'customers', slug, 'customer.yaml'))
  }
  for (const [slug, body] of Object.entries(opts.laneProofs ?? {})) {
    writeFileSync(join(root, 'operator', 'customers', slug, 'kind-proofs.yaml'), body)
  }
  git(root, ['add', '-A'])
  // --allow-empty: the no-op case below deliberately commits nothing.
  git(root, ['commit', '-q', '--allow-empty', '-m', 'change configs'])
  const after = git(root, ['rev-parse', 'HEAD']).trim()

  const binDir = join(root, '.fakebin')
  mkdirSync(binDir)
  writeFileSync(join(binDir, 'aws'), FAKE_AWS)
  writeFileSync(join(binDir, 'npx'), FAKE_NPX)
  writeFileSync(join(binDir, 'uv'), FAKE_UV)
  chmodSync(join(binDir, 'aws'), 0o755)
  chmodSync(join(binDir, 'npx'), 0o755)
  chmodSync(join(binDir, 'uv'), 0o755)

  const bucketDir = join(root, '.bucket')
  mkdirSync(bucketDir)

  return {
    root,
    binDir,
    bucketDir,
    awsLog: join(root, 'aws.log'),
    npxLog: join(root, 'npx.log'),
    uvLog: join(root, 'uv.log'),
    before,
    after,
  }
}

/** Mark a key as already present in the stand-in bucket (i.e. provisioned). */
function seedObject(fx: Fixture, key: string, body: string): void {
  const dest = join(fx.bucketDir, key)
  mkdirSync(join(dest, '..'), { recursive: true })
  writeFileSync(dest, body)
}

interface RunResult {
  code: number
  stdout: string
  stderr: string
  awsCalls: string[]
  npxCalls: string[]
  uvCalls: string[]
}

function runPublisher(fx: Fixture, env: Record<string, string> = {}): RunResult {
  // Strip GIT_* for the same reason the `git` helper above does, and it matters
  // more here: the publisher's first act is a `git diff` of the push range, so
  // an inherited GIT_DIR points it at the parent repository and it reports the
  // real repo's changed files instead of the fixture's. `cwd` does not override
  // those variables, and git exports them to every hook, which is why this only
  // failed under `git push`. SEAT_SPEC_* goes too: a shell holding the real
  // signing key turns on spec publishing, so a fixture expecting one upload saw
  // three. Tests that sign pass their own key in `env`.
  const inherited = Object.fromEntries(
    Object.entries(process.env).filter(
      ([k]) => !k.startsWith('GIT_') && !k.startsWith('SEAT_SPEC_')
    )
  ) as Record<string, string>
  const childEnv = {
    ...inherited,
    PATH: `${fx.binDir}:${process.env.PATH ?? ''}`,
    BEFORE_SHA: fx.before,
    AFTER_SHA: fx.after,
    // Explicit creds so the script never reaches the Cloudflare derivation path.
    R2_ACCESS_KEY_ID: 'test-key-id',
    R2_SECRET_ACCESS_KEY: 'test-secret',
    R2_ENDPOINT_URL: 'https://example.invalid',
    FAKE_AWS_LOG: fx.awsLog,
    FAKE_NPX_LOG: fx.npxLog,
    FAKE_UV_LOG: fx.uvLog,
    FAKE_AWS_BUCKET_DIR: fx.bucketDir,
    ...env,
  }

  let outcome: { code: number; stdout: string; stderr: string }
  try {
    const stdout = execFileSync('bash', [PUBLISHER], {
      cwd: fx.root,
      encoding: 'utf8',
      env: childEnv,
    })
    outcome = { code: 0, stdout, stderr: '' }
  } catch (err) {
    const e = err as { status?: number; stdout?: Buffer | string; stderr?: Buffer | string }
    outcome = {
      code: e.status ?? 1,
      stdout: String(e.stdout ?? ''),
      stderr: String(e.stderr ?? ''),
    }
  }

  const readLog = (path: string): string[] => {
    try {
      return readFileSync(path, 'utf8').split('\n').filter(Boolean)
    } catch {
      return []
    }
  }
  return {
    ...outcome,
    awsCalls: readLog(fx.awsLog),
    npxCalls: readLog(fx.npxLog),
    uvCalls: readLog(fx.uvLog),
  }
}

/** The three keys the publisher may write, as an upload's destination. */
const OWNED_WRITE =
  / s3:\/\/smd-customer-config\/(vaults\/[a-z0-9-]+\/(customer\.yaml|spec-pointer\.json)|fleet\/specs\/[a-z0-9-]+\/[0-9a-f]{64}\.json) /

/** Writes only. `s3 cp s3://... <local>` is the publisher's read-back verify. */
const uploads = (calls: string[]): string[] =>
  calls.filter((c) => c.startsWith('s3 cp ') && !c.startsWith('s3 cp s3://'))

afterEach(() => {
  while (fixtures.length > 0) {
    const dir = fixtures.pop()
    if (dir) rmSync(dir, { recursive: true, force: true })
  }
})

describe('ci-publish-customer-configs: never-create guard', () => {
  it('publishes a changed config when the slug already has an object', () => {
    const fx = makeFixture(['ashton-price'])
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'stale: true\n')

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(1)
    expect(uploads(res.awsCalls)[0]).toContain(
      's3://smd-customer-config/vaults/ashton-price/customer.yaml'
    )
    // The read-back comparison passed against real bytes, not a stubbed OK.
    expect(readFileSync(join(fx.bucketDir, 'vaults/ashton-price/customer.yaml'), 'utf8')).toBe(
      configBody('ashton-price')
    )
    expect(res.stdout).toContain('ashton-price published')
  })

  it('never creates an object for a slug that has none', () => {
    const fx = makeFixture(['never-provisioned'])

    const res = runPublisher(fx)

    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout).toContain('first publish is Captain-gated')
    // A skipped unprovisioned slug is not a pipeline failure.
    expect(res.code).toBe(0)
  })

  it('refuses to guess when the existence check fails for any reason but 404', () => {
    const fx = makeFixture(['ashton-price'])
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'stale: true\n')

    const res = runPublisher(fx, { FAKE_AWS_HEAD_ERROR: '1' })

    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.code).not.toBe(0)
    expect(res.stdout + res.stderr).toContain('refusing to guess whether the seat is provisioned')
  })

  it('does not delete the object a live Machine boots from when the file is removed', () => {
    const fx = makeFixture([], { deleted: ['retired-seat'] })
    seedObject(fx, 'vaults/retired-seat/customer.yaml', 'live: true\n')

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(res.awsCalls).toHaveLength(0)
    expect(res.stdout).toContain('customer retirement is manual')
    expect(readFileSync(join(fx.bucketDir, 'vaults/retired-seat/customer.yaml'), 'utf8')).toBe(
      'live: true\n'
    )
  })
})

describe('ci-publish-customer-configs: one key space', () => {
  it('writes only the customer.yaml and seat-spec keys, never a neighbouring key', () => {
    const fx = makeFixture(['ashton-price', 'pilot-law'])
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'a\n')
    seedObject(fx, 'vaults/pilot-law/customer.yaml', 'b\n')

    const res = runPublisher(fx, testSigningEnv(fx.root))
    expect(uploads(res.awsCalls)).toHaveLength(6)

    expect(res.code).toBe(0)
    for (const call of res.awsCalls) {
      expect(call).not.toContain('output-classes')
    }
    // Every write is one of the three keys this publisher owns: the
    // customer.yaml, the content-addressed spec, the spec pointer.
    for (const call of uploads(res.awsCalls)) {
      expect(call).toMatch(OWNED_WRITE)
    }
  })

  it('constructs the key from a constant basename and a charset-bounded slug', () => {
    const source = readFileSync(PUBLISHER, 'utf8')
    // One assignment, one literal. If a future edit made the object name an
    // input, these two assertions are what fail.
    const basenameAssignments = source.match(/^R2_CONFIG_BASENAME=.*$/gm) ?? []
    expect(basenameAssignments).toEqual(['R2_CONFIG_BASENAME="customer.yaml"'])
    const keyAssignments = source.match(/^[ \t]*key=.*$/gm) ?? []
    expect(keyAssignments).toEqual(['  key="vaults/${slug}/${R2_CONFIG_BASENAME}"'])
    // The slug segment carries the canonical pattern (#2285), not a looser
    // one. tests/customer-slug-pattern.test.ts holds all four guards to the
    // same shape; this assertion pins the key guard's copy of it.
    expect(source).toContain('^vaults/[a-z0-9][a-z0-9-]{0,38}[a-z0-9]/customer\\.yaml$')
  })

  it('refuses a slug that could name any other object', () => {
    // `.` is the character that separates `customer.yaml` from
    // `output-classes.json`; the slug charset cannot carry one.
    const fx = makeFixture(['bad.slug'])
    seedObject(fx, 'vaults/bad.slug/customer.yaml', 'x\n')

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(res.awsCalls).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('Refusing to publish suspicious slug')
  })
})

describe('ci-publish-customer-configs: validation and template dirs', () => {
  it('skips scaffold dirs and tombstones before the validator runs', () => {
    // The templates carry deliberate placeholder values and fail validation;
    // reaching the validator at all would fail the whole job. A decommissioned
    // seat's tombstone is a record, never a seat (scripts/lib/seat-dir.sh).
    // A preset of the one template (ADR 0100) sits one level deeper and is not a
    // seat either; read as basename(dirname) it would be a seat named after it.
    const fx = makeFixture([
      '_template',
      '_other-scaffold',
      '_template/presets/self-serve',
      'gone.decommissioned.2026-10-01',
    ])

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(res.awsCalls).toHaveLength(0)
    expect(res.npxCalls).toHaveLength(0)
    expect(res.stdout).toContain('Skipping scaffold dir: _template')
    expect(res.stdout).toContain('Skipping scaffold dir: _other-scaffold')
    expect(res.stdout).toContain('Skipping tombstone dir: gone.decommissioned.2026-10-01')
    expect(res.stdout).not.toContain('self-serve')
  })

  it('does not publish a config that fails validation', () => {
    const fx = makeFixture(['ashton-price'])
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'good: true\n')

    const res = runPublisher(fx, {
      FAKE_VALIDATOR_FAIL: 'operator/customers/ashton-price/customer.yaml',
    })

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    // The object a live seat boots from is untouched.
    expect(readFileSync(join(fx.bucketDir, 'vaults/ashton-price/customer.yaml'), 'utf8')).toBe(
      'good: true\n'
    )
  })

  it('publishes nothing when the push range touched no customer.yaml', () => {
    const fx = makeFixture([])

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(res.awsCalls).toHaveLength(0)
    expect(res.stdout).toContain('nothing to publish')
  })
})

// A seat's kind-proofs.yaml rides the same publish as its customer.yaml
// (2026-12-09: PR #4475's six merged revocations reached no seat, because only
// the provisioner wrote vaults/<slug>/kind-proofs.yaml).
describe('ci-publish-customer-configs: kind proofs reach the vault on merge', () => {
  const PROOFS_KEY = 'vaults/ashton-price/kind-proofs.yaml'
  const OLDER_KEY = 'vaults/ashton-price/lane-proofs.yaml'
  const REVOKED =
    'schema: 1\nlanes: {}\nrevoked:\n  - key: document-drafter.memo\n    why: the workspace takes it\n    taken_by: workrunner\n'

  it('publishes a merged kind-proofs.yaml when it is the only file the merge changed', () => {
    const fx = makeFixture([], {
      unchanged: ['ashton-price'],
      laneProofs: { 'ashton-price': REVOKED },
    })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', configBody('ashton-price'))
    seedObject(fx, PROOFS_KEY, 'schema: 1\nlanes: {}\nrevoked: []\n')

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(REVOKED)
    // And the copy a seat on the release before reads, with each switch under its older key too.
    expect(readFileSync(join(fx.bucketDir, OLDER_KEY), 'utf8')).toBe(
      `${REVOKED}# the older switch keys too\n`
    )
    // Validated by the task runner's own validator, on the authored file, first.
    expect(res.uvCalls).toHaveLength(1)
    expect(res.uvCalls[0]).toMatch(
      /python3 -m tasks\.work_kind_proof operator\/customers\/ashton-price\/kind-proofs\.yaml \S+$/
    )
    expect(uploads(res.awsCalls).filter((c) => c.includes('customer.yaml'))).toHaveLength(0)
  })

  it('refuses a kind-proofs.yaml the validator rejects, before anything is written', () => {
    const fx = makeFixture(['ashton-price'], {
      laneProofs: { 'ashton-price': 'schema: 1\nlanes:\n  INVALID: {}\nrevoked: []\n' },
    })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'stale: true\n')
    seedObject(fx, PROOFS_KEY, REVOKED)

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(REVOKED)
    expect(readFileSync(join(fx.bucketDir, 'vaults/ashton-price/customer.yaml'), 'utf8')).toBe(
      'stale: true\n'
    )
  })

  it('removes the vault copy of a seat that authors none (the seat keeps its own)', () => {
    const fx = makeFixture(['ashton-price'])
    seedObject(fx, 'vaults/ashton-price/customer.yaml', configBody('ashton-price'))
    for (const key of [PROOFS_KEY, OLDER_KEY]) seedObject(fx, key, REVOKED)

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    for (const key of [PROOFS_KEY, OLDER_KEY]) {
      expect(res.awsCalls.some((c) => c.startsWith(`s3 rm s3://smd-customer-config/${key}`))).toBe(
        true
      )
      expect(existsSync(join(fx.bucketDir, key))).toBe(false)
    }
    expect(res.uvCalls).toHaveLength(0)
  })
})

// Three faults the review of PR #4490 found, each a kind of work opened or closed on a
// seat by the wrong bytes, or an operator misled about what the vault holds.
describe('ci-publish-customer-configs: kind proofs, stale runs, cap and read-back', () => {
  const PROOFS_KEY = 'vaults/ashton-price/kind-proofs.yaml'
  const OLD = 'schema: 1\nlanes: {}\nrevoked: []\n'
  const REVOKED =
    'schema: 1\nlanes: {}\nrevoked:\n  - key: document-drafter.memo\n    why: the workspace takes it\n    taken_by: workrunner\n'

  it('deploy.yml runs one publisher at a time, never cancelling one mid-publish', () => {
    const workflow = parseYaml(
      readFileSync(join(REPO_ROOT, '.github', 'workflows', 'deploy.yml'), 'utf8')
    ) as { jobs: Record<string, { concurrency?: unknown }> }
    expect(workflow.jobs['publish-customer-configs']?.concurrency).toEqual({
      group: 'publish-customer-configs',
      'cancel-in-progress': false,
    })
  })

  it('a run whose commit is no longer main head publishes nothing', () => {
    const fx = makeFixture([], {
      unchanged: ['ashton-price'],
      laneProofs: { 'ashton-price': OLD },
    })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', 'stale: true\n')
    seedObject(fx, PROOFS_KEY, REVOKED)
    // A newer merge lands on main while this older run waits to publish.
    const newer = git(fx.root, ['commit-tree', `${fx.after}^{tree}`, '-p', fx.after, '-m', 'newer'])
    git(fx.root, ['update-ref', 'refs/heads/main', newer.trim()])

    const res = runPublisher(fx)

    expect(res.code, res.stdout + res.stderr).toBe(0)
    expect(res.stdout).toMatch(/main moved on/)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(REVOKED)
    expect(readFileSync(join(fx.bucketDir, 'vaults/ashton-price/customer.yaml'), 'utf8')).toBe(
      'stale: true\n'
    )
  })

  it('a run that cannot read origin/main publishes nothing and fails', () => {
    const fx = makeFixture([], {
      unchanged: ['ashton-price'],
      laneProofs: { 'ashton-price': REVOKED },
    })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', configBody('ashton-price'))
    seedObject(fx, PROOFS_KEY, OLD)
    git(fx.root, ['remote', 'set-url', 'origin', join(fx.root, 'no-such-remote')])

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(OLD)
  })

  it('refuses a kind-proofs.yaml over the seat adopter cap, before validating or writing', () => {
    const big = `${REVOKED}${'#'.repeat(256 * 1024)}\n`
    const fx = makeFixture(['ashton-price'], { laneProofs: { 'ashton-price': big } })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', configBody('ashton-price'))
    seedObject(fx, PROOFS_KEY, OLD)

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(res.stderr).toMatch(/262144-byte cap/)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.uvCalls).toHaveLength(0)
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(OLD)
  })

  it('an upload whose read-back fails is reported as unknown, not as unpublished', () => {
    const fx = makeFixture(['ashton-price'], { laneProofs: { 'ashton-price': REVOKED } })
    seedObject(fx, 'vaults/ashton-price/customer.yaml', configBody('ashton-price'))
    seedObject(fx, PROOFS_KEY, OLD)

    const res = runPublisher(fx, { FAKE_AWS_READBACK_FAIL_KEY: PROOFS_KEY })
    const out = res.stdout + res.stderr

    expect(res.code).not.toBe(0)
    // The upload landed: the seat may adopt it, and the log must say so.
    expect(readFileSync(join(fx.bucketDir, PROOFS_KEY), 'utf8')).toBe(REVOKED)
    expect(out).toMatch(/upload state is unknown/)
    expect(out).not.toMatch(/kind-proofs\.yaml was not published/)
  })
})

describe('ci-publish-customer-configs: image guard (2026-10-13 A&P outage)', () => {
  // The incident's shape: a config that adds an hourly cron whose pre_run.py
  // ships only in a newer image than the one the seat runs.
  const withCron = (slug: string): string =>
    [
      `customer_id: ${slug}`,
      'vertical: law-firm',
      'personas:',
      '  - slug: operator',
      '    skills:',
      '      - name: inbox-triage',
      '        version: pending',
      '        enabled: true',
      '      - name: connector-auth-check',
      '        version: pending',
      '        enabled: true',
      '    cron:',
      '      - skill: connector-auth-check',
      "        schedule: '13 * * * *'",
      '        pre_run: pre_run.py',
      '        wake_policy: pre_run_decides',
      '',
    ].join('\n')
  const withoutCron = (slug: string): string =>
    [
      `customer_id: ${slug}`,
      'vertical: law-firm',
      'personas:',
      '  - slug: operator',
      '    skills:',
      '      - name: inbox-triage',
      '        version: pending',
      '        enabled: true',
      '',
    ].join('\n')
  const manifest = (skills: Record<string, string[]>): string =>
    JSON.stringify({
      schema_version: 1,
      built_from: '7c75042c',
      skills: Object.fromEntries(
        Object.entries(skills).map(([name, files]) => [name, { pin: 'abc123', files }])
      ),
    })

  function fixtureWith(slug: string, body: string): Fixture {
    const fx = makeFixture([slug])
    writeFileSync(join(fx.root, 'operator', 'customers', slug, 'customer.yaml'), body)
    git(fx.root, ['add', '-A'])
    git(fx.root, ['commit', '-q', '-m', 'config names a new cron'])
    fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
    return fx
  }

  it('refuses a config naming a pre_run the running image lacks, leaving the object untouched', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    // The older image: connector-auth-check is not in it at all.
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({ 'inbox-triage': ['SKILL.md'] })
    )

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('pre_run:connector-auth-check/pre_run.py')
    expect(res.stdout + res.stderr).toContain('built from 7c75042c')
    expect(readFileSync(join(fx.bucketDir, 'vaults/ashton-price/customer.yaml'), 'utf8')).toBe(
      withoutCron('ashton-price')
    )
  })

  it('refuses when the skill is in the image but its pre_run is not', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({ 'inbox-triage': ['SKILL.md'], 'connector-auth-check': ['SKILL.md'] })
    )

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('pre_run:connector-auth-check/pre_run.py')
  })

  it('publishes the same config once the running image carries the pre_run', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({
        'inbox-triage': ['SKILL.md'],
        'connector-auth-check': ['SKILL.md', 'pre_run.py'],
      })
    )

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(1)
    expect(res.stdout).toContain('ashton-price published')
  })

  it('cannot determine the image (no manifest) and the config adds a requirement: refuses', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('cannot determine')
  })

  it('cannot determine the image (unreadable manifest): refuses, never passes', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/image-manifest.json', '{not json')

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('unreadable')
  })

  it('no manifest, but the config adds nothing over the object the seat boots from: publishes', () => {
    // A removal (the fix-forward for a skew) must not wait on a rebuild.
    const fx = fixtureWith('ashton-price', withoutCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withCron('ashton-price'))

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(1)
    expect(res.stdout).toContain('adds no skill or pre_run')
  })

  // FLEET RELEASE (2026-10-19): skills reach a seat as their own release, so a
  // seat runs its image's manifest PLUS the skills release its pointer names.
  const skillsRelease = (version: string, files: Record<string, string[]>): string =>
    JSON.stringify({
      version,
      source_sha: 'c'.repeat(40),
      files: Object.fromEntries(
        Object.entries(files).flatMap(([skill, fs]) =>
          fs.map((f) => [`${skill}/${f}`, { sha256: 'd'.repeat(64), size: 1 }])
        )
      ),
      retired: [],
      needs: {},
      pins: {},
    })
  const pointTo = (fx: Fixture, slug: string, version: string): void =>
    seedObject(
      fx,
      `vaults/${slug}/skills-pointer.json`,
      JSON.stringify({
        version,
        manifest_key: `fleet/skills/${version}.json`,
        manifest_sha256: '0'.repeat(64),
      })
    )

  it("a pre_run the image lacks but the seat's skills release carries: publishes", () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({ 'inbox-triage': ['SKILL.md'] })
    )
    seedObject(
      fx,
      'fleet/skills/202610191200-abcdef12.json',
      skillsRelease('202610191200-abcdef12', { 'connector-auth-check': ['SKILL.md', 'pre_run.py'] })
    )
    pointTo(fx, 'ashton-price', '202610191200-abcdef12')

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(1)
    expect(res.stdout).toContain('skills release 202610191200-abcdef12')
  })

  it('the skills release the pointer names lacks it too: refuses', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({ 'inbox-triage': ['SKILL.md'] })
    )
    seedObject(
      fx,
      'fleet/skills/202610191200-abcdef12.json',
      skillsRelease('202610191200-abcdef12', { 'connector-auth-check': ['SKILL.md'] })
    )
    pointTo(fx, 'ashton-price', '202610191200-abcdef12')

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('pre_run:connector-auth-check/pre_run.py')
  })

  it('a pointer outside the skills key space is ignored, never followed', () => {
    const fx = fixtureWith('ashton-price', withCron('ashton-price'))
    seedObject(fx, 'vaults/ashton-price/customer.yaml', withoutCron('ashton-price'))
    seedObject(
      fx,
      'vaults/ashton-price/image-manifest.json',
      manifest({ 'inbox-triage': ['SKILL.md'] })
    )
    seedObject(
      fx,
      'vaults/ashton-price/skills-pointer.json',
      JSON.stringify({ version: 'x', manifest_key: 'vaults/ashton-price/customer.yaml' })
    )

    const res = runPublisher(fx)

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
  })
})

describe('ci-publish-customer-configs: the signed seat spec (Wave 2 W4)', () => {
  const objectAt = (fx: Fixture, key: string): string =>
    readFileSync(join(fx.bucketDir, key), 'utf8')

  /** Commit a new seat at the fixture's HEAD; returns the new HEAD. */
  function addSeat(fx: Fixture, slug: string, body: string): string {
    mkdirSync(join(fx.root, 'operator', 'customers', slug), { recursive: true })
    writeFileSync(join(fx.root, 'operator', 'customers', slug, 'customer.yaml'), body)
    git(fx.root, ['add', '-A'])
    git(fx.root, ['commit', '-q', '-m', `add ${slug}`])
    return git(fx.root, ['rev-parse', 'HEAD']).trim()
  }

  it('signs and publishes customer.yaml, then the spec, then the pointer last', () => {
    const fx = makeFixture(['seat-alpha'])
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'stale: true\n')
    const signing = testSigningEnv(fx.root)

    const res = runPublisher(fx, signing)

    expect(res.code, res.stdout + res.stderr).toBe(0)
    const writes = uploads(res.awsCalls).map((c) => c.split(' ')[3])
    expect(writes).toHaveLength(3)
    expect(writes[0]).toBe('s3://smd-customer-config/vaults/seat-alpha/customer.yaml')
    expect(writes[1]).toMatch(
      /^s3:\/\/smd-customer-config\/fleet\/specs\/seat-alpha\/[0-9a-f]{64}\.json$/
    )
    expect(writes[2]).toBe('s3://smd-customer-config/vaults/seat-alpha/spec-pointer.json')
    const pointer = JSON.parse(objectAt(fx, 'vaults/seat-alpha/spec-pointer.json')) as Record<
      string,
      string
    >
    const specBytes = readFileSync(join(fx.bucketDir, pointer.spec_key))
    expect(createHash('sha256').update(specBytes).digest('hex')).toBe(pointer.spec_sha256)
    const pub = createPublicKey(readFileSync(signing.SEAT_SPEC_PUBKEY))
    expect(verify(null, specBytes, pub, Buffer.from(pointer.signature, 'base64'))).toBe(true)
    const spec = JSON.parse(specBytes.toString()) as Record<string, Record<string, string>>
    expect(spec.customer_yaml.sha256).toBe(
      createHash('sha256').update(configBody('seat-alpha')).digest('hex')
    )
    expect(spec.compiled_from).toBe(fx.after)
  })

  it('publishes customer.yaml and skips the spec loudly when no signing key is available', () => {
    const fx = makeFixture(['seat-alpha'])
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'stale: true\n')

    const res = runPublisher(fx)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(1)
    expect(res.stdout).toContain('the seat spec was compiled but NOT published')
  })

  it('a second run on the same tree writes nothing: the spec is current', () => {
    const fx = makeFixture(['seat-alpha'])
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'stale: true\n')
    const signing = testSigningEnv(fx.root)
    runPublisher(fx, signing)
    rmSync(fx.awsLog)

    const res = runPublisher(fx, signing)

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout).toContain('the published seat spec is current')
    expect(res.stdout).toContain('already holds these bytes')
  })

  // Signing disabled (SEAT_SPEC_ENABLED unset, so deploy.yml passes no key):
  // the compiler still runs before the customer.yaml write, unsigned but
  // checked. The image guard is not part of the signing path.
  it('signing disabled: a config naming a skill the image lacks is refused before customer.yaml is written', () => {
    const fx = makeFixture(['seat-alpha'])
    writeFileSync(
      join(fx.root, 'operator', 'customers', 'seat-alpha', 'customer.yaml'),
      'personas:\n  - slug: operator\n    skills:\n      - name: new-skill\n        enabled: true\n'
    )
    git(fx.root, ['commit', '-qam', 'enable a skill the image lacks'])
    fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'personas: []\n')
    seedObject(
      fx,
      'vaults/seat-alpha/image-manifest.json',
      JSON.stringify({ schema_version: 1, built_from: 'x', skills: {} })
    )

    const res = runPublisher(fx, { SEAT_SPEC_ENABLED: '', SEAT_SPEC_SIGNING_KEY: '' })

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('skill:new-skill')
    expect(objectAt(fx, 'vaults/seat-alpha/customer.yaml')).toBe('personas: []\n')
  })

  it('signing disabled: a capability need the image cannot be shown to provide is refused too', () => {
    const fx = makeFixture(['seat-alpha'])
    writeFileSync(
      join(fx.root, 'operator', 'customers', 'seat-alpha', 'customer.yaml'),
      'personas:\n  - slug: operator\n    skills:\n      - name: reader\n        enabled: true\n'
    )
    git(fx.root, ['commit', '-qam', 'enable reader'])
    fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'personas: []\n')
    const version = '202610230000-abcdef12'
    seedObject(
      fx,
      `fleet/skills/${version}.json`,
      JSON.stringify({
        version,
        files: { 'reader/SKILL.md': { sha256: 'd'.repeat(64), size: 1 } },
        needs: { reader: { paths: [], tools: [], verbs: ['matter_read'], action_classes: [] } },
      })
    )
    seedObject(
      fx,
      'vaults/seat-alpha/skills-pointer.json',
      JSON.stringify({
        version,
        manifest_key: `fleet/skills/${version}.json`,
        manifest_sha256: '0'.repeat(64),
      })
    )

    const res = runPublisher(fx, { SEAT_SPEC_ENABLED: '', SEAT_SPEC_SIGNING_KEY: '' })

    expect(res.code).not.toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout + res.stderr).toContain('verb:matter_read')
  })

  describe('a seat with a tasks bundle (ADR 0100 W5; Deploy run 41704284912)', () => {
    // The A&P shape: an enabled tracker skill cites the Smokeball connector's
    // python, which the tasks bundle carries and the image no longer does.
    const SB = '/opt/connectors/smokeball/.venv/bin/python'
    function apFixture(): Fixture {
      const fx = makeFixture(['seat-alpha'])
      mkdirSync(join(fx.root, 'operator', 'templates'), { recursive: true })
      writeFileSync(
        join(fx.root, 'operator', 'templates', 'tasks-bundle-paths.txt'),
        readFileSync(join(REPO_ROOT, 'operator', 'templates', 'tasks-bundle-paths.txt'))
      )
      writeFileSync(
        join(fx.root, 'operator', 'customers', 'seat-alpha', 'customer.yaml'),
        'personas:\n  - slug: operator\n    skills:\n      - name: task-list-keeper\n        enabled: true\n'
      )
      git(fx.root, ['add', '-A'])
      git(fx.root, ['commit', '-qm', 'enable the tracker'])
      fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
      seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'personas: []\n')
      const version = '202610230000-abcdef12'
      seedObject(
        fx,
        `fleet/skills/${version}.json`,
        JSON.stringify({
          version,
          files: { 'task-list-keeper/SKILL.md': { sha256: 'd'.repeat(64), size: 1 } },
          needs: { 'task-list-keeper': { paths: [SB], tools: [], verbs: [], action_classes: [] } },
        })
      )
      seedObject(
        fx,
        'vaults/seat-alpha/skills-pointer.json',
        JSON.stringify({
          version,
          manifest_key: `fleet/skills/${version}.json`,
          manifest_sha256: '0'.repeat(64),
        })
      )
      return fx
    }

    it('without a bundle pointer the path is refused, as today', () => {
      const fx = apFixture()
      const res = runPublisher(fx, { SEAT_SPEC_ENABLED: '', SEAT_SPEC_SIGNING_KEY: '' })
      expect(res.code).not.toBe(0)
      expect(uploads(res.awsCalls)).toHaveLength(0)
      expect(res.stdout + res.stderr).toContain(`path:${SB}`)
      expect(objectAt(fx, 'vaults/seat-alpha/customer.yaml')).toBe('personas: []\n')
    })

    it('with the seat bundle pointer the path counts as provided and the config publishes', () => {
      const fx = apFixture()
      seedObject(
        fx,
        'vaults/seat-alpha/bundles/jobs-pointer.json',
        JSON.stringify({
          version: '202611030000-0123abcd',
          manifest_key: 'fleet/bundles/jobs/202611030000-0123abcd.json',
          manifest_sha256: 'f'.repeat(64),
        })
      )
      const res = runPublisher(fx, testSigningEnv(fx.root))
      expect(res.stdout + res.stderr).not.toContain(`path:${SB}`)
      expect(res.code).toBe(0)
      expect(objectAt(fx, 'vaults/seat-alpha/customer.yaml')).toContain('task-list-keeper')
      const pointer = JSON.parse(objectAt(fx, 'vaults/seat-alpha/spec-pointer.json')) as Record<
        string,
        string
      >
      const spec = JSON.parse(objectAt(fx, pointer.spec_key)) as Record<string, unknown>
      expect(spec.bundles).toEqual({
        jobs: { pointer_key: 'vaults/seat-alpha/bundles/jobs-pointer.json', provides: [SB] },
      })
    })
  })

  describe('a config in the new settings names and the seat tasks bundle', () => {
    const KEY = 'vaults/seat-alpha/customer.yaml'
    const POINTER = 'vaults/seat-alpha/bundles/jobs-pointer.json'
    const version = '202611030000-0123abcd'
    const manifestKey = `fleet/bundles/jobs/${version}.json`
    const published = 'machine:\n  work_memory_mb: 512\n'

    /** The seat already boots a new-name file, so only the bundle is in question. */
    function publish(
      word: string,
      bundle: { pointer?: string; manifest?: Record<string, unknown> },
      before = published,
      env: Record<string, string> = {}
    ) {
      const fx = makeFixture(['seat-alpha'])
      const config = `personas: []\nmachine:\n  ${word}: 1024\n`
      writeFileSync(join(fx.root, 'operator/customers/seat-alpha/customer.yaml'), config)
      git(fx.root, ['commit', '-qam', 'the config'])
      fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
      seedObject(fx, KEY, before)
      if (bundle.pointer) seedObject(fx, POINTER, bundle.pointer)
      if (bundle.manifest) seedObject(fx, manifestKey, JSON.stringify(bundle.manifest))
      seedObject(
        fx,
        `fleet/images/${'e'.repeat(64)}/image-capabilities.json`,
        JSON.stringify({ schema_version: 1, settings_names: 2 })
      )
      const res = runPublisher(fx, { SEAT_SPEC_ENABLED: '', SEAT_SPEC_SIGNING_KEY: '', ...env })
      return { code: res.code, said: res.stdout + res.stderr, live: objectAt(fx, KEY), config }
    }
    const pointer = JSON.stringify({
      version,
      manifest_key: manifestKey,
      manifest_sha256: 'f'.repeat(64),
    })

    it('publishes onto a bundle that declares it, and onto a seat with none', () => {
      for (const bundle of [{ pointer, manifest: { version, settings_names: 2 } }, {}]) {
        const r = publish('work_memory_mb', bundle)
        expect(r.said).not.toContain('new settings names, and')
        expect([r.code, r.live]).toEqual([0, r.config])
      }
    })

    it('refuses a bundle that does not declare it, or whose declaration cannot be read', () => {
      const cases = [
        { pointer, manifest: { version } },
        { pointer },
        { pointer: 'not json' },
        { pointer: pointer.replace(manifestKey, 'vaults/other/secret.json') },
      ]
      for (const bundle of cases) {
        const r = publish('work_memory_mb', bundle)
        expect(r.code).not.toBe(0)
        expect(r.said).toContain('tasks bundle')
        expect(r.live).toBe(published)
      }
    })

    it('refuses the first new-name file while the image cannot be shown to read it', () => {
      const r = publish('work_memory_mb', {}, 'machine:\n  lane_memory_mb: 512\n')
      expect(r.code).not.toBe(0)
      expect(r.said).toContain('running image')
    })

    it('judges the bundle the seat reports running, not only the one it is pointed at', () => {
      const old = 'machine:\n  lane_memory_mb: 512\n'
      const bundle = { pointer, manifest: { version, settings_names: 2 } }
      const first = (word: string, jobs?: string) =>
        publish(word, bundle, old, {
          FLEET_IMAGE_LOOKUP: '1',
          FAKE_D1_image_ref: `registry.fly.io/hermes-fleet:rel@sha256:${'e'.repeat(64)}`,
          ...(jobs ? { FAKE_D1_bundles_json: JSON.stringify({ jobs }) } : {}),
        })
      const same = first('work_memory_mb', version)
      expect([same.code, same.live], same.said).toEqual([0, same.config])
      const cases = [
        ['202610010000-89abcdef', 'last reported running 202610010000-89abcdef'],
        [undefined, 'has not reported'],
      ] as const
      for (const [jobs, why] of cases) {
        const r = first('work_memory_mb', jobs)
        expect(r.code).not.toBe(0)
        expect(r.said).toContain(why)
        expect(r.live).toBe(old)
        const kept = first('lane_memory_mb', jobs)
        expect([kept.code, kept.live]).toEqual([0, kept.config])
      }
    })

    it('publishes an old-name file whatever the bundle says, as today', () => {
      for (const bundle of [{ pointer, manifest: { version } }, { pointer }, { pointer: 'x' }]) {
        const r = publish('lane_memory_mb', bundle)
        expect([r.code, r.live]).toEqual([0, r.config])
      }
    })
  })

  it('re-signs a published spec whose pointer no longer verifies', () => {
    const fx = makeFixture(['seat-alpha'])
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'stale: true\n')
    const signing = testSigningEnv(fx.root)
    runPublisher(fx, signing)
    const key = 'vaults/seat-alpha/spec-pointer.json'
    const pointer = JSON.parse(objectAt(fx, key)) as Record<string, string>
    seedObject(
      fx,
      key,
      JSON.stringify({ ...pointer, signature: 'AAAA' + pointer.signature.slice(4) })
    )
    rmSync(fx.awsLog)

    const res = runPublisher(fx, signing)

    expect(res.code, res.stdout + res.stderr).toBe(0)
    expect(res.stdout).toContain('does not verify against the committed key; re-signing it')
    const healed = JSON.parse(objectAt(fx, key)) as Record<string, string>
    expect(healed.signature).toBe(pointer.signature)
  })

  it('converges a seat outside the push range whose R2 bytes drifted', () => {
    const fx = makeFixture(['seat-alpha'])
    fx.before = addSeat(fx, 'seat-beta', configBody('seat-beta'))
    writeFileSync(
      join(fx.root, 'operator', 'customers', 'seat-alpha', 'customer.yaml'),
      'changed: 1\n'
    )
    git(fx.root, ['commit', '-qam', 'change seat-alpha only'])
    fx.after = git(fx.root, ['rev-parse', 'HEAD']).trim()
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'old\n')
    seedObject(fx, 'vaults/seat-beta/customer.yaml', 'drifted out of band\n')

    const res = runPublisher(fx, testSigningEnv(fx.root))

    expect(res.code, res.stdout + res.stderr).toBe(0)
    expect(objectAt(fx, 'vaults/seat-beta/customer.yaml')).toBe(configBody('seat-beta'))
    expect(objectAt(fx, 'vaults/seat-beta/spec-pointer.json')).toContain('spec_sha256')
  })

  it('an empty range (the post-release republish) converges every seat and publishes its spec', () => {
    // A dispatched Deploy (release-tick.yml) runs the publisher with BEFORE_SHA = AFTER_SHA
    // after a release lands, so a spec compiled against the older image is
    // replaced by one compiled against the image the seat now runs.
    const fx = makeFixture([])
    const head = addSeat(fx, 'seat-beta', configBody('seat-beta'))
    fx.before = head
    fx.after = head
    seedObject(fx, 'vaults/seat-beta/customer.yaml', configBody('seat-beta'))

    const res = runPublisher(fx, testSigningEnv(fx.root))

    expect(res.code, res.stdout + res.stderr).toBe(0)
    expect(res.stdout).toContain('nothing to publish from the range')
    expect(objectAt(fx, 'vaults/seat-beta/spec-pointer.json')).toContain('spec_sha256')
  })

  it('a refusal for a seat outside the push range is a warning, not a red deploy', () => {
    const fx = makeFixture([])
    const head = addSeat(
      fx,
      'seat-beta',
      'personas:\n  - slug: operator\n    skills:\n      - name: new-skill\n        enabled: true\n'
    )
    fx.before = head
    fx.after = head
    seedObject(fx, 'vaults/seat-beta/customer.yaml', 'personas: []\n')

    const res = runPublisher(fx, testSigningEnv(fx.root))

    expect(res.code).toBe(0)
    expect(uploads(res.awsCalls)).toHaveLength(0)
    expect(res.stdout).toContain('not changed in this push; the nightly reconciler pages it')
  })

  it('refuses to sign with a key that is not the committed public key', () => {
    const fx = makeFixture(['seat-alpha'])
    seedObject(fx, 'vaults/seat-alpha/customer.yaml', 'stale: true\n')
    const signing = testSigningEnv(fx.root)
    const other = mkdtempSync(join(tmpdir(), 'other-key-'))
    fixtures.push(other)

    const res = runPublisher(fx, {
      ...signing,
      SEAT_SPEC_PUBKEY: testSigningEnv(other).SEAT_SPEC_PUBKEY,
    })

    expect(res.code).not.toBe(0)
    expect(res.stdout + res.stderr).toContain('is not the committed seat-spec key')
    expect(uploads(res.awsCalls).some((c) => c.includes('spec-pointer'))).toBe(false)
  })
})

describe('entrypoint boot fetch validates before adopting', () => {
  const source = readFileSync(ENTRYPOINT, 'utf8')

  it('validates the fetched candidate before it replaces the live config', () => {
    const validateIdx = source.indexOf('validate_candidate_config "${LIVE_CUSTOMER_YAML}.r2.tmp"')
    const moveIdx = source.indexOf('mv -f "${LIVE_CUSTOMER_YAML}.r2.tmp" "${LIVE_CUSTOMER_YAML}"')
    expect(validateIdx).toBeGreaterThan(-1)
    expect(moveIdx).toBeGreaterThan(-1)
    expect(validateIdx).toBeLessThan(moveIdx)
  })

  it('uses the same on-box validator the live applier uses', () => {
    expect(source).toContain('from bootstrap.validate import validate_customer_yaml')
  })

  it('keeps the existing config when the candidate is refused', () => {
    expect(source).toContain('keeping the existing root-owned customer.yaml')
  })

  it('treats an unimportable validator as a refusal, not a skip', () => {
    expect(source).toContain('validator unimportable')
    expect(source).toContain('refusing to adopt it')
  })
})
