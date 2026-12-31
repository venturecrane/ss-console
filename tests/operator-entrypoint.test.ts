/**
 * Regression guard: the customer-Machine entrypoint must launch the Workspace
 * broker under a ROOT respawn supervisor (OP-P1-4 follow-up).
 *
 * The broker is the second principal that BOTH the Google capability path AND the
 * append-only audit_append path depend on. If it dies mid-run with no supervisor,
 * audit silently fails OPEN and Google capability stops — with no signal. Only a
 * root process can re-`setpriv` a fresh broker to uid workspace-broker, so the
 * supervisor MUST be forked while the entrypoint is still root, before it
 * exec-drops to the hermes gateway.
 *
 * These assertions lock that shape so a future edit can't quietly regress the
 * broker back to an un-supervised one-shot background launch.
 *
 * @see operator/templates/entrypoint.sh
 * @see docs/security/operator-threat-model.md  (§9 — WS5 / OP-P1-4)
 */

import { describe, it, expect } from 'vitest'
import { spawnSync } from 'child_process'
import {
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  readlinkSync,
  renameSync,
  symlinkSync,
  writeFileSync,
} from 'fs'
import { tmpdir } from 'os'
import { join, resolve } from 'path'
import { readSeatScript } from './_support/seat-layout'

const ENTRYPOINT = readSeatScript('operator/templates/entrypoint.sh')

// Strip `#`-comment lines so assertions match executable content only — the
// supervisor's rationale comments deliberately NAME the failure mode.
const ENTRYPOINT_CODE = ENTRYPOINT.split('\n')
  .filter((l) => !/^\s*#/.test(l))
  .join('\n')

// ADR 0100: the boot work every kind of work shares (authored kinds of work, the chronology firm config
// and controls, the run dir and its bind mount) is sourced from entrypoint-work-kinds.sh.
const KINDS_CODE = readSeatScript('operator/templates/entrypoint-work-kinds.sh')
  .split('\n')
  .filter((l) => !/^\s*#/.test(l))
  .join('\n')
const BOOT_CODE = `${ENTRYPOINT_CODE}\n${KINDS_CODE}`

describe('Operator customer Machine entrypoint — broker respawn supervisor', () => {
  it('defines the broker launch once, as a reusable function', () => {
    expect(ENTRYPOINT_CODE).toMatch(/launch_broker\(\)\s*\{/)
    // The broker module is referenced exactly once (inside the function), so the
    // supervisor is the sole launch site — no parallel un-supervised copy.
    const hits = ENTRYPOINT_CODE.match(/-m\s+workspace_broker\.server/g) ?? []
    expect(hits.length, 'broker should be launched from exactly one site').toBe(1)
  })

  it('runs the broker under a backgrounded while-true respawn loop', () => {
    // A subshell loop that re-invokes launch_broker forever, backgrounded so the
    // parent can proceed to the socket-wait and the exec-drop.
    expect(ENTRYPOINT_CODE).toMatch(/while\s+true;?\s*do[\s\S]*?launch_broker[\s\S]*?done\s*\)\s*&/)
    expect(ENTRYPOINT_CODE).toMatch(/SUPERVISOR_PID=\$!/)
  })

  it('never launches the broker as an un-supervised one-shot background job', () => {
    // The exact regression this guards: `... workspace_broker.server &` outside
    // the supervised loop, which can't be respawned after death.
    expect(
      /workspace_broker\.server\s*&/.test(ENTRYPOINT_CODE),
      'broker must not be backgrounded directly; only the supervisor subshell is backgrounded'
    ).toBe(false)
  })

  it('forks the supervisor while still root, BEFORE dropping to the hermes gateway', () => {
    const supervisorIdx = ENTRYPOINT_CODE.indexOf('SUPERVISOR_PID=$!')
    const hermesExec = ENTRYPOINT_CODE.search(/^smd_supervise$/m)
    expect(supervisorIdx, 'supervisor must be present').toBeGreaterThan(-1)
    expect(hermesExec, 'hermes exec-drop must be present').toBeGreaterThan(-1)
    expect(
      supervisorIdx < hermesExec,
      'the supervisor must be forked before the exec-drop to hermes (else it would not be root)'
    ).toBe(true)
  })

  it('preserves the gateway PID into each respawn (SO_PEERCRED gate survives)', () => {
    // The broker admits only the gateway PID; respawns must carry the same
    // SMD_GATEWAY_PID (the entrypoint PID, preserved across the exec).
    expect(ENTRYPOINT_CODE).toMatch(/SMD_GATEWAY_PID=["']?\$\{SMD_GATEWAY_PID\}/)
  })

  it('tears down the supervisor (not a stale broker PID) if the socket never appears', () => {
    // KILL: the loop ignores TERM since 2026-10-20 so the broker survives tini -g.
    expect(ENTRYPOINT_CODE).toMatch(/kill\s+-KILL\s+"\$\{SUPERVISOR_PID\}"/)
    // The old BROKER_PID variable is gone — the supervised loop owns the lifecycle.
    expect(/BROKER_PID=/.test(ENTRYPOINT_CODE)).toBe(false)
  })
})

/**
 * Regression guard: the ADR 0085 establishment spool and root intake launch
 * (ss#2161/#2162).
 *
 * The spool is the trust boundary an admin-instructed voice/shape submission
 * crosses: broker-written staging/runs, root-written results, hermes denied at
 * every level. Every directory must be EXPLICITLY owned and moded — a
 * default-moded ancestor silently widens the whole tree (the spec_applier
 * _harden_ancestors incident). The intake launch must be import-gated so a
 * lagging overlay pin degrades to a loud "not launched" line, never a broken
 * boot.
 */
describe('Operator customer Machine entrypoint — ADR 0085 establishment spool + intake', () => {
  it('creates every spool directory with an explicit owner and mode (no mkdir -p defaults)', () => {
    expect(ENTRYPOINT_CODE).toMatch(
      /install -d -o root -g workspace-broker -m 0750 "\$\{ESTABLISH_SPOOL_DIR\}"/
    )
    for (const child of ['staging', 'runs', 'results']) {
      expect(ENTRYPOINT_CODE).toMatch(
        new RegExp(
          `install -d -o root -g workspace-broker -m 0770 "\\$\\{ESTABLISH_SPOOL_DIR\\}/${child}"`
        )
      )
    }
    // The spool must never be created by a bare mkdir, whose mode is umask luck.
    expect(/mkdir[^\n]*establish-spool/.test(ENTRYPOINT_CODE)).toBe(false)
  })

  it('places the spool OUTSIDE the agent home, which goes 0700 mid-boot', () => {
    // The Hermes gateway chmods /opt/data to 0700 after the entrypoint has
    // granted its group-traverse, so a spool under that tree is reachable by
    // root (every health signal looks fine) and unreachable by the
    // workspace-broker uid that must create staging sets and run dirs. The
    // spool's own dirs are correct at 0770; the ANCESTOR severs them.
    // Live-caught on hermes-pilot-smokeball 2026-08-02, first establishment
    // call: PermissionError on .../establish-spool/staging. Falsifier: this
    // test fails on the pre-fix /opt/data path.
    const m = ENTRYPOINT_CODE.match(/ESTABLISH_SPOOL_DIR="([^"]+)"/)
    expect(m, 'ESTABLISH_SPOOL_DIR must be set').not.toBeNull()
    expect(m![1].startsWith('/opt/data')).toBe(false)
    expect(m![1]).toBe('/var/lib/smd-establish-spool')
  })

  it('exports the spool path and carries it into the broker env allowlist', () => {
    expect(ENTRYPOINT_CODE).toMatch(/export SMD_ESTABLISH_SPOOL_DIR="\$\{ESTABLISH_SPOOL_DIR\}"/)
    // launch_broker runs env -i with a fixed allowlist; the spool var must be
    // named there or the broker boots establishment-disabled forever.
    const launchFn = ENTRYPOINT_CODE.slice(
      ENTRYPOINT_CODE.indexOf('launch_broker()'),
      ENTRYPOINT_CODE.indexOf('-m workspace_broker.server')
    )
    expect(launchFn).toMatch(/SMD_ESTABLISH_SPOOL_DIR="\$\{SMD_ESTABLISH_SPOOL_DIR\}"/)
  })

  it('launches the root intake under an import-gated respawn loop, before the exec-drop', () => {
    // Gated: a lagging overlay (no establish_intake module) must degrade to
    // "not launched", never a broken boot.
    // ADR 0100: it runs in the one root poller process, whose launch is gated
    // on importing every loop it runs, establish_intake among them.
    expect(ENTRYPOINT_CODE).toMatch(
      /python -c "import root_pollers,[^"]*\bestablish_intake\b[^"]*"/
    )
    expect(ENTRYPOINT_CODE).not.toMatch(/-m establish_intake/)
    const launchIdx = ENTRYPOINT_CODE.indexOf('smd_root_poller root_pollers')
    const hermesExec = ENTRYPOINT_CODE.search(/^smd_supervise$/m)
    expect(launchIdx).toBeGreaterThan(-1)
    expect(
      launchIdx < hermesExec,
      'the intake must be forked while still root (it holds the R2 write credential)'
    ).toBe(true)
  })

  it('says so loudly when the intake is NOT launched', () => {
    expect(ENTRYPOINT_CODE).toMatch(/Root establishment intake NOT launched/)
  })
})

/**
 * ss#2614 (routine 11): the chronology runner daemon. Same invariants as the
 * appliers — forked while still root, under an import-gated respawn loop, and
 * loud when it is not launched — plus the tree it depends on: a root-owned
 * queue the broker uid can write, a root-only jobs dir, both reached through a
 * bind mount (the /opt/data mid-boot chmod severs a child dir's group
 * traverse, the audit-ledger lesson), the queue path carried into the broker's
 * env -i allowlist, and the firm config fetched from the vault fail-static.
 */
describe('entrypoint.sh: the chronology runner daemon (ss#2614)', () => {
  it('converges the queue and jobs dirs with explicit owners and modes, then binds them', () => {
    expect(BOOT_CODE).toMatch(
      /install -d -o root -g workspace-broker -m 0770 "\$\{TASKS_DATA_DIR\}\/queue"/
    )
    expect(BOOT_CODE).toMatch(
      // 0710 group jobs: the driver child traverses to its own task dir but
      // cannot list or open siblings (live-caught 2026-08-31 at 0700).
      /install -d -o root -g tasks -m 0710 "\$\{TASKS_DATA_DIR\}\/tasks"/
    )
    // The epoch's one run dir (the jobs-volume block, driven below).
    expect(BOOT_CODE).toMatch(/mount --bind "\$\{TASKS_DATA_DIR\}" "\$\{TASKS_RUN_DIR\}"/)
    // Pruned from the hermes chown sweep like the audit subtree: the tree at
    // its name (ADR 0103) and each older name beside it.
    expect(BOOT_CODE).toMatch(/^export TASKS_DATA_DIR="\/opt\/data\/tasks"$/m)
    expect(BOOT_CODE).toMatch(
      /-o -path "\$\{TASKS_DATA_DIR\}" -o -path \/opt\/data\/medchron -o -path \/opt\/data\/jobs (-o -path [^ ]+ )?\\\) -prune/
    )
    // The broker and the daemon are told the run dir of the epoch.
    expect(BOOT_CODE.match(/SMD_TASKS_RUN_DIR="\$\{TASKS_RUN_DIR\}"/g)).toHaveLength(2)
  })

  it('carries the queue path into the broker env allowlist', () => {
    const launchFn = ENTRYPOINT_CODE.slice(
      ENTRYPOINT_CODE.indexOf('launch_broker()'),
      ENTRYPOINT_CODE.indexOf('-m workspace_broker.server')
    )
    expect(launchFn).toMatch(/SMD_MEDCHRON_QUEUE_DIR="\$\{SMD_MEDCHRON_QUEUE_DIR\}"/)
  })

  it('fetches the firm config from the vault without a FATAL arm and fences it to root:tasks', () => {
    expect(BOOT_CODE).toMatch(
      /_vault="s3:\/\/\$\{R2_BUCKET_CONFIG\}\/vaults\/\$\{CUSTOMER_SLUG\}\/"/
    )
    expect(BOOT_CODE).toMatch(/"\$\{_vault\}medchron-firm\.yaml"/)
    // The verdict is recorded like every kind of work's inputs, so the self-test can tell a
    // cleanly empty vault (a note) from an unreachable one (a failure).
    for (const verdict of ['fetched', 'kept', 'absent', 'unreachable']) {
      expect(BOOT_CODE).toMatch(new RegExp(`_record_kind_inputs_state medchron ${verdict}`))
    }
    expect(BOOT_CODE).toMatch(/chown root:tasks "\$\{MEDCHRON_FIRM_CONFIG\}"/)
    expect(BOOT_CODE).toMatch(/chmod 0640 "\$\{MEDCHRON_FIRM_CONFIG\}"/)
    expect(BOOT_CODE).toMatch(/the chronology runner will refuse jobs/)
  })

  // 2026-09-04: the classifier's controls and the ICD tables are INSTALL-level
  // (a task's data_root is fresh per task and can never carry them), so the
  // entrypoint seeds them from the vault on every boot, fail-static like the
  // firm config, into a root-owned tree the tasks uid can read and not
  // write. Boot smoke asserts the result on the seat; this pins the shape.
  it('seeds the medchron controls tree from the vault on every boot, root-owned and jobs-readable, without a FATAL arm', () => {
    expect(BOOT_CODE).toMatch(/MEDCHRON_CONTROLS_DIR="\$\{TASKS_DATA_DIR\}\/controls"/)
    expect(BOOT_CODE).toMatch(
      /aws s3 cp[\s\S]*?--recursive[\s\S]*?"s3:\/\/\$\{R2_BUCKET_CONFIG\}\/vaults\/\$\{CUSTOMER_SLUG\}\/medchron-controls\/"/
    )
    // The swap is gated on the authored index arriving: an empty prefix or a
    // partial copy never replaces a good tree.
    expect(BOOT_CODE).toMatch(
      /&& \[ -f "\$\{MEDCHRON_CONTROLS_DIR\}\.r2\.tmp\/controls\.json" \]; then/
    )
    expect(BOOT_CODE).toMatch(/chown -R root:tasks "\$\{MEDCHRON_CONTROLS_DIR\}"/)
    expect(BOOT_CODE).toMatch(/find "\$\{MEDCHRON_CONTROLS_DIR\}" -type d -exec chmod 0750 \{\} \+/)
    expect(BOOT_CODE).toMatch(/find "\$\{MEDCHRON_CONTROLS_DIR\}" -type f -exec chmod 0640 \{\} \+/)
    expect(BOOT_CODE).toMatch(/the chronology runner will refuse the classify stage of every job/)
    // Seeded AFTER the data dir is established (inside entrypoint-work-kinds.sh) and
    // BEFORE the daemon forks (the entrypoint sources the fragment before it).
    const seedIdx = KINDS_CODE.indexOf('medchron-controls/')
    expect(seedIdx).toBeGreaterThan(
      KINDS_CODE.indexOf('install -d -o root -g root -m 0755 "${TASKS_DATA_DIR}"')
    )
    expect(ENTRYPOINT_CODE.indexOf('. /app/entrypoint-work-kinds.sh')).toBeGreaterThan(-1)
    expect(ENTRYPOINT_CODE.indexOf('. /app/entrypoint-work-kinds.sh')).toBeLessThan(
      ENTRYPOINT_CODE.indexOf('-m tasks.daemon')
    )
    // No FATAL arm anywhere in the controls block (it runs to the end of the fragment).
    expect(KINDS_CODE.slice(seedIdx)).not.toMatch(/FATAL/)
  })

  // 2026-10-31: a space-separated list of kinds of work was exported, reached the gateway's
  // env, and seat-probe (which rebuilds that env by word-splitting) broke on
  // smd-staging. FALSIFIER: join with spaces again and these fail.
  it('exports the authored-kinds list with commas, never spaces', () => {
    expect(KINDS_CODE).toMatch(/_ALL_KINDS="[a-z,]+"/)
    expect(KINDS_CODE).toMatch(
      /SMD_AUTHORED_KINDS="\$\(printf '%s' "\$\{_kinds\}" \| paste -sd, -\)"/
    )
    expect(KINDS_CODE).toMatch(/kind_on\(\) \{ case ",\$\{SMD_AUTHORED_KINDS\}," in \*",\$1,"\*\)/)
  })

  it('launches the daemon from its own venv under an import-gated respawn loop, before the exec-drop', () => {
    expect(ENTRYPOINT_CODE).toMatch(/\/opt\/tasks\/\.venv\/bin\/python -c "import tasks\.daemon"/)
    expect(ENTRYPOINT_CODE).toMatch(
      /while\s+true;?\s*do[\s\S]*?-m tasks\.daemon[\s\S]*?done\s*\)\s*&/
    )
    const launchIdx = ENTRYPOINT_CODE.indexOf('-m tasks.daemon')
    const hermesExec = ENTRYPOINT_CODE.search(/^smd_supervise$/m)
    expect(launchIdx).toBeGreaterThan(-1)
    expect(launchIdx < hermesExec, 'the daemon must be forked while still root').toBe(true)
    expect(ENTRYPOINT_CODE).toMatch(/Root jobs daemon NOT launched/)
  })

  // machine.lane_memory_mb (2026-10-13): the authored caps reach the daemon as
  // SMD_*_MEMORY_MAX_BYTES on the SAME command line that starts it, re-read
  // from the live root-owned customer.yaml on every respawn. tasks.work_kind_memory
  // prints nothing when unauthored, so the code defaults stand.
  // 2026-10-15: a daemon the loop respawned INSIDE a stopping Machine had no
  // stop flag, so it re-ran claimed work and spent a DELIVER wake's attempts on
  // a gateway that was already gone (proof:wake_lost, a page for our own
  // deploy). tasks.daemon exits 130 (STOPPED_EXIT) on the Machine's stop;
  // the loop must not respawn on it, and must still respawn a crash.
  it('does not respawn the daemon after the Machine stop, and does after a crash', () => {
    // The loop that encloses the daemon start: the last loop opener before it.
    const launch = ENTRYPOINT_CODE.indexOf('-m tasks.daemon')
    const open = ENTRYPOINT_CODE.lastIndexOf('( _mc_stop=', launch)
    const close = ENTRYPOINT_CODE.indexOf('done ) &', launch)
    expect(launch > -1 && open > -1 && close > launch, 'the task daemon respawn loop').toBe(true)
    const body = ENTRYPOINT_CODE.slice(open, close + 'done ) &'.length)
      .replace(/\/usr\/bin\/env \$\([\s\S]*?-m tasks\.daemon/, '"$STUB"')
      .replace(/sleep 5/, 'sleep 0')
      .replace(/\) &$/, ')')
    const run = (codes: number[]) => {
      const dir = mkdtempSync(join(tmpdir(), 'jobs-loop-'))
      const stub = join(dir, 'stub.sh')
      // Exit with the next code in the list; after the list, 130 (a stop) so a
      // loop that kept respawning still ends.
      writeFileSync(
        stub,
        `#!/bin/bash\nn=$(cat "${dir}/n" 2>/dev/null || echo 0)\necho $((n+1)) > "${dir}/n"\ncodes=(${codes.join(' ')})\nexit \${codes[$n]:-130}\n`,
        { mode: 0o755 }
      )
      const r = spawnSync('bash', ['-c', `set -e\nlog() { :; }\nSTUB="${stub}"\n${body}`], {
        encoding: 'utf8',
        timeout: 10000,
      })
      expect(r.status, r.stderr).toBe(0)
      return Number(readFileSync(join(dir, 'n'), 'utf8').trim())
    }
    expect(run([130]), 'a stop is final').toBe(1)
    expect(run([1, 130]), 'a crash is respawned').toBe(2)
    expect(run([0, 1, 130]), 'a clean exit is respawned').toBe(3)
  })

  it('passes the authored per-kind memory caps to every daemon start', () => {
    // Inside the respawn loop, so each start re-reads the config; an unscrubbed
    // env (never env -i), since the daemon copies its child allow-list from it.
    expect(ENTRYPOINT_CODE).toMatch(
      /while\s+true;?\s*do\s+\/usr\/bin\/env \$\(\/opt\/tasks\/\.venv\/bin\/python -m tasks\.work_kind_memory "\$\{LIVE_CUSTOMER_YAML\}" 2>\/dev\/null \|\| true\) SMD_TASKS_RUN_DIR="[^"]*" \\\n(\s+[A-Z_]+="[^"]*" \\\n)+\s+\/opt\/tasks\/\.venv\/bin\/python -m tasks\.daemon/
    )
  })

  it('shares the Smokeball token with the tasks uid through a setgid dir, never by widening the file to world', () => {
    expect(ENTRYPOINT_CODE).toMatch(/chmod 2770 "\$\{SMOKEBALL_TOKEN_DIR\}"/)
    expect(ENTRYPOINT_CODE).toMatch(/chmod 0660 "\$\{SMOKEBALL_TOKEN_DIR\}\/refresh_token"/)
    expect(ENTRYPOINT_CODE).not.toMatch(
      /chmod 0?66[4-7] "\$\{SMOKEBALL_TOKEN_DIR\}\/refresh_token"/
    )
  })
})

/**
 * Regression guard: the entrypoint must run the ADR 0009 cross-machine
 * isolation boot check (invariant_7 `verify_at_boot`) before it hands off to
 * the agent runtime, and must fail closed — including when the invariant module
 * itself is missing or unimportable (SEC-22).
 *
 * @see operator/safety_substrate/invariants/invariant_7.py
 * @see docs/adr/0009-cross-machine-query-prohibition.md
 */
describe('Operator customer Machine entrypoint — sftp staging directory', () => {
  it('creates the staging dir hermes-owned, with an explicit mode', () => {
    // `fly ssh sftp put` runs as ROOT. If the directory does not exist, the
    // first push creates it root-owned, and hermes then cannot unlink there
    // (unlink permission comes from the DIRECTORY, not the file), so every
    // transfer copy stays until someone runs a root op. Live-caught on
    // hermes-ashton-price 2026-08-26: root:root 0755, 18 files, 157 MiB of
    // client medical material, `PermissionError` on a hermes write probe.
    expect(ENTRYPOINT_CODE).toMatch(/STAGE_DIR="\/opt\/data\/tmp-deliverable"/)
    expect(ENTRYPOINT_CODE).toMatch(/install -d -o hermes -g hermes -m 0700 "\$\{STAGE_DIR\}"/)
    // Never a bare mkdir, whose mode is umask luck.
    expect(/mkdir[^\n]*tmp-deliverable/.test(ENTRYPOINT_CODE)).toBe(false)
  })

  it('creates it AFTER the chown sweep, so the sweep cannot be relied on instead', () => {
    // The boot sweep re-owns everything under /opt/data, which is why this
    // looked self-healing and was not: the sweep runs at boot, and the
    // directory is created by a push that happens later. Ordering it after
    // the sweep makes the establishment unconditional rather than incidental.
    // Falsifier: this fails if the install line is moved above the sweep.
    const sweep = ENTRYPOINT_CODE.indexOf('-prune -o -print0 | xargs -0 -r chown hermes:hermes')
    const stage = ENTRYPOINT_CODE.indexOf('install -d -o hermes -g hermes -m 0700 "${STAGE_DIR}"')
    expect(sweep, 'chown sweep must be present').toBeGreaterThan(-1)
    expect(stage, 'staging dir establishment must be present').toBeGreaterThan(-1)
    expect(stage).toBeGreaterThan(sweep)
  })
})

describe('Operator customer Machine entrypoint — ADR 0009 / SEC-22 isolation boot check', () => {
  it('invokes the invariant_7 boot check', () => {
    expect(ENTRYPOINT_CODE).toMatch(/safety_substrate\/invariants\/invariant_7\.py/)
    // Runs the module directly (its __main__ shim == verify_at_boot).
    expect(ENTRYPOINT_CODE).toMatch(/python3\s+"\$\{INVARIANT7_BOOT_CHECK\}"/)
  })

  it('fails closed on a missing invariant module (degraded substrate is a refusal, not a skip)', () => {
    // `[ ! -f "${INVARIANT7_BOOT_CHECK}" ]` -> exit 3, before the check can run.
    expect(ENTRYPOINT_CODE).toMatch(
      /\[\s*!\s+-f\s+"\$\{INVARIANT7_BOOT_CHECK\}"\s*\][\s\S]*?exit 3/
    )
  })

  it('refuses the boot (exit 3) on any non-zero check result — violation OR import error', () => {
    // The if/else around the python invocation must exit 3 in the else branch,
    // so an unimportable module (non-zero exit, no verify_at_boot pass) also
    // fails closed rather than falling through to the exec-drop.
    expect(ENTRYPOINT_CODE).toMatch(
      // PYTHONPATH=/app: the check imports adapter.* and safety_substrate.* by
      // package name (packaging stage 4), and /app is where the image copies both.
      /if\s+PYTHONPATH=\/app\s+\/opt\/hermes\/\.venv\/bin\/python3\s+"\$\{INVARIANT7_BOOT_CHECK\}";\s*then[\s\S]*?else[\s\S]*?exit 3[\s\S]*?fi/
    )
  })

  it('runs the boot check BEFORE the exec-drop to the hermes gateway', () => {
    const checkIdx = ENTRYPOINT_CODE.indexOf('INVARIANT7_BOOT_CHECK=')
    const hermesExec = ENTRYPOINT_CODE.search(/^smd_supervise$/m)
    expect(checkIdx, 'the boot check must be present').toBeGreaterThan(-1)
    expect(hermesExec, 'hermes exec-drop must be present').toBeGreaterThan(-1)
    expect(
      checkIdx < hermesExec,
      'isolation must be verified before the Machine serves any agent turn'
    ).toBe(true)
  })
})

/**
 * Regression guard: the root-side gateway liveness supervisor (P0 ss#2488).
 *
 * On 2026-08-20 the paying client's seat wedged for 33 minutes. Hermes' own
 * loop-liveness watchdog logged "...exiting with code 75 so the service
 * supervisor can restart it" and then did not exit — and there was no service
 * supervisor to restart it: entrypoint EXECS the gateway as the container's main
 * process, the respawner above covers the BROKER, and Fly does not restart a
 * Machine on a failing health check.
 *
 * These are SHAPE locks only. The state machine itself — arming, the recovery
 * re-check, the kill ledger, profile resolution — is driven for real in
 * operator/templates/tests/test_gateway_liveness_supervisor.py, which extracts
 * this block and runs it. A grep-only guard would have passed against the very
 * defect that opened the issue: a recovery path that logs its intent and then
 * never performs it.
 *
 * @see operator/templates/entrypoint.sh
 * @see operator/templates/tests/test_gateway_liveness_supervisor.py
 * @see docs/runbooks/operator/incidents/2026-08-20-gateway-wedge-no-restart.md
 */
describe('Operator customer Machine entrypoint — gateway liveness supervisor (ss#2488)', () => {
  it('runs the watcher in a backgrounded while-true subshell', () => {
    expect(ENTRYPOINT_CODE).toMatch(
      /\(\s*set \+e[\s\S]*?while\s+true;?\s*do[\s\S]*?gateway_liveness_escalate[\s\S]*?done\s*\)\s*&/
    )
  })

  it('disables the INHERITED errexit inside the subshell', () => {
    // entrypoint.sh runs under `set -euo pipefail` and a backgrounded subshell
    // inherits it, so ONE failed probe — a heartbeat read mid-replace, a `kill`
    // on a pid that just died — would end the supervisor for the life of the
    // container, silently, leaving the seat with no recovery at all. The broker
    // loop above pays for the same hazard with an `if` guard; this one turns
    // errexit off outright, because nearly every line in it is a probe that is
    // allowed to fail.
    const block = ENTRYPOINT_CODE.slice(
      ENTRYPOINT_CODE.indexOf('gateway_heartbeat_path()'),
      ENTRYPOINT_CODE.indexOf('Root gateway liveness supervisor launched')
    )
    expect(block.length, 'supervisor block must be present').toBeGreaterThan(0)
    expect(block).toMatch(/\(\s*\n\s*set \+e/)
  })

  it('forks the supervisor while still root, BEFORE the exec-drop to hermes', () => {
    const supervisorIdx = ENTRYPOINT_CODE.indexOf('gateway_liveness_escalate()')
    const hermesExec = ENTRYPOINT_CODE.search(/^smd_supervise$/m)
    expect(supervisorIdx, 'supervisor must be present').toBeGreaterThan(-1)
    expect(
      supervisorIdx < hermesExec,
      'only a root process forked before the exec-drop can signal the gateway'
    ).toBe(true)
  })

  it('is forked AFTER SMD_GATEWAY_PID is exported (its kill target)', () => {
    const pidExport = ENTRYPOINT_CODE.indexOf('smd_supervisor_boot')
    const supervisorIdx = ENTRYPOINT_CODE.indexOf('gateway_heartbeat_path()')
    expect(pidExport).toBeGreaterThan(-1)
    expect(pidExport < supervisorIdx).toBe(true)
  })

  it('escalates SIGTERM before SIGKILL, and kills the container main process', () => {
    // SIGTERM does nothing for a genuinely wedged loop — its handler would have
    // to run ON that loop. It is there for the false-positive case, where it
    // buys a clean shutdown (audit WAL flushed) instead of a hard kill.
    expect(ENTRYPOINT_CODE).toMatch(/kill -TERM "\$\{SMD_GATEWAY_PID\}"/)
    expect(ENTRYPOINT_CODE).toMatch(/kill -KILL "\$\{SMD_GATEWAY_PID\}"/)
    const term = ENTRYPOINT_CODE.indexOf('kill -TERM "${SMD_GATEWAY_PID}"')
    const hard = ENTRYPOINT_CODE.indexOf('kill -KILL "${SMD_GATEWAY_PID}"')
    expect(term < hard, 'SIGTERM must precede SIGKILL').toBe(true)
  })

  it('bounds restarts with a ledger on the VOLUME, so a flapping seat stops', () => {
    // The ledger has to survive the restart it records, or it bounds nothing.
    // Under root's own .smd-root since 2026-10-20 (still on the volume).
    expect(ENTRYPOINT_CODE).toMatch(
      /GATEWAY_LIVENESS_LEDGER_DIR="\$\{HERMES_HOME:-\/opt\/data\}\/\.smd-root\//
    )
    expect(ENTRYPOINT_CODE).toMatch(/gateway_liveness_kill_budget_ok/)
    expect(ENTRYPOINT_CODE).toMatch(/REFUSING to restart/)
  })

  it('never arms on a heartbeat it has not seen fresh this boot', () => {
    // /opt/data persists, so a beat from the PREVIOUS boot is on disk at every
    // cold start. Arming on it would SIGKILL the container on every boot.
    expect(ENTRYPOINT_CODE).toMatch(/armed=0/)
    expect(ENTRYPOINT_CODE).toMatch(/NOT arming/)
  })

  it('gates the SIGUSR2 stack dump on the handler actually being registered', () => {
    // SIGUSR2's default disposition is TERMINATE. If a future pin drops
    // faulthandler.register, an unguarded send stops being a diagnostic and
    // becomes an unlogged kill that skips the recovery re-check and the ledger.
    expect(ENTRYPOINT_CODE).toMatch(/grep -q 'faulthandler\.register'/)
  })

  it('resolves the profile from the gateway argv, never by mtime ordering', () => {
    // A seat may carry several persona homes (ADR 0011); only one is the
    // gateway's. "Newest mtime" identifies it only while it is healthy — the
    // exact assumption that stops holding in the scenario this watches for.
    expect(ENTRYPOINT_CODE).toMatch(
      /\$\{GATEWAY_LIVENESS_PROC_DIR\}\/\$\{SMD_GATEWAY_PID\}\/cmdline/
    )
    expect(
      /ls\s+-1t[\s\S]{0,120}gateway\.heartbeat/.test(ENTRYPOINT_CODE),
      'must not pick the heartbeat by mtime'
    ).toBe(false)
  })

  it('proves its own liveness with a per-iteration tick, not a pid file', () => {
    // boot-smoke-test.sh Step 11 already records why: a check that confirmed a
    // process EXISTED rather than that it WORKED is how the 2026-07-16
    // scheduler outage ran eight days green.
    expect(ENTRYPOINT_CODE).toMatch(/touch "\$\{GATEWAY_LIVENESS_RUN_DIR\}\/tick"/)
    expect(
      /supervisor\.pid/.test(ENTRYPOINT_CODE),
      'a pid file would prove a number was written once, not that the loop turns'
    ).toBe(false)
  })

  it('publishes its state machine as one word the webhook gate can read (part 2)', () => {
    // The gate is the hermes uid and the one process that survives a wedge; it
    // ships these on the control-plane heartbeat so a refusing or never-armed
    // supervisor reaches an inbox instead of only `fly logs`. Read-only for the
    // agent is the whole security property: root-owned dirs with no group/other
    // write bit, so the agent can neither forge, edit nor unlink a line.
    expect(ENTRYPOINT_CODE).toMatch(
      /install -d -o root -g root -m 0755 "\$\{GATEWAY_LIVENESS_RUN_DIR\}"/
    )
    expect(ENTRYPOINT_CODE).toMatch(
      /install -d -o root -g root -m 0755 "\$\{GATEWAY_LIVENESS_LEDGER_DIR\}"/
    )
    expect(
      /install -d -o root -g root -m 0700 "\$\{GATEWAY_LIVENESS_(RUN|LEDGER)_DIR\}"/.test(
        ENTRYPOINT_CODE
      ),
      'a 0700 dir would make every gate-derived heartbeat field NULL forever, and NULL is a hold'
    ).toBe(false)
    for (const word of ['not-armed', 'armed', 'inert', 'not-watching', 'refusing']) {
      expect(ENTRYPOINT_CODE, `state transition "${word}" must be written`).toMatch(
        new RegExp(`gateway_liveness_state ${word}\\b`)
      )
    }
  })
})

/**
 * ADR 0100 W3: the jobs bundle. A seat that authors a kind of work installs the
 * published bundle (overlay bundle_installer) and bind-mounts it over
 * /opt/tasks and /opt/connectors/smokeball BEFORE anything runs either: the
 * kind-of-work fragments (each checks its inputs with /opt/tasks's python), the
 * tasks daemon, and the gateway (which spawns the Smokeball MCP from
 * /opt/connectors/smokeball). The behavioural half drives the real fragment
 * with mount/setpriv stubbed, so it proves what is called in each case rather
 * than that the source contains certain words.
 */
describe('entrypoint: the jobs bundle mount (ADR 0100 W3)', () => {
  const BUNDLES_PATH = resolve('operator/templates/entrypoint-bundles.sh')
  const BUNDLES_CODE = readFileSync(BUNDLES_PATH, 'utf8')
    .split('\n')
    .filter((l) => !/^\s*#/.test(l))
    .join('\n')

  it('is sourced after the authored kinds of work are known and before every user of the task code', () => {
    const kindsSource = KINDS_CODE.indexOf('. /app/entrypoint-bundles.sh')
    expect(kindsSource).toBeGreaterThan(KINDS_CODE.indexOf('export SMD_AUTHORED_KINDS'))
    // The last thing the kinds-of-work file does, but for the chronology firm config's
    // adoption, which runs after it so the bundle's validator judges the copy
    // before the swap (2026-11-04, versioned firm inputs).
    const after = KINDS_CODE.slice(kindsSource).trim()
    expect(after.startsWith('. /app/entrypoint-bundles.sh\n')).toBe(true)
    expect(after.split('\n').slice(1).join('\n').trim()).toMatch(
      /^rm -f "\$\{SMD_KIND_INPUTS_STATE_DIR:-\/run\/smd-kinds\}\/medchron\.inputs"\n[\s\S]*chmod 0640 "\$\{MEDCHRON_FIRM_CONFIG\}"\nfi$/
    )
    const kinds = ENTRYPOINT_CODE.indexOf('. /app/entrypoint-work-kinds.sh')
    for (const later of [
      'for _kind in fetch-inputs', // the kind-of-work fragments (each runs /opt/tasks python)
      '-m tasks.daemon', // the runner launch
      'smd_supervisor_boot', // the gateway fork (it later spawns the Smokeball MCP)
    ]) {
      expect(ENTRYPOINT_CODE.indexOf(later), later).toBeGreaterThan(kinds)
    }
    expect(ENTRYPOINT_CODE.search(/^smd_supervise$/m)).toBeGreaterThan(kinds)
  })

  it('is in the image, beside the kinds-of-work file', () => {
    const dockerfile = readFileSync(resolve('operator/templates/Dockerfile'), 'utf8')
    expect(dockerfile).toMatch(
      /^COPY operator\/templates\/entrypoint-bundles\.sh \/app\/entrypoint-bundles\.sh$/m
    )
    // The installer's import check is the image's own script (ADR 0100 W3,
    // bundle-release). On an image without it the installer refuses every
    // bundle (bundle_installer.run_import_check: "not in this image"), so the
    // image copy runs; once the script is COPYed it must be to this path.
    const installer = readFileSync(
      resolve('operator/hermes-smd-overlay/bundle_installer/installer.py'),
      'utf8'
    )
    const runtime = /^DEFAULT_TASKS_RUNTIME = "([^"]+)"$/m.exec(installer)?.[1]
    expect(runtime).toBe('/app/tasks-runtime.sh')
    const copied = /^COPY operator\/templates\/tasks-runtime\.sh (\S+)$/m.exec(dockerfile)?.[1]
    if (copied !== undefined) expect(copied).toBe(runtime)
  })

  type Case = {
    kinds: string
    out?: 'none' | 'empty-dir' | 'v1'
    failMountOf?: string
    unreachable?: boolean
  }
  const runFragment = (c: Case) => {
    const dir = mkdtempSync(join(tmpdir(), 'bundle-boot-'))
    const calls = join(dir, 'calls')
    const out =
      c.out === 'v1'
        ? `202610310101-aaaaaaaa\t${dir}/v1`
        : c.out === 'empty-dir'
          ? `202610310101-aaaaaaaa\t${dir}/empty`
          : ''
    const py = join(dir, 'python')
    writeFileSync(py, `#!/bin/bash\necho "installer $*" >> "${calls}"\nprintf '%s' '${out}'\n`, {
      mode: 0o755,
    })
    const script = `
set -e
log() { echo "log $*" >> "${calls}"; }
install() { mkdir -p "\${@: -1}"; }
mountpoint() { [ -f "${dir}/m\${2//\\//_}" ]; }
mount() {
  echo "mount $*" >> "${calls}"
  [ "$1" = -o ] && return 0
  case "$3" in *${c.failMountOf ?? 'NEVER'}) return 1 ;; esac
  touch "${dir}/m\${3//\\//_}"
}
umount() { echo "umount $1" >> "${calls}"; rm -f "${dir}/m\${1//\\//_}"; }
setpriv() { echo "setpriv $1" >> "${calls}"; ${c.unreachable ? 'return 1' : 'return 0'}; }
mkdir -p "${dir}/root/opt/tasks" "${dir}/root/opt/connectors/smokeball" "${dir}/empty"
mkdir -p "${dir}/v1/tasks" "${dir}/v1/connectors/smokeball"
SMD_AUTHORED_KINDS="${c.kinds}"
SMD_BUNDLE_STATE_DIR="${dir}/state"
SMD_BUNDLE_PYTHON="${py}"
SMD_BUNDLE_TARGET_ROOT="${dir}/root"
. "${BUNDLES_PATH}"
`
    const driver = join(dir, 'driver.sh')
    writeFileSync(driver, script)
    const r = spawnSync('bash', [driver], { encoding: 'utf8', timeout: 10000 })
    expect(r.status, r.stderr).toBe(0)
    const stateFile = join(dir, 'state', 'jobs')
    const state = existsSync(stateFile) ? readFileSync(stateFile, 'utf8') : null
    const log = existsSync(calls) ? readFileSync(calls, 'utf8') : ''
    return { calls: log, state }
  }

  it('a seat that authors no kind of work runs no installer, mounts nothing and reports no bundle', () => {
    const r = runFragment({ kinds: ' ', out: 'v1' })
    expect(r.calls).not.toMatch(/^(installer|mount|setpriv) /m)
    expect(r.calls).toMatch(/authors no job lane/)
    expect(r.state).toBeNull()
  })

  it('an installer that names nothing leaves the image copy, reported as image', () => {
    const r = runFragment({ kinds: 'medchron', out: 'none' })
    expect(r.calls).toMatch(/installer -I -m bundle_installer jobs/)
    expect(r.calls).not.toMatch(/^mount /m)
    expect(r.calls).toMatch(/JOBS BUNDLE NOT MOUNTED/)
    expect(r.state).toBe('image\n')
  })

  it('a version dir without both trees mounts nothing: never half a bundle', () => {
    const r = runFragment({ kinds: 'note', out: 'empty-dir' })
    expect(r.calls).not.toMatch(/^mount --bind/m)
    expect(r.state).toBe('image\n')
  })

  it('the happy path: both bind mounts, the read-only remounts, both uid probes, the version', () => {
    const r = runFragment({ kinds: 'jobs demand', out: 'v1' })
    expect(r.calls).toMatch(/mount --bind \S+\/v1\/tasks \S+\/root\/opt\/tasks\n/)
    expect(r.calls).toMatch(
      /mount --bind \S+\/v1\/connectors\/smokeball \S+\/root\/opt\/connectors\/smokeball\n/
    )
    expect(r.calls).toMatch(/mount -o remount,bind,ro \S+\/opt\/tasks/)
    expect(r.calls).toMatch(/setpriv --reuid=tasks[\s\S]*setpriv --reuid=hermes/)
    expect(r.calls).not.toMatch(/umount/)
    expect(r.state).toBe('202610310101-aaaaaaaa\n')
  })

  it('a failed second mount unmounts the first: the image copy runs whole', () => {
    const r = runFragment({ kinds: 'medchron', out: 'v1', failMountOf: 'smokeball' })
    expect(r.calls).toMatch(/umount \S+\/opt\/tasks/)
    expect(r.calls).toMatch(/JOBS BUNDLE NOT MOUNTED/)
    expect(r.state).toBe('image\n')
  })

  it('a mount the task uids cannot run is taken down again', () => {
    const r = runFragment({ kinds: 'medchron', out: 'v1', unreachable: true })
    expect(r.calls).toMatch(/umount \S+\/opt\/connectors\/smokeball/)
    expect(r.calls).toMatch(/umount \S+\/opt\/tasks/)
    expect(r.state).toBe('image\n')
  })

  it('never fails the boot', () => {
    expect(BUNDLES_CODE).not.toMatch(/FATAL|exit /)
  })

  it('logs how the installer chose the version beside it', () => {
    // The installer's third field ("layout 2, via layout-latest") reaches the boot log.
    const dir = mkdtempSync(join(tmpdir(), 'bundle-how-'))
    const calls = join(dir, 'calls')
    const py = join(dir, 'python')
    writeFileSync(
      py,
      `#!/bin/bash\nprintf '%s\\t%s\\t%s' 202611040101-aaaaaaaa "${dir}/v1" 'layout 2, via layout-latest'\n`,
      { mode: 0o755 }
    )
    const driver = join(dir, 'driver.sh')
    writeFileSync(
      driver,
      `
log() { echo "log $*" >> "${calls}"; }
install() { mkdir -p "\${@: -1}"; }
mountpoint() { return 1; }
mount() { echo "mount $*" >> "${calls}"; }
umount() { :; }
setpriv() { return 0; }
mkdir -p "${dir}/root/opt/tasks" "${dir}/root/opt/connectors/smokeball" "${dir}/v1/tasks" "${dir}/v1/connectors/smokeball"
SMD_AUTHORED_KINDS=records SMD_BUNDLE_STATE_DIR="${dir}/state" SMD_BUNDLE_PYTHON="${py}" SMD_BUNDLE_TARGET_ROOT="${dir}/root"
. "${BUNDLES_PATH}"
`
    )
    const r = spawnSync('bash', [driver], { encoding: 'utf8', timeout: 10000 })
    expect(r.status, r.stderr).toBe(0)
    const log = readFileSync(calls, 'utf8')
    expect(log).toMatch(/mount --bind \S+\/v1\/tasks /)
    expect(log).toContain(
      'jobs bundle 202611040101-aaaaaaaa (layout 2, via layout-latest) mounted over /opt/tasks'
    )
    expect(readFileSync(join(dir, 'state', 'jobs'), 'utf8')).toBe('202611040101-aaaaaaaa\n')
  })
})

/**
 * ADR 0103 R2: the task volume tree's rename, behind TASKS_VOLUME_EPOCH in
 * entrypoint-work-kinds.sh. The block between its markers is run as written, with
 * mount/install stubbed and a fake root for /opt/data and /run, across two boots
 * of the same volume (a fresh /run each time). The falsifiers: a move that
 * merges into an existing tree (`mv a b` with b a directory nests a inside b),
 * a second boot that moves again, a link planted under /opt/data, an old tree with a file in it
 * removed as if it were empty, and a move whose file counts are not recorded.
 */
describe('entrypoint-kinds: the task volume epoch (ADR 0103)', () => {
  const KINDS_RAW = readSeatScript('operator/templates/entrypoint-work-kinds.sh')
  const start = KINDS_RAW.indexOf('# >>> jobs-volume')
  const end = KINDS_RAW.indexOf('# <<< jobs-volume')
  const BLOCK = KINDS_RAW.slice(start, end)

  it('the block is there to run', () => {
    expect(start).toBeGreaterThan(0)
    expect(end).toBeGreaterThan(start)
  })

  it('CI builds an epoch change not-volume-forward-compatible, judged against the last BUILT commit', () => {
    const deploy = readFileSync(resolve('.github/workflows/deploy.yml'), 'utf8')
    // The detect step hands on the commit the last image was built from.
    expect(deploy).toMatch(/echo "last_built=\$\{base\}" >> "\$GITHUB_OUTPUT"/)
    expect(deploy).toMatch(/LAST_BUILT: \$\{\{ steps\.changes\.outputs\.last_built \}\}/)
    // The epoch at that commit against this tree's, never HEAD~1: a merge whose
    // own build was skipped is built by a later merge, whose parent already
    // carries the new epoch.
    expect(deploy).toMatch(/git show "\$\{LAST_BUILT\}:operator\/fleet\/volume-epoch"/)
    expect(deploy).not.toMatch(/GITHUB_SHA\}~1/)
    expect(deploy).toMatch(/volume_flag="--not-volume-forward-compatible"/)
    expect(deploy).toMatch(
      /fleet build --notes "merge \$\{GITHUB_SHA::8\} \(CI\)" \$\{volume_flag\}/
    )
  })

  /** The seat's python, asked for the switch: the file's reasons line, under either name. */
  const SWITCH = `switch_said() { sed -n -E 's/^(handed|handover)_reasons: *//p' "$4"; }`
  const boot = (root: string, kinds = 'medchron,records') => {
    const run = mkdtempSync(join(tmpdir(), 'jobs-volume-run-'))
    const calls = join(run, 'calls')
    const driver = join(run, 'driver.sh')
    writeFileSync(
      driver,
      `set -e
log() { echo "log $*" >> "${calls}"; }
install() { mkdir -p "\${@: -1}"; }
mountpoint() { [ -f "${run}/m\${2//\\//_}" ]; }
mount() { echo "mount $*" >> "${calls}"; touch "${run}/m\${3//\\//_}"; }
${SWITCH}
SMD_AUTHORED_KINDS="${kinds}"
TASKS_DATA_DIR="${root}/opt/data/tasks"
SMD_TASKS_VOLUME_ROOT="${root}"
${BLOCK.replaceAll('/opt/hermes/.venv/bin/python', 'switch_said')}
echo "DATA=\${TASKS_DATA_DIR}" >> "${calls}"
echo "RUN=\${TASKS_RUN_DIR}" >> "${calls}"
echo "LANES=\${SMD_AUTHORED_KINDS}" >> "${calls}"
`
    )
    const r = spawnSync('bash', [driver], { encoding: 'utf8', timeout: 10000 })
    expect(r.status, r.stderr).toBe(0)
    return readFileSync(calls, 'utf8')
  }
  const volume = (files: string[]) => {
    const root = mkdtempSync(join(tmpdir(), 'jobs-volume-'))
    for (const f of files) {
      mkdirSync(join(root, f, '..'), { recursive: true })
      writeFileSync(join(root, f), 'x')
    }
    return root
  }
  const links = (dir: string): string[] =>
    readdirSync(dir, { recursive: true, encoding: 'utf8' }).filter((p) =>
      lstatSync(join(dir, p)).isSymbolicLink()
    )
  const state = (root: string): Record<string, string> =>
    Object.fromEntries(
      readFileSync(join(root, 'opt/data/tasks/volume-epoch.state'), 'utf8')
        .trim()
        .split('\n')
        .map((l) => l.split('=') as [string, string])
    )
  const HELD = ['opt/data/medchron/queue/q1.json', 'opt/data/medchron/jobs/j1/job.yaml']

  it('first boot: one rename, then the run dir bound to the new tree', () => {
    const root = volume(HELD)
    const log = boot(root)
    expect(log).toContain(
      `jobs volume: moved ${root}/opt/data/medchron to ${root}/opt/data/tasks (2 files before, 2 after)`
    )
    expect(existsSync(join(root, 'opt/data/medchron'))).toBe(false)
    expect(readFileSync(join(root, 'opt/data/tasks/tasks/j1/job.yaml'), 'utf8')).toBe('x')
    expect(log).toContain(`DATA=${root}/opt/data/tasks\n`)
    expect(log).toContain(`RUN=${root}/run/smd-tasks\n`)
    expect(log.match(/^mount .*$/gm)).toEqual([
      `mount --bind ${root}/opt/data/tasks ${root}/run/smd-tasks`,
    ])
    expect(links(join(root, 'opt/data'))).toEqual(['tasks/jobs'])
    expect(log).not.toMatch(/MISMATCH/)
  })

  it('answers to the run dir name of the release before too, on every boot', () => {
    const root = volume(HELD)
    for (let i = 0; i < 2; i += 1) boot(root)
    expect(readlinkSync(join(root, 'run/smd-jobs'))).toBe('smd-tasks')
    expect(links(join(root, 'run'))).toEqual(['smd-jobs'])
  })

  it('records the file count before and after the move, once', () => {
    const root = volume(HELD)
    boot(root)
    const first = state(root)
    expect(first).toMatchObject({
      epoch: '2',
      outcome: 'moved',
      files_before: '2',
      files_after: '2',
    })
    expect(first.recorded_at).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/)
    // A later boot, with more files on the volume by then, leaves the record alone.
    writeFileSync(join(root, 'opt/data/tasks/queue/q2.json'), 'x')
    const raw = readFileSync(join(root, 'opt/data/tasks/volume-epoch.state'), 'utf8')
    const log = boot(root)
    expect(readFileSync(join(root, 'opt/data/tasks/volume-epoch.state'), 'utf8')).toBe(raw)
    expect(log).not.toMatch(/recorded/)
  })

  it('records a second move afresh (a hand rollback put the tree back, with its old record inside)', () => {
    const root = volume(HELD)
    boot(root)
    // The hand rollback of the handbook, then one more file written under the old image.
    renameSync(join(root, 'opt/data/tasks'), join(root, 'opt/data/medchron'))
    writeFileSync(join(root, 'opt/data/medchron/queue/q2.json'), 'x')
    const log = boot(root)
    // Three task files and the first record, which rode back with the tree.
    expect(log).toContain('(4 files before, 4 after)')
    expect(state(root)).toMatchObject({ outcome: 'moved', files_before: '4', files_after: '4' })
  })

  it('second boot: nothing moves, the same bind', () => {
    const root = volume(HELD)
    boot(root)
    const log = boot(root)
    expect(log).not.toMatch(/jobs volume: moved|REFUSED/)
    expect(log.match(/^mount .*$/gm)).toEqual([
      `mount --bind ${root}/opt/data/tasks ${root}/run/smd-tasks`,
    ])
    expect(readdirSync(join(root, 'opt/data/tasks')).sort()).toEqual([
      'jobs',
      'queue',
      'tasks',
      'volume-epoch.state',
    ])
    expect(links(join(root, 'opt/data'))).toEqual(['tasks/jobs'])
  })

  it('with both trees refuses the kinds of work and merges nothing', () => {
    const root = volume([...HELD, 'opt/data/tasks/queue/other.json'])
    const log = boot(root)
    expect(log).toMatch(
      /JOBS VOLUME REFUSED: both \S+ and \S+ exist and \S+ holds 2 file\(s\); the two trees are never merged/
    )
    expect(log).toContain('LANES=\n')
    expect(log).not.toMatch(/^mount /m)
    expect(readFileSync(join(root, HELD[1]), 'utf8')).toBe('x')
    expect(readdirSync(join(root, 'opt/data/tasks/queue'))).toEqual(['other.json'])
    expect(existsSync(join(root, 'opt/data/tasks/medchron'))).toBe(false)
    // A refused boot writes no record: there was no move to describe.
    expect(existsSync(join(root, 'opt/data/tasks/volume-epoch.state'))).toBe(false)
  })

  it('removes an old tree of empty directories (an older image booted after a rollback) and goes on', () => {
    const root = volume(HELD)
    boot(root)
    const raw = readFileSync(join(root, 'opt/data/tasks/volume-epoch.state'), 'utf8')
    // What an R1 boot leaves on a moved volume: its install -d lines, no file.
    mkdirSync(join(root, 'opt/data/medchron/litigation/state'), { recursive: true })
    mkdirSync(join(root, 'opt/data/medchron/queue'), { recursive: true })
    const log = boot(root)
    expect(log).toMatch(
      /jobs volume: removed \S+\/opt\/data\/medchron, which held directories only/
    )
    expect(log).not.toMatch(/REFUSED|: moved/)
    expect(existsSync(join(root, 'opt/data/medchron'))).toBe(false)
    expect(log).toContain(`LANES=medchron,records\n`)
    expect(log.match(/^mount .*$/gm)).toEqual([
      `mount --bind ${root}/opt/data/tasks ${root}/run/smd-tasks`,
    ])
    expect(readFileSync(join(root, 'opt/data/tasks/tasks/j1/job.yaml'), 'utf8')).toBe('x')
    // The first move's record stands.
    expect(readFileSync(join(root, 'opt/data/tasks/volume-epoch.state'), 'utf8')).toBe(raw)
  })

  it.each([
    ['one regular file', 'file'],
    ['one symlink', 'link'],
  ])('refuses an old tree that holds %s beside the new one, and removes nothing', (_name, kind) => {
    const root = volume(HELD)
    boot(root)
    mkdirSync(join(root, 'opt/data/medchron/queue'), { recursive: true })
    const planted = join(root, 'opt/data/medchron/queue/late.json')
    if (kind === 'file') writeFileSync(planted, 'x')
    else expect(spawnSync('ln', ['-s', '/etc/hosts', planted]).status).toBe(0)
    const log = boot(root)
    expect(log).toMatch(/JOBS VOLUME REFUSED: both .* holds 1 file\(s\)/)
    expect(log).toContain('LANES=\n')
    expect(log).not.toMatch(/^mount /m)
    expect(lstatSync(planted)).toBeTruthy()
    expect(readFileSync(join(root, 'opt/data/tasks/tasks/j1/job.yaml'), 'utf8')).toBe('x')
  })

  it('refuses a link at either name', () => {
    const root = volume(['opt/data/elsewhere/x'])
    const r = spawnSync('ln', [
      '-s',
      join(root, 'opt/data/elsewhere'),
      join(root, 'opt/data/medchron'),
    ])
    expect(r.status).toBe(0)
    const log = boot(root)
    expect(log).toMatch(/JOBS VOLUME REFUSED: a symlink stands at/)
    expect(log).not.toMatch(/^mount /m)
    expect(existsSync(join(root, 'opt/data/tasks'))).toBe(false)
  })

  const LAST_RELEASE = ['opt/data/jobs/volume-epoch.state', 'opt/data/jobs/jobs/j1/job.yaml']

  it('renames the tree the last release left, whole', () => {
    const root = volume(LAST_RELEASE)
    const log = boot(root)
    expect(log).toContain(
      `jobs volume: moved ${root}/opt/data/jobs to ${root}/opt/data/tasks (2 files before, 2 after)`
    )
    expect(existsSync(join(root, 'opt/data/jobs'))).toBe(false)
    expect(readFileSync(join(root, 'opt/data/tasks/tasks/j1/job.yaml'), 'utf8')).toBe('x')
    expect(log).toContain('LANES=medchron,records\n')
    expect(state(root)).toMatchObject({ outcome: 'moved', files_before: '2', files_after: '2' })
  })

  it('refuses two trees that both hold the move record, and merges nothing', () => {
    const root = volume([...LAST_RELEASE, 'opt/data/tasks/volume-epoch.state'])
    const log = boot(root)
    expect(log).toMatch(/JOBS VOLUME REFUSED: both \S+jobs and \S+tasks exist/)
    expect(log).toContain('LANES=\n')
    expect(existsSync(join(root, LAST_RELEASE[1]))).toBe(true)
  })

  it('keeps a folder the agent made for itself at either name, and boots', () => {
    const root = volume([...LAST_RELEASE, 'opt/data/tasks/list.md'])
    for (let i = 0; i < 2; i += 1) {
      const log = boot(root)
      expect(log).toContain('LANES=medchron,records\n')
      expect(log).not.toMatch(/REFUSED/)
      expect(existsSync(join(root, 'opt/data/tasks-of-the-agent/list.md'))).toBe(true)
      expect(existsSync(join(root, 'opt/data/tasks/tasks/j1/job.yaml'))).toBe(true)
      // Before the second boot the agent makes one at the old name.
      mkdirSync(join(root, 'opt/data/jobs'), { recursive: true })
      writeFileSync(join(root, 'opt/data/jobs/notes.md'), 'x')
    }
    expect(existsSync(join(root, 'opt/data/jobs/notes.md'))).toBe(true)
  })

  /** What this release renames inside the tree, the name before first. */
  const LATER: [string, string][] = [
    ['jobs/t1/envelope.json', 'tasks/t1/envelope.json'],
    ['demand-jobs/t1/envelope.json', 'demand-tasks/t1/envelope.json'],
    ['drafting-jobs/t1/envelope.json', 'drafting-tasks/t1/envelope.json'],
    ['litigation-jobs/t1/envelope.json', 'litigation-tasks/t1/envelope.json'],
    ['negotiation-jobs/t1/envelope.json', 'negotiation-tasks/t1/envelope.json'],
    ['lane-proofs/drafting/a1/result.json', 'kind-proofs/drafting/a1/result.json'],
    ['lane-holds/t1.json', 'kind-holds/t1.json'],
    ['lane-proofs.runtime.json', 'kind-proofs.runtime.json'],
    ['lane-proofs.yaml', 'kind-proofs.yaml'],
  ]
  const TREE = 'opt/data/tasks'
  const holds = (root: string, path: string) => readFileSync(join(root, TREE, path), 'utf8')
  const there = (root: string, path: string) => existsSync(join(root, TREE, path))

  it('renames every folder and file to the names it reads, whole, once', () => {
    const root = volume([`${TREE}/volume-epoch.state`, ...LATER.map(([was]) => `${TREE}/${was}`)])
    // An install -d of this release's, left empty beside one of them.
    mkdirSync(join(root, TREE, 'kind-holds'), { recursive: true })
    expect(boot(root)).toContain('LANES=medchron,records\n')
    const moved = () => {
      for (const [was, now] of LATER) {
        // A task's saved files name its folder in full: under the name before it is still there.
        expect(there(root, was), was).toBe(/^(\w+-)?jobs\//.test(was))
        expect(holds(root, now), now).toBe('x')
      }
    }
    moved()
    expect(boot(root)).not.toMatch(/ now/)
    moved()
  })

  it('takes away the links the release before left under the new names, half made or whole', () => {
    const root = volume([`${TREE}/drafting-jobs/t1/envelope.json`])
    symlinkSync('drafting-jobs', join(root, TREE, 'drafting-tasks'))
    symlinkSync('drafting-jobs', join(root, TREE, 'drafting-tasks.link'))
    expect(boot(root)).toContain('LANES=medchron,records\n')
    expect(lstatSync(join(root, TREE, 'drafting-tasks')).isDirectory()).toBe(true)
    expect(holds(root, 'drafting-tasks/t1/envelope.json')).toBe('x')
    expect(links(join(root, TREE))).toEqual(['drafting-jobs'])
    expect(readlinkSync(join(root, TREE, 'drafting-jobs'))).toBe('drafting-tasks')
  })

  it('makes the link a boot cut off after the rename did not', () => {
    const root = volume([`${TREE}/drafting-tasks/t1/envelope.json`])
    boot(root)
    expect(holds(root, 'drafting-jobs/t1/envelope.json')).toBe('x')
  })

  it('moves the authored proofs file with its switch reading the same, and says what it reads', () => {
    const root = volume([`${TREE}/volume-epoch.state`])
    writeFileSync(join(root, TREE, 'lane-proofs.yaml'), 'handover_reasons: [a, b]\n')
    expect(boot(root)).toContain(
      'kind-proofs.yaml now; the hand-over switch reads the same ([a, b])'
    )
    expect(there(root, 'lane-proofs.yaml')).toBe(false)
    expect(holds(root, 'kind-proofs.yaml')).toBe('handover_reasons: [a, b]\n')
  })

  it('keeps the proofs file it had, and boots no kind of work, when the switch would read otherwise', () => {
    const root = volume([`${TREE}/volume-epoch.state`])
    writeFileSync(join(root, TREE, 'lane-proofs.yaml'), 'handover_reasons: [a, b]\n')
    writeFileSync(join(root, TREE, 'kind-proofs.yaml'), 'handed_reasons: [a]\n')
    const log = boot(root)
    expect(log).toMatch(/JOBS VOLUME REFUSED: the hand-over switch reads one way/)
    expect(log).toContain('LANES=\n')
    expect(holds(root, 'lane-proofs.yaml')).toContain('[a, b]')
  })

  it('leaves the words the agent uses itself alone where no kind of work is authored', () => {
    const root = volume([`${TREE}/jobs/list.md`, `${TREE}/demand-jobs/list.md`])
    boot(root, '')
    expect(there(root, 'jobs/list.md')).toBe(true)
    expect(there(root, 'tasks')).toBe(false)
  })

  it('moves neither of two folders that both hold something, and boots no kind of work', () => {
    const root = volume([`${TREE}/kind-holds/t1.json`, `${TREE}/lane-holds/t2.json`])
    const log = boot(root)
    expect(log).toMatch(/JOBS VOLUME REFUSED: both \S+lane-holds and \S+kind-holds hold something/)
    expect(log).toContain('LANES=\n')
    expect(there(root, 'kind-holds/t1.json')).toBe(true)
    expect(there(root, 'lane-holds/t2.json')).toBe(true)
  })

  it('on a seat with neither tree binds the new name and records that nothing moved', () => {
    const root = volume([])
    const log = boot(root)
    expect(log).not.toMatch(/moved|REFUSED/)
    expect(log).toContain(`DATA=${root}/opt/data/tasks\n`)
    expect(existsSync(join(root, 'opt/data/tasks'))).toBe(true)
    expect(state(root)).toMatchObject({ outcome: 'none', files_before: '0', files_after: '0' })
  })

  it('on a seat with no kind of work and no tree makes neither a tree nor a record', () => {
    const root = volume([])
    const log = boot(root, '')
    expect(log).not.toMatch(/^mount /m)
    expect(existsSync(join(root, 'opt/data/tasks'))).toBe(false)
  })
})

/**
 * Firm inputs adopt live (2026-11-04): every kind of work's inputs land as a VERSIONED
 * copy behind a symlink, validated by the runner's own validator BEFORE the
 * swap. The helpers in entrypoint-fetch-inputs.sh are run as the kind-of-work fragments
 * call them, against a fake vault (aws), a stub validator and a fake root; the
 * root firm-inputs applier (overlay firm_inputs_applier) does the same live.
 * The falsifiers: swap before validating (a refused copy goes live), `rm -rf;
 * mv` (no symlink, no version), and a refusal that removes the live copy.
 */
describe('entrypoint kind-of-work fragments: versioned firm inputs, validated before the swap', () => {
  const HELPER = resolve('operator/templates/entrypoint-fetch-inputs.sh')
  const KIND_CODE = (kind: string) =>
    readFileSync(resolve(`operator/templates/entrypoint-${kind}.sh`), 'utf8')
      .split('\n')
      .filter((l) => !/^\s*#/.test(l))
      .join('\n')
  const INPUTS_ENV: Record<string, string> = {
    demand: 'TASKS_DEMAND_INPUTS',
    drafting: 'TASKS_DRAFTING_INPUTS',
    litigation: 'TASKS_LITIGATION_INPUTS',
  }

  for (const [kind, env] of Object.entries(INPUTS_ENV)) {
    it(`the ${kind} fragment adopts through the versioned helper, never rm -rf + mv`, () => {
      const f = KIND_CODE(kind)
      const V = `"\${${env}}"`
      expect(f).toContain(`_kind_inputs_begin ${kind} ${V}`)
      expect(f).toContain(`_adopt_kind_inputs ${kind} ${V} "\${${env}}.r2.tmp"`)
      expect(f.indexOf('_kind_inputs_begin')).toBeLessThan(f.indexOf('if _fetch_kind_inputs'))
      expect(f).not.toContain(`rm -rf ${V}\n`)
      expect(f).not.toContain(`mv "\${${env}}.r2.tmp" ${V}`)
    })
  }

  it('the chronology config is adopted after the bundle mounts, through the same helper', () => {
    const kinds = readSeatScript('operator/templates/entrypoint-work-kinds.sh')
    const adopt = kinds.indexOf(
      '_adopt_kind_inputs medchron "${MEDCHRON_FIRM_CONFIG}" "${MEDCHRON_FIRM_CONFIG}.r2.tmp"'
    )
    expect(adopt).toBeGreaterThan(kinds.indexOf('. /app/entrypoint-bundles.sh'))
    expect(kinds).not.toContain('mv -f "${MEDCHRON_FIRM_CONFIG}.r2.tmp" "${MEDCHRON_FIRM_CONFIG}"')
  })

  const world = () => {
    const root = mkdtempSync(join(tmpdir(), 'firm-inputs-'))
    const shims = join(root, 'shims')
    mkdirSync(shims)
    const shim = (name: string, body: string) =>
      writeFileSync(join(shims, name), `#!/bin/sh\n${body}\n`, { mode: 0o755 })
    // head-object answers the ETag; cp lands litigation-firm.yaml with the budget word.
    shim(
      'aws',
      [
        'case "$1 $2" in',
        '  "s3api head-object") echo "\\"$(cat "$FAKE_DIR/etag")\\""; exit 0 ;;',
        '  "s3 cp") for a in "$@"; do d="$a"; done; mkdir -p "$d"; printf \'budget: %s\\n\' "$(cat "$FAKE_DIR/budget")" > "$d/litigation-firm.yaml"; exit 0 ;;',
        '  "s3 ls") exit 0 ;;',
        'esac',
        'exit 2',
      ].join('\n')
    )
    shim('chown', 'exit 0')
    shim('sleep', 'exit 0')
    shim(
      'install',
      'args=""; while [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2 ;; *) args="$args $1"; shift ;; esac; done; exec /usr/bin/install $args'
    )
    // The stub validator: `-m tasks.litigation.firm <dir>`, exit 1 on a "bad" budget.
    shim(
      'validator',
      'if grep -q bad "$3/litigation-firm.yaml"; then echo "litigation-firm.yaml: budget is not a number" >&2; exit 1; fi; echo OK; exit 0'
    )
    mkdirSync(join(root, 'config'))
    return { root, shims }
  }

  const boot = (w: { root: string; shims: string }, etag: string, budget: string) => {
    writeFileSync(join(w.root, 'etag'), etag)
    writeFileSync(join(w.root, 'budget'), budget)
    const script = [
      'set -euo pipefail',
      'log() { echo "LOG $*"; }',
      'R2_BUCKET_CONFIG=b CUSTOMER_SLUG=pilot R2_ACCESS_KEY_ID=k R2_SECRET_ACCESS_KEY=s _seed_endpoint=http://e',
      `. "${HELPER}"`,
      `DIR="${w.root}/config/litigation"`,
      '_kind_inputs_begin litigation "${DIR}"',
      'if _fetch_kind_inputs litigation "${DIR}" litigation-firm.yaml; then',
      '  _adopt_kind_inputs litigation "${DIR}" "${DIR}.r2.tmp" || true',
      'fi',
    ].join('\n')
    // nosemgrep: javascript.lang.security.audit.dangerous-spawn-shell.dangerous-spawn-shell - a test running the repo's own shell helper on a temp dir it made; no outside input
    const r = spawnSync('bash', ['-c', script], {
      encoding: 'utf8',
      timeout: 20000,
      env: {
        PATH: `${w.shims}:/usr/bin:/bin`,
        FAKE_DIR: w.root,
        SMD_KIND_INPUTS_STATE_DIR: join(w.root, 'run/smd-kinds'),
        SMD_FIRM_VALIDATOR_PYTHON: join(w.shims, 'validator'),
        SMD_FIRM_LINK_PYTHON: 'python3',
      },
    })
    expect(r.status, r.stderr + r.stdout).toBe(0)
    return r.stdout
  }
  const live = (w: { root: string }) => join(w.root, 'config/litigation')
  const word = (w: { root: string }) =>
    readFileSync(join(w.root, 'run/smd-kinds/litigation.inputs'), 'utf8').trim()
  const versions = (w: { root: string }) =>
    readdirSync(join(w.root, 'config'))
      .filter((n) => n.startsWith('litigation.v'))
      .sort()

  it('lands a versioned copy behind a symlink, and a refused copy never replaces it', () => {
    const w = world()
    let out = boot(w, '1a2b3c4d00ff', '100')
    expect(lstatSync(live(w)).isSymbolicLink()).toBe(true)
    expect(readFileSync(join(live(w), 'litigation-firm.yaml'), 'utf8')).toBe('budget: 100\n')
    expect(versions(w)).toEqual(['litigation.v1a2b3c4d'])
    expect(word(w)).toBe('fetched')
    expect(out).toContain('(version 1a2b3c4d)')

    out = boot(w, 'badbadba0000', 'bad')
    expect(readFileSync(join(live(w), 'litigation-firm.yaml'), 'utf8')).toBe('budget: 100\n')
    expect(versions(w)).toEqual(['litigation.v1a2b3c4d'])
    expect(word(w)).toBe('rejected')
    expect(out).toMatch(
      /ERROR: the litigation firm inputs .*do not validate.*budget is not a number/
    )
    expect(existsSync(`${live(w)}.r2.tmp`)).toBe(false)
  })

  it('converts a pre-versioning copy and prunes to the newest three', () => {
    const w = world()
    mkdirSync(live(w))
    writeFileSync(join(live(w), 'litigation-firm.yaml'), 'budget: 1\n')
    spawnSync('touch', ['-t', '202501010000', live(w)])
    for (const [i, etag] of ['aaaaaaaa', 'bbbbbbbb', 'cccccccc', 'dddddddd'].entries()) {
      boot(w, `${etag}00`, String(i + 2))
      spawnSync('touch', ['-t', `20260101000${i}`, join(w.root, `config/litigation.v${etag}`)])
    }
    expect(lstatSync(live(w)).isSymbolicLink()).toBe(true)
    expect(readFileSync(join(live(w), 'litigation-firm.yaml'), 'utf8')).toBe('budget: 5\n')
    // The legacy copy (00000000) and the oldest new one are pruned.
    expect(versions(w)).toEqual([
      'litigation.vbbbbbbbb',
      'litigation.vcccccccc',
      'litigation.vdddddddd',
    ])
  })
})
