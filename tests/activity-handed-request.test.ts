/**
 * What the firm reads in Activity for a request its workspace makes: that the work
 * was started and its documents filed, each once, beside the reply.
 *
 * tests/fixtures/record-handed-request.json is what the seat serves for one such
 * request, taken through the broker's own verbs
 * (operator/workspace_broker/tests/test_handover_record.py holds it to that).
 */

import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  clientSummaryFor,
  isClientVisibleAction,
  mappedActionsForCategories,
} from '../src/lib/portal/operator/activity-language'
import { parseAuditEntries } from '../src/lib/portal/operator/activity-read'
import type { AuditEntry } from '../src/lib/portal/operator/audit'
import { LANE_SKILL } from '../src/lib/operator/work-kinds.generated'

const served: unknown = JSON.parse(
  readFileSync(path.resolve(__dirname, 'fixtures/record-handed-request.json'), 'utf8')
)

const lines = (entries: readonly AuditEntry[]) =>
  entries.filter((e) => isClientVisibleAction(e.action)).map(clientSummaryFor)

const line = (action: string, skill: string | null) => {
  const [entry] = parseAuditEntries({
    entries: [{ id: 'e', ts: '2026-12-30T18:00:00Z', actor: 'workspace-broker', action, skill }],
  })
  return clientSummaryFor(entry)
}

describe('a request the workspace makes, in Activity', () => {
  it('reads as started, filed and answered, in that order', () => {
    expect(lines(parseAuditEntries(served))).toEqual([
      'Started drafting a document for a matter',
      'Filed a drafted document on the matter',
      'Sent a confirmed message',
    ])
  })

  it.each([
    [
      LANE_SKILL.medchron,
      'Started a medical chronology package for a matter',
      'Filed a medical chronology package on the matter',
    ],
    [
      LANE_SKILL.demand,
      'Started a gap audit and draft demand for a matter',
      'Filed a gap audit and draft demand on the matter',
    ],
    [
      LANE_SKILL.litigation,
      'Started a litigation status list',
      'Filed a litigation status list in the firm library',
    ],
    [LANE_SKILL.records, 'Started work on a request', 'Filed documents on the matter'],
    [
      'a-skill-this-page-does-not-know',
      'Started work on a request',
      'Filed documents on the matter',
    ],
    [null, 'Started work on a request', 'Filed documents on the matter'],
  ])('is worded by its kind of work: %s', (skill, started, filed) => {
    expect([line('TASK_STARTED', skill), line('TASK_FILED', skill)]).toEqual([started, filed])
  })

  it('never says stuck, late, SMD or what comes next', () => {
    for (const skill of [...Object.values(LANE_SKILL), null]) {
      for (const action of ['TASK_STARTED', 'TASK_FILED']) {
        expect(line(action, skill)).not.toMatch(/stuck|late\b|delay|SMD|will |soon|next|\u2014/i)
      }
    }
  })

  it('is filtered with the entries of the same work', () => {
    const found = mappedActionsForCategories(['configuration'])
    expect(found).toEqual(
      expect.arrayContaining(['TASK_STARTED', 'TASK_FILED', 'DRAFTING_TASK_SUBMITTED'])
    )
  })

  it('still reads a Record written before these entries, under either name', () => {
    expect(line('DRAFTING_TASK_DELIVERED', LANE_SKILL.drafting)).toBe(
      'Filed a drafted document on the matter'
    )
    expect(line('DRAFTING_JOB_SUBMITTED', null)).toBe('Started drafting a document for a matter')
  })
})
