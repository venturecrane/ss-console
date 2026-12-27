import { describe, it, expect } from 'vitest'
import {
  buildServiceList,
  operatorInputs,
  serviceListStats,
  type OperatorInput,
} from '../src/lib/admin/services-list'
import type { Engagement } from '../src/lib/db/engagements'
import type { Quote } from '../src/lib/db/quotes'
import type { RosterCustomer } from '../src/lib/admin/fleet-roster'
import type { OperatorSeatCommercial } from '../src/lib/db/services'

const NOW = new Date('2026-06-10T12:00:00Z')

function eng(
  partial: Partial<Engagement> & { id: string; entity_id: string; status: string }
): Engagement {
  return {
    quote_id: null,
    scope_summary: 'Ops cleanup',
    start_date: null,
    estimated_end: null,
    handoff_date: null,
    safety_net_end: null,
    ...partial,
  } as unknown as Engagement
}

describe('buildServiceList', () => {
  it('excludes completed and cancelled engagements (in-motion only)', () => {
    const rows = buildServiceList({
      engagements: [
        eng({ id: 'e1', entity_id: 'c1', status: 'completed' }),
        eng({ id: 'e2', entity_id: 'c2', status: 'cancelled' }),
        eng({ id: 'e3', entity_id: 'c3', status: 'active' }),
      ],
      entityName: () => 'Client',
      quotesById: new Map(),
      operators: [],
      now: NOW,
    })
    expect(rows.map((r) => r.title === 'Ops cleanup' && r.statusLabel)).toEqual(['Active'])
  })

  it('sorts by risk: overdue handoff, then config issue and safety-net soon, then the rest', () => {
    const operators: OperatorInput[] = [
      {
        entityId: 'op1',
        clientName: 'Alpha',
        configError: 'personas_json is malformed',
        subscriptionStatus: 'active',
        recurringPrice: null,
      },
      {
        entityId: 'op2',
        clientName: 'Bravo',
        configError: null,
        subscriptionStatus: 'active',
        recurringPrice: null,
      },
    ]
    const rows = buildServiceList({
      engagements: [
        eng({ id: 'e1', entity_id: 'c1', status: 'active' }),
        eng({
          id: 'e2',
          entity_id: 'c2',
          status: 'handoff',
          handoff_date: '2026-06-05T00:00:00Z', // 5d overdue
        }),
        eng({
          id: 'e3',
          entity_id: 'c3',
          status: 'safety_net',
          safety_net_end: '2026-06-13T00:00:00Z', // 3d out
        }),
      ],
      entityName: (id) => id,
      quotesById: new Map(),
      operators,
      now: NOW,
    })
    expect(rows[0].risk).toContain('Handoff overdue')
    expect(rows[1].statusLabel).toBe('Config issue')
    expect(rows[2].risk).toContain('Safety-net ends')
    expect(rows[3]).toMatchObject({
      clientName: 'Bravo',
      statusLabel: 'Subscription active',
      riskTone: 'muted',
    })
  })

  it('draws consulting value from the quote; operator value from the spine price', () => {
    const quote = { id: 'q1', total_price: 8400 } as unknown as Quote
    const rows = buildServiceList({
      engagements: [eng({ id: 'e1', entity_id: 'c1', status: 'active', quote_id: 'q1' })],
      entityName: () => 'Client',
      quotesById: new Map([['q1', quote]]),
      operators: [
        {
          entityId: 'op1',
          clientName: 'Op',
          configError: null,
          subscriptionStatus: 'active',
          recurringPrice: 1200,
        },
      ],
      now: NOW,
    })
    const consulting = rows.find((r) => r.kind === 'consulting')!
    const operator = rows.find((r) => r.kind === 'operator')!
    expect(consulting.value).toBe('$8,400')
    expect(operator.value).toBe('$1,200/mo')
  })

  it('renders an unpriced operator value as null, never fabricated', () => {
    const rows = buildServiceList({
      engagements: [],
      entityName: () => 'Client',
      quotesById: new Map(),
      operators: [
        {
          entityId: 'op1',
          clientName: 'Op',
          configError: null,
          subscriptionStatus: 'active',
          recurringPrice: null,
        },
      ],
      now: NOW,
    })
    expect(rows.find((r) => r.kind === 'operator')!.value).toBeNull()
  })
})

describe('serviceListStats', () => {
  it('counts in-motion, by kind, and at-risk', () => {
    const rows = buildServiceList({
      engagements: [
        eng({ id: 'e1', entity_id: 'c1', status: 'handoff', handoff_date: '2026-06-01T00:00:00Z' }),
        eng({ id: 'e2', entity_id: 'c2', status: 'active' }),
      ],
      entityName: () => 'C',
      quotesById: new Map(),
      operators: [
        {
          entityId: 'op1',
          clientName: 'Op',
          configError: 'malformed',
          subscriptionStatus: 'active',
          recurringPrice: null,
        },
      ],
      now: NOW,
    })
    const s = serviceListStats(rows)
    expect(s.inMotion).toBe(3)
    expect(s.consulting).toBe(2)
    expect(s.operator).toBe(1)
    expect(s.atRisk).toBe(2) // overdue handoff + config issue
  })
})

describe('operatorInputs', () => {
  const customer = (slug: string) =>
    ({
      entity_id: 'e1',
      entity_name: 'Firm',
      customer_slug: slug,
      config_error: null,
    }) as unknown as RosterCustomer
  const seat = (slug: string, status: string, price: number) =>
    ({
      instance_slug: slug,
      subscription_status: status,
      service_id: `svc-${slug}`,
      service_status: 'active',
      recurring_price: price,
    }) as unknown as OperatorSeatCommercial

  it('gives two seats of one client their own status and price', () => {
    const inputs = operatorInputs(
      [customer('firm'), customer('firm-marketing')],
      [seat('firm', 'active', 5000), seat('firm-marketing', 'paused', 900)]
    )
    expect(inputs.map((o) => [o.subscriptionStatus, o.recurringPrice])).toEqual([
      ['active', 5000],
      ['paused', 900],
    ])
  })

  const rowsFor = (...statuses: string[]) =>
    buildServiceList({
      engagements: [],
      entityName: () => '',
      quotesById: new Map(),
      operators: operatorInputs(
        statuses.map((s) => customer(s)),
        statuses.map((s) => seat(s, s, 100))
      ),
      now: NOW,
    })

  it.each(['active', 'provisioning', 'paused', 'cancelled'])(
    'a %s subscription speaks of the subscription and is never green: the Operator may be stopped',
    (status) => {
      expect(rowsFor(status)[0]).toMatchObject({
        statusLabel: `Subscription ${status}`,
        risk: `Subscription ${status}`,
        tone: 'muted',
        riskTone: 'muted',
      })
    }
  )

  it.each([
    ['past_due', 'Subscription past due'],
    ['some_new_word', 'Subscription needs checking'],
  ])('%s warns in words, above a healthy row, and counts as at risk', (status, label) => {
    const rows = rowsFor('active', status)
    expect(rows[0]).toMatchObject({
      statusLabel: label,
      risk: label,
      tone: 'attention',
      riskTone: 'warn',
    })
    expect(serviceListStats(rows).atRisk).toBe(1)
  })

  it('a seat with no subscription in the read shows a dash, never a made-up state', () => {
    const rows = buildServiceList({
      engagements: [],
      entityName: () => '',
      quotesById: new Map(),
      operators: operatorInputs([customer('bought-online')], []),
      now: NOW,
    })
    expect(rows[0]).toMatchObject({ statusLabel: '—', risk: '—', value: null })
  })
})
