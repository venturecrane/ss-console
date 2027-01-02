import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { resolve } from 'path'

/**
 * The assessment rows are read with parameterized, org-scoped SQL. The data
 * layer's behaviour runs on D1 in tests/assessments-behaviour.test.ts.
 */

describe('assessments: data access layer', () => {
  const source = () => readFileSync(resolve('src/lib/db/assessments.ts'), 'utf-8')

  it('uses parameterized queries (no string interpolation in SQL)', () => {
    const code = source()
    expect(code).toContain('.bind(')
    // Should not use template literals in SQL strings
    expect(code).not.toMatch(/prepare\(`[^`]*\$\{/)
  })

  it('scopes all queries to org_id', () => {
    const code = source()
    expect(code).toContain("'org_id = ?'")
    expect(code).toContain('org_id = ?')
  })
})
