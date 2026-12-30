import { describe, it, expect } from 'vitest'
import {
  activityDisposition,
  clientSummaryFor,
  isWithheldEntry,
  SUPPRESSED_ACTION_REASONS,
} from '../src/lib/portal/operator/activity-language'
import type { AuditEntry } from '../src/lib/portal/operator/audit'
import {
  STATED_IN_REVISION_ACTOR,
  STATED_PREFERENCE_LINE,
} from '../src/lib/portal/operator/stated-preference'

/**
 * A rule the seat kept from an attorney's own revision request (2026-12-22,
 * operator/workspace_broker/preference_record.py). Its two rows reach the feed
 * with the actor preference_marker.py writes; the firm sees ONE truthful line,
 * never "SMD recorded" (nobody at SMD did) and never "Applied a rule" as a
 * second line for the same act.
 */
function row(action: string, actor: string): AuditEntry {
  return {
    id: `e-${action}-${actor}`,
    ts: '2026-12-22T00:00:00Z',
    actor,
    actorRole: 'captain',
    action,
    target: null,
    decision: null,
    reason: null,
    skill: null,
  }
}

describe('a rule kept from an attorney revision request', () => {
  it('the actor is the one the broker writes', () => {
    // operator/workspace_broker/preference_marker.py MARK
    expect(STATED_IN_REVISION_ACTOR).toBe('stated-in-revision')
  })

  it('the row that records it reads as the one line, and the install row as nothing', () => {
    const recorded = row('RULE_RECORDED_BY_SMD', STATED_IN_REVISION_ACTOR)
    const installed = row('ESTABLISHMENT_RESULT', STATED_IN_REVISION_ACTOR)
    expect(clientSummaryFor(recorded)).toBe(STATED_PREFERENCE_LINE)
    expect(isWithheldEntry(recorded)).toBe(false)
    expect(isWithheldEntry(installed)).toBe(true)
  })

  it('FALSIFIER: every other rule keeps its own lines', () => {
    expect(clientSummaryFor(row('RULE_RECORDED_BY_SMD', 'smd'))).toBe(
      "SMD recorded a firm rule from an attorney's email"
    )
    expect(clientSummaryFor(row('ESTABLISHMENT_RESULT', 'operator'))).toBe(
      'Applied a rule to how work is written'
    )
    expect(isWithheldEntry(row('ESTABLISHMENT_RESULT', 'operator'))).toBe(false)
  })

  it('the removal is kept off the feed with a stated reason', () => {
    expect(activityDisposition('PREFERENCE_PURGED')).toBe('suppressed')
    expect(SUPPRESSED_ACTION_REASONS['PREFERENCE_PURGED']).toMatch(/audit record/i)
  })
})
