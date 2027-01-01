/**
 * Tests for the one-command daily request check: laptop/ops-requests (the
 * transport) and laptop/requests_digest.py (the read, which runs on the seat).
 *
 * Why (2026-11-10): "what did the firm ask its Operator today" was a free-text
 * task handed to a workspace Claude session, which took minutes when it worked
 * and 20 when the session never started. What these pin is the part that
 * matters to the person reading the answer: a day with no requests and a read
 * that failed never look alike.
 */
import { describe, it, expect, beforeEach } from 'vitest'
import { execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const laptop = path.join(process.cwd(), 'operator', 'ops-machine', 'laptop')
const digest = path.join(laptop, 'requests_digest.py')

/** Noon Phoenix on a date, as epoch seconds (Arizona is UTC-7 all year). */
const noon = (day: string): number => Date.parse(`${day}T12:00:00-07:00`) / 1000

let dir: string

/** Build the two seat databases with python's own sqlite, as the seat has them. */
function seed(script: string): void {
  execFileSync('python3', ['-I', '-c', script, dir], { encoding: 'utf8' })
}

const SCHEMA = `
import sqlite3, sys, os
d = sys.argv[1]
r = sqlite3.connect(os.path.join(d, 'requests.db'))
r.execute("create table requests (vendor_message_id text primary key, internet_message_id text, received_at real not null, sender text, subject text, reply_opening text, opening_at real, thread_ref text, request_opening text, request_text text, reply_text text)")
r.execute("create table replies (sent_message_id text primary key, in_reply_to text, sent_at real not null, opening text, text text)")
a = sqlite3.connect(os.path.join(d, 'audit.db'))
a.execute("create table audit_log (ts text, action_type text, actor text, metadata text)")
a.execute("create table medchron_jobs (id text, state text, matter_id text, cents integer, created_at text, updated_at text)")
`

function run(day: string, env: Record<string, string> = {}) {
  return spawnSync('python3', ['-I', digest, day], {
    env: {
      ...process.env,
      SMD_SEAT_LAYOUT: path.join(dir, 'layout.json'),
      ...env,
    },
    encoding: 'utf8',
  })
}

beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ops-requests-'))
  // The seat's layout file, in the generated file's own shape, pointing at dir.
  fs.writeFileSync(
    path.join(dir, 'layout.json'),
    JSON.stringify({
      paths: {
        requests_db: { path: path.join(dir, 'requests.db') },
        audit_volume_db: { path: path.join(dir, 'audit.db') },
      },
    })
  )
})

describe('requests_digest.py (the read on the seat)', () => {
  it('lists a request with who asked, what, and each reply, and its task', () => {
    seed(`${SCHEMA}
r.execute("insert into requests values ('v1','i1',?, 'pat@firm.example','Chronology please',null,null,'t1',null,'Please update the chronology.',null)", (${noon('2026-11-09')},))
r.execute("insert into replies values ('s1','v1',?, 'On it', 'The update is under way.')", (${noon('2026-11-09')} + 120,))
r.execute("insert into replies values ('s2','t1',?, 'Done', 'The chronology was updated.')", (${noon('2026-11-09')} + 7200,))
a.execute("insert into medchron_jobs values ('J1','held','M-1',2463,'2026-11-09T19:02:00+00:00','2026-11-09T20:00:00+00:00')")
r.commit(); a.commit()`)
    const got = run('2026-11-09')
    expect(got.status).toBe(0)
    expect(got.stdout).toContain('REQUESTS RECEIVED: 1')
    expect(got.stdout).toContain('from pat@firm.example')
    expect(got.stdout).toContain('Asked:   Please update the chronology.')
    expect(got.stdout).toContain('The update is under way.')
    expect(got.stdout).toContain('The chronology was updated.')
    expect(got.stdout).toMatch(/medchron {2}id=J1 {2}state=held.*needs a look/)
    expect(got.stdout).toContain('(1 held or failed)')
  })

  it('says NONE YET for a request with no reply', () => {
    seed(`${SCHEMA}
r.execute("insert into requests values ('v1','i1',?, 'pat@firm.example','Hello',null,null,null,null,'Where is it?',null)", (${noon('2026-11-10')},))
r.commit()`)
    expect(run('2026-11-10').stdout).toContain('Reply:   NONE YET')
  })

  it('shows the SMD note that answered a request by hand, and NONE YET only where no note names it', () => {
    seed(`${SCHEMA}
a.execute("create table note_jobs (id text, created_at text, requester text, request_ref text, text text, state text, reply_sent_at text)")
r.execute("insert into requests values ('vA','iA',?, 'pat@firm.example','Fix the exhibit',null,null,'tA',null,'Please fix it.',null)", (${noon('2026-12-16')},))
r.execute("insert into requests values ('vB','iB',?, 'lee@firm.example','A checklist',null,null,'tB',null,'Make a list.',null)", (${noon('2026-12-16')} + 60,))
a.execute("insert into note_jobs values ('N1','2026-12-16T20:04:00Z','pat@firm.example','vA','Pat, the exhibit is corrected.','delivered','2026-12-16T20:05:00Z')")
a.execute("insert into note_jobs values ('N2','2026-12-16T20:06:00Z','lee@firm.example','vZ','Lee, about another email.','delivered','2026-12-16T20:07:00Z')")
r.commit(); a.commit()`)
    const got = run('2026-12-16')
    expect(got.status).toBe(0)
    const [first, second] = got.stdout.split('from lee@firm.example')
    expect(first).toContain('SMD note 1:05 PM: Pat, the exhibit is corrected.')
    expect(first).not.toContain('NONE YET')
    expect(second).toContain('Reply:   NONE YET')
    expect(got.stdout).not.toContain('about another email')
  })

  it('shows what became of each request handed to the workspace, by either id a row names it with', () => {
    // The tables are the broker's own statements, read from its source, and each row names its email the way
    // the broker does. The first version of this test invented both, and passed while the tool found nothing.
    const asks = ['answered', 'saved', 'ended', 'open', 'returned', 'added', 'mailbox', 'unhanded']
    seed(`${SCHEMA}
import ast, json
def const(name, src):
    for n in ast.parse(open(os.path.join('operator', 'workspace_broker', src)).read()).body:
        if isinstance(n, ast.Assign) and n.targets[0].id == name: return ast.literal_eval(n.value)
a.execute(const('CREATE_SQL', 'smd_owed.py'))
for statement in const('COLUMNS', 'handed.py').values(): a.execute(statement)
a.execute(const('CREATE_SQL', 'handed_return.py'))
for n, who in enumerate(${JSON.stringify(asks)}):
    r.execute("insert into requests values (?,?,?,?,'Ask',null,null,?,null,'Please.',null)", ('graph-%d' % n, '<%d@firm.example>' % n, ${noon('2026-12-28')} + n * 60, who + '@firm.example', 't%d' % n))
def owed(id, ref, graph='', closed=None, why=None, taker='workspace', reason='request', env=None):
    a.execute("insert into smd_owed (id, created_at, kind, request_ref, request_graph_id, closed_at, closed_why, taker, reason, envelope_json) values (?,'2026-12-28T19:33:00Z','job_request',?,?,?,?,?,?,?)", (id, ref, graph, closed, why, taker, reason, env))
def delivered(id, at, sent, text):
    a.execute("insert into handed_deliveries (owed_id, delivered_at, form, files_json, text, reply_sent_at) values (?,?,'message','[]',?,?)", (id, at, text, sent))
owed('O0', '<0@firm.example>', 'graph-0', '2026-12-28T20:14:00Z', 'delivered', env=json.dumps({'also': [{'request_ref': '<5@firm.example>'}]}))
delivered('O0', '2026-12-28T20:13:00Z', '2026-12-28T20:14:00Z', 'The four papers are saved.')
owed('O1', '<1@firm.example>', closed='2026-12-28T20:15:00Z', why='delivered')
delivered('O1', '2026-12-28T20:15:00Z', None, 'Not out yet.')
owed('O2', '<2@firm.example>', closed='2026-12-28T20:20:00Z', why='withdrawn by the sender')
owed('O3', '<3@firm.example>')
owed('O4', '<4@firm.example>', taker='smd')
owed('O6', 'graph-6')
owed('O7', '<7@firm.example>', reason='')
r.commit(); a.commit()`)
    const got = run('2026-12-28')
    expect(got.status, got.stderr).toBe(0)
    const of = (who: string) =>
      got.stdout.split(`from ${who}@firm.example`)[1].split('\n\n')[0].split('\n').slice(3)
    expect(of('answered')).toEqual(['   Reply 1:14 PM: The four papers are saved.'])
    expect(of('added')).toEqual(['   Reply 1:14 PM: The four papers are saved.'])
    expect(of('saved')).toEqual(['   Delivered 1:15 PM, reply NOT SENT YET'])
    expect(of('ended')).toEqual(['   Closed 1:20 PM: withdrawn by the sender'])
    expect(of('open')).toEqual(['   With the workspace since 12:33 PM'])
    expect(of('mailbox')).toEqual(['   With the workspace since 12:33 PM'])
    expect(of('returned')[0]).toContain('back with SMD')
    expect(of('unhanded')).toEqual(['   Reply:   NONE YET'])
  })

  it('says it could not look at the handed requests, never NONE YET, when the lookup fails', () => {
    seed(`${SCHEMA}
a.execute("create table smd_owed (id text)")
r.execute("insert into requests values ('v1','i1',?, 'pat@firm.example','Ask',null,null,null,null,'Please.',null)", (${noon('2026-12-28')},))
r.commit(); a.commit()`)
    const got = run('2026-12-28')
    expect(got.stdout).toContain('could not look at the handed requests')
    expect(got.stdout).not.toContain('NONE YET')
  })

  it('reads the casefile table of a kind of work the A&P seat still holds instead of naming it NOT READ', () => {
    seed(`${SCHEMA}
a.execute("create table casefile_jobs (id text, state text, cents integer, created_at text, updated_at text)")
a.execute("insert into casefile_jobs values ('C1','delivered',8,'2026-12-16T19:00:00Z','2026-12-16T19:05:00Z')")
a.commit()`)
    const got = run('2026-12-16')
    expect(got.stdout).toMatch(/casefile {2}id=C1 {2}state=delivered/)
    expect(got.stdout).not.toContain('NOT READ')
  })

  it('reports an empty day with the read check that proves the read worked', () => {
    seed(`${SCHEMA}
r.execute("insert into requests values ('v1','i1',?, 'pat@firm.example','Old',null,null,null,null,'x',null)", (${noon('2026-11-09')},))
r.commit()`)
    const got = run('2026-11-10')
    expect(got.status).toBe(0)
    expect(got.stdout).toContain('REQUESTS RECEIVED: 0')
    expect(got.stdout).toMatch(
      /READ CHECK: 1 requests in the index in all; newest of any date 2026-11-09/
    )
    expect(got.stdout).toContain('the day before had 1')
  })

  it('a missing index is READ FAILED and exit 3, never zero requests', () => {
    const got = run('2026-11-10')
    expect(got.status).toBe(3)
    expect(got.stdout).toContain('READ FAILED')
    expect(got.stdout).toContain('NOT zero requests')
    expect(got.stdout).not.toContain('REQUESTS RECEIVED')
  })

  it('reads both paths from the keys the real seat layout file carries', () => {
    const real = JSON.parse(
      fs.readFileSync(
        path.join(process.cwd(), 'operator', 'templates', 'seat-layout.generated.json'),
        'utf8'
      )
    ) as { paths: Record<string, { path: string }> }
    expect(real.paths.requests_db.path).toMatch(/requests\.db$/)
    expect(real.paths.audit_volume_db.path).toMatch(/audit\.db$/)
  })

  it('a missing seat layout is READ FAILED, never zero requests', () => {
    fs.rmSync(path.join(dir, 'layout.json'))
    const got = run('2026-11-10')
    expect(got.status).toBe(3)
    expect(got.stdout).toContain('could not read the seat layout')
  })

  it('a missing task database is "could not look", never "no jobs"', () => {
    seed(SCHEMA)
    fs.rmSync(path.join(dir, 'audit.db'))
    const got = run('2026-11-10')
    expect(got.status).toBe(0)
    expect(got.stdout).toContain('TASKS: could not look')
  })

  it('names a table of a kind of work it does not know instead of skipping it', () => {
    seed(`${SCHEMA}
a.execute("create table brandnew_jobs (id text, state text, created_at text)")
a.commit()`)
    expect(run('2026-11-10').stdout).toMatch(/NOT READ: kind table\(s\).*brandnew_jobs/)
  })

  it('names each held reply, its reason word, and when the same request was answered, even a day later', () => {
    seed(`${SCHEMA}
a.execute("insert into audit_log values ('2026-11-10T20:00:00', 'REPLY_HELD', 'op', '{\\"message_id\\": \\"v9\\", \\"reason\\": \\"matter_mismatch cited 4412 to the wrong person\\"}')")
a.execute("insert into audit_log values ('2026-11-11T16:30:00', 'REPLY_SENT', 'op', '{\\"in_reply_to\\": \\"v9\\"}')")
a.execute("insert into audit_log values ('2026-11-10T21:00:00', 'REPLY_SENT', 'op', '{\\"in_reply_to\\": \\"other\\"}')")
a.commit()`)
    const out = run('2026-11-10').stdout
    expect(out).toContain('REPLIES HELD THAT DAY: 1')
    expect(out).toMatch(
      /held 1:00 PM {2}reason=matter_mismatch: a reply to the same request was sent 2026-11-11 09:30 AM MST/
    )
    expect(out).not.toContain('4412') // only the reason's first word, never its free text
  })

  it('flags a held reply whose request was never answered, and one that names no request', () => {
    seed(`${SCHEMA}
a.execute("insert into audit_log values ('2026-11-10T20:00:00', 'REPLY_HELD', 'op', '{\\"message_id\\": \\"v7\\", \\"reason\\": \\"rate_limited\\", \\"held_for_release\\": true}')")
a.execute("insert into audit_log values ('2026-11-10T19:00:00', 'REPLY_SENT', 'op', '{\\"in_reply_to\\": \\"v7\\"}')")
a.execute("insert into audit_log values ('2026-11-10T22:00:00', 'REPLY_HELD', 'op', '{\\"reason\\": \\"empty_body\\"}')")
a.commit()`)
    const out = run('2026-11-10').stdout
    expect(out).toContain('REPLIES HELD THAT DAY: 2')
    // A reply sent BEFORE the hold does not answer it.
    expect(out).toMatch(
      /reason=rate_limited {2}held_for_release: NO reply to that request sent since.*needs a look/
    )
    expect(out).toMatch(/reason=empty_body: the hold names no request/)
  })

  it('knows every task table of a kind of work the Operator code creates', () => {
    // A kind of work added without a row in JOB_QUERIES would be reported as NOT READ on
    // the seat; this fails at merge instead, where the fix is one line.
    const out = execFileSync(
      'git',
      ['grep', '-hoE', 'CREATE TABLE IF NOT EXISTS [a-z_]+_tasks', '--', 'operator'],
      { encoding: 'utf8', env: stripGit(process.env) }
    )
    const created = [
      ...new Set(
        out
          .split('\n')
          .filter(Boolean)
          .map((l) => l.split(' ').pop())
      ),
    ]
    expect(created.length).toBeGreaterThan(5)
    const source = fs.readFileSync(digest, 'utf8')
    // The digest reads a seat on either version, so it asks by the name both have.
    for (const table of created.map((name) => name!.replace(/_tasks$/, '_jobs'))) {
      expect(source, `${table} missing from JOB_QUERIES`).toContain(
        `"${table}": "select * from ${table}"`
      )
    }
  })
})

/** A pre-push hook exports GIT_DIR and friends; a test's git must not inherit them. */
function stripGit(env: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
  return Object.fromEntries(Object.entries(env).filter(([k]) => !k.startsWith('GIT_')))
}

describe('ops-requests (the laptop command)', () => {
  let home: string

  /** A stub fly whose workspace answers with whatever WORKSPACE_SAYS holds. */
  function call(args: string[], workspaceSays: string): { status: number; stdout: string } {
    home = fs.mkdtempSync(path.join(os.tmpdir(), 'ops-requests-home-'))
    const bin = path.join(home, 'bin')
    const tools = path.join(home, 'tools')
    fs.mkdirSync(bin)
    fs.mkdirSync(tools)
    fs.mkdirSync(path.join(home, '.claude'))
    fs.copyFileSync(
      path.join(process.cwd(), 'operator', 'ops-machine', 'workspaces.json'),
      path.join(home, '.claude', 'smd-ops-workspaces.json')
    )
    fs.writeFileSync(path.join(home, 'says'), workspaceSays)
    fs.writeFileSync(
      path.join(bin, 'fly'),
      `#!/bin/bash
case "$*" in
  *"machine list"*) echo '[{"id":"m1","state":"started"}]' ;;
  *"bash -s"*) cat > "${home}/sent.sh"; cat "${home}/says" ;;
  *) : ;;
esac
exit 0
`,
      { mode: 0o755 }
    )
    for (const name of ['ops', 'ops-requests', 'requests_digest.py']) {
      fs.copyFileSync(path.join(laptop, name), path.join(tools, name))
      fs.chmodSync(path.join(tools, name), 0o755)
    }
    const got = spawnSync(path.join(tools, 'ops-requests'), args, {
      env: { ...process.env, HOME: home, PATH: `${bin}:${process.env.PATH}` },
      encoding: 'utf8',
      maxBuffer: 16 * 1024 * 1024,
    })
    return { status: got.status ?? -1, stdout: got.stdout }
  }

  it('prints the digest and exits 0 when the read check came back', () => {
    const got = call(['ap'], 'REQUESTS RECEIVED: 0\nREAD CHECK: 61 requests\nops-requests-exit=0\n')
    expect(got.status).toBe(0)
    expect(got.stdout).toContain('REQUESTS RECEIVED: 0')
    expect(got.stdout).not.toContain('ops-requests-exit')
  })

  it('a read that came back is never called failed because the day was long', () => {
    const long = 'Reply:   sent\n'.repeat(200_000)
    const got = call(['ap'], `READ CHECK: 61 requests\n${long}ops-requests-exit=0\n`)
    expect(got.stdout).not.toContain('REQUEST CHECK FAILED')
    expect(got.status).toBe(0)
  })

  it('sends the digest script itself and runs it on the seat as hermes, with the day', () => {
    call(['ap', '2026-11-09'], 'READ CHECK: x\nops-requests-exit=0\n')
    const sent = fs.readFileSync(path.join(home, 'sent.sh'), 'utf8')
    expect(sent).toContain('runuser -u hermes -- python3 - 2026-11-09')
    const b64 = sent.match(/printf %s '([A-Za-z0-9+/=]+)'/)?.[1] ?? ''
    expect(Buffer.from(b64, 'base64').toString('utf8')).toBe(fs.readFileSync(digest, 'utf8'))
  })

  it('exits 1 and says it is not zero requests when the read never finished', () => {
    // The seat was unreachable: output, an exit code even, but no READ CHECK.
    const got = call(['ap'], 'Error: app not found\nops-requests-exit=1\n')
    expect(got.status).toBe(1)
    expect(got.stdout).toContain('REQUEST CHECK FAILED')
    expect(got.stdout).toContain('NOT zero requests')
  })

  it('exits 1 when the workspace returned nothing at all', () => {
    const got = call(['ap'], '')
    expect(got.status).toBe(1)
    expect(got.stdout).toContain('REQUEST CHECK FAILED')
  })

  it('does not trust a 0 exit that arrives without the read check', () => {
    const got = call(['ap'], 'REQUESTS RECEIVED: 0\nops-requests-exit=0\n')
    expect(got.status).toBe(1)
  })

  it('refuses a date that is not YYYY-MM-DD before reaching the workspace', () => {
    const got = call(['ap', "x'; rm -rf ~; '"], '')
    expect(got.status).toBe(2)
    expect(fs.existsSync(path.join(home, 'sent.sh'))).toBe(false)
  })
})
