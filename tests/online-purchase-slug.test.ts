/**
 * An Operator bought online is stored as `operator-online`, and every person
 * gets their own answer from every door.
 *
 * Real migrated schema, real handlers and routes. Faked: the email sender,
 * Stripe's network and Clerk's session. The expected answers are written out.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { D1Database } from '@cloudflare/workers-types'
import { discoverNumericMigrations, runMigrations } from '@venturecrane/crane-test-harness'
import { resolve } from 'node:path'
import { ORG_ID } from '../src/lib/constants'
import {
  adminSession,
  bindEnv,
  formRequest,
  migratedDb,
  routeContext,
  seedEntity,
  seedOrg,
} from './_stubs/behavioural'

const sent: Array<{ to: string; html: string }> = []
vi.mock('../src/lib/email/resend', () => ({
  sendEmail: async (_key: string | undefined, m: { to: string; html: string }) => {
    sent.push(m)
    return { success: true }
  },
}))

import { handleRetainerInvoicePaid } from '../src/lib/webhooks/stripe-subscription-handler'
import { resolveOperatorAccess } from '../src/lib/portal/operator-access'
import { resolveOperatorSetupAccess } from '../src/lib/portal/operator-setup-access'
import { resolveOperatorSetupState } from '../src/lib/portal/operator-setup-state'
import { resolvePortalOfferings } from '../src/lib/portal/offerings'
import { productDisplayName } from '../src/lib/portal/billing'
import { listOperatorSeatCommercials } from '../src/lib/db/services'
import { POST as stripeWebhook } from '../src/pages/api/webhooks/stripe'
import { GET as checkoutEntry } from '../src/pages/api/checkout/operator'
import { POST as roleAction } from '../src/pages/api/portal/products/operator/role-action'
import { POST as invitations } from '../src/pages/api/portal/products/operator/invitations'
import { POST as manageBilling } from '../src/pages/api/portal/billing/manage'
import { POST as activate } from '../src/pages/api/admin/operator/intake/[id]/activate'

const ENT = 'ent-1'
const SECRET = 'whsec_test'
const SETUP = '/portal/products/operator/setup'
const SLUG = 'operator-online'
const PEOPLE = ['buyer', 'staff', 'administrator', 'nobody'] as const
type Person = (typeof PEOPLE)[number]

let db: D1Database

const run = (sql: string, ...args: unknown[]) =>
  db
    .prepare(sql)
    .bind(...args)
    .run()
async function rows<T>(sql: string): Promise<T[]> {
  return (await db.prepare(sql).all<T>()).results
}

async function seedRole(person: Person, slug: string, role: string): Promise<void> {
  await run(
    `INSERT INTO product_roles (id, org_id, user_id, entity_id, product_slug, role)
     VALUES (?, ?, ?, ?, ?, ?)`,
    `role-${person}`,
    ORG_ID,
    `u-${person}`,
    ENT,
    slug,
    role
  )
}

/** The firm's own seat, with a staff member and an administrator. */
async function seedSeat(): Promise<void> {
  await run(
    `INSERT INTO subscriptions (id, org_id, entity_id, product_slug, instance_slug, status, settings_json)
     VALUES ('sub-seat', ?, ?, 'operator', 'the-firm', 'active', '{"stripe_customer_id":"cus_firm"}')`,
    ORG_ID,
    ENT
  )
  await run(
    `INSERT INTO customer_configs
       (entity_id, org_id, customer_slug, schema_version, personas_json, git_sha, synced_at)
     VALUES (?, ?, 'the-firm', '1.0.0', '[]', 'sha', '2026-08-20T00:00:00Z')`,
    ENT,
    ORG_ID
  )
  await seedRole('staff', 'operator', 'staff')
  await seedRole('administrator', 'operator', 'principal')
}

/** A purchase already on record. */
async function seedPurchase(): Promise<void> {
  await run(
    `INSERT INTO subscriptions (id, org_id, entity_id, product_slug, status, stripe_subscription_id, settings_json)
     VALUES ('sub-online', ?, ?, ?, 'provisioning', 'sub_stripe_online', '{"stripe_customer_id":"cus_card"}')`,
    ORG_ID,
    ENT,
    SLUG
  )
  await run(
    `INSERT INTO operator_onboarding_intake (id, org_id, entity_id, subscription_id)
     VALUES ('in-1', ?, ?, 'sub-online')`,
    ORG_ID,
    ENT
  )
  await seedRole('buyer', SLUG, 'principal')
}

function locals(person: Person): App.Locals {
  const address = {
    emailAddress: `${person}@example.com`,
    verification: { status: 'verified' },
  }
  return {
    auth: () => ({ userId: `clerk_${person}`, orgId: null, sessionId: null }),
    currentUser: async () => ({
      primaryEmailAddress: address,
      emailAddresses: [address],
      firstName: person,
      lastName: null,
      username: null,
    }),
    cfContext: undefined,
  } as unknown as App.Locals
}

/** What a route answered: its redirect, else its status. */
async function post(route: typeof roleAction, person: Person, fields: Record<string, string>) {
  const res = await route({
    locals: locals(person),
    request: formRequest('https://portal.test/x', fields),
  } as unknown as Parameters<typeof roleAction>[0])
  return res.headers.get('Location') ?? res.status
}

/** Every door's answer to one person. */
async function answers(person: Person) {
  const who = locals(person)
  const setup = await resolveOperatorSetupAccess(db, who, { allowedRoles: ['principal'] })
  const seat = (roles: ('principal' | 'staff')[]) =>
    resolveOperatorAccess(db, who, { allowedRoles: roles, customerSlug: 'the-firm' })
  return {
    setup: setup.kind,
    setupState: (await resolveOperatorSetupState(db, ENT, `u-${person}`)).surfaceState,
    seat: (await seat(['principal', 'staff'])).kind,
    seatAdmin: (await seat(['principal'])).kind,
    manageOnline: await post(manageBilling, person, { product_slug: SLUG }),
    manageSeat: await post(manageBilling, person, {
      product_slug: 'operator',
      instance: 'the-firm',
    }),
    roleAction: await post(roleAction, person, {
      action: 'grant',
      userId: 'u-nobody',
      role: 'staff',
      instance: 'the-firm',
    }),
    invitations: await post(invitations, person, { email: 'x@example.com', instance: 'the-firm' }),
  }
}

const SEAT_PATH = '/portal/products/operator/the-firm/settings'
const REFUSED = {
  setup: 'redirect',
  setupState: 'no_role',
  seat: 'redirect',
  seatAdmin: 'redirect',
  manageOnline: `${SETUP}?cs=billing_forbidden`,
  manageSeat: `${SEAT_PATH}?cs=billing_forbidden`,
  roleAction: 403,
  invitations: 403,
}
const EXPECTED: Record<Person, typeof REFUSED | Record<string, unknown>> = {
  nobody: REFUSED,
  buyer: {
    ...REFUSED,
    setup: 'allowed',
    setupState: 'setup',
    manageOnline: 'https://stripe.test/cus_card',
  },
  staff: { ...REFUSED, seat: 'allowed' },
  administrator: {
    ...REFUSED,
    seat: 'allowed',
    seatAdmin: 'allowed',
    manageSeat: 'https://stripe.test/cus_firm',
    // SMD runs the roster at launch: past the role gate, refused at the next one.
    roleAction: expect.stringMatching(/the-firm.*status=not_permitted$/),
    invitations: expect.stringMatching(/the-firm.*status=not_permitted$/),
  },
}

async function sign(body: string): Promise<string> {
  const ts = Math.floor(Date.now() / 1000)
  const enc = new TextEncoder()
  const algorithm = { name: 'HMAC', hash: 'SHA-256' }
  const key = await crypto.subtle.importKey('raw', enc.encode(SECRET), algorithm, false, ['sign'])
  const mac = new Uint8Array(await crypto.subtle.sign('HMAC', key, enc.encode(`${ts}.${body}`)))
  return `t=${ts},v1=${Array.from(mac, (b) => b.toString(16).padStart(2, '0')).join('')}`
}

/** Stripe's own event for a completed online checkout, through the route. */
async function buyOnline(): Promise<number> {
  const body = JSON.stringify({
    id: 'evt_1',
    object: 'event',
    type: 'checkout.session.completed',
    created: 1785000000,
    data: {
      object: {
        id: 'cs_1',
        object: 'checkout.session',
        client_reference_id: 'clerk_buyer',
        customer: 'cus_card',
        subscription: 'sub_stripe_online',
        amount_total: 7900,
        customer_details: { email: 'buyer@example.com', name: 'Buyer' },
        metadata: { product_slug: 'hosted-agent' },
        payment_status: 'paid',
      },
    },
  })
  const request = new Request('https://smd.test/api/webhooks/stripe', {
    method: 'POST',
    headers: { 'Stripe-Signature': await sign(body) },
    body,
  })
  const res = await stripeWebhook({ request } as unknown as Parameters<typeof stripeWebhook>[0])
  return res.status
}

const snapshot = async () => ({
  subscriptions: await rows('SELECT * FROM subscriptions'),
  roles: await rows('SELECT * FROM product_roles'),
  intakes: await rows('SELECT * FROM operator_onboarding_intake'),
})

beforeEach(async () => {
  sent.length = 0
  vi.stubGlobal('fetch', async (_url: string, init: RequestInit) =>
    Response.json({
      url: `https://stripe.test/${new URLSearchParams(String(init.body)).get('customer')}`,
    })
  )
  db = await migratedDb()
  bindEnv({
    DB: db,
    PORTAL_BASE_URL: 'https://portal.test',
    STRIPE_API_KEY: 'sk_test',
    STRIPE_WEBHOOK_SECRET: SECRET,
  })
  await seedOrg(db, ORG_ID)
  await seedEntity(db, { id: ENT, orgId: ORG_ID })
  for (const person of PEOPLE) {
    await run(
      `INSERT INTO users (id, org_id, email, name, role, entity_id, clerk_user_id)
       VALUES (?, ?, ?, ?, 'client', ?, ?)`,
      `u-${person}`,
      ORG_ID,
      `${person}@example.com`,
      person,
      ENT,
      `clerk_${person}`
    )
  }
})

afterEach(() => vi.unstubAllGlobals())

describe('an Operator bought online', () => {
  describe('at a client that also has a seat', () => {
    it.each(PEOPLE)('%s, for a purchase already on record', async (person) => {
      await seedSeat()
      await seedPurchase()
      expect(await answers(person)).toEqual(EXPECTED[person])
    })

    it.each(PEOPLE)('%s, for a new purchase', async (person) => {
      await seedSeat()
      expect(await buyOnline()).toBe(200)
      expect(await answers(person)).toEqual(EXPECTED[person])
    })
  })

  it('a replayed purchase changes nothing, even when its order was not marked processed', async () => {
    await buyOnline()
    const before = await snapshot()
    const mail = sent.length
    expect(await buyOnline()).toBe(200)
    expect(sent).toHaveLength(mail)
    await run("UPDATE stripe_checkout_orders SET status = 'received'")
    expect(await buyOnline()).toBe(200)
    expect(await snapshot()).toEqual(before)
    expect(before.subscriptions).toHaveLength(1)
  })

  it('stays provisioning through its first paid invoice', async () => {
    await seedPurchase()
    const res = await handleRetainerInvoicePaid(db, undefined, 'sub_stripe_online', {
      id: 'in_first',
      amount_due: 7900,
      amount_paid: 7900,
      hosted_invoice_url: null,
      due_date: null,
      status_transitions: { paid_at: 1785100000 },
    })
    expect(res.status).toBe(200)
    expect(await rows('SELECT status FROM invoices')).toEqual([{ status: 'paid' }])
    expect(await rows('SELECT status FROM subscriptions')).toEqual([{ status: 'provisioning' }])
  })

  it('sends a returning buyer to setup, and the go-live email to the buyer', async () => {
    await seedPurchase()
    const entry = await checkoutEntry({ locals: locals('buyer') } as unknown as Parameters<
      typeof checkoutEntry
    >[0])
    expect(entry.headers.get('Location')).toBe(`https://portal.test${SETUP}`)

    await run("UPDATE operator_onboarding_intake SET customer_slug = 'buyer-op'")
    await activate(
      routeContext({
        request: formRequest('https://admin.test/x', { communication_channel_details: 'Email it' }),
        params: { id: 'in-1' },
        session: adminSession(ORG_ID),
      }) as unknown as Parameters<typeof activate>[0]
    )
    expect(sent.map((m) => m.to)).toEqual(['buyer@example.com'])
  })

  it('is the Operator bought online, not a seat, in the portal and in admin billing', async () => {
    await seedSeat()
    await seedPurchase()
    const offerings = await resolvePortalOfferings(db, ORG_ID, ENT)
    expect(offerings.boughtOnline?.id).toBe('sub-online')
    expect(offerings.operators.map((o) => o.slug)).toEqual(['the-firm'])
    expect(productDisplayName(offerings.boughtOnline!)).toBe('Operator')
    const seats = await listOperatorSeatCommercials(db, ORG_ID)
    expect(seats.map((s) => s.subscription_id)).toEqual(['sub-seat'])
  })
})

it('the billing door takes the posted value', async () => {
  await seedPurchase()
  expect(await post(manageBilling, 'buyer', { product_slug: 'operator-online' })).toBe(
    'https://stripe.test/cus_card'
  )
})

// FALSIFIER: merge the Worker without 0162 and a row left by the first move opens nothing.
it('a purchase still stored under the retired name opens its pages once 0162 has run', async () => {
  const retired = 'hosted-agent'
  await seedPurchase()
  await run('UPDATE subscriptions SET product_slug = ?', retired)
  await run('UPDATE product_roles SET product_slug = ?', retired)
  expect((await answers('buyer')).setup).not.toBe(EXPECTED.buyer.setup)
  const again = discoverNumericMigrations(resolve(__dirname, '../migrations')).filter((f) =>
    f.endsWith('0162_online_product_slug_again.sql')
  )
  expect(again).toHaveLength(1)
  await runMigrations(db, { files: again })
  const buyer = await answers('buyer')
  expect(buyer.setup).toBe(EXPECTED.buyer.setup)
  expect(buyer.manageOnline).toBe(EXPECTED.buyer.manageOnline)
})

it('the welcome email links the setup page once, from the address the route builds', async () => {
  expect(await buyOnline()).toBe(200)
  const welcome = sent.find((m) => m.to === 'buyer@example.com')
  const links = [...(welcome?.html ?? '').matchAll(/href="([^"]*operator\/setup[^"]*)"/g)]
  expect(links.map((m) => m[1])).toEqual([`https://portal.test${SETUP}`])
})
