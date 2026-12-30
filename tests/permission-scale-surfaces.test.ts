/**
 * The one permission scale as an administrator meets it: what the Settings page
 * offers, what the route accepts, and that Settings, Duties and Activity all
 * read the change back in the same words. Real config, database and compiler;
 * only sign-in and the Machine are stood in for.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { parse } from 'yaml'
import type { APIContext } from 'astro'
import type { D1Database } from '@cloudflare/workers-types'
import { experimental_AstroContainer as AstroContainer } from 'astro/container'
import { env } from 'cloudflare:workers'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import { validate } from '../src/lib/operator/customer-yaml'
import { validateRoutineGrid } from '../src/lib/operator/routine-grid'
import { levelsOf, type RejectionCode } from '../src/lib/operator/entitlement-compiler'
import { projectCustomerYamlToConfigRow } from '../src/lib/portal/customer-config-projection'
import { projectRow, type CustomerConfigRow } from '../src/lib/portal/customer-config'
import { permissionRows, resolveSettingsBanner } from '../src/lib/portal/operator/settings-page'
import { readLiveLevels } from '../src/lib/portal/operator/permission-change'
import { resolveOperatorWork } from '../src/lib/portal/operator/facets/work/work'
import { loadActivityPage } from '../src/lib/portal/operator/activity-read'
import { clientSummaryFor } from '../src/lib/portal/operator/activity-language'
import OperatorWork from '../src/components/portal/operator/facets/OperatorWork.astro'

const SLUG = 'ashton-price'
const held = vi.hoisted((): { config: unknown } => ({ config: null }))
vi.mock('../src/lib/portal/operator-access', () => ({
  resolveOperatorAccess: async () => ({
    kind: 'ok',
    roles: ['principal'],
    client: { id: 'ent' },
    user: { id: 'u', email: 'admin@firm.example' },
  }),
}))
vi.mock('../src/lib/portal/customer-config', async (original) => ({
  ...(await original<object>()),
  getCustomerConfigBySlug: async () => held.config,
}))

import { POST } from '../src/pages/api/portal/products/operator/[instance]/entitlement'

const file = (name: string): unknown =>
  parse(readFileSync(resolve('operator/customers', SLUG, name), 'utf8'))

function seatConfig(): CustomerConfigRow {
  const yaml = validate(file('customer.yaml'))
  const grid = validateRoutineGrid(file('routine-grid.yaml'))
  if (!yaml.ok || !grid.ok) throw new Error('seat config invalid')
  return projectRow(
    projectCustomerYamlToConfigRow(
      yaml.value,
      { entityId: 'ent', orgId: 'org', gitSha: 'x', syncedAt: '2026-01-01T00:00:00Z' },
      grid.value
    )
  )
}

let db: D1Database
let config: CustomerConfigRow
/** What the Machine holds, and every change it was asked for. */
let saved: Record<string, string>
let asked: { action_class: string; ceiling: string }[]
let reachable: boolean

beforeEach(async () => {
  db = createTestD1()
  await runMigrations(db, { files: discoverNumericMigrations(resolve('migrations')) })
  config = seatConfig()
  held.config = config
  saved = {}
  asked = []
  reachable = true
  Object.assign(env, {
    DB: db,
    OPERATOR_MCP_WEBHOOK_SECRET: 'test-master-secret',
    OPERATOR_RUNTIME_READ_SECRET: 'test-read-secret',
    OPERATOR_RUNTIME_READ_URL: 'https://{app}.fly.test',
  })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    if (!reachable) return new Response('{}', { status: 503 })
    if (String(url).endsWith('/entitlement/set')) {
      const { changes } = JSON.parse(String(init?.body)) as { changes: typeof asked }
      asked.push(...changes)
      for (const c of changes) saved[c.action_class] = c.ceiling
      return new Response(JSON.stringify({ applied: changes, persona: 'operator' }))
    }
    const entries = Object.entries(saved).map(([action_class, ceiling]) => ({
      persona: 'operator',
      action_class,
      ceiling,
    }))
    return new Response(JSON.stringify({ entries }))
  })
})
afterEach(() => {
  vi.restoreAllMocks()
  for (const key of Object.keys(env)) Reflect.deleteProperty(env, key)
})

async function submit(fields: Record<string, string>) {
  const response = await POST({
    params: { instance: SLUG },
    request: new Request('https://portal.test/x', {
      method: 'POST',
      body: new URLSearchParams({ reason: 'after a good month', ...fields }),
    }),
    locals: {},
  } as unknown as APIContext)
  return new URL(response.headers.get('Location')!, 'https://portal.test').searchParams.get(
    'status'
  )
}
const levels = async () => (await readLiveLevels(db, env, SLUG, config))!
/** The newest permission change as the client's Activity page words it. */
async function activityLine(): Promise<string | null> {
  const { rows } = await loadActivityPage(
    { db, env: {}, actorUserId: 'u', entityId: 'ent' },
    SLUG,
    { actor: 'admin@firm.example', actorRole: 'principal' },
    {
      skills: [],
      actions: [],
      from: null,
      to: null,
      q: null,
      sort: 'ts_desc',
      page: 1,
      pageSize: 50,
    }
  )
  return clientSummaryFor(rows.find((r) => r.action === 'PERMISSION_CHANGED')!)
}
const control = async (kind: string) =>
  permissionRows(await levels(), config.vertical).controls.find((c) => c.actionClass === kind)!

describe('what Settings offers', () => {
  it('one control moves five routines, names them all, and stops at the limit', async () => {
    const sending = await control('external_send')
    expect(sending.label).toBe('Sending outside the firm')
    expect(sending.routines).toHaveLength(5)
    expect(sending.choices!.map((c) => c.label)).toEqual(['Surfaces it', 'Prepares it'])
    expect(sending.choices!.find((c) => c.selected)!.label).toBe('Prepares it')
  })

  it('shows Asks first only where it is already the level, never as something to pick', () => {
    const grid = config.routine_grid!
    const persona = structuredClone(config.personas.find((p) => p.slug === grid.persona)!)
    const labels = () =>
      permissionRows({ grid, live: levelsOf(persona) }, null)
        .controls.find((c) => c.actionClass === 'external_send_client')!
        .choices!.map((c) => c.label)
    expect(labels()).not.toContain('Asks first')
    persona.entitlements.exposure.external_send_client = 'confirm'
    expect(labels()).toContain('Asks first')
  })

  it('a kind nobody set reads Not set, with a control only where there is room', () => {
    const grid = config.routine_grid!
    const bare = structuredClone(config.personas.find((p) => p.slug === grid.persona)!)
    bare.entitlements = {
      ...bare.entitlements,
      exposure: {},
      exposure_ceiling: { external_send_client: 'draft_for_review' },
    }
    const { controls } = permissionRows({ grid, live: levelsOf(bare) }, null)
    const named = (kind: string) => controls.find((c) => c.actionClass === kind)!
    expect(named('external_send')).toMatchObject({ level: 'Not set', choices: null })
    expect(named('external_send_client').choices![0]).toEqual({
      value: '',
      label: 'Not set',
      selected: true,
    })
  })
})

describe('what the route accepts', () => {
  it('a change is the level shown, for that kind, and every page reads it back', async () => {
    expect(await submit({ actionClass: 'external_send_client', level: 'autonomous' })).toBe(
      'entitlement_applied'
    )
    expect(asked).toEqual([{ action_class: 'external_send_client', ceiling: 'autonomous' }])

    expect((await control('external_send_client')).level).toBe('Handles it')
    const work = resolveOperatorWork(config, await levels())
    expect(work.authority).toContainEqual({
      label: 'Email to your clients',
      sentence: 'Handles it',
    })
    expect(await activityLine()).toBe(
      'A permission was changed (Email to your clients: Prepares it → Handles it)'
    )
  })

  it('refuses a level above the limit, and Asks first, without asking the Machine', async () => {
    expect(await submit({ actionClass: 'external_send', level: 'autonomous' })).toBe(
      'entitlement_rejected_above_limit'
    )
    expect(await submit({ actionClass: 'external_send_client', level: 'confirm' })).toBe(
      'entitlement_rejected_asks_first_unavailable'
    )
    expect(await submit({ actionClass: 'internal_write', level: 'refused' })).toBe(
      'entitlement_rejected_not_changeable'
    )
    expect(asked).toEqual([])
  })

  it('still takes the form a page opened before the change sends, under the same limits', async () => {
    expect(await submit({ routine: 'Trial binder', targetTier: 'flag-only' })).toBe(
      'entitlement_applied'
    )
    expect(asked).toEqual([{ action_class: 'external_send', ceiling: 'refused' }])
    expect(await submit({ routine: 'Trial binder', targetTier: 'auto-handle' })).toBe(
      'entitlement_rejected_above_limit'
    )
    expect(await submit({ routine: 'Medical chronology', targetTier: 'flag-only' })).toBe(
      'entitlement_rejected_not_changeable'
    )
    expect(asked).toHaveLength(1)
  })

  it('every refusal has its own words on the page', () => {
    const codes: Record<RejectionCode, true> = {
      above_limit: true,
      asks_first_unavailable: true,
      invalid_level: true,
      not_changeable: true,
      persona_missing: true,
      unknown_exposure_key: true,
    }
    for (const code of Object.keys(codes)) {
      expect(resolveSettingsBanner(`entitlement_rejected_${code}`, null)?.tone).toBe('error')
    }
  })
})

it('a change recorded before the scale was one still reads in its words', async () => {
  await db
    .prepare(
      'INSERT INTO operator_permission_changes (id, entity_id, customer_slug, routine, from_tier, ' +
        'to_tier, delta_json, actor_user_id, actor_email, actor_role, source, reason, status) ' +
        "VALUES ('old', 'ent', ?, 'Service confirmation', 'prepare-and-route', 'flag-only', '[]', " +
        "'u', 'admin@firm.example', 'principal', 'portal', 'r', 'applied')"
    )
    .bind(SLUG)
    .run()
  expect(await activityLine()).toBe(
    'A permission was changed (Service confirmation: Prepares it → Surfaces it)'
  )
})

it('Duties says the kinds list is the levels on file when the Operator did not answer', async () => {
  const container = await AstroContainer.create()
  const list = async () => {
    const model = resolveOperatorWork(config, await levels())
    const html = await container.renderToString(OperatorWork, { props: { model } })
    return html.slice(0, html.indexOf('Email to your own team'))
  }
  expect(await list()).not.toContain('could not reach the Operator')
  reachable = false
  expect(await list()).toContain('could not reach the Operator')
})
