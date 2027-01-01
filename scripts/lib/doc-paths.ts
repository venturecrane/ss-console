/**
 * File paths a current document names that are not in the tree, and the same for
 * the lists that checks and builds read (the path rail, below).
 *
 * Agents search docs/ before they build, so a document that points at a deleted
 * file sends the next build from the wrong picture. On 2026-12-15 the current
 * documents held over a hundred such paths.
 *
 * A path counts when it is in backticks and starts at a known root. It may be
 * written from the repo root, from docs/ or docs/runbooks/, from the overlay, or
 * from src/pages/admin/ (the admin portal page). To name a file that is gone on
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

/** An archived document left in place says so at its top and is history too. */
export function isArchived(text: string): boolean {
  return /^> \*\*Archived /m.test(text.slice(0, 1500))
}

export function deadPaths(text: string, tracked: ReadonlySet<string>): string[] {
  if (isArchived(text)) return []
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

/**
 * THE PATH RAIL. Lists, baselines, rules, configs and root tests name operator/
 * and src/ paths, and most fail silently when one moves: a path filter stops
 * firing, a size limit stops applying, `existsSync(old)` is false forever. So
 * every path they name exists, as a file, a folder, a glob that matches
 * something, or an import without its extension. scripts/move-paths.ts rewrites
 * the same files when a folder moves.
 *
 * To name a path that is gone on purpose, say so on its line: "past", "made up",
 * or one of the words above. In a .github path list, a comment starting
 * `# past` covers the lines under it, up to the next blank line.
 */
const RAILED = [
  /^\.github\/(?!ISSUE_TEMPLATE\/)/,
  /^operator\/contracts\/[^/]+$/,
  /^scripts\/sprawl\//,
  /(^|\/)(CLAUDE\.md|Dockerfile|\.dockerignore)$/,
  /^\.claude\/rules\//,
  /^(\.gitignore|\.gitattributes|\.prettierignore|knip\.jsonc|tsconfig\.json|[\w.]+\.config\.\w+)$/,
  /^tests\/(?!fixtures\/).*\.(ts|mjs|js)$/,
]
/** Railed by folder but not checked. move-paths still renames in them. */
const NOT_CHECKED = new Set([
  'scripts/sprawl/snapshot.json', // a dated measurement of the tree as it was
  'tests/docs-paths.test.ts', // the dead paths these two name are their test cases
  'tests/move-paths.test.ts',
])
/** Baselines whose keys are written from operator/, not from the repo root. */
const FROM_OPERATOR = /^operator\/contracts\/operator-(function-size|pyright-baseline)\.json$/
const OPERATOR_KEY = /^\s*"([\w.-]+\/[\w./-]+\.\w+)(?:::[^"]*)?":/

const SAYS_PAST = /\b(past|made[ -]up)\b/i
export const PAST_COMMENT = /^#\s*past\b/i
/** A test's stand-in name: `src/a.ts`, `operator/x/`, `operator/customers/example-firm/`. */
const STAND_IN = /\/([a-z]|test_[a-z]|(example|acme)[\w-]*)(\.\w+)?(\/|$)/
const IGNORE_FILE = /(^|\/)\.(git|docker|prettier)ignore$/

/** Where a repo path can start: not inside a longer path or a site route, but after ./ ../ or ${VAR}/. */
export const PATH_START = '(?<![\\w.@-])(?<!(?<![.}])/)'
const NAMED = new RegExp(`${PATH_START}(?:operator|src)/[\\w./@*\\[\\]-]*`, 'g')

export interface Tree {
  files: ReadonlySet<string>
  folders: ReadonlySet<string>
}

export function treeOf(tracked: Iterable<string>): Tree {
  const files = new Set([...tracked].filter(Boolean))
  const folders = new Set<string>()
  for (const f of files)
    for (let i = f.indexOf('/'); i > 0; i = f.indexOf('/', i + 1)) folders.add(f.slice(0, i))
  return { files, folders }
}

export function isRailed(file: string): boolean {
  return RAILED.some((r) => r.test(file))
}

export function isFromOperator(file: string): boolean {
  return FROM_OPERATOR.test(file)
}

function exists(path: string, { files, folders }: Tree): boolean {
  const spellings = [path, path.replace(/(?<!\/)\[\w+\]$/, '')] // pip extras: overlay[dev]
  for (const p of spellings) {
    if (files.has(p) || folders.has(p)) return true
    const bare = p.replace(/\.js$/, '')
    if (['.ts', '.tsx', '.astro', '.mjs', '.js', '/index.ts'].some((e) => files.has(bare + e)))
      return true
    if (!p.includes('*')) continue
    const glob = new RegExp(
      `^${p.replace(/[.[\]]/g, '\\$&').replace(/\*+\/?/g, (m) => (m === '*' ? '.*' : '(.*)?'))}$`
    )
    for (const f of [...files, ...folders]) if (glob.test(f)) return true
  }
  return false
}

/** `line: path` for every operator/ or src/ path this railed file names that is not in the tree. */
export function deadNamedPaths(file: string, text: string, tree: Tree): string[] {
  if (NOT_CHECKED.has(file)) return []
  const isTest = file.startsWith('tests/')
  const dead: string[] = []
  let past = false
  for (const [i, line] of text.split('\n').entries()) {
    past = line.trim() !== '' && (past || PAST_COMMENT.test(line))
    if (past || SAYS_GONE.test(line) || SAYS_PAST.test(line)) continue
    const named = [...line.matchAll(NAMED)].map((m) => {
      // A name finished at run time (`entrypoint-${kind}.sh`, `{a,b}`): its folder must exist.
      // An ignore file names what is not in the tree, so the same there.
      const unfinished = /[${<%]/.test(line[m.index + m[0].length] ?? '')
      if (unfinished) return m[0].replace(/[^/]*$/, '')
      return IGNORE_FILE.test(file) ? m[0].replace(/(?<=\/)[^/]+\/?$/, '') : m[0]
    })
    const key = isFromOperator(file) ? OPERATOR_KEY.exec(line) : null
    if (key) named.push(`operator/${key[1]}`)
    for (const p of named.map((n) => n.replace(n.includes('[') ? /[/.]+$/ : /[/.\]]+$/, '')))
      if (!exists(p, tree) && !(isTest && STAND_IN.test(p))) dead.push(`${i + 1}: ${p}`)
  }
  return dead
}
