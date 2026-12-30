<!--
Enterprise PR template. Every section is required unless explicitly marked
optional. Reviewers: do not approve a PR that leaves the "Acceptance
criteria status" or "Linked issue" sections blank or templated. AC
auto-ticking on merge is documented at:
https://github.com/venturecrane/crane-console/blob/main/docs/runbooks/ac-tick-workflow-rollout.md
-->

## Summary

<!-- 2-3 sentences. What changed and why. -->

## Root cause

<!--
Required when the title starts with `fix` and the change touches a client
surface (the merge check reads it: scripts/fix-kind-proof.mjs). Delete the
section otherwise. Fix the root cause, not the symptom. Review rejects a fix
that cannot answer all three.
-->

- Cause: <!-- the root cause in one sentence, and how many past tasks had it (the number and how it was counted) -->
- Unseen: <!-- path of a test file this PR changes, and the variation in it the fix was NOT built from -->
- No special lists: <!-- "none typed in", or each file that types in a name, value, matter or document and why it is not the answer to one case. A fix that depends on one is a patch and does not ship. -->

<!--
If this PR raises or removes a spend limit, or changes what a client is told
about the engagement (letter text, scope, price), add his own words from chat:

Captain approval: "<his words>" (YYYY-MM-DD)

The merge check holds the PR without it (scripts/captain-approval-proof.mjs).
Never write the quote for him.
-->

## Linked issue

<!--
Use one of:
  Closes #NNN     — this PR fully resolves the issue
  Refs #NNN       — this PR is partial; the issue stays open
  None            — only for chores with no associated issue (rare; explain)
-->

Closes #

## Acceptance criteria status

<!--
For each acceptance criterion in the linked issue, state which commit/file
satisfies it OR mark it deferred with `scope-deferred` label + rationale below.

Do not skip ACs you didn't touch — list them all and mark them as already-met,
N/A, or deferred. Reviewers approve based on this table.

LAYER TAGS. ACs authored per the reachability contract carry a `(repo)` or `(runtime)` tag, and
the tag rides into this table verbatim. A `(runtime)` AC is a gate on a live
layer: D1, R2, the Fly volume, the running Machine, monitoring, or an external
record. Marking one `met` requires a `crane_verify` ID (`vfy_...`) in the
Evidence column, not a file:line — a file:line says the code exists, which is
not the same claim. If the gate is not actually closed, mark the AC
`deferred` and put in the row who switches it on and by when:
`owner: <who>; enforce_by: YYYY-MM-DD`. "not met", "unmet", "pending" and
"not yet" are not accepted. `.github/workflows/runtime-ac-proof.yml` blocks the
PR otherwise, reading any table with a Status column under any heading. See
`docs/doctrine/wired-contract.md` and Law 9.

CLIENT SURFACE. When the diff touches a kind of work, a seat or the send path
(`scripts/lib/touch-map.mjs`), add at least one `(runtime)` row naming the act
a client performs; the check warns when there is none. An `n/a` on such a PR
says why: `n/a: <why it does not apply>`. A bare `n/a` there fails the check.
-->

| AC (verbatim from issue) | Status               | Evidence                         |
| ------------------------ | -------------------- | -------------------------------- |
|                          | met / deferred / n/a | commit / file:line / explanation |

## Deferred ACs (required if `scope-deferred` label is set)

<!--
Only fill this section if you are deferring one or more ACs. Each deferred AC
needs a rationale and a follow-on issue. The `scope-deferred` label is what
unblocks any TODO-in-source CI check — without this section filled in, that
check will fail.
-->

- **AC:** _(verbatim text)_
  - **Why deferred:** _(scope, dependency, infra gap, etc.)_
  - **Tracked in:** #NNN

## Test plan

- [ ] `npm run verify` passes
- [ ] _(feature-specific manual verification)_

## Security Checklist

<!--
Pause and check each item. Self-attestation is the floor; the Semgrep gate
and Secret Detection workflow are the belt-and-suspenders.
-->

- [ ] No secrets in code or comments
- [ ] No PII exposed in frontend responses
- [ ] Input validation on new endpoints
- [ ] Parameterized queries for any SQL (use `.bind()`)
- [ ] Auth required on new endpoints
- [ ] No internal IDs that enable enumeration

## Feature Impact

<!--
Does this PR remove, disable, or change any existing user-facing
functionality?

Write "None" if no existing features are affected.
Write "Authorized — #{directive}" if the Captain approved the removal/change.
If neither applies, STOP — fetch `crane_doc('global', 'guardrails.md')`.
-->

**Feature impact:** None

## Deployment Notes

<!-- Schema migrations, env vars, secret rotations, manual ops? Leave blank if standard deploy. -->

🤖 Generated with [Claude Code](https://claude.com/claude-code)
