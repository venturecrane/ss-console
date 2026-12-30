/**
 * The per-customer Machine fly.toml, rendered for real by the one renderer
 * (operator/bin/lib/render-fly-toml.sh, sourced the way provision-customer.sh
 * sources it) and parsed as TOML.
 *
 * The overlay plugins (audit, voice, webhook-router, trust) call
 * `require("SMD_CUSTOMER_SLUG", "SMD_D1_AUDIT_BINDING")` at register and bail to
 * a degraded no-op branch if either is missing. `SMD_CUSTOMER_SLUG` was once
 * omitted from the template (only `CUSTOMER_SLUG` was set), which silently
 * disabled the entire SMD plugin suite on customer-zero (ss-console#1285).
 *
 * ss#2612: the [[vm]] block once hardcoded `cpus = 1` while rendering size and
 * memory from customer.yaml, so an authored shared-cpu-2x ran on one vCPU. The
 * cpu fields come from operator/bin/customer-setting; its tests render every
 * seat size (operator/bin/tests/test_customer_setting.py).
 */

import { describe, it, expect } from 'vitest'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { parse as parseToml } from 'smol-toml'
import { parse as parseYaml } from 'yaml'

// Env vars the overlay plugins require() at register. Dropping any silently
// degrades the whole suite.
const REQUIRED_PLUGIN_ENV = ['SMD_CUSTOMER_SLUG', 'SMD_D1_AUDIT_BINDING'] as const

const RENDER_LIB = resolve(__dirname, '../operator/bin/lib/render-fly-toml.sh')
const TEMPLATE_DIR = resolve(__dirname, '../operator/templates')

interface FlyToml {
  kill_signal?: string
  kill_timeout?: number
  build?: Record<string, unknown>
  env: Record<string, string>
}

/** Render the template the way provisioning does, then parse it. */
function render(slug: string): FlyToml {
  const out = join(mkdtempSync(join(tmpdir(), 'smd-flytoml-')), 'fly.toml')
  execFileSync(
    'bash',
    ['-c', 'set -euo pipefail; source "$1"; render_fly_toml "$2"', 'render', RENDER_LIB, out],
    {
      encoding: 'utf8',
      env: {
        ...process.env,
        SLUG: slug,
        FLY_REGION: 'phx',
        MACHINE_SIZE: 'shared-cpu-2x',
        MEMORY_MB: '4096',
        MACHINE_CPU_KIND: 'shared',
        MACHINE_CPUS: '2',
        R2_BUCKET_CONFIG: 'smd-customer-config',
        TEMPLATE_DIR,
      },
    }
  )
  return parseToml(readFileSync(out, 'utf8')) as unknown as FlyToml
}

describe('operator fly.toml: required plugin env', () => {
  const toml = render('acme-law')

  for (const key of REQUIRED_PLUGIN_ENV) {
    it(`renders ${key} in [env]`, () => {
      expect(toml.env[key], key).toBeTruthy()
    })
  }

  it('binds SMD_CUSTOMER_SLUG to the seat slug', () => {
    expect(toml.env.SMD_CUSTOMER_SLUG).toBe('acme-law')
  })
})

describe('operator fly.toml: one image for every seat (fleet release, 2026-10-19)', () => {
  const toml = render('acme-law')

  it('gives the supervisor its stop allowance: SIGTERM and 300 s', () => {
    // Fly's default (SIGINT, 5 s) killed every running task on every deploy.
    expect(toml.kill_signal).toBe('SIGTERM')
    expect(toml.kill_timeout).toBe(300)
  })

  it('passes no per-seat build args (the slug and the Hermes pin never reach the image)', () => {
    // [build] stays only for the --build fallback.
    expect(toml.build).toBeDefined()
    expect(toml.build?.args).toBeUndefined()
    expect(Object.keys(toml.env).filter((k) => /^HERMES_(REF|UPSTREAM_)/.test(k))).toEqual([])
  })

  it('the A&P seat authors the runner-capable size (ADR 0087)', () => {
    const ap = parseYaml(
      readFileSync(resolve(__dirname, '../operator/customers/ashton-price/customer.yaml'), 'utf8')
    ) as { machine: { size: string; memory_mb: number } }
    expect(ap.machine).toMatchObject({ size: 'shared-cpu-4x', memory_mb: 8192 })
  })
})
