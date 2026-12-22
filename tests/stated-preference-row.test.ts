import { describe, it, expect } from 'vitest'
import { experimental_AstroContainer as AstroContainer } from 'astro/container'
import AuditEntryRow from '../src/components/portal/operator/AuditEntryRow.astro'
import type { AuditEntry } from '../src/lib/portal/operator/audit'
import {
  STATED_IN_REVISION_ACTOR,
  STATED_PREFERENCE_LINE,
} from '../src/lib/portal/operator/stated-preference'

/**
 * The firm's activity row for a rule the seat kept from an attorney's own
 * revision request, rendered as the page renders it: it shows the approved
 * line and the Operator as the actor, the way the Operator's own rows show,
 * and never the mark or SMD's role (rev-4, 2026-12-22).
 */
function entry(actor: string, actorRole: AuditEntry['actorRole']): AuditEntry {
  return {
    id: 'e-invented-1',
    ts: '2026-12-22T00:00:00Z',
    actor,
    actorRole,
    action: 'RULE_RECORDED_BY_SMD',
    target: null,
    decision: null,
    reason: null,
    skill: null,
  }
}

async function render(e: AuditEntry): Promise<string> {
  const container = await AstroContainer.create()
  return container.renderToString(AuditEntryRow, { props: { entry: e } })
}

describe('the activity row of a rule an attorney stated in a revision', () => {
  it('shows the approved line and the Operator, never the mark or the captain role', async () => {
    const html = await render(entry(STATED_IN_REVISION_ACTOR, 'captain'))
    expect(html).toContain(STATED_PREFERENCE_LINE)
    expect(html).not.toContain(STATED_IN_REVISION_ACTOR)
    expect(html.toLowerCase()).not.toContain('captain')
    expect(html).toMatch(/>\s*operator\s*</)
    expect(html).toMatch(/>\s*agent\s*</)
  })

  it('leaves every other row as written', async () => {
    const html = await render(entry('smd', 'captain'))
    expect(html).toMatch(/>\s*smd\s*</)
    expect(html).toMatch(/>\s*captain\s*</)
  })
})
