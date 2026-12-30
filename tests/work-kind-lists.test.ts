/**
 * Every list of the kinds of work the console holds equals operator/contracts/work-kinds.yaml.
 *
 * The declaration is generated into src/lib/operator/work-kinds.generated.ts.
 * Each list below was a hand copy; this compares it with the generated constant
 * (by the column that says how it differs), through what each module does with
 * it, so a lane added to the yaml and missed here, or a hand list edited
 * alone, fails.
 */
import { describe, expect, it } from 'vitest'
import {
  WORK_KIND_SKILL,
  WORK_KINDS,
} from '../src/lib/operator/customer-yaml/sections-capabilities'
import { parseFirmInputs } from '../src/lib/operator/heartbeat-firm-inputs'
import {
  FIRM_INPUT_EXTRAS,
  FIRM_INPUT_FILE_KINDS,
  FIRM_INPUT_KINDS,
  KIND_EMAIL_LABEL,
  KIND_FIRM_MODULE,
  KIND_SKILL,
} from '../src/lib/operator/work-kinds.generated'
import { cardSubject } from '../src/lib/operator/request-card-email'
import type { RequestCard } from '../src/lib/operator/request-card'
import { KIND_INPUTS } from '../scripts/lib/seat-spec'

const ENTRY = { verdict: 'fetched', etag8: '1a2b3c4d', applied_at: null }

describe('the console job-lane lists equal the declaration', () => {
  it('the capability table names every lane with its skill, in declared order', () => {
    expect(Object.entries(WORK_KIND_SKILL)).toEqual(Object.entries(KIND_SKILL))
  })

  it('the heartbeat accepts exactly the firm-input lanes and the extras', () => {
    for (const lane of [...FIRM_INPUT_KINDS, ...FIRM_INPUT_EXTRAS]) {
      expect(parseFirmInputs({ [lane]: ENTRY }), lane).not.toBeNull()
    }
    for (const lane of WORK_KINDS.filter((l) => !FIRM_INPUT_KINDS.includes(l))) {
      expect(parseFirmInputs({ [lane]: ENTRY }), lane).toBeNull()
    }
  })

  it('a job card says what a person calls each lane, and a lane with no label by its name', () => {
    for (const lane of WORK_KINDS) {
      const card = {
        kind: 'job_done',
        task: { workKind: lane, state: 'delivered' },
        minutes: 1,
        who: 'someone@firm.example',
        subject: 's',
      } as unknown as RequestCard
      const word = (KIND_EMAIL_LABEL as Record<string, string>)[lane] ?? lane
      expect(cardSubject('seat', card)).toContain(`: ${word} delivered: `)
    }
  })

  it('the seat-spec compiler knows each firm-input lane by its module and manifest', () => {
    const expected = Object.fromEntries(
      FIRM_INPUT_KINDS.map((lane) => [
        lane,
        {
          module: `operator/runners/tasks/${(KIND_FIRM_MODULE as Record<string, string>)[lane].replaceAll('.', '/')}.py`,
          manifest: FIRM_INPUT_FILE_KINDS.includes(lane)
            ? `${lane}-firm.yaml`
            : `${lane}/${lane}-firm.yaml`,
        },
      ])
    )
    expect(KIND_INPUTS).toEqual(expected)
  })
})
