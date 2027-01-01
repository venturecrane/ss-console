import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * A request for papers from a matter's file is handed to the firm's workspace,
 * never worked in a turn (ADR 0102 amendments 4 and 6).
 *
 * On 11-02/03 a records request ran inside the Operator's chat turn: the model
 * chose which files to search, how often and with what words, retyped the
 * finder's page ranges and got them wrong, and nothing in a turn can stop spend.
 * The turn now makes one submit (`records_task_submit`) and says nothing about
 * the request; the workspace's one reply carries the papers. This pins that text,
 * and pins that the in-turn procedure (the page finder, the stage tool and the
 * facts marker) is gone from every skill the model reads.
 */

const ROUTER = 'operator/skills/matter-inbox-router/SKILL.md'
const RECORDS = 'operator/skills/matter-records/SKILL.md'
const TOOL = 'operator/hermes-smd-overlay/plugins/hermes-smd-tasks/records.py'
const HEADING = '## Requests for matter records'
const WITHDRAWN = ['find_pages_in_file', 'stage_matter_files', '[[FILE FACTS]]']

function section(): string {
  const text = readFileSync(ROUTER, 'utf8')
  const start = text.indexOf(HEADING)
  expect(start, `${ROUTER} has no "${HEADING}" section`).toBeGreaterThan(-1)
  const end = text.indexOf('\n## ', start + HEADING.length)
  return text.slice(start, end === -1 ? undefined : end)
}

function filesUnder(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    return statSync(path).isDirectory() ? filesUnder(path) : path.endsWith('.md') ? [path] : []
  })
}

describe('matter records procedure (router)', () => {
  const body = section()
  const router = readFileSync(ROUTER, 'utf8')

  it('is a QUEUE class in the routing table', () => {
    expect(router).toMatch(
      /^\| Matter records request\s*\| \*\*QUEUE this turn\*\* \(`matter-records` REQUEST mode\)/m
    )
  })

  it('submits when the submit tool is present, and says nothing of a `none` request', () => {
    expect(body).toMatch(/\*\*If `records_task_submit` is among your tools\*\*/)
    expect(body).toMatch(/pass(?:ing)? the matter number exactly as the email writes it/)
    expect(body).toMatch(
      /When it says `none`, never tell the colleague the request was received, queued or refused, and then follow the answer's `instruction`/
    )
  })

  // The submit answers `none` or a reason, never a sentence of its own, so nothing
  // here pins an acknowledgement.
  it('is told by the tool itself that the request goes to the workspace', () => {
    const tool = readFileSync(TOOL, 'utf8')
    expect(tool).toMatch(/the request goes to the firm's own workspace/)
    expect(tool).not.toMatch(/"say": (?!"none")/)
  })

  it('takes any ask for documents from the file, named or by kind, and never lists files in the turn', () => {
    // 2026-11-24 (A&P): "send me every parent statement, attached" was answered
    // in the turn with eight searches, eight reads and a list of email file names.
    expect(body).toMatch(/\*\*This class is any ask for documents FROM a matter's file\*\*/)
    expect(body).toMatch(/"every parent statement"/)
    expect(body).toMatch(
      /you never call `find_files_on_matter`, `get_files_on_matter`, `list_folders` or `read_document`, and you never answer with file names, folders or what you could or could not open/
    )
    expect(router).toMatch(
      /^\| Matter records request\s*\|[^\n]*named or by kind[^\n]*never searched, listed, read or attached in the turn/m
    )
    const rubric = readFileSync(
      'operator/skills/matter-inbox-router/references/routing-rubric.md',
      'utf8'
    )
    expect(rubric).toMatch(
      /\| \*\*matter records request\*\*[^\n]*named or by kind[^\n]*never answer with file names/
    )
    const skill = readFileSync(RECORDS, 'utf8')
    expect(skill).toMatch(
      /\*\*Finding which files those are is the workspace's work, never the turn's\.\*\*/
    )
  })

  // 2026-12-30: this branch promised the papers with no tool called, and nothing held
  // the promise. Nothing is sent, and the turn's silence hands the email over
  // (operator/hermes-smd-overlay/tests/test_turn_over.py).
  it('without the submit tool, sends nothing and hands the email over', () => {
    const rubric = readFileSync(
      'operator/skills/matter-inbox-router/references/routing-rubric.md',
      'utf8'
    )
    for (const text of [body, rubric]) {
      expect(text).toMatch(
        /If it is not(?:\*\*)?, search no file, attach nothing, and hand the email over \((?:SKILL\.md )?note 8\)\./
      )
      expect(text).not.toMatch(/they will be sent to you/)
    }
    expect(body).not.toMatch(/SMD reads every request/)
  })

  it('carries its absolute guards', () => {
    expect(body).toMatch(/\(a\) never find, read, cut, attach or draft records in the turn/)
    expect(body).toMatch(/\(b\) any rostered colleague may ask, this is not reserved/)
    expect(body).toMatch(/\(c\) the tool takes the requester and the words from this email/)
  })

  it('keeps the staff-only rule and never sends another person the files', () => {
    expect(body).toMatch(/Files go only to the firm's own staff who asked/)
    expect(body).toMatch(
      /A request from anyone else, or for another person, gets a reply saying where the files are, never the files/
    )
  })
})

describe('records is delivery of documents, never a question about them (tie-break 15)', () => {
  const router = readFileSync(ROUTER, 'utf8')
  const rubric = readFileSync(
    'operator/skills/matter-inbox-router/references/routing-rubric.md',
    'utf8'
  )
  // The shape of a real follow-up question (invented words): a $0 replay sent it
  // to records 3 of 3 under the first wording of this fix (2026-11-24).
  const QUESTION = 'are there new records or statements to produce since the last production?'

  it('names a question about what exists or what to produce as not this class', () => {
    expect(router).toContain('"' + QUESTION + '"')
    expect(router).toMatch(/\*\*Only an ask for the documents themselves to be delivered\*\*/)
    expect(router).toMatch(/drafting beats records/)
  })

  it('the class line in the procedure says delivered, named or by kind, never "named records"', () => {
    expect(router).toMatch(
      /- \*\*Matter records request\*\* \(a \*\*rostered colleague\*\* asking for documents already in one matter's file to be delivered to them, named or by kind/
    )
  })

  it("a question about the substance of a document we made is the workspace's, a plain fact about it the turn's", () => {
    expect(rubric).toMatch(
      /^18\. [^\n]*hand the email over \(SKILL\.md note 8\), after doing or submitting anything else it asks\. A plain fact about it \(when it was sent, where it is saved\) you answer/m
    )
  })

  it("a legal question from the firm's own people goes to the workspace, an outsider's to the attorney", () => {
    expect(router).toMatch(
      /- \*\*Legal-substance question\*\* [^\n]*From a colleague, an attorney included: hand the email over \(note 8\)[^\n]*no word on whose judgment it is[^\n]*From anyone else: acknowledge, defer to the attorney/
    )
  })

  it('the rubric carries tie-break 15 and the outside-party and caseload-review lines', () => {
    expect(rubric).toMatch(/^15\. \*\*Matter records versus general, drafting and the rest\.\*\*/m)
    expect(rubric).toMatch(
      /A caseload review is not a queued task\.[^\n]*never the matter records class/
    )
    expect(rubric).toMatch(/REQUESTED or ORDERED from someone outside the firm[^\n]*is file work/)
  })
})

describe('the Operator never tells a colleague a limit of its own (2026-11-24)', () => {
  const router = readFileSync(ROUTER, 'utf8')

  it('sends nothing and hands the email over with one call', () => {
    expect(router).toMatch(
      /^8\. \*\*What you cannot finish, you hand over with one call\.\*\* [^\n]*send no reply to that email, not even about the parts you did[^\n]*call `hand_over_email` with a short note[^\n]*\(a yes, a thank you\) is not handed over/m
    )
  })

  // "Let me look into that" went to people because skills and tools ordered it (2026-12-30). Only the
  // detector, for a reply that says it unasked, may hold it; letters only, so a wrapped line still reads.
  it('no instruction tells the Operator to send a holding line', () => {
    const letters = (text: string) => text.toLowerCase().replace(/[^a-z]/g, '')
    const files = readdirSync('operator', { recursive: true, encoding: 'utf8' }).filter(
      (f) =>
        !/(^|\/)tests\//.test(f) &&
        /^((skills|templates)\/.*\.md|(connectors\/.*_connector|hermes-smd-overlay\/(plugins|shared))\/.*\.py)$/.test(
          f
        )
    )
    const holding = files.filter((f) =>
      letters(readFileSync(`operator/${f}`, 'utf8').replaceAll("\\'", "'")).includes(
        letters("Let me look into that. I'll reply in this thread")
      )
    )
    expect(files.length).toBeGreaterThan(200)
    expect(holding).toEqual(['hermes-smd-overlay/shared/reply_could_not.py'])
  })
})

describe('matter-records skill', () => {
  const skill = readFileSync(RECORDS, 'utf8')

  it('has a REQUEST mode and no DELIVER mode: no turn sends the papers', () => {
    expect(skill).toMatch(/^## REQUEST mode/m)
    expect(skill).not.toMatch(/^## DELIVER mode/m)
    expect(skill).toMatch(/There is no DELIVER mode/)
  })

  it('says nothing of a `none` request', () => {
    expect(skill).toMatch(/when `say` is `none`, \*\*say nothing about that request\*\*/)
  })

  it('carries its absolute guards', () => {
    expect(skill).toMatch(/\(a\) Never find, read, cut, attach or draft records in the turn/)
    expect(skill).toMatch(
      /\(b\) Any rostered colleague may ask; this is not reserved to administrators/
    )
    expect(skill).toMatch(/\(c\) The tool takes the requester and the words from this email/)
    expect(skill).toMatch(/quoted or\s+attached part submits nothing/)
  })

  it('passes the matter number as the email writes it, never a Smokeball id, looking nothing up', () => {
    expect(skill).toMatch(/\*\*Take the matter number\*\* exactly as the email writes it/)
    expect(skill).toMatch(/never pass a Smokeball id, and never search for\s+the matter/)
    expect(skill).toMatch(/passing `matter_number` when the email\s+gives one/)
    const tool = readFileSync(TOOL, 'utf8')
    expect(tool).toContain('"matter_number": {')
    expect(tool).not.toMatch(/"matter_id": \{/)
  })

  it('is not admin-reserved', () => {
    expect(skill).toMatch(/admin_only: false/)
  })
})

describe('the in-turn records procedure is withdrawn everywhere the model reads', () => {
  it('no skill names the page finder, the stage tool or the facts marker', () => {
    const offenders = filesUnder('operator/skills').flatMap((file) => {
      const text = readFileSync(file, 'utf8')
      return WITHDRAWN.filter((name) => text.includes(name)).map((name) => `${file}: ${name}`)
    })
    expect(offenders).toEqual([])
  })
})
