/**
 * The "built N times" census: one idea that should live in one place, counted
 * by how many places it lives in today (2026-11-10 architecture review, wave 0
 * item 0.9, the "What done means, in numbers" table).
 *
 * Each concept below has ONE stated detection rule, a target, and a function
 * that returns its instances (files, or one representative file per distinct
 * copy). tests/sprawl-concepts.test.ts holds a known answer for every detector
 * in both directions; tests/sprawl-ratchet.test.ts fails when a count rises
 * past scripts/sprawl/concept-baseline.json, and when one falls without the
 * baseline being lowered (`npx tsx scripts/sprawl-audit.ts --write-concept-baseline`).
 *
 * Only ideas a pattern can find reliably are here. The wave 2 task rows
 * (per-kind host loops, verdict readers, ledger classes, firm-settings loaders,
 * paid-session setups, model-id literals, Word-to-text) are counted by a
 * structural mark each one carries (a method name, a class shape, a literal
 * form), locked at their 2026-11-12 counts. Task-run engines, page readers and
 * paid page stores still need a reader of the code and are left out.
 */

import {
  INSTRUMENT_PATH,
  type RatchetResult,
  type SourceFile,
  countRatchet,
  isTestPath,
} from './analyze'
import { KIND_SKILL } from '../../src/lib/operator/work-kinds.generated'
import { parsesCustomerYaml } from './customer-yaml-reads'

/** End-to-end test harnesses (operator/hermes-smd-overlay/tests_e2e/), which isTestPath does not
 * cover. Scoped to the customer-yaml census, the only one that finds a file there, so no other
 * count moves. */
const E2E_HARNESS = /(^|\/)tests_e2e\//

export const CONCEPT_BASELINE = 'scripts/sprawl/concept-baseline.json'

export type Concept = {
  id: string
  rule: string
  target: string
  instances: (files: SourceFile[]) => string[]
}

/** This file states the vocabulary it searches for; it is the instrument, not an instance. */
const SELF = 'scripts/sprawl/concepts.ts'

const COMMENT_LINE = /^\s*(#|\/\/|\/\*|\*)/
const PROGRAM = /\.(ts|tsx|mjs|cjs|js|astro|py|sh|bash)$|^(operator\/bin|\.claude\/bin)\/[^/.]+$/

function codeLines(text: string): string[] {
  return text.split('\n').filter((line) => !COMMENT_LINE.test(line))
}

/** Non-test program files (no docs, no config data), the instrument itself left out. */
function programs(files: SourceFile[]): SourceFile[] {
  return files.filter(
    (f) =>
      f.path !== SELF &&
      !INSTRUMENT_PATH.test(f.path) &&
      !isTestPath(f.path) &&
      PROGRAM.test(f.path)
  )
}

function matching(files: SourceFile[], test: (code: string[]) => boolean): string[] {
  return files
    .filter((f) => test(codeLines(f.text)))
    .map((f) => f.path)
    .sort()
}

/** The kinds of work and the skill that authors each, from the one declaration
 * (operator/contracts/work-kinds.yaml, projected into the console by
 * operator/bin/gen-work-kinds.py), so a kind added there is counted here with no edit. */
const KIND_SKILLS: Record<string, string> = { ...KIND_SKILL }
const KINDS = Object.keys(KIND_SKILLS)

const KIND_SET = new Set(KINDS)

/** The kind names written as whole words on a line (a word is a run of letters, digits, _ and -). */
function kindWords(line: string): Set<string> {
  return new Set(line.split(/[^\w-]+/).filter((w) => KIND_SET.has(w)))
}

/** Distinct kinds of work written as a quoted string, an object key, or a shell case arm. */
function kindTokens(code: string[]): Set<string> {
  const out = new Set<string>()
  for (const line of code) {
    for (const m of line.matchAll(/['"`]([\w-]+)['"`]|([\w-]+)\s*[:)]/g)) {
      const word = m[1] ?? m[2]
      if (KIND_SET.has(word)) out.add(word)
    }
  }
  return out
}

/** A Python docstring opens here: a triple-quoted string first on its line, as the first
 * statement of the module (no code line before it) or of a def or class (the code line before
 * it is the header, or the `):` / `) -> T:` that closes a wrapped signature). */
const DOCSTRING_OPEN = /^\s*[rRuUbB]{0,2}("""|''')/
const DEF_HEADER = /^\s*((async\s+)?def|class)\b.*:\s*$|^\s*\)\s*(->.*)?:\s*$/

/**
 * A Python file's text with its docstrings blanked (line count kept). A docstring is prose
 * the interpreter never runs as a list, so kinds it names in a sentence are not a restated
 * list. Only docstrings go: a triple-quoted string bound to a name, passed to a call or
 * held in a table is still code and still counted.
 */
function withoutDocstrings(text: string): string {
  const lines = text.split('\n')
  let previous: string | undefined
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const open = DOCSTRING_OPEN.exec(line)
    if (open && (previous === undefined || DEF_HEADER.test(previous))) {
      const quote = open[1]
      const rest = line.slice(open[0].length)
      let end = i
      if (!rest.includes(quote)) {
        while (end + 1 < lines.length && !lines[end + 1].includes(quote)) end++
        end = Math.min(end + 1, lines.length - 1)
      }
      for (let j = i; j <= end; j++) lines[j] = ''
      previous = 'docstring'
      i = end
      continue
    }
    if (line.trim() !== '' && !COMMENT_LINE.test(line)) previous = line
  }
  return lines.join('\n')
}

/** Program files for the kind-of-work rules: Python docstrings blanked, everything else as read. */
function kindSources(files: SourceFile[]): SourceFile[] {
  return programs(files).map((f) =>
    f.path.endsWith('.py') ? { ...f, text: withoutDocstrings(f.text) } : f
  )
}

function listsKinds(code: string[]): boolean {
  if (kindTokens(code).size >= 4) return true
  return code.some((line) => kindWords(line).size >= 4)
}

function kindSkillPairs(code: string[]): number {
  const pairs = new Set<string>()
  for (const line of code) {
    for (const kind of kindWords(line)) if (line.includes(KIND_SKILLS[kind])) pairs.add(kind)
  }
  return pairs.size
}

/** A function (declaration or arrow) whose name starts format/fmt and names money. A value such as
 * `const formattedAmount = \`$...\`` is a formatted string, not a formatter, and does not count. */
const MONEY_FORMATTER =
  /(?:function\s+(?:format|fmt)\w*(?:Currency|Money|Dollar|Cent|Amount|Price)\w*\s*\(|(?:const|let)\s+(?:format|fmt)\w*(?:Currency|Money|Dollar|Cent|Amount|Price)\w*\s*=\s*(?:\([^)]*\)|\w+)\s*(?::[^=]+)?=>)/

function definesMoneyFormatter(code: string[]): boolean {
  return code.some((line) => MONEY_FORMATTER.test(line))
}

const ISSUE_CALL = /\bgh issue \w+|\bissues\.(create|update|createComment|listForRepo)\b/g

function rollsAnIssue(code: string[]): boolean {
  return (code.join('\n').match(ISSUE_CALL) ?? []).length >= 4
}

/** Surplus byte-identical copies: per group of same-named identical files, every file past the first. */
function surplusCopies(files: SourceFile[]): string[] {
  const groups = new Map<string, string[]>()
  for (const f of files) {
    const key = `${f.path.split('/').pop()}\u0000${f.text}`
    groups.set(key, [...(groups.get(key) ?? []), f.path])
  }
  return [...groups.values()].flatMap((paths) => [...paths].sort().slice(1)).sort()
}

const WRITING_RULES = '## Delivery channels + refusal fallback (law seat rule)'

/** One representative SKILL.md per distinct body of the law-seat writing-rules section. */
function distinctWritingRuleBodies(files: SourceFile[]): string[] {
  const first = new Map<string, string>()
  for (const f of [...files].sort((a, b) => a.path.localeCompare(b.path))) {
    if (!f.path.endsWith('/SKILL.md')) continue
    const at = f.text.indexOf(WRITING_RULES)
    if (at < 0) continue
    const rest = f.text.slice(at + WRITING_RULES.length)
    const end = rest.search(/^## /m)
    const body = (end < 0 ? rest : rest.slice(0, end)).trim()
    if (!first.has(body)) first.set(body, f.path)
  }
  return [...first.values()].sort()
}

const RUNNER = 'operator/runners/tasks/tasks/'

/** The task runner's folders that moved to the Document Deliverables System and still run on a seat
 * (operator/runners/tasks/seat_shipped.py): a count under RUNNER is a count here too. */
const MOVED_FROM_RUNNER = [
  'operator/document_deliverables/matter_file/paid/',
  'operator/document_deliverables/matter_file/papers/',
  'operator/document_deliverables/matter_file/stages/',
  'operator/document_deliverables/seat/wire/',
]

/** Non-test Python files whose path starts with one of `roots`. */
function python(files: SourceFile[], ...roots: string[]): SourceFile[] {
  const under = roots.flatMap((r) => (r === RUNNER ? [r, ...MOVED_FROM_RUNNER] : [r]))
  return programs(files).filter(
    (f) => f.path.endsWith('.py') && under.some((r) => f.path.startsWith(r))
  )
}

const BROKER = 'operator/workspace_broker/'

/** A method `run_task` or `tick` defined on a class (indented `def name(self`). */
const HOST_LOOP = /^\s+def (run_task|tick)\(self\b/

/** A function that reads a task's verdict: read_verdict, read_verdicts, finished_verdict,
 * or a bare `read(` in a file that names verdict.json. */
const VERDICT_READER = /^\s*def (read_verdicts?|finished_verdict)\(/

function readsVerdicts(code: string[]): boolean {
  if (code.some((l) => VERDICT_READER.test(l))) return true
  return code.some((l) => /^def read\(/.test(l)) && code.some((l) => l.includes('verdict.json'))
}

/** A task ledger: a method recording a task's transition, `def record(self, task_id`. */
const LEDGER_RECORD = /^\s+def record\(self, task_id\b/

/** A kind's firm-settings loader: it declares its own `*ConfigError` and a `def load(`. */
function loadsFirmSettings(code: string[]): boolean {
  return (
    code.some((l) => /^class \w*ConfigError\(/.test(l)) && code.some((l) => /^def load\(/.test(l))
  )
}

/** A paid session set up in place: the model doorway and the spend limits both constructed. */
function setsUpPaidSession(code: string[]): boolean {
  return code.some((l) => /\bDoorway\(/.test(l)) && code.some((l) => /\bLimits\(/.test(l))
}

/** A Claude model id written as a string literal (claude-opus-..., claude-sonnet-..., claude-haiku-...). */
const MODEL_ID = /['"]claude-(opus|sonnet|haiku|fable)-[\w.-]+['"]/

/** Word to text: a function of its own that turns a .docx into text (`docx_text`, `_docx_text`,
 * `word_text`). A file that builds or edits a .docx is not one. */
const WORD_TO_TEXT = /^\s*def _?\w*(docx|word)_text\w*\(/

function readsWordText(code: string[]): boolean {
  return code.some((l) => WORD_TO_TEXT.test(l))
}

/** The full-filename rule written in place: a vendor row's name and its extension joined unless the
 * name already ends with it (`name.lower().endswith(ext...)`). */
const FILENAME_RULE = /\.lower\(\)\.endswith\(\s*ext\b/

/** A seat file write (`.add_file(` or `.add_file_version(`) and the send record's own flags. */
const SEAT_FILE_WRITE = /\.add_file(_version)?\(/
const SEND_FLAG = /["'](pending|sent)["']|\b(pending|sent)=/

function keepsItsOwnSendRecord(code: string[]): boolean {
  return code.some((l) => SEAT_FILE_WRITE.test(l)) && code.some((l) => SEND_FLAG.test(l))
}

// ---- wave 5: how a firm's file is read, downloaded and named ------------------------------
const CONNECTOR = 'operator/connectors/'

/** A PDF library imported (pymupdf, fitz or pypdf; at the top or inside a function). */
const PDF_LIB_IMPORT = /^\s*(import (pymupdf|fitz|pypdf)\b|from (pymupdf|fitz|pypdf)[ .])/
/** A text layer read: `.get_text(` or `.extract_text(` (not `extract_text_ex(`). */
const TEXT_LAYER_READ = /\.(get_text|extract_text)\(/

function readsPdfText(code: string[]): boolean {
  return code.some((l) => PDF_LIB_IMPORT.test(l)) && code.some((l) => TEXT_LAYER_READ.test(l))
}

/** A page-readability predicate, by the names the kinds of work gave them: which pages have no usable text
 * layer and go to paid reading (wave 5 PR R moves each verbatim, under its own name). */
const READABLE_TEST =
  /^\s*def (ocr_pages|_no_text|_needs_reading|junk_page|thin|garbled|glyph_junk|not_english|_text_layer_absent|vision_pages|_looks_scanned|page_needs_vision)\(/

/** A writer of paid transcription text into a store reused across tasks. */
const PAGE_STORE_WRITE = /^\s*def (put_text|cache_put|put_page|put_pages)\(/

/** A download through the seat: `seat.fetch(` (`sr.seat.fetch`, `self.seat.fetch`). */
const SEAT_FETCH = /\bseat\.fetch\(/

/** A file's name and its extension joined on one line: a `name` key or variable, then `}{` or `+`,
 * then an `ext` / `fileExtension` key. Every such line is one site. */
const NAME_EXT_JOIN =
  /(?:\[\s*["']name["']\s*\]|\.get\(\s*["']name["']\s*\)|\bname\b)[^\n]{0,30}?(?:\}\{|\+)[^\n]{0,30}?(?:\[\s*["']ext["']|\.get\(\s*["'](?:ext|fileExtension)["'])/

/** One instance per joining line, named `<path>#<n>` (the n-th in its file), so an edit above a
 * join moves no instance. */
function joinSites(files: SourceFile[]): string[] {
  const out: string[] = []
  for (const f of files) {
    const n = codeLines(f.text).filter((l) => NAME_EXT_JOIN.test(l)).length
    for (let i = 1; i <= n; i++) out.push(`${f.path}#${i}`)
  }
  return out.sort()
}

export const CONCEPTS: Concept[] = [
  {
    id: 'kind-host-loops',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ defining a `run_task(self` or `tick(self` method.',
    target: '1 task host plus per-kind hooks',
    instances: (files) =>
      matching(python(files, RUNNER), (code) => code.some((l) => HOST_LOOP.test(l))),
  },
  {
    id: 'verdict-readers',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ defining read_verdict, read_verdicts or finished_verdict, or a module-level read( beside verdict.json.',
    target: '1 (one verdict shape, one reader)',
    instances: (files) => matching(python(files, RUNNER), readsVerdicts),
  },
  {
    id: 'kind-ledger-classes',
    rule: 'Non-test Python file under operator/workspace_broker/ defining a `record(self, task_id` method.',
    target: '1 ledger class plus per-kind rules',
    instances: (files) =>
      matching(python(files, BROKER), (code) => code.some((l) => LEDGER_RECORD.test(l))),
  },
  {
    id: 'firm-settings-loaders',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ declaring its own `*ConfigError` class and a module-level `load(`.',
    target: '1 loader over declared keys',
    instances: (files) => matching(python(files, RUNNER), loadsFirmSettings),
  },
  {
    id: 'paid-session-setups',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ constructing both `Doorway(` and `Limits(`.',
    target: '1 paid-session kit',
    instances: (files) => matching(python(files, RUNNER), setsUpPaidSession),
  },
  {
    id: 'model-id-literals',
    rule: 'Non-test Python file under operator/ with a quoted Claude model id (claude-opus-, claude-sonnet-, claude-haiku-, claude-fable-).',
    target: '1 home for model facts',
    instances: (files) =>
      matching(python(files, 'operator/'), (code) => code.some((l) => MODEL_ID.test(l))),
  },
  {
    id: 'word-to-text',
    rule: 'Non-test Python file under operator/ defining its own .docx-to-text function (a def named *docx_text* or *word_text*).',
    target: '1 Word reader',
    instances: (files) => matching(python(files, 'operator/'), readsWordText),
  },
  {
    id: 'filename-rule-copies',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ writing the full-filename rule itself (`.lower().endswith(ext`: a vendor name and its extension joined unless the name already ends with it).',
    target: '1 (tasks/filing.full_name)',
    instances: (files) =>
      matching(python(files, RUNNER), (code) => code.some((l) => FILENAME_RULE.test(l))),
  },
  {
    id: 'send-record-copies',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ that calls a seat file write (`.add_file(` or `.add_file_version(`) and sets a `pending` or `sent` flag itself.',
    target: '1 (tasks/filing.SendRecord)',
    instances: (files) => matching(python(files, RUNNER), keepsItsOwnSendRecord),
  },
  {
    id: 'kind-of-work-lists',
    rule: 'Non-test program file naming 4+ declared kinds of work (operator/contracts/work-kinds.yaml) as quoted strings, object keys or case arms, or 4+ on one line; Python docstrings are prose, not counted.',
    target: '1 declaration plus generated files',
    instances: (files) => matching(kindSources(files), listsKinds),
  },
  {
    id: 'kind-skill-tables',
    rule: 'Non-test program file pairing 4+ declared kinds of work with their skill names on the same line; Python docstrings are prose, not counted.',
    target: '1',
    instances: (files) => matching(kindSources(files), (code) => kindSkillPairs(code) >= 4),
  },
  {
    id: 'customer-yaml-hand-parsers',
    rule: "Non-test Python file (tests_e2e/ harnesses are tests here) that applies a yaml load to customer.yaml: the load's argument, or a name it is traceably bound from in that file, says customer.yaml (scripts/sprawl/customer-yaml-reads.ts).",
    target: '1 reader per process',
    instances: (files) =>
      matching(
        programs(files).filter((f) => f.path.endsWith('.py') && !E2E_HARNESS.test(f.path)),
        parsesCustomerYaml
      ),
  },
  {
    id: 'broker-socket-clients',
    rule: 'Non-test Python file that opens an AF_UNIX socket and calls .connect(.',
    target: '1 client per process',
    instances: (files) =>
      matching(
        programs(files).filter((f) => f.path.endsWith('.py')),
        (code) =>
          code.some((l) => l.includes('AF_UNIX')) && code.some((l) => l.includes('.connect('))
      ),
  },
  {
    id: 'money-formatters',
    rule: 'File under src/ or workers/ defining a function (declaration or arrow) named format*/fmt* with Currency, Money, Dollar, Cent, Amount or Price in the name.',
    target: '1 (src/lib/format/money.ts)',
    instances: (files) =>
      matching(
        programs(files).filter((f) => /^(src|workers)\//.test(f.path)),
        definesMoneyFormatter
      ),
  },
  {
    id: 'resend-senders',
    rule: 'Non-test program file that posts to api.resend.com/emails itself.',
    target: '1 per language',
    instances: (files) =>
      matching(programs(files), (code) => code.some((l) => l.includes('api.resend.com/emails'))),
  },
  {
    id: 'inline-rolling-issue-workflows',
    rule: 'Workflow under .github/workflows with 4+ `gh issue` or `issues.*` write/list calls inline.',
    target: '0 (one rolling-issue command)',
    instances: (files) =>
      matching(
        files.filter((f) => /^\.github\/workflows\/[^/]+\.ya?ml$/.test(f.path)),
        rollsAnIssue
      ),
  },
  {
    id: 'hand-kept-python-copies',
    rule: 'Non-test Python file under operator/ byte-identical to a same-named file; every copy past the first counts.',
    target: '0 (stamped by a tool)',
    instances: (files) =>
      surplusCopies(programs(files).filter((f) => /^operator\/.*\.py$/.test(f.path))),
  },
  {
    id: 'writing-rules-bodies',
    rule: `Distinct bodies of the "${WRITING_RULES}" section across SKILL.md files.`,
    target: '1 plus stated additions',
    instances: distinctWritingRuleBodies,
  },
  {
    id: 'pdf-text-readers',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ or operator/connectors/ that imports pymupdf, fitz or pypdf and calls `.get_text(` or `.extract_text(`.',
    target: "1 (matter_file/papers/pdf.py) plus the connector's own pypdf reader",
    instances: (files) => matching(python(files, RUNNER, CONNECTOR), readsPdfText),
  },
  {
    id: 'readable-tests',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ or operator/connectors/ defining a page-readability predicate by name (ocr_pages, _no_text, _needs_reading, junk_page, thin, garbled, glyph_junk, not_english, _text_layer_absent, vision_pages, _looks_scanned, page_needs_vision).',
    target: '1 (matter_file/papers/readable.py) plus the connector',
    instances: (files) =>
      matching(python(files, RUNNER, CONNECTOR), (code) => code.some((l) => READABLE_TEST.test(l))),
  },
  {
    id: 'paid-page-store-writers',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ or operator/connectors/ defining put_text, cache_put, put_page or put_pages.',
    target: '1 (matter_file/papers/textcache.py) plus the connector',
    instances: (files) =>
      matching(python(files, RUNNER, CONNECTOR), (code) =>
        code.some((l) => PAGE_STORE_WRITE.test(l))
      ),
  },
  {
    id: 'downloaders',
    rule: 'Non-test Python file under operator/runners/tasks/tasks/ calling `seat.fetch(`.',
    target: '1 (matter_file/papers/pull.py)',
    instances: (files) =>
      matching(python(files, RUNNER), (code) => code.some((l) => SEAT_FETCH.test(l))),
  },
  {
    id: 'file-name-display-joins',
    rule: 'Line of a non-test Python file under operator/runners/tasks/tasks/ joining a `name` key or variable and an `ext` / `fileExtension` key with `}{` or `+`; one instance per line.',
    target: '1 display rule (de-doubled) plus the match keys',
    instances: (files) => joinSites(python(files, RUNNER)),
  },
]

export type ConceptRow = {
  id: string
  count: number
  target: string
  rule: string
  instances: string[]
}

export function conceptCensus(files: SourceFile[], concepts = CONCEPTS): ConceptRow[] {
  return concepts.map((c) => {
    const instances = c.instances(files)
    return { id: c.id, count: instances.length, target: c.target, rule: c.rule, instances }
  })
}

/**
 * The fitness function: a count may not rise past its baseline (a concept with
 * no baseline row may not exist), and a count that fell fails until the
 * baseline is lowered, so a consolidation is locked in.
 *
 * @public Merge-gate check. tests/sprawl-ratchet.test.ts imports it.
 */
export function conceptRatchet(
  rows: ConceptRow[],
  baseline: Record<string, number>
): RatchetResult {
  return countRatchet(new Map(rows.map((r) => [r.id, r.count])), baseline, -1, 'places')
}

/** The baseline document the generator writes: counts gate; `$` keys carry rule and target for the reader. */
export function conceptBaselineDoc(rows: ConceptRow[]): Record<string, unknown> {
  const doc: Record<string, unknown> = {
    $comment:
      'Written by scripts/sprawl-audit.ts --write-concept-baseline; gated by tests/sprawl-ratchet.test.ts. Lower only.',
  }
  for (const r of rows) {
    doc[r.id] = r.count
    doc[`$${r.id}`] = `target ${r.target}. ${r.rule}`
  }
  return doc
}
