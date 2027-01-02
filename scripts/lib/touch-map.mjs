/**
 * Touch map: which changed paths reach a client.
 *
 * The runtime-AC merge gate (scripts/runtime-ac-proof.mjs) used to read only
 * the PR body, so a PR that changed a kind of work and wrote no `(runtime)` row
 * at all passed: there was nothing in the body to check. This module answers
 * the one question the body cannot: does the diff touch something a client
 * reaches? It reads only the changed paths, which a machine can see, never the
 * author's account of the change.
 *
 * Four classes, most specific first:
 *
 *   send-path    code that composes, binds or transmits a message a client
 *                receives (the reply plugin, the broker's send verbs and
 *                fences, the mail connector, the send-render contract), and
 *                the Enforcer and the Recorder, which a send cannot pass without
 *   client-work  code a client's request runs through on a seat or on the
 *                client's ops workspace (the task code, connectors, skills,
 *                the broker, the other Core components, the overlay's plugins and shared modules, the
 *                drafting templates, the packs, and the Document Deliverables
 *                System with the workspace programs that run it).
 *   seat         what a seat is built and booted from (the image templates,
 *                the overlay's bootstrap and appliers, a live customer.yaml,
 *                provisioning and boot smoke), and the client workspaces'
 *                configuration (ops-machine/workspaces.json)
 *   none         everything else: docs, tests, CI, hooks, the web app,
 *                workers, laptop-side fleet and ops tooling
 *
 * Test files never count. A change confined to tests changes no behavior on
 * a seat, and counting it would mark every test-hardening PR as client work.
 *
 * DERIVED FROM THE REPLAY, not from guesswork: the globs were read off the
 * changed-path distribution of the 1,120 PRs merged 2026-09-01 to 2026-11-09,
 * and tests/fixtures/touch-map/replay.json pins the classification of named
 * PRs on both sides (tests/touch-map.test.ts). Laptop-side fleet tooling
 * (operator/bin/lib/fleet) is deliberately `none`: it builds and releases
 * seats but no client request runs through it, and the release itself is
 * already proven by its own checks.
 */

/** A path segment or filename that marks a test, fixture or test kit. */
const TEST_PATH_RE =
  /(^|\/)(tests?|__tests__|fixtures|testdata)\/|(^|\/)(test_[^/]*|[^/]*_test\.py|[^/]*\.(test|spec)\.[cm]?[jt]sx?|conftest\.py|[^/]*testkit[^/]*)$/

/**
 * Ordered rules. The first match wins, so the narrow send-path rules sit above
 * the broad client-work rules that would otherwise swallow them.
 * @type {{ cls: 'send-path' | 'client-work' | 'seat', re: RegExp }[]}
 */
export const TOUCH_RULES = [
  // send-path
  { cls: 'send-path', re: /^operator\/hermes-smd-overlay\/plugins\/hermes-smd-reply\// },
  {
    cls: 'send-path',
    re: /^operator\/workspace_broker\/(reply_binding|transmit_verbs|send_as_acts|participant_fence|participant_lookup|delivery_proof|msgraph_ops|agentmail_ops)\.py$/,
  },
  { cls: 'send-path', re: /^operator\/connectors\/msgraph-mail\// },
  { cls: 'send-path', re: /^operator\/contracts\/send-render\.yaml$/ },
  // The Enforcer decides whether a message may go; the Recorder writes the row a send is refused without.
  { cls: 'send-path', re: /^operator\/core\/(enforcer|recorder)\// },

  // client-work
  { cls: 'client-work', re: /^operator\/runners\// },
  { cls: 'client-work', re: /^operator\/connectors\// },
  { cls: 'client-work', re: /^operator\/skills\// },
  { cls: 'client-work', re: /^operator\/workspace_broker\// },
  { cls: 'client-work', re: /^operator\/core\// },
  { cls: 'client-work', re: /^operator\/templates\/drafting\// },
  { cls: 'client-work', re: /^operator\/hermes-smd-overlay\/(plugins|shared)\// },
  // The firm's documents are built from the law pack, and the firm's workspace
  // builds and checks them through the Document Deliverables System, its
  // adapters and the pickup that claims each task: every one reaches a client.
  { cls: 'client-work', re: /^operator\/packs\// },
  { cls: 'client-work', re: /^operator\/document_deliverables\// },
  // What it was before 2026-12-30, which a change from before then still names.
  { cls: 'client-work', re: /^operator\/workrunner(_adapters)?\// },
  { cls: 'client-work', re: /^operator\/eight\// },
  { cls: 'client-work', re: /^operator\/ops-machine\/finisher\// },
  // The workspace's programs that run a client's task, named for the component
  // they belong to: `coordinator` (its tick, its taking of a task and a task's
  // run), `supervisor`, and `walled` and `walls` (the agent and its fence);
  // until 2026-12-30 `finisher`, `workrunner` and `monitor`, which a change from
  // before then still names. A new program of any of them carries its name and is
  // caught here; the workspace's own upkeep (triage, failover, idle stop, sweep,
  // the shell) is not. The launcher they all start the checkout's code with is
  // one of them.
  {
    cls: 'client-work',
    re: /^operator\/ops-machine\/bin\/(?:ops-)?(?:coordinator|supervisor|walled|walls|finisher|workrunner|monitor)\b[^/]*$/,
  },
  { cls: 'client-work', re: /^operator\/ops-machine\/run$/ },

  // seat
  { cls: 'seat', re: /^operator\/templates\// },
  { cls: 'seat', re: /^operator\/hermes-smd-overlay\// },
  { cls: 'seat', re: /^operator\/customers\/(?!_template\/)[^/]+\// },
  // A client's ops workspace is configured in one file: which kinds of work it
  // takes, the reasons a request is handed to it and whether its lead runs. It is to the
  // workspace what customer.yaml is to the seat.
  { cls: 'seat', re: /^operator\/ops-machine\/workspaces\.json$/ },
  { cls: 'seat', re: /^operator\/bin\/(provision-customer|boot-smoke-test)\.sh$/ },
  { cls: 'seat', re: /^operator\/bin\/lib\/(stage-[^/]+|medchron-vendor-[^/]+)\.sh$/ },
]

/**
 * Whether a path is a test, a fixture or a test kit (never a client surface).
 * @param {string} path - repo-relative, forward slashes
 */
export function isTestPath(path) {
  return TEST_PATH_RE.test(String(path ?? '').replace(/^\.\//, ''))
}

/** The classes that make a PR a client-surface PR. */
export const CLIENT_SURFACE_CLASSES = ['send-path', 'client-work', 'seat']

/**
 * The class of one changed path.
 * @param {string} path - repo-relative, forward slashes
 * @returns {'send-path' | 'client-work' | 'seat' | 'none'}
 */
export function classifyPath(path) {
  const p = String(path ?? '').replace(/^\.\//, '')
  if (p === '' || TEST_PATH_RE.test(p)) return 'none'
  for (const rule of TOUCH_RULES) if (rule.re.test(p)) return rule.cls
  return 'none'
}

/**
 * The classes a PR's changed paths touch, and the paths behind each.
 *
 * `cls` is the most specific class touched (send-path over client-work over
 * seat), or `none`. `clientSurface` is true when any path is a client surface.
 *
 * @param {string[]} paths
 * @returns {{ cls: 'send-path' | 'client-work' | 'seat' | 'none', clientSurface: boolean, byClass: Record<string, string[]> }}
 */
export function classifyPaths(paths) {
  /** @type {Record<string, string[]>} */
  const byClass = {}
  for (const p of paths ?? []) {
    const c = classifyPath(p)
    if (c === 'none') continue
    ;(byClass[c] ??= []).push(p)
  }
  const cls = CLIENT_SURFACE_CLASSES.find((c) => byClass[c]) ?? 'none'
  return { cls, clientSurface: cls !== 'none', byClass }
}
