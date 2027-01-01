/**
 * Fix everything that names a folder or file under operator/ or src/ that moved.
 *
 *   npx tsx scripts/move-paths.ts moves.yaml            # print the edits
 *   npx tsx scripts/move-paths.ts moves.yaml --write    # make them
 *   npx tsx scripts/move-paths.ts --check               # every dead path, the ones already known included
 *
 * moves.yaml maps old to new, one per line: `operator/references: operator/contracts/references`.
 * Run it before or after your `git mv`; it moves no files. It rewrites the files
 * the path rail reads (scripts/lib/doc-paths.ts) and the current documents:
 * baseline keys are renamed and their numbers carried over, and a .github path
 * list gains the new path and keeps the old under `# past`, because the
 * base-commit walk reads history with those lists. Then it prints what it does
 * not rewrite, which is yours to fix: other files naming an old path, and lists
 * written from inside operator/.
 */
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from 'yaml'
import {
  deadNamedPaths,
  deadPaths,
  isArchived,
  isCurrentDoc,
  isFromOperator,
  isRailed,
  PAST_COMMENT,
  PATH_START,
  treeOf,
  type Tree,
} from './lib/doc-paths'

export type Moves = Readonly<Record<string, string>>

const PATH_LIST = /^\.github\/[\w-]+-paths\.txt$/
const PAST_HEADER =
  '# past: moved folders, kept so the base-commit walk still matches the history it reads.'
/** Lists that name paths from inside operator/ (or the overlay), where a bare `bin/` is too common to rewrite. */
const WRITTEN_FROM_OPERATOR =
  /^(operator\/(pytest\.ini|ruff\.toml|pyproject\.toml|contracts\/overlay-pairs\.json)|\.github\/workflows\/operator-substrate\.yml)$/

/** Records of past states: they keep the paths of their day, and are not listed. */
const HISTORY = /^(docs\/(archive|reviews)|\.stitch|tests\/fixtures)\/|^\.gitleaksignore$/
/** Generated from docs/adr/, whose records keep the paths of their day (npm run handbook:adr-index). */
const GENERATED_DOC = 'docs/handbook/adr-index.md'

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const longestFirst = (moves: Moves) => Object.keys(moves).sort((a, b) => b.length - a.length)
const PATH_END = '(?![\\w-]|\\.\\w)'

/** Every spelling of a moved path in one pass, so a path moved onto another's old name is not moved twice. */
export function renameIn(text: string, moves: Moves): string {
  const olds = longestFirst(moves)
  const whole = new RegExp(`${PATH_START}(${olds.map(escape).join('|')})${PATH_END}`, 'g')
  const out = text.replace(whole, (_, old: string) => moves[old])
  // `import '../src/lib/x'` names src/lib/x.ts.
  const modules = new Map(
    olds.filter((o) => /\.(tsx?|mjs)$/.test(o)).map((o) => [o.replace(/\.\w+$/, ''), moves[o]])
  )
  const bare = new RegExp(
    `(?<=\\.\\/)(${[...modules.keys()].map(escape).join('|')})(?=(\\.js)?['"])`,
    'g'
  )
  const imported = modules.size
    ? out.replace(bare, (_, old: string) => modules.get(old)!.replace(/\.\w+$/, ''))
    : out
  // `join(ROOT, 'operator', 'bin')` names operator/bin.
  return imported.replace(
    /(['"])(operator|src)\1(?:,\s*(['"])[\w.@-]+\3)+/g,
    (args, quote: string) => {
      const parts = args.split(/,\s*/).map((a) => a.slice(1, -1))
      const old = olds.find((o) => `${parts.join('/')}/`.startsWith(`${o}/`))
      if (!old) return args
      const now = [...moves[old].split('/'), ...parts.slice(old.split('/').length)]
      return now.map((p) => quote + p + quote).join(', ')
    }
  )
}

/** The path lists' own glob shapes (operator/bin/substrate-paths-changed.py `matches`). */
function covers(pattern: string, path: string): boolean {
  if (pattern.endsWith('/**')) return `${path}/`.startsWith(pattern.slice(0, -2))
  return new RegExp(`^${pattern.split('*').map(escape).join('[^/]*')}$`).test(path)
}

/** What a wider pattern (`operator/bin/**`) no longer covers once a move has taken it elsewhere. */
function movedOutOf(pattern: string, moves: Moves, isFolder: (p: string) => boolean): string[] {
  return Object.entries(moves)
    .filter(([old, to]) => covers(pattern, old) && !covers(pattern, to))
    .map(([old, to]) => (isFolder(old) ? `${to}/**` : to))
}

/** A .github path list: the new path in the old one's place, the old one under `# past`. */
export function renameInPathList(text: string, moves: Moves, isFolder: (p: string) => boolean) {
  const out: string[] = []
  const past: string[] = []
  let inPast = false
  for (const line of text.trimEnd().split('\n')) {
    inPast = line.trim() !== '' && (inPast || PAST_COMMENT.test(line))
    const now = inPast ? line : renameIn(line, moves)
    out.push(now)
    if (inPast || line.trim() === '' || line.startsWith('#')) continue
    if (now !== line) past.push(line)
    else out.push(...movedOutOf(line, moves, isFolder))
  }
  const once = out.filter((l, i) => l === '' || l.startsWith('#') || out.indexOf(l) === i)
  const header = once.indexOf(PAST_HEADER)
  if (past.length > 0 && header >= 0) once.splice(header + 1, 0, ...past)
  else if (past.length > 0) once.push('', PAST_HEADER, ...past)
  return once.join('\n') + '\n'
}

const KEY = /^\s*("(?:[^"\\]|\\.)*"):/gm
const keyCounts = (text: string) => {
  const n = new Map<string, number>()
  for (const [, k] of text.matchAll(KEY)) n.set(k, (n.get(k) ?? 0) + 1)
  return n
}

export function rewrite(
  file: string,
  text: string,
  moves: Moves,
  isFolder: (p: string) => boolean
): string {
  if (PATH_LIST.test(file)) return renameInPathList(text, moves, isFolder)
  let out = renameIn(text, moves)
  if (isFromOperator(file))
    out = out.replace(/^(\s*")([^"]+)(?=":)/gm, (all, open: string, key: string) => {
      const now = renameIn(`operator/${key}`, moves)
      if (now === `operator/${key}`) return all
      if (!now.startsWith('operator/')) throw new Error(`${file}: ${key} leaves operator/`)
      return open + now.slice('operator/'.length)
    })
  if (file.endsWith('.json') && out !== text) {
    // Two limits under one name would let the looser one win.
    const before = keyCounts(text)
    for (const [k, n] of keyCounts(out))
      if (n > (before.get(k) ?? 0) && before.has(k))
        throw new Error(`${file}: ${k} is already there; merge the two by hand`)
  }
  return out
}

/** Places that name an old path and are not rewritten, as `file:line: text`. */
function leftBehind(file: string, text: string, moves: Moves): string[] {
  const olds = longestFirst(moves)
  const joined = olds.map((o) => o.split('/').map(escape).join(`(?:/|['"]\\s*[,/]\\s*['"])`))
  const inside = olds.filter((o) => o.startsWith('operator/')).map((o) => escape(o.slice(9)))
  const named = new RegExp(`${PATH_START}(${joined.join('|')})${PATH_END}`)
  const fromOperator =
    WRITTEN_FROM_OPERATOR.test(file) && inside.length > 0
      ? new RegExp(`(?<![\\w/.-])(${inside.join('|')})${PATH_END}`)
      : null
  return text
    .split('\n')
    .flatMap((line, i) =>
      named.test(line) || fromOperator?.test(line)
        ? [`${file}:${i + 1}: ${line.trim().slice(0, 140)}`]
        : []
    )
}

function printEdit(file: string, before: string, after: string): void {
  const [a, b] = [before.split('\n'), after.split('\n')]
  if (a.length === b.length)
    a.forEach(
      (l, i) => l !== b[i] && console.log(`${file}:${i + 1}\n  - ${l.trim()}\n  + ${b[i].trim()}`)
    )
  else {
    // A path list grew: what left the live lines and what the file gained.
    const extra = (xs: string[], than: string[]) => xs.filter((x) => !than.includes(x))
    const past = b.slice(b.indexOf(PAST_HEADER) + 1 || b.length).filter(Boolean)
    console.log(file)
    for (const l of past.filter((p) => a.includes(p))) console.log(`  > ${l}   (now under # past)`)
    for (const l of extra(b, a)) if (l) console.log(`  + ${l}`)
  }
}

function readMoves(path: string, tree: Tree): Moves {
  const raw: unknown = parse(readFileSync(path, 'utf8'))
  if (typeof raw !== 'object' || raw === null) throw new Error(`${path} holds no old: new map`)
  const moves: Record<string, string> = {}
  for (const [k, v] of Object.entries(raw)) {
    const [old, to] = [k, String(v)].map((p) => p.replace(/\/+$/, ''))
    if (!/^(operator|src)\/./.test(old)) throw new Error(`${old}: only operator/ and src/ paths`)
    if (![old, to].some((p) => tree.files.has(p) || tree.folders.has(p)))
      throw new Error(`${old}: neither it nor ${to} is in the tree`)
    moves[old] = to
  }
  return moves
}

function printDead(tree: Tree): void {
  for (const file of tree.files) {
    const hits = isRailed(file) ? deadNamedPaths(file, readFileSync(file, 'utf8'), tree) : []
    if (isCurrentDoc(file)) hits.push(...deadPaths(readFileSync(file, 'utf8'), tree.files))
    for (const hit of new Set(hits)) console.log(`${file}:${hit}`)
  }
}

function readText(file: string): string | null {
  try {
    return readFileSync(file, 'utf8')
  } catch {
    return null // moved, and the move not yet added to git
  }
}

/** Print every edit, then what is left to fix by hand; returns the new text of each changed file. */
function planEdits(tree: Tree, moves: Moves): Map<string, string> {
  const isFolder = (p: string) => tree.folders.has(p) || tree.folders.has(moves[p])
  const edits = new Map<string, string>()
  const left: string[] = []
  for (const file of tree.files) {
    const text = readText(file)
    if (text === null) continue
    const currentDoc = isCurrentDoc(file) && !isArchived(text) && file !== GENERATED_DOC
    const now = isRailed(file) || currentDoc ? rewrite(file, text, moves, isFolder) : text
    if (now !== text) {
      edits.set(file, now)
      printEdit(file, text, now)
    }
    if (!PATH_LIST.test(file) && !HISTORY.test(file)) left.push(...leftBehind(file, now, moves))
  }
  console.log(`\nNOT REWRITTEN, fix by hand (${left.length} lines):\n${left.join('\n')}`)
  return edits
}

function main(argv: string[]): void {
  const mapFile = argv.find((a) => !a.startsWith('--')) ?? ''
  const check = argv.includes('--check')
  if (!mapFile && !check)
    throw new Error('usage: npx tsx scripts/move-paths.ts moves.yaml [--write] | --check')
  const git = (...args: string[]) =>
    execFileSync('git', args, { encoding: 'utf8', maxBuffer: 64 << 20 })
  const mapPath = resolve(mapFile)
  process.chdir(git('rev-parse', '--show-toplevel').trim())
  const tree = treeOf(git('ls-files', '-z').split('\0'))
  if (check) return printDead(tree)

  const edits = planEdits(tree, readMoves(mapPath, tree))
  const write = argv.includes('--write')
  console.log(`\n${edits.size} files ${write ? 'rewritten' : 'would change (--write to do it)'}`)
  if (!write || edits.size === 0) return
  for (const [file, text] of edits) writeFileSync(file, text)
  execFileSync('npx', ['prettier', '--write', '--ignore-unknown', ...edits.keys()], {
    stdio: ['ignore', 'ignore', 'inherit'],
  })
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url))
  main(process.argv.slice(2))
