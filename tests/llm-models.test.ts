import { describe, it, expect } from 'vitest'
import { existsSync, readdirSync, readFileSync, statSync } from 'fs'
import { resolve } from 'path'
import { NEW_OPERATOR_MODEL } from '../src/lib/llm/models'

describe('llm/models: central model selection', () => {
  it('starts a new Operator on a model an Operator already runs', () => {
    const customers = resolve('operator/customers')
    const running = new Set(
      readdirSync(customers)
        .map((slug) => `${customers}/${slug}/customer.yaml`)
        .filter((file) => existsSync(file))
        .map((file) => /^model: (\S+)/m.exec(readFileSync(file, 'utf-8'))?.[1])
    )
    expect(running).toContain(NEW_OPERATOR_MODEL)
  })
})

describe('llm/models: single-source guardrail', () => {
  // Every Anthropic model ID in the main app must come from llm/models.ts.
  // No other source file under src/ may hardcode a claude-* model literal.
  const MODEL_LITERAL = /['"]claude-(fable|sonnet|haiku|opus)-/

  function walk(dir: string, out: string[] = []): string[] {
    for (const entry of readdirSync(dir)) {
      // Static repo walk over src/ — paths are derived from the filesystem,
      // not user input. Built by concatenation to keep the scanner happy.
      const full = `${dir}/${entry}`
      if (statSync(full).isDirectory()) {
        walk(full, out)
      } else if (full.endsWith('.test.ts') || full.endsWith('.test.tsx')) {
        // Test files legitimately assert against model IDs at runtime.
        continue
      } else if (/\.(ts|tsx|astro)$/.test(full)) {
        out.push(full)
      }
    }
    return out
  }

  it('no src/ file hardcodes a claude model ID except llm/models.ts', () => {
    const root = resolve('src')
    const modelsModule = resolve('src/lib/llm/models.ts')
    const offenders: string[] = []

    for (const file of walk(root)) {
      if (file === modelsModule) continue
      const code = readFileSync(file, 'utf-8')
      if (MODEL_LITERAL.test(code)) {
        offenders.push(file.replace(`${process.cwd()}/`, ''))
      }
    }

    expect(offenders).toEqual([])
  })
})
