/**
 * What an error report really carries, read off the wire from the real SDK.
 * The portal's requests hold sessions and form text. From version 11 the SDK puts
 * the cookie and the address in the timing record of a sampled request unless the
 * options say otherwise, so the probe arrives already marked as sampled. Every value here is invented.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { APIContext } from 'astro'
import { env as testEnv } from 'cloudflare:workers'
import { wrapRequestHandler } from '@sentry/cloudflare/request'
import { captureError, withSentryRequestHandler } from '../src/lib/observability/sentry'

const DSN = 'https://abc123@o1.ingest.sentry.io/1'
const PRIVATE = ['session-value-1', 'typed-text-2', '203.0.113.9', 'reader@example.com']
const TIMING = '"url.path"'

function portalRequest(): Request {
  return new Request('https://portal.smd.services/portal/messages', {
    method: 'POST',
    headers: {
      'sentry-trace': '12312012123120121231201212312012-1121201211212012-1',
      cookie: 'visit=session-value-1',
      'content-type': 'application/json',
      'cf-connecting-ip': '203.0.113.9',
      'x-forwarded-for': '203.0.113.9',
      'x-auth-user': 'reader@example.com',
    },
    body: JSON.stringify({ note: 'typed-text-2' }),
  })
}

/** Runs ``send`` and returns everything the SDK tried to send. */
async function sent(send: (ctx: ExecutionContext) => Promise<Response>): Promise<string> {
  const bodies: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: unknown, init?: { body?: unknown }) => {
      const b = init?.body
      bodies.push(typeof b === 'string' ? b : new TextDecoder().decode(b as Uint8Array))
      return new Response('{}')
    })
  )
  const waiting: Promise<unknown>[] = []
  const ctx = {
    waitUntil: (p: Promise<unknown>) => void waiting.push(p),
    passThroughOnException: () => undefined,
    props: {},
  } as unknown as ExecutionContext
  await (await send(ctx)).text()
  for (let i = 0; i < waiting.length; i++) await waiting[i]
  return bodies.join('\n')
}

describe('error reports carry no personal data', () => {
  // The SDK keeps the first setup it is given for the life of the process, so
  // each test clears it or the second would inherit the first's options.
  beforeEach(() => {
    delete (globalThis as Record<string, unknown>).__SENTRY_CLOUDFLARE_CLIENT__
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    delete testEnv['SENTRY_DSN' as keyof typeof testEnv]
  })

  it('sends the error and none of the private request values', async () => {
    Object.assign(testEnv, { SENTRY_DSN: DSN })
    const request = portalRequest()
    const wire = await sent((cfContext) =>
      withSentryRequestHandler(
        { request, locals: { cfContext } } as unknown as APIContext,
        async () => {
          await request.text()
          captureError(new Error('probe failure'), 'probe-area')
          return new Response('ok')
        }
      )
    )
    expect(wire).toContain('probe failure')
    expect(wire).toContain('probe-area')
    expect(wire, 'no timing record was sent, so nothing was measured').toContain(TIMING)
    for (const value of PRIVATE) expect(wire).not.toContain(value)
  })

  it('FALSIFIER: the same request under the SDK defaults does send private values', async () => {
    const wire = await sent((context) =>
      wrapRequestHandler(
        { options: { dsn: DSN, tracesSampleRate: 0.1 }, request: portalRequest(), context },
        async () => new Response('ok')
      )
    )
    expect(wire).toContain(TIMING)
    expect(wire).toContain('session-value-1')
    expect(wire).toContain('203.0.113.9')
  })
})
