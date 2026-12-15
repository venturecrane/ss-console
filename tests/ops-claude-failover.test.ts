/**
 * Claude account failover on the ops machines (smd-ops and every client ops
 * workspace).
 *
 * On 2026-11-08 the A&P workspace's Claude account hit its weekly limit and
 * every window sat at Claude's limit prompt until the reset, while the
 * Captain's second account sat unused. Three pieces move a stuck session onto
 * the other account with no person typing:
 *   - bin/ops-claude-accounts: the per-Machine record of which account is
 *     exhausted until when (parses Claude's own "resets ..." text);
 *   - bin/claude (the shim): picks the first account not exhausted, keeps the
 *     tokens away from every tool, and inside tmux resumes the same
 *     conversation on the next account when the watcher asks;
 *   - bin/ops-claude-failover (cron): spots a window stuck at the limit message,
 *     marks the account, and asks for the restart, or pages once when every
 *     account is spent.
 * These tests run the real scripts against a fake HOME, a fake `tmux` and a
 * fake Claude binary. Token values here are test strings, never real ones.
 */
import { execFileSync, spawn, spawnSync, type ChildProcess } from 'node:child_process'
import {
  symlinkSync,
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { afterEach, describe, expect, it } from 'vitest'

const BIN = join(fileURLToPath(new URL('..', import.meta.url)), 'operator', 'ops-machine', 'bin')
const SHIM = join(BIN, 'claude')
const ACCOUNTS = join(BIN, 'ops-claude-accounts')
const WATCHER = join(BIN, 'ops-claude-failover')
const TOOL_ENV = join(BIN, 'ops-tool-env')

// Sunday 2026-11-08 10:00 in Phoenix (UTC-7, no DST).
const NOW = Date.UTC(2026, 10, 8, 17, 0, 0) / 1000
const LIMIT_SCREEN = [
  '> keep going on the chronology',
  '',
  "  ⎿  You've hit your weekly limit · resets Mon 12:00am (America/Phoenix)",
  '     /rate-limit-options',
  '  1. Stop and wait for limit to reset',
  '  2. Switch to usage credits',
].join('\n')

const homes: string[] = []
const kids: ChildProcess[] = []
afterEach(() => {
  for (const k of kids.splice(0)) k.kill()
  for (const h of homes.splice(0)) rmSync(h, { recursive: true, force: true })
})

function makeHome(): string {
  const home = mkdtempSync(join(tmpdir(), 'ops-claude-'))
  homes.push(home)
  for (const d of ['fakebin', 'state', 'logs']) mkdirSync(join(home, d), { recursive: true })
  // tmux capture-pane prints the screen the test wrote.
  writeFileSync(join(home, 'fakebin', 'tmux'), '#!/bin/sh\ncat "$HOME/screen.txt"\n')
  chmodSync(join(home, 'fakebin', 'tmux'), 0o755)
  return home
}

function baseEnv(home: string, extra: Record<string, string> = {}): NodeJS.ProcessEnv {
  return {
    PATH: `${join(home, 'fakebin')}:${process.env.PATH ?? '/usr/bin:/bin'}`,
    HOME: home,
    TZ: 'America/Phoenix',
    OPS_CLAUDE_NOW: String(NOW),
    ...extra,
  }
}

function run(cmd: string, args: string[], env: NodeJS.ProcessEnv): string {
  return execFileSync(cmd, args, { env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
}

function accounts(home: string, ...args: string[]): string {
  return run('python3', [ACCOUNTS, ...args], baseEnv(home)).trim()
}

function stateOf(home: string): Record<string, { exhausted_until: number }> {
  return JSON.parse(readFileSync(join(home, 'state', 'claude-accounts.json'), 'utf8')).accounts
}

describe('ops-claude-accounts: reading the reset out of Claude’s limit message', () => {
  const at = (text: string) => Number(accounts(makeHome(), 'parse', text))
  it('a weekday reset is the coming one', () => {
    expect(at("You've hit your weekly limit · resets Mon 12:00am")).toBe(
      Date.UTC(2026, 10, 9, 7, 0) / 1000
    )
  })
  it('a time later today is today, an earlier one is tomorrow', () => {
    expect(at("You've hit your session limit · resets 3:45pm")).toBe(
      Date.UTC(2026, 10, 8, 22, 45) / 1000
    )
    expect(at("You've hit your session limit · resets 9am")).toBe(
      Date.UTC(2026, 10, 9, 16, 0) / 1000
    )
  })
  it('a dated reset with a named zone', () => {
    expect(at('resets Nov 12, 5pm (America/Phoenix)')).toBe(Date.UTC(2026, 10, 13, 0, 0) / 1000)
  })
  it('an unreadable reset is retried in an hour, not trusted', () => {
    const home = makeHome()
    expect(accounts(home, 'mark', 'B', "You've hit your weekly limit")).toContain('retry in 1h')
    expect(stateOf(home).B.exhausted_until).toBe(NOW + 3600)
  })
})

describe('the claude shim', () => {
  function shim(home: string, args: string[], extra: Record<string, string> = {}): string {
    return run(
      'bash',
      [SHIM, ...args],
      baseEnv(home, { OPS_CLAUDE_SHIM_DRY: '1', ...extra })
    ).trim()
  }
  const TOKENS = { CLAUDE_OAUTH_TOKEN_A: 'test-token-a', CLAUDE_OAUTH_TOKEN_B: 'test-token-b' }

  it('with no token behaves exactly as before: the stored login, exec', () => {
    const out = shim(makeHome(), ['--name', 'ops-x', '--remote-control', 'ops-x'])
    expect(out).toBe(
      'account=login mode=exec env_file=none args=--name ops-x --remote-control ops-x'
    )
  })

  it('prefers B, falls to A when B is exhausted, and never prints a token', () => {
    const home = makeHome()
    expect(shim(home, ['-p', 'hi'], TOKENS)).toMatch(/^account=B /)
    accounts(home, 'mark', 'B', "You've hit your weekly limit · resets Mon 12:00am")
    const out = shim(home, ['-p', 'hi'], TOKENS)
    expect(out).toMatch(/^account=A /)
    expect(out).toContain('token_var=CLAUDE_CODE_OAUTH_TOKEN')
    expect(out).not.toContain('test-token')
  })

  it('with a third account C present, prefers C, then B, then A', () => {
    const home = makeHome()
    const three = { ...TOKENS, CLAUDE_OAUTH_TOKEN_C: 'test-token-c' }
    expect(shim(home, ['-p', 'hi'], three)).toMatch(/^account=C /)
    accounts(home, 'mark', 'C', "You've hit your weekly limit · resets Mon 12:00am")
    expect(shim(home, ['-p', 'hi'], three)).toMatch(/^account=B /)
    accounts(home, 'mark', 'B', "You've hit your weekly limit · resets Mon 12:00am")
    const out = shim(home, ['-p', 'hi'], three)
    expect(out).toMatch(/^account=A /)
    expect(out).not.toContain('test-token')
  })

  it('hands Claude no account token variable but the one it runs on, whatever its letter', () => {
    const home = makeHome()
    const seen = join(home, 'seen')
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash\n{ printf 'tok=%s ' "$CLAUDE_CODE_OAUTH_TOKEN"; env | cut -d= -f1 | grep -c '^CLAUDE_OAUTH_TOKEN_'; true; } > "${seen}"\n`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    run(
      'bash',
      [SHIM, '-p', 'hi'],
      baseEnv(home, {
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
        ...TOKENS,
        CLAUDE_OAUTH_TOKEN_C: 'test-token-c',
      })
    )
    expect(readFileSync(seen, 'utf8').trim()).toBe('tok=test-token-c 0')
  })

  it('reads the tokens from ~/.claude-oauth on a workspace', () => {
    const home = makeHome()
    writeFileSync(join(home, '.claude-oauth'), "export CLAUDE_OAUTH_TOKEN_A='test-token-a'\n")
    expect(shim(home, ['-p', 'hi'])).toMatch(/^account=A /)
  })

  it('strips the line break a terminal copy leaves in a token before Claude sees it', () => {
    const home = makeHome()
    const seen = join(home, 'seen')
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash\nprintf '%s' "$CLAUDE_CODE_OAUTH_TOKEN" > "${seen}"\n`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    run(
      'bash',
      [SHIM, '-p', 'hi'],
      baseEnv(home, {
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
        CLAUDE_OAUTH_TOKEN_B: 'test-tok\nen-b\r ',
      })
    )
    expect(readFileSync(seen, 'utf8')).toBe('test-token-b')
  })

  it('run through a ~/bin symlink, still finds its helpers beside the real script', () => {
    const home = makeHome()
    mkdirSync(join(home, 'bin'), { recursive: true })
    symlinkSync(SHIM, join(home, 'bin', 'claude'))
    const out = run(
      'bash',
      [join(home, 'bin', 'claude'), '-p', 'hi'],
      baseEnv(home, { OPS_CLAUDE_SHIM_DRY: '1', ...TOKENS })
    ).trim()
    expect(out).toMatch(/^account=B /)
    expect(out).toContain('env_file=' + TOOL_ENV)
  })

  it('a token session drops Remote Control and gets a known session id', () => {
    const out = shim(
      makeHome(),
      ['--name', 'ops-x-1', '--remote-control', 'ops-x-1', 'do the task'],
      TOKENS
    )
    expect(out).toMatch(/args=--session-id [0-9a-f-]{36} --name ops-x-1 do the task$/)
    expect(out).toContain('env_file=' + TOOL_ENV)
  })

  it('in tmux, resumes the SAME conversation on the other account when the watcher asks', () => {
    const home = makeHome()
    const log = join(home, 'launches')
    // The fake Claude records which token and arguments it got, and what a tool
    // would inherit. On its first run it plays the watcher: marks its account
    // exhausted and asks for the restart.
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash
echo "token=$CLAUDE_CODE_OAUTH_TOKEN envfile=$CLAUDE_ENV_FILE a=\${CLAUDE_OAUTH_TOKEN_A:-unset} api=\${ANTHROPIC_API_KEY:-unset} args=$*" >> "${log}"
if [ ! -f "$HOME/once" ]; then
  touch "$HOME/once"
  python3 "${ACCOUNTS}" mark B "You've hit your weekly limit · resets Mon 12:00am" >/dev/null
  : > "$HOME/state/claude-panes/pane-7.restart"
  exit 143
fi
exit 0
`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    run(
      'bash',
      [SHIM, '--name', 'ops-x-1', '--remote-control', 'ops-x-1', 'do the task'],
      baseEnv(home, {
        ...TOKENS,
        ANTHROPIC_API_KEY: 'test-client-key',
        TMUX_PANE: '%7',
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
      })
    )
    const [first, second, third] = readFileSync(log, 'utf8').trim().split('\n')
    expect(third).toBeUndefined()
    expect(first).toMatch(/^token=test-token-b /)
    expect(second).toMatch(/^token=test-token-a /)
    const sid = first.match(/--session-id ([0-9a-f-]{36})/)![1]
    expect(second).toContain(`--resume ${sid}`)
    expect(second).toContain('--name ops-x-1')
    expect(second).toContain('Continue the task exactly where you left off')
    expect(second).not.toContain('do the task')
    expect(second).not.toContain('--remote-control')
    for (const line of [first, second]) {
      expect(line).toContain(`envfile=${TOOL_ENV}`)
      expect(line).toContain('a=unset')
      expect(line).toContain('api=unset')
    }
    // The pane's registration is cleaned up when the session ends.
    expect(existsSync(join(home, 'state', 'claude-panes', 'pane-7'))).toBe(false)
  })
})

describe('the claude shim on a client workspace: whatever code starts runs on the client key (2026-12-11)', () => {
  // A made-up key, as the entrypoint writes it into ~/.ops-secrets from OPS_TOOL_ANTHROPIC_API_KEY. A
  // Machine is a client workspace because that file holds a key, never because of its name.
  const KEY = 'sk-ant-api03-test-client-key-0123456789'
  const FP = KEY.slice(-20)
  const ALL_TOKENS = {
    CLAUDE_OAUTH_TOKEN_A: 'test-token-a',
    CLAUDE_OAUTH_TOKEN_B: 'test-token-b',
    CLAUDE_OAUTH_TOKEN_Q: 'test-token-q',
    CLAUDE_CODE_OAUTH_TOKEN: 'test-token-env',
    ANTHROPIC_AUTH_TOKEN: 'test-bearer',
  }
  function clientHome(): string {
    const home = makeHome()
    writeFileSync(
      join(home, '.ops-secrets'),
      `export OPS_SEAT_APP=seat-x\nexport ANTHROPIC_API_KEY=${KEY}\n`
    )
    // Variations it was not built from: the Machine still holds the subscription tokens, and a
    // stored login's config file has the key marked rejected by a person earlier.
    writeFileSync(join(home, '.claude-oauth'), "export CLAUDE_OAUTH_TOKEN_C='test-token-c'\n")
    writeFileSync(
      join(home, '.claude.json'),
      JSON.stringify({
        oauthAccount: { emailAddress: 'x' },
        customApiKeyResponses: { approved: [], rejected: [FP] },
      })
    )
    return home
  }
  function recorder(home: string): string {
    const seen = join(home, 'seen')
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash\n{ printf 'key=%s envfile=%s args=%s\\n' "$ANTHROPIC_API_KEY" "$CLAUDE_ENV_FILE" "$*"; env | cut -d= -f1 | grep -E 'OAUTH|AUTH_TOKEN' || true; } > "${seen}"\n`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    return seen
  }

  it('an interactive session runs on the key alone, approved, with every token gone and no failover', () => {
    const home = clientHome()
    const seen = recorder(home)
    run(
      'bash',
      [SHIM, '--name', 'ops-x-1', '--remote-control', 'ops-x-1', 'do the task'],
      baseEnv(home, {
        ...ALL_TOKENS,
        TMUX_PANE: '%7',
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
      })
    )
    const lines = readFileSync(seen, 'utf8').trim().split('\n')
    expect(lines).toEqual([`key=${KEY} envfile=${TOOL_ENV} args=--name ops-x-1 do the task`])
    // The approval Claude reads before it uses the key: added, taken out of rejected, the rest kept.
    const conf = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'))
    expect(conf.customApiKeyResponses).toEqual({ approved: [FP], rejected: [] })
    expect(conf.oauthAccount).toEqual({ emailAddress: 'x' })
    // No pane is registered: the watcher has nothing to move.
    expect(existsSync(join(home, 'state', 'claude-panes', 'pane-7'))).toBe(false)
  })

  it('print mode runs on the key too, and the config dir Claude is given gets the approval', () => {
    const home = clientHome()
    const seen = recorder(home)
    const cfg = join(home, 'cfg')
    mkdirSync(cfg)
    run(
      'bash',
      [SHIM, '-p', 'hi'],
      baseEnv(home, {
        ...ALL_TOKENS,
        CLAUDE_CONFIG_DIR: cfg,
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
      })
    )
    expect(readFileSync(seen, 'utf8').trim()).toBe(`key=${KEY} envfile=${TOOL_ENV} args=-p hi`)
    expect(
      JSON.parse(readFileSync(join(cfg, '.claude.json'), 'utf8')).customApiKeyResponses.approved
    ).toEqual([FP])
  })

  it('refuses to start a session it could not approve the key for, rather than fall to the login', () => {
    const home = clientHome()
    const seen = recorder(home)
    writeFileSync(join(home, '.claude.json'), '{not json')
    expect(() =>
      run(
        'bash',
        [SHIM, '--name', 'ops-x-1'],
        baseEnv(home, { OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude') })
      )
    ).toThrow()
    expect(existsSync(seen)).toBe(false)
  })

  it('says so in its dry launch, names only, and lists no account', () => {
    const home = clientHome()
    const out = run(
      'bash',
      [SHIM, '-p', 'hi'],
      baseEnv(home, { OPS_CLAUDE_SHIM_DRY: '1', ...ALL_TOKENS })
    ).trim()
    expect(out).toBe(
      `account=client-key mode=exec env_file=${TOOL_ENV} key_var=ANTHROPIC_API_KEY token_var=none print=1 args=-p hi`
    )
    expect(out).not.toContain('test-')
    expect(
      run('bash', [SHIM], baseEnv(home, { OPS_CLAUDE_LIST_ACCOUNTS: '1', ...ALL_TOKENS })).trim()
    ).toBe('')
  })

  it('a client workspace that has lost its key is refused, whatever tokens it still holds', () => {
    const home = makeHome()
    writeFileSync(join(home, '.ops-secrets'), 'export OPS_SEAT_APP=seat-x\n') // the key is gone
    writeFileSync(join(home, '.claude-oauth'), "export CLAUDE_OAUTH_TOKEN_C='test-token-c'\n")
    const marker = join(home, 'smd-ops-workspace')
    writeFileSync(marker, 'some-client\n')
    const seen = recorder(home)
    const env = baseEnv(home, {
      ...ALL_TOKENS,
      SMD_OPS_WORKSPACE_MARKER: marker,
      OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
    })
    for (const args of [
      ['-p', 'hi'],
      ['--name', 'ops-x-1'],
    ]) {
      const r = spawnSync('bash', [SHIM, ...args], { env, encoding: 'utf8' })
      expect(r.status).toBe(3)
      expect(r.stderr).toContain('refused')
      expect(r.stderr).not.toContain('test-')
    }
    expect(existsSync(seen)).toBe(false) // Claude never started, on no token
    expect(
      spawnSync('bash', [SHIM], { env: { ...env, OPS_CLAUDE_SHIM_DRY: '1' }, encoding: 'utf8' })
        .status
    ).toBe(3)
    expect(run('bash', [SHIM], { ...env, OPS_CLAUDE_LIST_ACCOUNTS: '1' }).trim()).toBe('')
  })

  it('a tools secrets file with no key is not a client workspace: the accounts, as before', () => {
    const home = makeHome()
    writeFileSync(join(home, '.ops-secrets'), 'export OPS_SEAT_APP=seat-x\n')
    const out = run(
      'bash',
      [SHIM, '-p', 'hi'],
      baseEnv(home, { OPS_CLAUDE_SHIM_DRY: '1', CLAUDE_OAUTH_TOKEN_B: 'test-token-b' })
    ).trim()
    expect(out).toMatch(/^account=B /)
  })
})

describe('hand work on a client workspace runs on the plan accounts (2026-12-13)', () => {
  const KEY = 'sk-ant-api03-test-client-key-0123456789'
  const PTY = 'import os,pty,sys; sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))'
  const SELFTEST = join(BIN, 'ops-selftest')
  const HAND = { OPS_HAND_WORK: '1', TMUX_PANE: '%7' }
  const TOKENS_FILE =
    "export CLAUDE_OAUTH_TOKEN_A='test-token-a'\nexport CLAUDE_OAUTH_TOKEN_B='test-token-b'\n"

  function workspace(opts: { key?: boolean; tokens?: boolean } = {}): string {
    const home = makeHome()
    writeFileSync(
      join(home, '.ops-secrets'),
      opts.key === false ? 'export OPS_SEAT_APP=seat-x\n' : `export ANTHROPIC_API_KEY=${KEY}\n`
    )
    writeFileSync(join(home, 'marker'), 'some-client\n')
    if (opts.tokens !== false) {
      writeFileSync(join(home, '.claude-oauth'), TOKENS_FILE, { mode: 0o600 })
    }
    return home
  }
  function env(home: string, extra: Record<string, string> = {}): NodeJS.ProcessEnv {
    return baseEnv(home, { SMD_OPS_WORKSPACE_MARKER: join(home, 'marker'), ...extra })
  }
  /** Run a command in a terminal of its own, as a tmux pane gives it. */
  function inTerminal(cmd: string[], e: NodeJS.ProcessEnv) {
    const r = spawnSync('python3', ['-c', PTY, ...cmd], { env: e, encoding: 'utf8', input: '' })
    return { status: r.status, out: r.stdout.replace(/\r/g, '').trim() }
  }
  const dry = (home: string, args: string[], extra: Record<string, string>) =>
    inTerminal(['bash', SHIM, ...args], env(home, { OPS_CLAUDE_SHIM_DRY: '1', ...extra })).out

  it('a marked session in a tmux terminal gets an account; take any one condition away and it gets the key', () => {
    const home = workspace()
    const session = ['--name', 'ops-x-1', '--remote-control', 'ops-x-1', 'do the task']
    expect(dry(home, session, HAND)).toMatch(/^account=B mode=run /)
    expect(dry(home, session, HAND)).not.toContain('test-token')
    // No marker; another value of it; no tmux; started from inside Claude.
    expect(dry(home, session, { TMUX_PANE: '%7' })).toMatch(/^account=client-key /)
    expect(dry(home, session, { ...HAND, OPS_HAND_WORK: '0' })).toMatch(/^account=client-key /)
    expect(dry(home, session, { OPS_HAND_WORK: '1' })).toMatch(/^account=client-key /)
    expect(dry(home, session, { ...HAND, CLAUDECODE: '1' })).toMatch(/^account=client-key /)
    // No terminal.
    expect(
      run('bash', [SHIM, ...session], env(home, { OPS_CLAUDE_SHIM_DRY: '1', ...HAND }))
    ).toMatch(/^account=client-key /)
    // Not a plain session: print mode however it is spelled, a subcommand, a flag nobody listed.
    for (const args of [
      ['-p', 'hi'],
      ['--name', 'x', '--print', 'hi'],
      ['-cp', 'hi'],
      ['--print=hi'],
      ['mcp', 'list'],
      ['--some-new-flag'],
    ]) {
      expect(dry(home, args, HAND), args.join(' ')).toMatch(/^account=client-key /)
    }
  })

  it('moves to the next account at a limit, and nothing the session starts can stay on one', () => {
    const home = workspace()
    const log = join(home, 'launches')
    // The fake Claude says what it got, then starts claude -p and a second marked-looking session
    // the way its Bash tool would (after CLAUDE_ENV_FILE), and as a hook would (its own environment).
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash
echo "tok=\${CLAUDE_CODE_OAUTH_TOKEN:-unset} key=\${ANTHROPIC_API_KEY:-unset} bearer=\${ANTHROPIC_AUTH_TOKEN:-unset} marker=\${OPS_HAND_WORK:-unset} args=$*" >> "${log}"
[ -n "$NESTED" ] && exit 0
export NESTED=1
if [ ! -f "$HOME/once" ]; then
  touch "$HOME/once"
  python3 "${ACCOUNTS}" mark B "You've hit your weekly limit · resets Mon 12:00am" >/dev/null
  : > "$HOME/state/claude-panes/pane-7.restart"
  exit 143
fi
bash "${SHIM}" --name hook
( . "$CLAUDE_ENV_FILE"; bash "${SHIM}" -p tool; bash "${SHIM}" --name tool )
`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    const r = inTerminal(
      ['bash', SHIM, '--name', 'ops-x-1', 'do the task'],
      env(home, {
        ...HAND,
        ANTHROPIC_API_KEY: KEY,
        ANTHROPIC_AUTH_TOKEN: 'test-bearer',
        OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude'),
      })
    )
    expect(r.status).toBe(0)
    const [first, second, ...nested] = readFileSync(log, 'utf8').trim().split('\n')
    expect(first).toMatch(/^tok=test-token-b key=unset bearer=unset marker=unset /)
    expect(second).toMatch(/^tok=test-token-a key=unset bearer=unset marker=unset /)
    expect(second).toContain(`--resume ${first.match(/--session-id ([0-9a-f-]{36})/)![1]}`)
    expect(nested).toEqual(
      ['--name hook', '-p tool', '--name tool'].map(
        (args) => `tok=unset key=${KEY} bearer=unset marker=unset args=${args}`
      )
    )
  })

  it('with no token, or every account spent, runs on the key and says so once, on screen and in the log', () => {
    for (const why of [
      'no plan account token is on it',
      'every plan account is at its usage limit',
    ]) {
      const spent = why.startsWith('every')
      const home = workspace({ tokens: spent })
      // A stored order that names the login must not bring it back on a client workspace.
      writeFileSync(join(home, '.claude-account-order'), 'login B A\n')
      if (spent) {
        accounts(home, 'mark', 'A', "You've hit your weekly limit · resets Mon 12:00am")
        accounts(home, 'mark', 'B', "You've hit your weekly limit · resets Wed 12:00am")
      }
      const seen = join(home, 'seen')
      writeFileSync(
        join(home, 'fakebin', 'real-claude'),
        `#!/bin/bash\necho "tok=\${CLAUDE_CODE_OAUTH_TOKEN:-unset} key=$ANTHROPIC_API_KEY" > "${seen}"\n`
      )
      chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
      const r = inTerminal(
        ['bash', SHIM, '--name', 'ops-x-1'],
        env(home, { ...HAND, OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude') })
      )
      const line = `hand work on this workspace runs on the client's own API key: ${why}`
      expect(r.out).toBe(`claude (ops shim): ${line}`)
      expect(readFileSync(join(home, 'logs', 'claude-failover.log'), 'utf8')).toContain(line)
      expect(readFileSync(seen, 'utf8').trim()).toBe(`tok=unset key=${KEY}`)
      expect(existsSync(join(home, 'state', 'claude-panes', 'pane-7'))).toBe(false)
    }
  })

  it('a workspace that has lost its key still opens hand work on an account, and nothing else', () => {
    const home = workspace({ key: false })
    expect(dry(home, ['--name', 'x'], HAND)).toMatch(/^account=B /)
    const plain = inTerminal(['bash', SHIM, '--name', 'x'], env(home, { TMUX_PANE: '%7' }))
    expect(plain.status).toBe(3)
    const bare = workspace({ key: false, tokens: false })
    const none = inTerminal(['bash', SHIM, '--name', 'x'], env(bare, HAND))
    expect(none.status).toBe(3)
    expect(none.out).toContain('cannot start')
  })

  it('lists its accounts to the limit watcher and none to the work runner', () => {
    const home = workspace()
    const list = (how: string) =>
      run('bash', [SHIM], env(home, { OPS_CLAUDE_LIST_ACCOUNTS: how })).trim()
    expect(list('hand-work')).toBe('B A')
    expect(list('1')).toBe('')
  })

  it('ops-start marks its own session, and not the shell it leaves behind', () => {
    const home = workspace()
    for (const d of ['dev/ss-console', 'dev/engagements/.git', '.venvs/tools/bin', 'inbox']) {
      mkdirSync(join(home, d), { recursive: true })
    }
    const log = join(home, 'launches')
    const script = (path: string, body: string) => {
      writeFileSync(path, `#!/bin/bash\n${body}\n`)
      chmodSync(path, 0o755)
    }
    script(join(home, 'fakebin', 'gh'), 'exit 0')
    script(join(home, 'fakebin', 'git'), 'exit 0')
    script(join(home, '.venvs/tools/bin/python'), 'exit 0')
    script(join(home, 'shim'), `echo "claude marker=\${OPS_HAND_WORK:-unset} $2" >> "${log}"`)
    writeFileSync(
      join(home, '.bash_profile'),
      `echo "shell marker=\${OPS_HAND_WORK:-unset}" >> "${log}"\n`
    )
    const e = env(home, { OPS_CLAUDE_SHIM: join(home, 'shim') })
    run('bash', [join(BIN, 'ops-start')], e) // a plain attach
    writeFileSync(join(home, 'inbox', 'pending-20261213T000000-42.md'), 'a task\n')
    run('bash', [join(BIN, 'ops-start')], e) // a task
    expect(readFileSync(log, 'utf8').trim().split('\n')).toEqual([
      expect.stringMatching(/^claude marker=1 ops-/),
      'shell marker=unset',
      expect.stringMatching(/^claude marker=1 ops-.*-42$/),
      'shell marker=unset',
    ])
  })

  it('the selftest proves each kind of launch, and fails when hand work reaches no account', () => {
    const selftest = (home: string) =>
      spawnSync('bash', [SELFTEST, '--claude'], {
        env: env(home, { OPS_SELFTEST_BIN: BIN }),
        encoding: 'utf8',
      })
    const good = selftest(workspace())
    expect(good.stdout.trim().split('\n')).toEqual([
      "PASS claude runs on the client's own key (API billing), no account token",
      "PASS claude -p runs on the client's key, hand-work marker or not",
      "PASS a claude started from inside a hand-work session runs on the client's key",
      'PASS a hand-work session runs on plan account B',
      'PASS the plan account tokens are readable by ops alone',
    ])
    expect(good.status).toBe(0)
    const none = selftest(workspace({ tokens: false }))
    expect(none.status).toBe(1)
    expect(none.stdout).toContain('FAIL a hand-work session does not reach a plan account')
    const open = workspace()
    chmodSync(join(open, '.claude-oauth'), 0o644)
    expect(selftest(open).stdout).toContain('is readable beyond ops')
  })

  it('the entrypoint writes the tokens for the shim alone, and removes the file when there are none', () => {
    const home = makeHome()
    const entry = readFileSync(join(BIN, '..', 'entrypoint.sh'), 'utf8')
    const block = entry.slice(
      entry.indexOf('oauth_vars=$('),
      entry.indexOf("# The ops user's crontab is kept on the volume")
    )
    const boot = (extra: Record<string, string>) =>
      run('bash', ['-c', `set -euo pipefail; chown() { :; }; ${block}`], {
        ...baseEnv(home, extra),
        HOME_DIR: home,
        OPS_WORKSPACE: 'some-client',
        OPS_TOOL_ANTHROPIC_API_KEY: KEY,
      })
    const file = join(home, '.claude-oauth')
    boot({ CLAUDE_OAUTH_TOKEN_A: 'test-tok\nen-a', CLAUDE_OAUTH_TOKEN_Q: 'test-token-q' })
    expect(readFileSync(file, 'utf8')).toBe(
      'export CLAUDE_OAUTH_TOKEN_A=test-token-a\nexport CLAUDE_OAUTH_TOKEN_Q=test-token-q\n'
    )
    expect(statSync(file).mode & 0o777).toBe(0o600)
    boot({})
    expect(existsSync(file)).toBe(false)
  })

  it('ops-workspace accounts stages the tokens and writes the live file, printing names only', () => {
    const home = makeHome()
    const got = join(home, 'got')
    writeFileSync(
      join(home, 'fakebin', 'fly'),
      `#!/bin/bash
case "$*" in
  "secrets import"*) sed 's/^/import /' >> "${got}" ;;
  *LIST_ACCOUNTS=hand-work*) echo "B A" ;;
  "ssh console"*) sed 's/^/live /' >> "${got}" ;;
esac
echo "argv $*" >> "${got}"
`
    )
    chmodSync(join(home, 'fakebin', 'fly'), 0o755)
    const reg = join(home, 'workspaces.json')
    writeFileSync(
      reg,
      JSON.stringify({ workspaces: { 'some-client': { app: 'ops-x', seat_app: 'seat-x' } } })
    )
    const out = run(
      'bash',
      [join(BIN, 'ops-workspace'), 'accounts', 'some-client'],
      baseEnv(home, {
        OPS_WORKSPACES_JSON: reg,
        OPS_WS_IN_VAULT: '1',
        ANTHROPIC_API_KEY__SOME_CLIENT: KEY,
        CRANE_CONTEXT_KEY: 'test-crane',
        CLAUDE_OAUTH_TOKEN_A: 'test-token-a',
        CLAUDE_OAUTH_TOKEN_B: 'test-tok\nen-b',
      })
    )
    expect(out).toContain('accounts in order: B A')
    expect(out).not.toContain('test-')
    const lines = readFileSync(got, 'utf8').trim().split('\n')
    expect(lines).toContain('import CLAUDE_OAUTH_TOKEN_B=test-token-b')
    expect(lines).toContain('live export CLAUDE_OAUTH_TOKEN_B=test-token-b')
    expect(lines.filter((l) => l.startsWith('argv')).join('\n')).not.toContain('test-')
  })
})

describe('an account added to a running Machine', () => {
  it('a live tmux session restarts onto it, read from ~/.claude-oauth at the restart', () => {
    const home = makeHome()
    const log = join(home, 'launches')
    writeFileSync(join(home, '.claude-oauth'), "export CLAUDE_OAUTH_TOKEN_B='test-token-b'\n")
    // First run: B hits its limit and, meanwhile, C's token is written to the
    // Machine (what ops-workspace accounts does). The restart must land on C.
    writeFileSync(
      join(home, 'fakebin', 'real-claude'),
      `#!/bin/bash
echo "token=$CLAUDE_CODE_OAUTH_TOKEN $(grep -x 'reloads=1' "$HOME/state/claude-panes/pane-7")" >> "${log}"
if [ ! -f "$HOME/once" ]; then
  touch "$HOME/once"
  python3 "${ACCOUNTS}" mark B "You've hit your weekly limit · resets Mon 12:00am" >/dev/null
  printf "export CLAUDE_OAUTH_TOKEN_B='test-token-b'\\nexport CLAUDE_OAUTH_TOKEN_C='test-token-c'\\n" > "$HOME/.claude-oauth"
  : > "$HOME/state/claude-panes/pane-7.restart"
  exit 143
fi
exit 0
`
    )
    chmodSync(join(home, 'fakebin', 'real-claude'), 0o755)
    run(
      'bash',
      [SHIM, '--name', 'ops-x-1', 'do the task'],
      baseEnv(home, { TMUX_PANE: '%7', OPS_CLAUDE_BIN: join(home, 'fakebin', 'real-claude') })
    )
    const lines = readFileSync(log, 'utf8').trim().split('\n')
    expect(lines).toEqual(['token=test-token-b reloads=1', 'token=test-token-c reloads=1'])
  })

  it('the shim lists the Machine accounts by name for the watcher', () => {
    const home = makeHome()
    writeFileSync(
      join(home, '.claude-oauth'),
      "export CLAUDE_OAUTH_TOKEN_A='a'\nexport CLAUDE_OAUTH_TOKEN_C='c'\n"
    )
    const out = run('bash', [SHIM], baseEnv(home, { OPS_CLAUDE_LIST_ACCOUNTS: '1' })).trim()
    expect(out).toBe('C A')
  })
})

describe('ops-tool-env: what every tool command sources', () => {
  it('keeps the workspace secrets and removes every Claude account token', () => {
    const home = makeHome()
    writeFileSync(join(home, '.ops-secrets'), "export ANTHROPIC_API_KEY='test-client-key'\n")
    const out = run(
      'bash',
      ['-c', `. "${TOOL_ENV}"; env | cut -d= -f1 | sort`],
      baseEnv(home, {
        CLAUDE_CODE_OAUTH_TOKEN: 'x',
        CLAUDE_OAUTH_TOKEN_A: 'x',
        CLAUDE_OAUTH_TOKEN_B: 'x',
        CLAUDE_OAUTH_TOKEN_C: 'x',
        CLAUDE_OAUTH_TOKEN_Q: 'x',
      })
    )
    expect(out).toContain('ANTHROPIC_API_KEY')
    expect(out).not.toMatch(/OAUTH_TOKEN/)
  })
})

describe('ops-claude-failover: the watcher', () => {
  function register(home: string, account: string, reloads = true): void {
    const sleeper = spawn('sleep', ['60'])
    kids.push(sleeper)
    mkdirSync(join(home, 'state', 'claude-panes'), { recursive: true })
    writeFileSync(
      join(home, 'state', 'claude-panes', 'pane-7'),
      `pid=${sleeper.pid}\npane=%7\naccount=${account}\nsid=abc\naccounts=B A\nstarted=${NOW}\n` +
        (reloads ? 'reloads=1\n' : '')
    )
  }
  const watch = (home: string) => run('bash', [WATCHER], baseEnv(home, { OPS_FAILOVER_DRY: '1' }))

  it('moves a window stuck at the limit to the other account, after confirming it is stuck', () => {
    const home = makeHome()
    register(home, 'B')
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN)
    const first = watch(home)
    expect(first).toContain('confirming next run')
    expect(first).not.toContain('would: restart')
    const second = watch(home)
    expect(second).toContain('would: restart pane %7 on A')
    expect(stateOf(home).B.exhausted_until).toBe(Date.UTC(2026, 10, 9, 7, 0) / 1000)
  })

  it('rescues a session opened before an account was added: moves it to the new one', () => {
    const home = makeHome()
    register(home, 'B') // registered with the old list, "B A"
    accounts(home, 'mark', 'A', "You've hit your weekly limit · resets Wed 12:00am")
    writeFileSync(
      join(home, '.claude-oauth'),
      "export CLAUDE_OAUTH_TOKEN_A='a'\nexport CLAUDE_OAUTH_TOKEN_B='b'\nexport CLAUDE_OAUTH_TOKEN_C='c'\n"
    )
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN)
    watch(home)
    const out = watch(home)
    expect(out).toContain('would: restart pane %7 on C')
    expect(out).not.toContain('would page')
  })

  it('does not restart a window whose old shim cannot reach the new account; says how to move it', () => {
    const home = makeHome()
    register(home, 'B', false) // a pre-2026-11-21 shim: no reloads=1
    accounts(home, 'mark', 'A', "You've hit your weekly limit · resets Wed 12:00am")
    writeFileSync(
      join(home, '.claude-oauth'),
      "export CLAUDE_OAUTH_TOKEN_A='a'\nexport CLAUDE_OAUTH_TOKEN_B='b'\nexport CLAUDE_OAUTH_TOKEN_C='c'\n"
    )
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN)
    watch(home)
    const out = watch(home)
    expect(out).not.toContain('would: restart')
    expect(out).toContain('claude --resume abc')
    expect(watch(home)).not.toContain('claude --resume abc') // said once, not every minute
  })

  it('leaves a working session alone even when it prints the words', () => {
    const home = makeHome()
    register(home, 'B')
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN + '\nworking 1')
    watch(home)
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN + '\nworking 2')
    expect(watch(home)).not.toContain('would: restart')
    expect(existsSync(join(home, 'state', 'claude-accounts.json'))).toBe(false)
  })

  it('ignores limits that are not the account’s (spend, fast mode)', () => {
    const home = makeHome()
    register(home, 'B')
    writeFileSync(join(home, 'screen.txt'), "You've hit your monthly spend limit · resets Dec 1")
    watch(home)
    expect(watch(home)).toBe('')
    writeFileSync(join(home, 'screen.txt'), "You've hit your fast limit · resets 3:45pm")
    watch(home)
    expect(watch(home)).toBe('')
  })

  // 2026-11-19: this exact line sat on every workspace pane, and the blanket
  // "spend" drop discarded it, so no pane failed over. It names the account's
  // weekly limit resetting, so it is the account's limit.
  it('fails over on a spend notice that names the weekly limit resetting', () => {
    const home = makeHome()
    register(home, 'B')
    writeFileSync(
      join(home, 'screen.txt'),
      "  ⎿  You've hit your monthly spend limit · your weekly limit resets Nov 20, 11pm"
    )
    expect(watch(home)).toContain('confirming next run')
    expect(watch(home)).toContain('would: restart pane %7 on A')
    expect(stateOf(home).B.exhausted_until).toBe(Date.UTC(2026, 10, 21, 6, 0) / 1000)
  })

  it('with every account spent, pages once and does not restart', () => {
    const home = makeHome()
    register(home, 'B')
    accounts(home, 'mark', 'A', "You've hit your session limit · resets 3:45pm")
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN)
    watch(home)
    const second = watch(home)
    expect(second).toContain(
      'would page: every Claude account on this Machine is at its usage limit'
    )
    expect(second).toContain('A resets Sun 2026-11-08 15:45')
    expect(second).toContain('B resets Mon 2026-11-09 00:00')
    expect(second).not.toContain('would: restart')
    expect(watch(home)).not.toContain('would page')
  })

  it('does nothing for a session on the stored login (no tokens on this Machine)', () => {
    const home = makeHome()
    register(home, 'login')
    writeFileSync(join(home, 'screen.txt'), LIMIT_SCREEN)
    watch(home)
    expect(watch(home)).toBe('')
  })
})
