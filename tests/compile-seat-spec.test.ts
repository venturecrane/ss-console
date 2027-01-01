/**
 * The seat-spec compiler (scripts/lib/seat-spec*.ts, Wave 2 W4): golden refusal
 * cases, byte stability, the signing contract, and the two tables it must hold
 * equal to the code it mirrors (fleet build's kind schema modules, the committed
 * public key's id). The shell callers are covered by
 * tests/config-publish-guards.test.ts and tests/r2-config-reconcile.test.ts.
 */
import { createPublicKey, generateKeyPairSync } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { describe, expect, it } from 'vitest'

import { SETTINGS_NAMES } from '../src/lib/operator/customer-yaml'
import {
  KIND_INPUTS,
  canonicalJson,
  imagePathOf,
  readTasksBundlePaths,
  sha256Hex,
} from '../scripts/lib/seat-spec'
import {
  compileSpec,
  keyIdOf,
  pointerProblem,
  sameSpec,
  signedPointer,
  specBytes,
  type CompileInputs,
} from '../scripts/lib/seat-spec-compile'

const REPO_ROOT = fileURLToPath(new URL('..', import.meta.url))
const SHA = 'a'.repeat(40)

const CONFIG = [
  'customer_id: seat-alpha',
  'personas:',
  '  - slug: operator',
  '    skills:',
  '      - name: matter-reader',
  '        version: pending',
  '        enabled: true',
  '      - name: dormant',
  '        enabled: false',
  '',
].join('\n')

const IMAGE_MANIFEST = {
  schema_version: 1,
  built_from: 'b'.repeat(40),
  skills: { 'matter-reader': { pin: 'abc123', files: ['SKILL.md'] } },
}

const SKILLS_MANIFEST = {
  version: '202610230000-abcdef12',
  files: { 'matter-reader/SKILL.md': { sha256: 'c'.repeat(64), size: 1 } },
  needs: {
    'matter-reader': {
      paths: ['/app/bin/reader'],
      tools: ['email_search'],
      verbs: ['matter_read'],
      action_classes: ['read'],
    },
    dormant: { paths: ['/app/never'], tools: [], verbs: [], action_classes: [] },
  },
}

const CAPS_ALL = {
  schema_version: 1,
  paths: ['/app/bin/reader'],
  tools: ['email_search'],
  verbs: ['matter_read'],
  action_classes: ['read'],
}

function inputs(over: Partial<CompileInputs> = {}): CompileInputs {
  return {
    slug: 'seat-alpha',
    compiledFrom: SHA,
    customerYaml: Buffer.from(CONFIG),
    kindProofs: null,
    kinds: [],
    kindSchemaDigests: { demand: 'd'.repeat(64) },
    imageManifest: IMAGE_MANIFEST,
    imageCapabilities: CAPS_ALL,
    imageKindInputs: { demand: 'd'.repeat(64) },
    skillsPointer: {
      version: SKILLS_MANIFEST.version,
      manifest_key: `fleet/skills/${SKILLS_MANIFEST.version}.json`,
      manifest_sha256: 'e'.repeat(64),
    },
    skillsManifest: SKILLS_MANIFEST,
    ...over,
  }
}

describe('compileSpec: golden cases', () => {
  it('compiles a config the image can run, naming only enabled skills', () => {
    const r = compileSpec(inputs())
    expect(r.imageRefusals).toEqual([])
    expect(r.kindRefusals).toEqual([])
    const req = r.spec.requires as Record<string, unknown>
    expect(req.skills).toEqual(['matter-reader'])
    expect(req.image).toEqual(['skill:matter-reader'])
    // The disabled skill's need is not a requirement.
    expect((req.capabilities as Record<string, string[]>).paths).toEqual(['/app/bin/reader'])
  })

  it('refuses an enabled skill that needs a capability the image lacks', () => {
    const r = compileSpec(inputs({ imageCapabilities: { ...CAPS_ALL, verbs: [] } }))
    expect(r.imageRefusals.join('\n')).toContain('verb:matter_read')
  })

  it('a capability need is met by a directory the image carries', () => {
    const caps = { ...CAPS_ALL, paths: ['/app/bin/reader/main.py'] }
    expect(compileSpec(inputs({ imageCapabilities: caps })).imageRefusals).toEqual([])
  })

  it('refuses a skill the image and the skills release both lack', () => {
    const r = compileSpec(
      inputs({
        imageManifest: { ...IMAGE_MANIFEST, skills: {} },
        skillsManifest: { ...SKILLS_MANIFEST, files: {} },
      })
    )
    expect(r.imageRefusals.join('\n')).toContain('skill:matter-reader')
  })

  it('without capabilities, refuses only a need the published config did not already have', () => {
    const before = Buffer.from(CONFIG)
    const same = compileSpec(inputs({ imageCapabilities: undefined, published: before }))
    expect(same.imageRefusals).toEqual([])
    const none = compileSpec(
      inputs({ imageCapabilities: undefined, published: Buffer.from('personas: []\n') })
    )
    expect(none.imageRefusals.join('\n')).toContain('cannot determine')
  })

  describe('the tasks bundle provides its guaranteed paths (ADR 0100 W5, Deploy run 41704284912)', () => {
    // A&P-shaped: a tracker skill runs the Smokeball connector's python, which
    // since #3694 only the tasks bundle carries; the image's capabilities list
    // everything else. Before this, every config publish on a task seat was
    // refused with "the enabled skills need what the seat's image does not
    // provide: path:/opt/connectors/smokeball/.venv/bin/python".
    const SB = '/opt/connectors/smokeball/.venv/bin/python'
    const sbManifest = {
      ...SKILLS_MANIFEST,
      needs: {
        'matter-reader': {
          ...SKILLS_MANIFEST.needs['matter-reader'],
          paths: ['/app/bin/reader', SB],
        },
      },
    }
    const pointer = {
      version: '202611030000-0123abcd',
      manifest_key: 'fleet/bundles/jobs/202611030000-0123abcd.json',
      manifest_sha256: 'f'.repeat(64),
    }
    const apInputs = (over: Partial<CompileInputs> = {}): CompileInputs =>
      inputs({
        skillsManifest: sbManifest,
        tasksBundlePaths: readTasksBundlePaths(REPO_ROOT),
        ...over,
      })

    it('reproduces the refusal: no bundle pointer, the image alone must provide the path', () => {
      const r = compileSpec(apInputs())
      expect(r.imageRefusals.join('\n')).toContain(
        "the enabled skills need what the seat's image does not provide"
      )
      expect(r.imageRefusals.join('\n')).toContain(`path:${SB}`)
      expect(r.spec.bundles).toBeUndefined()
    })

    it('with a bundle pointer the path counts as provided and the spec records it came from the bundle', () => {
      const r = compileSpec(apInputs({ tasksBundlePointer: pointer }))
      expect(r.imageRefusals).toEqual([])
      expect(r.spec.bundles).toEqual({
        jobs: { pointer_key: 'vaults/seat-alpha/bundles/jobs-pointer.json', provides: [SB] },
      })
      // The requirement itself is unchanged: the seat still needs the path.
      const req = r.spec.requires as { capabilities: { paths: string[] } }
      expect(req.capabilities.paths).toContain(SB)
    })

    it('a malformed or foreign pointer is no bundle: refused as before', () => {
      for (const bad of [
        new Error('unreadable'),
        { ...pointer, manifest_key: 'fleet/skills/202611030000-0123abcd.json' },
        { ...pointer, manifest_sha256: 'nope' },
        'not an object',
      ]) {
        const r = compileSpec(apInputs({ tasksBundlePointer: bad }))
        expect(r.imageRefusals.join('\n')).toContain(`path:${SB}`)
      }
    })

    it('the bundle answers only its own paths: any other unmet need is still refused', () => {
      const r = compileSpec(
        apInputs({
          tasksBundlePointer: pointer,
          imageCapabilities: { ...CAPS_ALL, paths: [], verbs: [] },
        })
      )
      const text = r.imageRefusals.join('\n')
      expect(text).toContain('path:/app/bin/reader')
      expect(text).toContain('verb:matter_read')
      expect(text).not.toContain(SB)
    })

    it("the checkout's list is the bundle's /opt paths, including the one 16 A&P skills cite", () => {
      const paths = readTasksBundlePaths(REPO_ROOT)
      expect(paths).toContain(SB)
      expect(paths.every((p) => p.startsWith('/opt/'))).toBe(true)
      expect(paths).toContain('/opt/tasks/.venv/bin/tasks')
    })
  })

  it('refuses the SPEC, not the config, when a kind schema digest differs from the image', () => {
    const r = compileSpec(
      inputs({
        kinds: ['demand'],
        imageKindInputs: { demand: 'f'.repeat(64) },
      })
    )
    expect(r.imageRefusals).toEqual([])
    expect(r.kindRefusals.join('\n')).toContain('kind of work demand')
  })

  it('refuses a kind of work whose image recorded no kind-input digests', () => {
    const r = compileSpec(inputs({ kinds: ['demand'], imageKindInputs: undefined }))
    expect(r.kindRefusals.join('\n')).toContain('cannot determine')
  })

  it('names a staged kind of work by key only and pins its schema, never its inputs (2026-11-05)', () => {
    const r = compileSpec(inputs({ kinds: ['demand'] }))
    expect((r.spec.lanes as Record<string, unknown>).demand).toEqual({
      key: 'vaults/seat-alpha/demand/demand-firm.yaml',
    })
    expect(
      (r.spec.requires as Record<string, Record<string, unknown>>).lane_schema_digests.demand
    ).toEqual({
      path: '/app/runners/tasks/tasks/demand/firm.py',
      sha256: 'd'.repeat(64),
    })
  })

  it('a firm-inputs publish leaves the spec bytes unchanged (no ss-console push needed)', () => {
    // The inputs are not an input to the compiler at all, so two compiles of
    // the same seat on either side of an engagements merge are byte-equal.
    const before = specBytes(compileSpec(inputs({ kinds: ['demand'] })).spec)
    const after = specBytes(compileSpec(inputs({ kinds: ['demand'] })).spec)
    expect(after).toEqual(before)
    expect(new TextDecoder().decode(before)).not.toMatch(/"lanes":\{"demand":\{[^}]*sha256/)
  })
})

describe('a config in the new settings names goes only where it can be read', () => {
  const renamed = Buffer.from(`${CONFIG}machine:\n  work_memory_mb: 1024\n`)
  const old = Buffer.from(`${CONFIG}machine:\n  lane_memory_mb: 1024\n`)
  const reads = { settings_names: SETTINGS_NAMES.version }
  const version = '202611030000-0123abcd'
  const pointer = {
    version,
    manifest_key: `fleet/bundles/jobs/${version}.json`,
    manifest_sha256: 'f'.repeat(64),
  }
  const refused = (over: Partial<CompileInputs>) =>
    compileSpec(inputs({ customerYaml: renamed, ...over })).imageRefusals.join('\n')
  const CAPS_NEW = { ...CAPS_ALL, ...reads }

  it('refused while the running image does not declare it', () => {
    for (const settings_names of [undefined, 1, '2', true, 2.5]) {
      const text = refused({ imageCapabilities: { ...CAPS_ALL, settings_names } })
      expect(text).toContain('running image does not declare')
    }
  })

  it('published once the image and the bundle both declare it', () => {
    expect(refused({ imageCapabilities: CAPS_NEW })).toBe('')
    const bundle = {
      tasksBundlePointer: pointer,
      tasksBundleManifest: { version, ...reads },
      tasksBundleReported: { jobs: version },
    }
    expect(refused({ imageCapabilities: CAPS_NEW, ...bundle })).toBe('')
    const later = { settings_names: SETTINGS_NAMES.version + 1 }
    expect(refused({ imageCapabilities: { ...CAPS_ALL, ...later } })).toBe('')
  })

  it('refused while the mounted bundle does not declare it, or its declaration cannot be read', () => {
    const on = (over: Partial<CompileInputs>) => refused({ imageCapabilities: CAPS_NEW, ...over })
    expect(on({ tasksBundlePointer: pointer, tasksBundleManifest: { version } })).toContain(
      `tasks bundle ${version} does not declare`
    )
    const unread: Partial<CompileInputs>[] = [
      { tasksBundlePointer: pointer },
      { tasksBundlePointer: pointer, tasksBundleManifest: new Error('unreadable') },
      { tasksBundlePointer: new Error('unreadable'), tasksBundleManifest: reads },
      { tasksBundlePointer: { version: 'x' }, tasksBundleManifest: reads },
      { tasksBundleManifest: new Error('the bundle pointer could not be read') },
    ]
    for (const over of unread) expect(on(over)).toContain('cannot determine')
  })

  it('refused while the seat reports running another bundle than the one it is pointed at', () => {
    const on = (tasksBundleReported: unknown, over: Partial<CompileInputs> = {}) =>
      compileSpec(
        inputs({
          customerYaml: renamed,
          imageCapabilities: CAPS_NEW,
          tasksBundlePointer: pointer,
          tasksBundleManifest: { version, ...reads },
          tasksBundleReported,
          published: old,
          ...over,
        })
      )
    const reports: [unknown, string][] = [
      [{ jobs: '202610010000-89abcdef' }, 'last reported running 202610010000-89abcdef'],
      [{ jobs: 'image' }, "last reported running the image's own copy"],
      // The name an Operator will send next: read the same way, and it wins over the old one.
      [{ tasks: '202610010000-89abcdef' }, 'last reported running 202610010000-89abcdef'],
      [{ tasks: 'image', jobs: version }, "last reported running the image's own copy"],
      [undefined, 'has not reported'],
      [{}, 'has not reported'],
      [{ jobs: 7 }, 'has not reported'],
      [new Error('not JSON'), 'has not reported'],
    ]
    for (const [report, why] of reports) {
      expect(on(report).imageRefusals.join('\n')).toContain(why)
      expect(on(report, { customerYaml: old }).imageRefusals).toEqual([])
      // Already on the new names (a paused seat whose pointer moved): its later edits still publish.
      const again = on(report, { published: renamed })
      expect(again.imageRefusals).toEqual([])
      expect(again.notes.join('\n')).toContain('already uses the new settings names')
    }
    expect(on({ jobs: version }).imageRefusals).toEqual([])
    expect(on({ tasks: version }).imageRefusals).toEqual([])
  })

  it('with the image unreadable, only a seat already on the new names keeps publishing', () => {
    for (const imageCapabilities of [undefined, new Error('not JSON')]) {
      expect(refused({ imageCapabilities, published: old })).toContain('cannot determine')
      const again = compileSpec(
        inputs({ customerYaml: renamed, imageCapabilities, published: renamed })
      )
      expect(again.imageRefusals).toEqual([])
      expect(again.notes.join('\n')).toContain('already uses the new settings names')
    }
  })

  it('a config in the old names is judged exactly as before, whatever is declared', () => {
    const cases: Partial<CompileInputs>[] = [
      {},
      { tasksBundlePointer: pointer },
      { tasksBundlePointer: pointer, tasksBundleManifest: new Error('unreadable') },
      { tasksBundleManifest: new Error('unreadable') },
    ]
    for (const over of cases) {
      const r = compileSpec(inputs({ customerYaml: old, ...over }))
      expect(r.imageRefusals).toEqual([])
      expect(r.notes).toEqual(
        compileSpec(inputs({ customerYaml: old, tasksBundlePointer: over.tasksBundlePointer }))
          .notes
      )
    }
  })
})

describe('compileSpec: canonical bytes', () => {
  it('is byte-stable across runs and independent of key order', () => {
    const a = specBytes(compileSpec(inputs()).spec)
    const b = specBytes(compileSpec(inputs()).spec)
    expect(a).toEqual(b)
    expect(canonicalJson({ b: 1, a: { d: 2, c: [3, { f: 4, e: 5 }] } })).toBe(
      '{"a":{"c":[3,{"e":5,"f":4}],"d":2},"b":1}'
    )
  })

  it('treats a spec differing only in compiled_from as the same spec', () => {
    const a = compileSpec(inputs()).spec
    const b = compileSpec(inputs({ compiledFrom: 'b'.repeat(40) })).spec
    expect(specBytes(a)).not.toEqual(specBytes(b))
    expect(sameSpec(a, b)).toBe(true)
    const c = compileSpec(inputs({ customerYaml: Buffer.from(`${CONFIG}notes: x\n`) })).spec
    expect(sameSpec(a, c)).toBe(false)
  })
})

describe('signing', () => {
  const pair = () => {
    const { privateKey, publicKey } = generateKeyPairSync('ed25519')
    return {
      priv: String(privateKey.export({ format: 'pem', type: 'pkcs8' })),
      pub: String(publicKey.export({ format: 'pem', type: 'spki' })),
    }
  }

  it('a signed pointer verifies; a tampered spec, signature or key does not', () => {
    const k = pair()
    const spec = compileSpec(inputs()).spec
    const pointer = signedPointer(spec, k.priv, k.pub)
    const bytes = specBytes(spec)
    expect(pointerProblem(pointer, bytes, k.pub)).toBeNull()

    const tampered = new TextEncoder().encode(
      new TextDecoder().decode(bytes).replace('matter-reader', 'matter-writer')
    )
    expect(pointerProblem(pointer, tampered, k.pub)).toContain('do not hash')
    const sig = Buffer.from(String(pointer.signature), 'base64')
    sig[3] ^= 1
    expect(
      pointerProblem({ ...pointer, signature: sig.toString('base64') }, bytes, k.pub)
    ).toContain('does not verify')
    expect(pointerProblem(pointer, bytes, pair().pub)).toContain('not the committed key')
  })

  it('refuses to sign with a key whose public half is not the committed one', () => {
    const spec = compileSpec(inputs()).spec
    expect(() => signedPointer(spec, pair().priv, pair().pub)).toThrow(/not the committed/)
  })

  it('the committed public key is Ed25519 with key_id 15850dd6829dc7ee', () => {
    const pem = readFileSync(join(REPO_ROOT, 'operator', 'templates', 'seat-spec.pub'), 'utf8')
    const key = createPublicKey(pem)
    expect(key.asymmetricKeyType).toBe('ed25519')
    expect(keyIdOf(key)).toBe('15850dd6829dc7ee')
  })
})

describe('tables held equal to the code they mirror', () => {
  // KIND_INPUTS and fleet build's WORK_KIND_SCHEMA_MODULES (lane-inputs.json) are both
  // derived from operator/contracts/work-kinds.yaml; tests/work-kind-lists.test.ts
  // and operator/bin/tests/test_task_work_kind_lists.py hold each to it.

  it('every kind schema module is copied into the image at the path the spec names', () => {
    const dockerfile = readFileSync(join(REPO_ROOT, 'operator/templates/Dockerfile'), 'utf8')
    expect(dockerfile).toContain('COPY operator/runners/ /app/runners/')
    for (const { module } of Object.values(KIND_INPUTS)) {
      expect(imagePathOf(module).startsWith('/app/runners/')).toBe(true)
    }
  })
})

describe('the cross-language fixture the seat verifier tests against', () => {
  // operator/hermes-smd-overlay/tests/test_spec_verifier.py verifies these
  // bytes with `cryptography`. This test proves they are what the compiler
  // produces, so a change to the canonical form fails here and there together.
  const dir = join(REPO_ROOT, 'operator/hermes-smd-overlay/tests/fixtures/seat_spec')

  it('is exactly the compiler output for its inputs, and its pointer verifies', () => {
    const r = compileSpec({
      slug: 'seat-alpha',
      compiledFrom: '1'.repeat(40),
      customerYaml: Buffer.from(
        'customer_id: seat-alpha\npersonas:\n  - slug: operator\n    skills:\n      - name: matter-reader\n        version: pending\n        enabled: true\n'
      ),
      kindProofs: Buffer.from('lanes: {}\n'),
      kinds: ['demand'],
      kindSchemaDigests: { demand: 'd'.repeat(64) },
      imageManifest: {
        schema_version: 1,
        built_from: 'x',
        skills: { 'matter-reader': { pin: 'abc123', files: ['SKILL.md'] } },
      },
      imageCapabilities: { paths: [], tools: [], verbs: [], action_classes: [] },
      imageKindInputs: { demand: 'd'.repeat(64) },
    })
    const committed = readFileSync(join(dir, 'spec.json'))
    expect(new Uint8Array(committed)).toEqual(specBytes(r.spec))
    const pointer: unknown = JSON.parse(readFileSync(join(dir, 'pointer.json'), 'utf8'))
    expect(
      pointerProblem(pointer, committed, readFileSync(join(dir, 'seat-spec.pub'), 'utf8'))
    ).toBeNull()
  })
})
