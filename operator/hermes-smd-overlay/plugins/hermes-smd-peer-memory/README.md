# hermes-smd-peer-memory

Per-peer working-preference memory — the **learned lane** of the Operator
relationship model (ADR 0048). The Operator's personality is its relationships,
applied: for each colleague it works with, a separate memory of how *that*
person likes to work with it, captured from the content of their requests on any
channel and surfaced before each turn.

Hermes' native `memory` tool is per-profile and identity-blind (one
`MEMORY.md`/`USER.md`, no per-peer keying, no capture nudge). This plugin builds
the per-peer layer on top of it — zero changes to Hermes core.

## How it works

| Hook | Role |
| --- | --- |
| `pre_llm_call` | Carries the only per-peer id Hermes threads (`sender_id`) and the turn's message. Stashes who is speaking and, on an email, what they wrote themselves, by `session_id`, and injects the per-peer context block: the peer's active preferences, each with a short tag, plus, on every sender-attributed turn, the capture instruction (without it the lane never fills, ss #1941). |
| `on_session_end` | Evicts the session's stash. |

The `record_peer_preference` handler checks and writes in one place, so its
answer is what happened: `ok: true` with what was kept and which tags ended, or
`ok: false`, why, and that the reply must not say otherwise.

Capture is **explicit**, via the agent-callable `record_peer_preference` tool:
the agent records a concrete *stated* or *demonstrated* preference. There is no
inference path — trait/psychological labelling is rejected by construction (no
trait column; `source` is the only provenance). This is the line that keeps the
learned lane from becoming Honcho-by-the-back-door.

**The latest thing they said is followed.** When what a person says, in any
words, changes or ends a listed preference, the agent names it by its tag in
`replaces`, with the new preference or alone. The agent reads the meaning; the
code checks that each tag is exactly one of that person's own active rows (same
customer, person, persona, space and kind) and writes nothing if any is not. An
ended row keeps its words, with `superseded_by` (the new row's id, or
`taken_back`), `ended_at` and `ended_in` (the session).

**A person's own instruction.** What one of the client's own people states in an
email has one way in, `store.keep_stated`: `quote` must be their exact words from
that email, the line may name nobody else, and a second reading
(`shared.rule_reading`) checks the line against everything they wrote. It answers
that the line is right, repeats or replaces a listed row, is wrong (it goes back
to the agent with why) or is nothing lasting. One that could not be read is not
kept and becomes SMD's item. The words are stored in `quote`, and a stated row
with them is shown as the person's own instruction
(`store.is_instruction`): it holds until their own words end it. A stated row
without them (older, or said in a chat) is a preference, as before. What is
written to a person who did not ask for it follows their notes too:
`python -m shared.person_notes <address>` gives them for anyone on the client's
staff list, and for nobody else.

## Trust contract (ADR 0048)

- **Stated or demonstrated only. Never a trait label.** "Wants bullet
  summaries" ✓. "Is impatient" ✗.
- **Server-side attribution.** The peer is the turn's sender, resolved from the
  stash; the agent cannot record a preference for someone else.
- **Taint-aware.** A turn that read untrusted content keeps only what one of the
  firm's own people stated in this email, in their exact words (`quote`), with no
  `why` or `how_to_apply`: injected instructions must not plant durable per-peer
  memory. A sender off the roster, a *demonstrated* preference and a chat (where
  Hermes mixes in the message being answered) keep nothing there. In an email's session, a turn that is not the person's own
  message keeps nothing.
- **Reversible + inspectable.** Nothing is deleted; Captain reads and overrides
  through the admin Learned lane (ss-console `memory_export?table=peer_preferences`).

## Storage

`peer_preferences` on the per-customer **agent-state** D1 binding
(`SMD_D1_AGENT_STATE_BINDING`, falling back to `SMD_D1_AUDIT_BINDING`) — the
same hermes-writable file as `agent_skills_inventory`, created idempotently at
register time. Not the broker-owned audit ledger; not the Honcho mirror. See
`schemas.py` for the table.

## Authored seed

The **authored** relationship lane (ADR 0048 — `customer.yaml relationship:` →
`SOUL.md`) is the seed: per-person preferences written for the engagement. This
plugin writes the same *kind* of per-person preference, captured live. Two
sources, one model.

## Space mode (ADR 0091, a seat several people share)

On a seat whose customer.yaml authors `people:` (the couples role), Hermes'
native memory is off (`bootstrap.translate`) and this plugin replaces it:

- Every row carries the **space** it was said in (`person:<id>` or `shared`),
  resolved by `shared.space` from the turn's channel, never named by the model.
  A turn is injected only rows from the spaces it may read: a person's DM reads
  `shared` and their own; the group reads `shared`; an unresolved turn reads
  nothing.
- A **`remember`** tool keeps a fact in the current space (`kind = 'memory'`).
  It takes no space argument, and it is registered only on a space-mode seat.
- A person's Telegram id and email resolve to one `person:<id>`, so their
  preferences follow them across channels.
- A write whose space is unresolved is refused, and so is a `remember` on a
  tainted turn outside the person's own space.
- A preference kept in another space is shown without a tag: it is changed where
  it was said.

The columns after the first release (`space`, `kind`, `from_web`, `ended_at`,
`ended_in`, `quote`) are added by `store.ensure_schema` to a table
created before them (`schemas.PEER_PREFERENCES_ADDED_COLUMNS`): that is this
table's migration. Older rows read `''` / `'preference'` and are never injected
on a space-mode seat. A seat without `people:` never enters the space branch.
