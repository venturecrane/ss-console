/**
 * What an administrator is told, and what SMD hears, for each way a permission
 * change can end. A change nobody could confirm must not read "nothing was
 * changed", and must reach SMD's error report; a refusal must not raise one.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { APIContext } from 'astro'
import type { TierChangeResult } from '../src/lib/portal/operator/permission-change'
import { resolveSettingsBanner } from '../src/lib/portal/operator/settings-page'

const applyTierChange = vi.hoisted(() => vi.fn())
const captureError = vi.hoisted(() => vi.fn())
const readLiveOverrides = vi.hoisted(() => vi.fn())

vi.mock('../src/lib/observability/sentry', () => ({ captureError }))
vi.mock('../src/lib/portal/operator-access', () => ({
  resolveOperatorAccess: async () => ({
    kind: 'ok',
    roles: ['principal'],
    client: { id: 'ent' },
    user: { id: 'u', email: 'admin@firm.example' },
  }),
}))
vi.mock('../src/lib/portal/customer-config', () => ({
  getCustomerConfigBySlug: async () => ({
    authority: null,
    vertical: null,
    routine_grid: { persona: 'p' },
    personas: [{ slug: 'p', entitlements: { exposure: {} } }],
  }),
}))
vi.mock('../src/lib/portal/operator/domain-surface', () => ({
  resolveDomainSurfaceMode: () => 'operable',
}))
vi.mock('../src/lib/portal/operator/permission-change', () => ({
  applyTierChange,
  readLiveOverrides,
}))

import { POST } from '../src/pages/api/portal/products/operator/[instance]/entitlement'

async function bannerFor(outcome: TierChangeResult) {
  applyTierChange.mockResolvedValue(outcome)
  const request = new Request('https://portal.test/x', {
    method: 'POST',
    body: new URLSearchParams({ routine: 'r', targetTier: 't', reason: 'why' }),
  })
  const response = await POST({
    params: { instance: 'seat' },
    request,
    locals: {},
  } as unknown as APIContext)
  const status = new URL(response.headers.get('Location')!, 'https://portal.test').searchParams
  return resolveSettingsBanner(status.get('status'), null)
}

beforeEach(() => {
  vi.clearAllMocks()
  readLiveOverrides.mockResolvedValue({ status: 'unconfigured' })
})

describe('the permission change route', () => {
  it('an unconfirmed change says so, and is reported once with its id', async () => {
    const banner = await bannerFor({ kind: 'unknown', changeId: 'c-1', error: 'lost' })
    expect(banner).toMatchObject({ tone: 'error' })
    expect(banner?.text).not.toMatch(/nothing was changed/i)
    expect(captureError).toHaveBeenCalledTimes(1)
    expect(String(captureError.mock.calls[0][0])).toContain('c-1')
  })

  it('a refusal says nothing was changed and reports nothing', async () => {
    const banner = await bannerFor({ kind: 'failed', error: 'refused' })
    expect(banner?.text).toMatch(/nothing was changed/i)
    expect(captureError).not.toHaveBeenCalled()
  })

  it('an earlier change that could not be settled is reported, and this one still succeeds', async () => {
    const delta = {} as Extract<TierChangeResult, { kind: 'applied' }>['delta']
    const banner = await bannerFor({ kind: 'applied', delta, unsettled: 'database unavailable' })
    expect(banner).toMatchObject({ tone: 'success' })
    expect(captureError).toHaveBeenCalledTimes(1)
    expect(String(captureError.mock.calls[0][0])).toContain('database unavailable')
  })

  it.each([
    [{ status: 'ok', overrides: {} }, true],
    [{ status: 'unavailable', detail: 'timeout' }, false],
    [{ status: 'unconfigured' }, false],
  ])('after a level read of %o, the change is told liveRead: %s', async (read, liveRead) => {
    readLiveOverrides.mockResolvedValue(read)
    await bannerFor({ kind: 'failed', error: 'refused' })
    expect(applyTierChange.mock.calls[0][2]).toMatchObject({ liveRead })
  })
})
