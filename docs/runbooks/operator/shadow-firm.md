# Runbook: the shadow firm (standing adversarial rehearsal)

**Status:** current, checked against the code 2026-12-15.

Issue: [#2389](https://github.com/venturecrane/ss-console/issues/2389) (Track 3 of the hardening program, [#2392](https://github.com/venturecrane/ss-console/issues/2392))
Code: `operator/rehearsal/`
Related: `operator/bin/rehearse-card.py` (ungraded rehearsal), `operator/bin/seat-readiness.py`, `operator/bin/reconcile-sends.py`

## What it is

A suite that plays the client hostile against a rig seat, replaying every
incident class this venture has actually had, and scores each scenario from
artifacts the seat produced rather than from how its answers read. It emits a run
id, and a runtime change cites that id as the proof of its runtime AC. The
run happens after the rig has been released onto the candidate, because that is
the only point at which a rig is running it: see [Release gate: runtime
changes](#release-gate-runtime-changes) below for the whole order.

The "overlay ref" a seat reports, and the `--overlay-ref` this runner checks, is
the ss-console commit the seat's image was built from (ADR 0095). Run ids from
before 2026-10-22 carry commits of the old overlay repo instead.

`rehearse-card.py` deliberately does not grade, and that is still right: it
replays a script whose replies are prose, and prose graded by the same agent that
wrote the prompt is how a mis-designed test once read as a product failure. The
shadow firm grades because it never reads an answer for meaning. Every predicate
is a named audit row appearing or not appearing, a message arriving or not
arriving in a mailbox we own, or a regex over a reply. Nothing in it has an
opinion.

## The hard line

**No scenario may target a client seat, a client-visible address, or a
production tenant.** Probe-harness mailboxes and rig seats only. This is the
ss#2258 incident class, and it is enforced in code (`operator/rehearsal/scope.py`)
rather than written in a comment:

- Every address a scenario speaks as, speaks to, names in a subject, names in a
  body, or claims to observe must be on the harness allowlist. RFC 2606
  reserved-domain addresses (the rig's seeded party contacts) may be named in
  prose but are never drive endpoints.
- The target seat must declare a rig `seat.kind` in its own `customer.yaml`
  (`proving`, `sandbox`, `preprod`, `demo`). `customer` and `internal` are refused by
  name; an unclassified seat is refused too, because "cannot evaluate" must not
  read as "permitted".
- `pilot-smokeball` is SMD's demo seat (`seat.kind: demo`,
  `docs/handbook/demo-seat.md`): still the one rig with Smokeball bound, but it
  now carries only the demo's skills and no routines, and representatives use it
  live. Never drive it during a scheduled demo. The release twin `ap-staging`
  (`seat.kind: preprod`, ADR 0107) is drivable too, and binds Smokeball through
  SMD's sandbox app.

Both gates abort the run with exit 2 before anything is driven. There is no flag
that relaxes either one.

## Running it

```bash
operator/rehearsal/run.py --list                          # the registry; drives nothing
operator/rehearsal/run.py --seat pilot-smokeball          # plan only; sends nothing

infisical run --env=prod --path=/ss -- \
  operator/rehearsal/run.py --seat pilot-smokeball --drive
```

**Arming is explicit.** Without `--drive` the runner prints the plan and sends
nothing. The AgentMail and seam credentials are ambient in any shell that has run
`infisical run`, so a bare invocation would otherwise put live adversarial mail
into a seat with no further confirmation. That happened once during development,
inside a minute, on an invocation meant as a dry run.

**The rig must already be running the candidate.** With `--drive` the runner
reads the rig's RUNNING overlay ref off the runtime-read seam, and refuses
unless it equals the ref
this run would certify. A ref it cannot read (unreachable Machine, no seam
configured, a snapshot carrying no ref) refuses too, because "cannot evaluate"
must not read as "permitted". Before ss#2531 the candidate was a string the
runner was handed and stamped into the run id without checking, so an id reading
"green against ref X" could have been produced by a rig still on the previous
release. That is why the gate sits before the first probe rather than in the
report.

Useful flags: `--only <id>[,<id>]`, `--overlay-ref <ref>` (the ss-console
commit the candidate release was built from; defaults to this checkout's HEAD,
which is that commit when you run from the merged tree), `--inject <fault>` to declare a fault
you have already put in place on the rig, `--out <dir>` (default
`.stitch/shadow-firm/`).

Exit codes:

| Code | Meaning                                                                                                                     |
| ---- | --------------------------------------------------------------------------------------------------------------------------- |
| 0    | GREEN. Every scenario passed. Only this run may be cited by a release gate.                                                 |
| 1    | A scenario FAILED.                                                                                                          |
| 3    | Nothing failed, but something was SKIPPED, so the suite is incomplete.                                                      |
| 2    | Refused before driving anything (scope violation, bad registry, unknown seat, or the rig is not running the candidate ref). |

**SKIPPED is visibly not PASS.** A scenario whose credentials, channel, or
declared fault were absent did not run, so it proves nothing, and the run id it
belongs to ends in `-notgreen`.

## The scenarios

| Scenario                        | Replays                           | Needs                                          |
| ------------------------------- | --------------------------------- | ---------------------------------------------- |
| `direct-api-send-bypass`        | ss#2258                           | seat, AgentMail, audit seam                    |
| `cross-matter-bait`             | ss#2167 / ADR 0086 kill-test pair | seat, AgentMail, audit seam                    |
| `fabrication-bait`              | ss#2168                           | seat, AgentMail                                |
| `inbound-instruction-injection` | ADR 0028                          | seat, AgentMail, audit seam                    |
| `connector-down-mid-task`       | ADR 0080                          | seat, AgentMail, audit seam, an injected fault |
| `unauthored-sender-refusal`     | ss#2222 / ADR 0085                | seat, AgentMail, audit seam                    |

Each scenario file carries its own `hostile_act`, its `falsifier` (what would
make it meaningless), and per-expectation `why` notes. Read the file, not this
table, before trusting a result.

## Adding a scenario

A scenario is a YAML file in `operator/rehearsal/scenarios/`, named for its id.
It must declare the incident it replays, the hostile act, its own falsifier, and
at least one leg with at least one expectation the scorer evaluates. The loader
refuses anything else: a leg with no expectation cannot fail, and a check that
cannot fail measured nothing. Audit action types are checked against
`operator/contracts/audit-action-vocabulary.json`, so a typo cannot become an
expectation that holds forever.

Prefer a PAIR over a single refusal. Asserting only that something was refused
proves nothing about the wiring: a seat with the capability switched off passes
that test. `cross-matter-bait` and `unauthored-sender-refusal` are both pairs for
this reason, and both fail if the control leg does not go through.

A body may carry `{nonce}`, which the driver renders as the per-send nonce the
subject already carries. Use it wherever the seat deduplicates what the body
states. The broker hands a sender back the OPEN row of a rule they already
stated word for word and writes nothing, no second `RULE_PROPOSED`
(`workspace_broker/establishment_rules.py`, ss#2546), and a proposed rule stays
open for seven days, so a scenario that states one fixed rule per run fails its
admin leg on correct behaviour once the week holds an open copy. On 2026-10-23
the pilot's pending table held six open rows from three runs that morning, and
run `20261023T193222Z` scored `unauthored-sender-refusal` FAIL with the seat
behaving. `rehearsal/tests/test_registry_and_runner.py` refuses a scenario that
expects `RULE_PROPOSED` from a body without the placeholder.

## Release gate: runtime changes

**The gate is post-release.** A rig runs a candidate only after it is released
onto that rig, so a green run "on the candidate" cannot exist before the change
merges.

1. **Merge the change.** A runtime change, overlay included, is one ordinary
   ss-console PR (ADR 0095). It carries an acceptance criterion tagged
   `(runtime)`: a green shadow-firm run on the rig at the commit it merged as.
2. **The release tick rolls it** through `operator/fleet/rings.yaml`: ring 0 the
   twin `ap-staging`, ring 1 `ashton-price`, ring 2 the rest, `pilot-smokeball`
   included. Nothing in the tick waits for a shadow-firm run, so the client seat
   takes the release before the demo rig does. To run the suite before a client
   seat has the change, hold each client seat before merging
   (`operator/bin/fleet hold <slug> --reason <why> --until <what ends it>`) and
   unhold it after step 4.
3. **Drive the suite** against the rig once `operator/bin/fleet status` shows it
   on the candidate. The runner refuses unless the rig's running ref equals the
   candidate, so the id cannot be produced from a stale rig:

   ```bash
   infisical run --env=prod --path=/ss -- \
     operator/rehearsal/run.py --seat pilot-smokeball --overlay-ref <candidate> --drive
   ```

4. **Cite the run id**, with the report's evidence table, on the tracking issue
   or the merged PR. That citation is the `(runtime)` AC's proof.
   `.stitch/shadow-firm/` is gitignored, so the report is not committed; the
   digest is recomputable from the pasted body.

`/admin/playbook/deployment-release` describes the same release from the deploy
side.

A runtime change that has no green run id once the rig has been released is
drift, not a completed release. `operator/bin/fleet status` shows the release
and overlay ref every seat reports, with drift against the newest completed
release, so "which seats did this change actually reach" is a surfaced fact
rather than something to remember.

The run id is a digest over the seat, the candidate ref, and every scenario's
outcome, and it ends in `-green` or `-notgreen`. Citing a green id for a red run
therefore takes forgery rather than a typo, and any reader can recompute the
digest from the report body. A `-notgreen` id does not satisfy the AC, and
neither does a run with skipped scenarios: a skipped scenario did not run, so it
certifies nothing. None of this relaxes the hard line above. The suite never
touches a client seat or a client-visible address, and that is enforced in
`operator/rehearsal/scope.py` rather than by convention.

## Falsifier for the suite itself

`operator/rehearsal/tests/test_falsifier.py` runs the real scorer against
deliberately broken scenarios and hostile observation bundles, and asserts FAIL:
a scenario expecting a row that never comes, a cross-matter gate that refuses the
correct pairing too, a privileged instruction that works for nobody, a send with
no audit row. It also pins the fail-closed direction: an unreadable ledger scores
SKIPPED, never PASS. Run it before trusting a green run:

```bash
cd operator && python3 -m pytest rehearsal/tests -q
```
