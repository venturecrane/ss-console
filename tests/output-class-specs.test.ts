/**
 * The console's reader of a client's output-class specs (ADR 0083), and the
 * read-only page that shows them (ADR 0085 §7).
 *
 *  1. ONE KEY SPACE. The reader addresses `vaults/<slug>/output-classes.json`
 *     and nothing beside it.
 *  2. UNREADABLE IS NOT ABSENT. A document it cannot parse is reported as such,
 *     and everything the Operator's own establishment writes does parse.
 *  3. THE PAGE IS A WINDOW. No form returns to it: the firm tells its Operator.
 */

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import {
  SPEC_SCHEMA_VERSION,
  assertSpecKey,
  parseSpecDocument,
  readSpecDocument,
  specObjectKey,
} from '../src/lib/operator/output-class-specs'

const MODULE_SOURCE = readFileSync(
  fileURLToPath(new URL('../src/lib/operator/output-class-specs.ts', import.meta.url)),
  'utf8'
)

const SPECS_VIEW_SOURCE = readFileSync(
  fileURLToPath(
    new URL('../src/components/portal/operator/OutputClassSpecs.astro', import.meta.url)
  ),
  'utf8'
)

const RULES_VIEW_SOURCE = readFileSync(
  fileURLToPath(
    new URL('../src/components/portal/operator/OutputClassRules.astro', import.meta.url)
  ),
  'utf8'
)

/** Minimal stand-in for the one R2Bucket method this module uses. */
class FakeBucket {
  readonly objects = new Map<string, string>()

  get(key: string): Promise<{ text: () => Promise<string> } | null> {
    const stored = this.objects.get(key)
    if (stored === undefined) return Promise.resolve(null)
    return Promise.resolve({ text: () => Promise.resolve(stored) })
  }
}

function asBucket(fake: FakeBucket): R2Bucket {
  return fake as unknown as R2Bucket
}

describe('output-class specs: one key space', () => {
  it('builds the key from a constant basename and a charset-bounded slug', () => {
    expect(specObjectKey('ashton-price')).toBe('vaults/ashton-price/output-classes.json')
  })

  it('refuses a slug that could name any other object', () => {
    // `.` is the character that separates `output-classes.json` from
    // `customer.yaml`, and `/` is the one that leaves the prefix entirely.
    for (const slug of ['bad.slug', 'a/b', '../etc', 'UPPER', '', '  ']) {
      expect(() => specObjectKey(slug)).toThrow(/refusing a customer slug/)
    }
  })

  it('refuses any assembled key outside the output-classes shape', () => {
    for (const key of [
      'vaults/ashton-price/customer.yaml',
      'vaults/ashton-price/voice/output-classes.json',
      'customers/ashton-price/output-classes.json',
      'vaults//output-classes.json',
    ]) {
      expect(() => assertSpecKey(key)).toThrow(/outside the output-classes key space/)
    }
  })

  it('names the object exactly once, as a literal', () => {
    // If a future edit made the object name an input, this is what fails.
    const assignments = MODULE_SOURCE.match(/^const SPEC_OBJECT_BASENAME =.*$/gm) ?? []
    expect(assignments).toEqual([`const SPEC_OBJECT_BASENAME = 'output-classes.json'`])
    // The only mention of the neighbouring key is in prose.
    const codeLines = MODULE_SOURCE.split('\n').filter(
      (l) => !l.trimStart().startsWith('*') && !l.trimStart().startsWith('//')
    )
    expect(codeLines.join('\n')).not.toContain('customer.yaml')
  })
})

/**
 * Code and markup with the prose stripped out.
 *
 * The window assertions below are about what the component DOES, and a doc
 * comment explaining why the form was removed necessarily names the form and
 * the route it used to post to. Asserting against the raw file would make those
 * explanations unwritable, which is the wrong pressure to put on the one place
 * the reasoning lives.
 */
function withoutComments(source: string): string {
  return source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/^\s*\/\/.*$/gm, '')
}

describe('output-class specs: the portal is a window, not a door (ADR 0085 §7)', () => {
  // The Advanced page used to be the authoring ENTRY: a form of textareas
  // ADR 0085 found that inverted ADR 0083's own
  // model — a property is authored by SAYING it — and demoted the form to a
  // read-only view. A form reappearing here is not a cosmetic regression: it
  // reinstates the administrative-web-form experience the ADR removed, beside a
  // conversational path that would then be a second writer of the same object.

  it('renders no form and no write control', () => {
    for (const [name, raw] of [
      ['OutputClassSpecs', SPECS_VIEW_SOURCE],
      ['OutputClassRules', RULES_VIEW_SOURCE],
    ] as const) {
      const source = withoutComments(raw)
      expect(source, name).not.toMatch(/<form\b/)
      expect(source, name).not.toMatch(/method="POST"/)
      for (const control of ['TextArea', 'TextInput', 'CheckboxOption', 'SubmitButton']) {
        expect(source, `${name} imports ${control}`).not.toMatch(
          new RegExp(`import ${control} from`)
        )
      }
    }
  })

  it('submits nowhere', () => {
    expect(withoutComments(SPECS_VIEW_SOURCE)).not.toMatch(/action=/)
  })

  it('shows the established body as authored, line breaks intact', () => {
    // The prose was written conversationally, so its line breaks are the
    // author's. Reflowing it would show a client something other than what
    // their Operator was told.
    expect(SPECS_VIEW_SOURCE).toContain('whitespace-pre-wrap')
  })

  it('shows the stored shape rules through the one plain-English renderer', () => {
    // Rules → sentence is inspectable. Rendering the raw stored shape, or
    // describing it a second way here, is how the rule and the client's
    // understanding of the rule drift apart.
    expect(RULES_VIEW_SOURCE).toContain('describeAssertions')
  })

  it('keeps the empty state, the unreadable state, and the expectation lines', () => {
    // Each says something a blank region would not. `absent` is the ordinary
    // state of a firm that has established nothing; `unreadable` is prose
    // somebody wrote that we could not display, and must never render as the
    // former. The expectation line is the class DECLARATION, which lives in
    // customer.yaml and is not what this view demoted.
    expect(SPECS_VIEW_SOURCE).toContain('No output classes are set up for this Operator yet')
    expect(SPECS_VIEW_SOURCE).toContain('could not be read')
    expect(SPECS_VIEW_SOURCE).toContain("{prop.expected ? 'Spec expected' : 'No spec expected'}")
  })

  it('shows no provenance', () => {
    // A stored SpecBody is a body, a digest, and (for format) rules. There is
    // no by-whom and no when in it. Deriving either for display would be a
    // client-facing fact read off a field never authored as one — the Pattern B
    // fabrication this repo treats as P0.
    const source = withoutComments(SPECS_VIEW_SOURCE)
    expect(source).not.toContain('sha256')
    for (const invented of ['Established by', 'Last updated', 'Updated by', 'Set by']) {
      expect(source, invented).not.toContain(invented)
    }
  })
})

describe('output-class specs: parsing what is already in the vault', () => {
  it('refuses a document of an unknown schema version rather than best-effort parsing it', () => {
    const parsed = parseSpecDocument(JSON.stringify({ schema_version: 2, classes: {} }))
    expect(parsed.ok).toBe(false)
  })

  it('refuses malformed JSON and a non-object root', () => {
    expect(parseSpecDocument('{not json').ok).toBe(false)
    expect(parseSpecDocument('[]').ok).toBe(false)
  })

  it('refuses an entry missing its body or its digest', () => {
    const parsed = parseSpecDocument(
      JSON.stringify({
        schema_version: SPEC_SCHEMA_VERSION,
        classes: { staff: { voice: { body: 'Warm.' } } },
      })
    )
    expect(parsed.ok).toBe(false)
  })

  it('reports an absent object distinctly from an unreadable one', async () => {
    const bucket = new FakeBucket()
    expect((await readSpecDocument(asBucket(bucket), 'ashton-price')).kind).toBe('absent')

    bucket.objects.set('vaults/ashton-price/output-classes.json', 'not json at all')
    const read = await readSpecDocument(asBucket(bucket), 'ashton-price')
    // The page says "could not be read" for one and "nothing established" for the other.
    expect(read.kind).toBe('unreadable')
  })
})

describe('output-class specs: what the Operator stores beside a body', () => {
  // establish_intake adds `provenance` beside a distilled body and `adjustments`
  // for each confirmed sentence, possibly on a property with no body at all.
  const ADJUSTMENTS = [{ id: '0a1b2c3d', text: 'Use numbered headings.' }]
  const PROVENANCE = { document_count: 1, run_id: 'run-7' }

  function parseVoice(entry: unknown) {
    return parseSpecDocument(
      JSON.stringify({
        schema_version: SPEC_SCHEMA_VERSION,
        customer: 'ashton-price',
        classes: { staff: { voice: entry } },
      })
    )
  }

  it('reads the body of a property that also carries both', () => {
    const parsed = parseVoice({
      body: 'Plain.',
      sha256: 'AB',
      adjustments: ADJUSTMENTS,
      provenance: PROVENANCE,
    })
    expect(parsed).toEqual({
      ok: true,
      doc: {
        schema_version: SPEC_SCHEMA_VERSION,
        classes: { staff: { voice: { body: 'Plain.', sha256: 'ab' } } },
      },
    })
  })

  it('reads a property with only adjustments, including an emptied list', () => {
    for (const adjustments of [ADJUSTMENTS, []]) {
      const parsed = parseVoice({ adjustments })
      expect(parsed.ok).toBe(true)
      if (parsed.ok) expect(parsed.doc.classes['staff']?.voice?.body).toBeUndefined()
    }
  })

  it('refuses a property with neither a body nor a list of adjustments', () => {
    for (const entry of [{}, { provenance: PROVENANCE }]) {
      expect(parseVoice(entry).ok, JSON.stringify(entry)).toBe(false)
    }
  })

  it('refuses a malformed adjustments value', () => {
    expect(parseVoice({ body: 'x', sha256: 'y', adjustments: 'not a list' }).ok).toBe(false)
  })
})
