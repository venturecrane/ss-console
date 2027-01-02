/**
 * R2 key collision resistance (ss#2315, #2280 hardening item 11).
 *
 * An upload path used a client-supplied filename as the whole key leaf,
 * sanitized with `replace(/[^a-zA-Z0-9._-]/g, '_')`. That expression is
 * many-to-one — `notes v1.txt`, `notes+v1.txt` and `notes(v1).txt` all become
 * `notes_v1.txt` — so two distinct uploads wrote the same key and the second
 * destroyed the first.
 *
 * Engagement deliverables are prefix-listed, not
 * pointer-indexed, and the list renders on the CLIENT portal. Losing one is
 * losing a document a client could see.
 *
 * The fix must not change what anyone reads. Two invariants are pinned here
 * alongside the collision itself: the key stays under the same prefix (so
 * prefix listing and the portal's path-traversal check are unaffected), and
 * the last path segment is still the sanitized filename (so every display
 * site's `key.split('/').pop()` keeps showing the name the client gave).
 */

import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { resolve } from 'path'
import { getEngagementDocumentKey, listDocuments } from '../src/lib/storage/r2'

// ---------------------------------------------------------------------------
// Minimal in-memory R2
// ---------------------------------------------------------------------------

interface StoredObject {
  key: string
  body: ArrayBuffer
}

function makeBucket(): { bucket: R2Bucket; store: Map<string, StoredObject> } {
  const store = new Map<string, StoredObject>()
  const bucket = {
    list({ prefix }: { prefix: string }) {
      return Promise.resolve({
        objects: [...store.values()]
          .filter((o) => o.key.startsWith(prefix))
          .map((o) => ({ key: o.key, size: o.body.byteLength, uploaded: new Date(0) })),
      })
    },
  } as unknown as R2Bucket
  return { bucket, store }
}

const ORG = 'org-r2'

// ---------------------------------------------------------------------------
// Engagement deliverables — prefix-listed, client-visible
// ---------------------------------------------------------------------------

describe('getEngagementDocumentKey', () => {
  const ENGAGEMENT = 'eng-r2'

  it('gives colliding filenames distinct keys while both stay listable', async () => {
    const { bucket, store } = makeBucket()

    const keyA = await getEngagementDocumentKey(ORG, ENGAGEMENT, 'Scope (final).pdf')
    const keyB = await getEngagementDocumentKey(ORG, ENGAGEMENT, 'Scope [final].pdf')
    expect(keyA).not.toBe(keyB)

    store.set(keyA, { key: keyA, body: new ArrayBuffer(1) })
    store.set(keyB, { key: keyB, body: new ArrayBuffer(2) })

    const listed = await listDocuments(bucket, `${ORG}/engagements/${ENGAGEMENT}/docs/`)
    expect(listed.map((o) => o.key).sort()).toEqual([keyA, keyB].sort())
  })

  it('keeps the last segment as the sanitized name every display site renders', async () => {
    const key = await getEngagementDocumentKey(ORG, ENGAGEMENT, 'Q3 Report.pdf')
    expect(key.startsWith(`${ORG}/engagements/${ENGAGEMENT}/docs/`)).toBe(true)
    expect(key.split('/').pop()).toBe('Q3_Report.pdf')
  })

  it('is stable for the same original filename', async () => {
    const first = await getEngagementDocumentKey(ORG, ENGAGEMENT, 'Q3 Report.pdf')
    const second = await getEngagementDocumentKey(ORG, ENGAGEMENT, 'Q3 Report.pdf')
    expect(first).toBe(second)
  })
})

describe('deliverables upload route', () => {
  it('builds its key through the shared helper rather than its own sanitizer', () => {
    const source = readFileSync(
      resolve('src/pages/api/admin/engagements/[id]/deliverables.ts'),
      'utf-8'
    )
    expect(source).toContain('getEngagementDocumentKey')
    expect(source).not.toContain("replace(/[^a-zA-Z0-9._-]/g, '_')")
  })
})
