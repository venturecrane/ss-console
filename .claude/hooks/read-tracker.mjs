#!/usr/bin/env node
/**
 * read-tracker.mjs -- PostToolUse hook on Read and on the two Gmail tools that
 * open an email. It appends one line per call to a per-session read log:
 *
 *  1. The `operator/customers/...` suffix of a file read. engagement-guard.mjs
 *     consults these to decide whether this session has loaded an engagement's
 *     dossier before writing into that engagement.
 *
 *  2. `gmail:<tool>:<id>` for an email opened. /eos Check I consults these: a
 *     promise lives in the email, and the session that read it is the only one
 *     that can record it. Ids only, never a sender, a subject or a word of it.
 *
 * CROSS-REPO. Engagement material lives in the private `venturecrane/engagements`
 * repo, so the dossier read logged here and the write it later authorizes are
 * routinely in different checkouts. The log therefore lives at ONE absolute
 * location shared by every repo and worktree; deriving it from the project dir
 * would split it in two and silently make the guard unsatisfiable. See
 * .claude/hooks/lib/engagement-paths.mjs.
 *
 * Suffix matching everywhere: paths are recorded and compared by their
 * `operator/customers/...` suffix, so worktree, primary-checkout, and
 * engagements-repo absolute paths never mismatch.
 *
 * Failure posture: FAIL OPEN, silently. This is workflow hygiene in the
 * worktree-guard idiom, not a safety gate.
 */

import fs from 'node:fs'
import path from 'node:path'
import { readLogDir, suffixOf } from './lib/engagement-paths.mjs'

// Kept 45 days, longer than the obligation-capture-at-close review interval:
// that review joins these logs against ~/.claude/ss-obligation-journal, and a
// 7-day prune deleted the evidence before the review could read it (scored
// 2026-11-16). The log is keyed by session id, so age changes nothing else.
const LOG_TTL_MS = 45 * 24 * 60 * 60 * 1000 // prune logs older than 45 days

/** `gmail:<tool>:<id>` for a Gmail tool that opens an email, or null. */
function gmailLine(tool, input) {
  const opened = /Gmail__(get_thread|get_message)$/.exec(tool ?? '')?.[1]
  const id = String(input?.threadId ?? input?.messageId ?? '').replaceAll(/[^A-Za-z0-9_-]/g, '')
  return opened && id ? `gmail:${opened}:${id}` : null
}

/** The engagement suffix of the file read, or null for any other file. */
function fileLine(input) {
  const target = input?.file_path ?? input?.notebook_path
  return typeof target === 'string' ? suffixOf(target) : null
}

try {
  const payload = JSON.parse(fs.readFileSync(0, 'utf8'))
  const line = gmailLine(payload?.tool_name, payload?.tool_input) ?? fileLine(payload?.tool_input)
  if (!line) process.exit(0)

  const sessionId =
    typeof payload?.session_id === 'string' && payload.session_id.length > 0
      ? payload.session_id.replaceAll(/[^A-Za-z0-9_-]/g, '')
      : 'unknown-session'

  const logDir = readLogDir()
  fs.mkdirSync(logDir, { recursive: true })

  // Opportunistic prune: read logs are session-scoped, kept long enough to be
  // the evidence for the obligation-capture review, then dropped.
  const now = Date.now()
  for (const f of fs.readdirSync(logDir)) {
    try {
      const full = path.join(logDir, f)
      if (now - fs.statSync(full).mtimeMs > LOG_TTL_MS) fs.unlinkSync(full)
    } catch {
      /* prune is best-effort */
    }
  }

  fs.appendFileSync(path.join(logDir, sessionId), line + '\n')
  process.exit(0)
} catch {
  process.exit(0) // fail open: a broken tracker must not degrade Reads
}
