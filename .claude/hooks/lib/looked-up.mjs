/**
 * Looked up, not remembered (rule 2, know-before-you-speak-or-act; Laws 4 and 10).
 *
 * The Captain, 2026-12-10: "rule 2 with the check". That day an agent told
 * him a message had been sent before it had been. A statement to him that
 * client work was sent, filed, delivered, finished or is running, or a clock
 * time for it, must come from something the agent read in the same reply.
 *
 * Two pure halves, used by the Stop hook (reply-contract.mjs):
 *
 * - `statusClaims(msg)`: the sentences of a reply that state such a status as
 *   a present fact. Code, quotes, questions, plans ("will", "once", "if") and
 *   sentences that already say they were not re-checked are not claims.
 * - `turnLookups(transcriptPath)`: the tool calls made since the last message
 *   a person (or the harness) sent, read from the session transcript. Calls
 *   that only write a file or hand work to another agent are not lookups: a
 *   report from another agent is a claim, not an observation (Law 14).
 *
 * What it cannot do: tell whether the lookup read the thing the sentence is
 * about. It catches the turn that looked at nothing, which is the miss that
 * happened; a turn that read something else and then guessed still passes.
 */
import { readFileSync } from 'node:fs'

/** Tool calls that observe nothing about the world. */
const NOT_A_LOOKUP = /^(Edit|Write|NotebookEdit|TodoWrite|Agent|Task|SendMessage|Skill|ExitPlanMode|EnterWorktree|ExitWorktree)$/

/**
 * Went out of our hands: stated of anything, this is a claim.
 */
const DONE = '(?:sent|filed|delivered|uploaded|re-?filed|re-?sent)'
const OUT_RES = [
  new RegExp(`\\b(?:is|are|was|were|has been|have been|got|been|gets)\\s+(?:already\\s+|now\\s+|just\\s+|also\\s+)?${DONE}\\b`, 'i'),
  new RegExp(`\\b(?:I|we|the operator|it)\\s+(?:have\\s+|has\\s+|just\\s+|already\\s+)*${DONE}\\b`, 'i'),
  /\b(?:went|has gone|have gone|is going|are going) out\b/i,
]
/**
 * Finished or running: a claim only when the sentence is about client work.
 * The first cut read these of anything and would have bounced 714 of 5,148
 * replayed turns, most of them an agent reporting on its own builders, tests
 * and reviews, which the harness tells it about without a tool call.
 */
const STATE_RES = [
  /\b(?:is|are)\s+(?:now\s+|still\s+|currently\s+|already\s+)?(?:running|live|finished|complete|completed|done|in the queue)\b/i,
  /\b(?:has|have)\s+(?:now\s+|already\s+|just\s+)?(?:finished|completed|gone live|started)\b/i,
  /\b(?:finished|completed|started) at\b/i,
]
const CLIENT_WORK_RE =
  /\b(?:tasks?|jobs?|requests?|chronolog(?:y|ies)|drafts?|documents?|letters?|demands?|messages?|emails?|repl(?:y|ies)|operator|seats?|matters?|filings?|briefs?|memos?|discovery|notes?|status list)\b/i
const OUR_OWN_WORK_RE =
  /\b(?:builders?|reviewers?|reviews?|agents?|subagents?|tests?|checks?|sessions?|PRs?|pull requests?|merges?|branch(?:es)?|verify|suite|CI|critics?|replays?|rehearsals?|builds?)\b/i
/** A clock time: 3:42 PM, 15:42 MST, 9 AM MST. */
const CLOCK_RE = /\b\d{1,2}:\d{2}\s?(?:[AP]\.?M\.?|MST)\b|\b\d{1,2}\s?[AP]\.?M\.?\s+MST\b/i
/** A plan, a condition, a general rule or a question is not a statement of fact. */
const NOT_A_FACT_RE =
  /\?\s*$|^\||^(?:while|when|before|after|once|if|until|unless)\b|\b(?:will|would|once|if|until|unless|should|whether|when it|after it|to be|can be|could|may|might|must|going to|needs? to|next|plan|only when|whenever|every time|before|after|while|anything|whatever|what (?:was|we|gets|is|it))\b/i
/** The honest way to pass on something not read this turn. */
const SAID_UNCHECKED_RE =
  /\b(?:not re-?checked|not checked|not measured|not verified|not confirmed|last read|as of my last|I(?: am|'m) inferring|have not looked)\b/i

/** Whether one sentence states a status of client work as a present fact. */
function isClaim(s) {
  if (NOT_A_FACT_RE.test(s) || SAID_UNCHECKED_RE.test(s)) return false
  if (OUT_RES.some((re) => re.test(s))) return true
  if (!CLIENT_WORK_RE.test(s) || OUR_OWN_WORK_RE.test(s)) return false
  return CLOCK_RE.test(s) || STATE_RES.some((re) => re.test(s))
}

/** The reply with code, quotes and block quotes removed, as sentences. */
function sentences(msg) {
  return String(msg ?? '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`[^`\n]*`/g, ' ')
    .replace(/^\s*>.*$/gm, ' ')
    .replace(/"[^"\n]{0,300}"|“[^”\n]{0,300}”/g, ' ')
    .split(/(?<=[.!?])\s+|\n+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

/**
 * Sentences that state a sent/filed/delivered/finished/running status, or a
 * clock time, as a present fact.
 * @param {string} msg
 * @returns {string[]}
 */
export function statusClaims(msg) {
  return sentences(msg).filter(isClaim)
}

/** Whether a transcript row is a message that starts a turn (not a tool result). */
function startsTurn(row) {
  if (row?.type !== 'user' || row.isSidechain) return false
  const content = row.message?.content
  if (typeof content === 'string') return true
  return Array.isArray(content) && !content.some((b) => b?.type === 'tool_result')
}

/**
 * The lookups made in the current turn.
 * @param {string | undefined} transcriptPath
 * @returns {{ known: boolean, lookups: string[] }} `known` is false when the
 *   transcript cannot be read; the check then stays silent (fail open).
 */
export function turnLookups(transcriptPath) {
  let rows
  try {
    rows = readFileSync(String(transcriptPath), 'utf8')
      .split('\n')
      .filter(Boolean)
      .map((line) => {
        try {
          return JSON.parse(line)
        } catch {
          return null
        }
      })
  } catch {
    return { known: false, lookups: [] }
  }
  let start = -1
  for (let i = rows.length - 1; i >= 0; i--) {
    if (startsTurn(rows[i])) {
      start = i
      break
    }
  }
  if (start === -1) return { known: false, lookups: [] }
  const lookups = []
  for (const row of rows.slice(start + 1)) {
    if (row?.type !== 'assistant' || row.isSidechain) continue
    for (const block of row.message?.content ?? []) {
      if (block?.type === 'tool_use' && !NOT_A_LOOKUP.test(String(block.name))) {
        lookups.push(String(block.name))
      }
    }
  }
  return { known: true, lookups }
}

/**
 * The claims of a reply that nothing in its turn looked up.
 * @param {string} msg
 * @param {{ known: boolean, lookups: string[] }} turn
 * @returns {string[]}
 */
export function unreadClaims(msg, turn) {
  if (!turn?.known || turn.lookups.length > 0) return []
  return statusClaims(msg)
}

export const LOOK_IT_UP =
  'Nothing in this turn looked that up. Look it up now with a tool (read the sent message, the filed document, the task, the clock), ' +
  'then write one line: "Checked:" followed by what you read just now, or "Correction:" followed by the sentence as it should have read. ' +
  'If it cannot be looked up, write "Correction:" and say it is not re-checked and when it was last read. ' +
  'Do NOT repeat the reply. This bounce happens at most once per reply.'
