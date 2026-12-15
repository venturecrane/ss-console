/**
 * File paths a current document names that are not in the tree.
 *
 * Agents search docs/ before they build, so a document that points at a deleted
 * file sends the next build from the wrong picture. On 2026-12-15 the current
 * documents held over a hundred such paths.
 *
 * A path counts when it is in backticks and starts at a known root. It may be
 * written from the repo root, from docs/ or docs/runbooks/, from the overlay, or
 * from src/pages/admin/ (the admin console page). To name a file that is gone on
 * purpose, say so on the same line: removed, deleted, retired, never built.
 */
const ROOTS = 'operator|src|docs|scripts|workers|migrations|tests|\\.github|\\.claude'
const EXT = 'py|tsx?|mjs|sh|md|ya?ml|json|astro|toml|sql'
const BASES = ['', 'docs/', 'docs/runbooks/', 'operator/hermes-smd-overlay/', 'src/pages/admin/']
const SAYS_GONE = /\b(removed|deleted|retired|never built)\b/i

/** Documents that are history: they describe the tree as it was. */
const HISTORY = /^docs\/runbooks\/operator\/incidents\//
const CURRENT =
  /^(docs\/(handbook|specs|runbooks|style|security|doctrine|product)\/.*|\.claude\/rules\/.*|CLAUDE|operator\/CLAUDE)\.md$/

export function isCurrentDoc(path: string): boolean {
  return CURRENT.test(path) && !HISTORY.test(path)
}

export function deadPaths(text: string, tracked: ReadonlySet<string>): string[] {
  // An archived document left in place says so at its top and is history too.
  if (/^> \*\*Archived /m.test(text.slice(0, 1500))) return []
  const path = new RegExp(`\`((?:${ROOTS})/[\\w./@\\[\\]-]+\\.(?:${EXT}))(?::[\\d,-]+)?\``, 'g')
  return text
    .split('\n')
    .flatMap((line, i) =>
      SAYS_GONE.test(line)
        ? []
        : [...line.matchAll(path)]
            .filter(([, p]) => !BASES.some((b) => tracked.has(b + p)))
            .map(([, p]) => `${i + 1}: ${p}`)
    )
}
