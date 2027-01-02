---
title: Knowledge & Memory
section: engineering
order: 3
owner: engineering
review_every: 90
summary: The three knowledge lanes - authored, learned, inferred - that compose the Operator's model of a client, why the Operator reads all three but writes none of the authored lane, and why the memory is part of the moat
sources:
  - label: ADR 0048 - Operator relationship model
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0048-operator-relationship-model.md
  - label: ADR 0012 - customer.yaml storage
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0012-customer-yaml-storage.md
  - label: ADR 0019 - customer.yaml to profile translation
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0019-customer-yaml-to-profile-config-translation.md
  - label: ADR 0016 - Honcho disposition
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0016-honcho-disposition.md
  - label: ADR 0083 - Authorship model and output classes
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0083-authorship-model-output-classes.md
  - label: ADR 0091 - Privacy by space for multi-person seats
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0091-privacy-by-space-for-multi-person-seats.md
  - label: What a person states or a correction teaches (seat side)
    href: https://github.com/venturecrane/ss-console/blob/main/operator/core/knowledge_base/rule_record_stated.py
  - label: The one question any system asks of the Knowledge Base
    href: https://github.com/venturecrane/ss-console/blob/main/operator/core/knowledge_base/knowledge_base.py
  - label: The Knowledge Base and its map
    href: https://github.com/venturecrane/ss-console/blob/main/docs/plans/operator-learning/map.md
  - label: Peer-memory plugin (overlay)
    href: https://github.com/venturecrane/ss-console/blob/main/operator/hermes-smd-overlay/plugins/hermes-smd-peer-memory/__init__.py
  - label: ADR 0037 - The Operator Thesis
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0037-operator-thesis.md
last_reviewed: "2026-10-21"
---

This page explains what the Operator knows about a client and its people, where each kind of knowledge comes from, and what the Operator may and may not change about it. An administrator needs it when an agent's report about a seat's memory, a learned preference or a correction sends you here.

## Three lanes, one legible surface

The Operator's knowledge of a client composes three lanes into one human-readable, Captain-reviewable view (ADR 0048). A human employee's model of you is opaque; the Operator's is legible and correctable - that is delight, trust, and governance in one surface.

| Lane | Source | What it holds | Status |
| --- | --- | --- | --- |
| **Authored** | `customer.yaml`, Captain-set | How to work with each person; context; guardrails | Shipped - the seed |
| **Learned** | Overlay `hermes-smd-peer-memory` plugin, keyed per peer, stored on the seat's volume | How each person actually works, observed over sessions | Shipped |
| **Inferred** | `persona_observations` / Honcho | Unstated patterns from history | Configured per engagement (Phase 2) |

The Operator **reads the authored and learned lanes**; inferred conclusions are mirrored for review and never read at runtime (below). It **cannot write the authored lane and cannot raise its own permissions** (ADR 0048 §2c; see `/admin/playbook/autonomy-governance`). Relationship state shapes help, style, and anticipation; it never self-grants capability or autonomy. A good employee learns your coffee order on their own; they do not start wiring money because they feel trusted (ADR 0048 §2c).

## The authored lane: customer.yaml is the guide

The authored lane is `customer.yaml` - the Captain-authored configuration that is the high-confidence backbone of the model and the seed of every per-person relationship. It is where the human guide encodes how a specific business works, who its people are, and what the operator may do. This is the "guide" leg of the harness-plus-guide-plus-memory moat (ADR 0037, Tenet 4).

**Storage (ADR 0012).** Git is the source of truth. Each customer's config lives at one canonical path, is PR-reviewed, schema-validated, and secret-scanned before merge. On merge, CI projects the YAML into two read replicas: a normalized JSON projection in portal D1 (for fast portal reads on the hot path) and the canonical YAML under the customer's prefix in the shared `smd-customer-config` R2 bucket (`vaults/<slug>/customer.yaml`), which the Machine reads at boot and the root config applier polls (`.github/workflows/deploy.yml`). The replicas are never edited directly - if drift is ever detected, the resolution is always "re-sync from git," never "patch the replica." This is the GitOps pattern that Kubernetes manifests and Terraform state converged on: reviewability and version history come from git, read-path latency comes from local replicas. Onboarding and offboarding are themselves PRs. Critically, `customer.yaml` never contains literal secret values - the OAuth section declares scopes only, and secrets stay in Infisical or on the customer's volume (ADR 0012; see `/admin/playbook/operator-platform`).

**Translation (ADR 0019).** At Machine boot, the `hermes-smd bootstrap` CLI translates the authored `customer.yaml` into each persona's Hermes-native `config.yaml` and `SOUL.md`. The relationship block is materialized into `SOUL.md` and served back to the legible surface through a config-export seam. The translation is deterministic and idempotent (covered in `/admin/playbook/operator-platform`).

## The learned lane: per-person working preferences

The learned lane captures how each person likes to work - cadence (bullets versus prose), autonomy (act versus ask), how they word requests and corrections, how they refer to others - learned from the content of requests across sessions and communication channels (ADR 0048 §3, as amended 2026-06-16).

It is built by the overlay's **`hermes-smd-peer-memory`** plugin on top of Hermes, because Hermes' native memory is per-profile and identity-blind (one memory file per profile, no per-peer keying). The plugin supplies:

- **Explicit capture.** The agent records a stated or demonstrated preference with the `record_peer_preference` tool. The tool finds whose it is itself, so the agent never names the person, and it answers whether the preference was kept.
- **The latest thing they said wins.** When a person changes a preference or takes it back, the agent names the one it replaces from that person's list and the tool ends it. Nobody can end another person's preference. An ended one stays on file, marked with when and in which session it ended, and is no longer followed.
- **Per-peer keying.** Each unit is keyed on the person the turn belongs to (the verified inbound sender on email, the per-user id on communication channels that thread one), so one person's preferences stay separate from another's, and that peer's active preferences are injected at the start of each turn.
- **Spaces on a shared seat.** On a seat that authors `people:` (several people share it), every row is kept in the space it was said in, a turn sees only the spaces it may read, a person's communication channels resolve to one identity, and a `remember` tool keeps facts in the current space. (ADR 0091; overlay `core/knowledge_base/notes_space.py`.) Every other seat behaves as described above.
- **One record.** Hermes' own MEMORY.md and USER.md files, which have no author and are read whoever is asking, are off on every seat (`bootstrap/translate.py`).
- **Inspectable storage with provenance.** Rows live in the Machine-local agent-state SQLite database on the seat's own volume (`SMD_D1_AGENT_STATE_BINDING`), with source and session recorded, so they are Captain-inspectable and reversible (ADR 0016's mirror-don't-gate posture). The per-customer D1 this lane was first designed against was never built (ADR 0062).

Two disciplines keep this lane honest. First, each unit is a **stated or concretely demonstrated** preference, written as preference plus why plus how-to-apply - **never a trait or psychological label** (ADR 0048 §3). The model records "prefers bulleted summaries, asked for them twice," not "is a detail-oriented person." Second, **taint-aware learning**: on a session that ingested untrusted inbound, only what one of the firm's own people stated in their email is kept, in their exact words and nothing the agent added; everything else is refused, so an injected message does not become a learned rule (ADR 0048 §2f; the taint mechanism is in `/admin/playbook/autonomy-governance`).

There is no approval gate between the agent and its memory. Safety is the trust discipline (stated/demonstrated only), inspectability (the rows on the seat's volume), and taint-awareness - not an interposed queue (ADR 0048 §3).

## What the work teaches: how a person or the client wants documents done

The lane above is about working with a person. How documents are written, laid out, named and saved is kept apart, in the Knowledge Base's Standards, and the work itself keeps it up to date.

**What is kept.** Two sorts of thing, each one plain sentence with the person's own words and where they said it:

- **A stated rule.** Somebody on the client's staff says how it is to be done from now on. It is kept for whom they said it: themselves, the attorney whose work it is, or everyone.
- **A learned item.** Somebody corrects a document the Operator delivered. What is kept is the rule behind the correction, not the one spot. It belongs to the attorney whose document it was, whoever wrote the correction, and to that kind of document only.

A learned item can also come from two things nobody says outright: a change somebody at the client made themselves to a document the Operator delivered, and something about how a document is made that they ask for on one request and then on another. Either one is held as a candidate the first time and is used only when a second request shows it again. A changed document teaches only when everybody its Word file names as having worked on it is one of the client's own people, by the name in the seat's `users` or its roster of attorneys. A document the other side marked up names them, so it teaches nothing, and so does one that names nobody.

Nothing is learned from outside the client's staff, or from quoted or forwarded words; where it cannot be told whose a line is, it is not used (`operator/hermes-smd-overlay/shared/reply_text.py`, `own_words`). Nothing learned changes who may be written to, what may be sent or what is checked. A stated rule in an email the Operator Agent answers itself is said back once, on that answer. One handed over after a document's reply has gone is kept without a word, and nobody is written to about something learned.

**How it gets there.** The Operator Agent, or the Worker in the Document Deliverables System, hands over what it read. The seat checks who sent the email and that the words are theirs, then the Operator's own model reads them a second time against the rule. What is not yet certain, such as a question about how a document looks, is held as a candidate and shown to nobody; it is kept if a second instance bears it out, and dropped after 90 days otherwise. A change or a repeated ask that the second reading does not find the item right for is dropped at once. No reply waits for any of this. (`operator/core/knowledge_base/rule_record_stated.py`, `rule_held.py`, `rule_kept.py`.)

**One question, for any system.** Whatever is about to do a piece of work asks the Knowledge Base what applies to it, giving the kind of work, the person it is for or written to and, when there is one, the reader and the matter. The answer is the client's own rules, that person's rules and how that person likes to be worked with. Each item comes with its words, whether it was stated or learned, and whether it must be followed. A rule about one matter, one reader or one person is given for that one alone. What cannot be read is said to be unread, never empty. The Document Deliverables System asks it for every document and reply, and a Routine is given the answer before it starts, for the person the seat's settings have it write to. Today the programs of the two Routines, the litigation list and the negotiation watch, do not read what they are given, so a kept rule does not yet change them. (`operator/core/knowledge_base/knowledge_base.py`; the rules come from the broker, and the notes about a person are read as the Operator Agent's own user, the only one that may open them.)

**Where it is used.** The next document of that kind is laid out with the rules that apply, each with its id, stated rules first and learned items last under their own heading (laid out by `operator/document_deliverables/library/reading.py`). The request and every stated rule win over a learned item. The Checker writes one line for each: followed, not followed, or does not apply. A stated rule not followed is put right before the document goes out; a learned item not followed is noted. A rule the Checker left out goes back to it once.

**How it ends.** The person says to stop, in their own words, and it is not used again; one of the client's administrators can end anybody's. A newer rule can take the place of an older one. SMD removes one, or everything kept for an attorney who leaves, with `python -m workspace_broker.preference_purge` as root on the seat (`docs/runbooks/operator/finisher.md`).

## Adjacent stores: corrections and record stores

Two other overlay plugins hold durable seat knowledge outside the three lanes. **Correction capture** (`hermes-smd-corrections`, ADR 0083 §4) records an administrator's statement about how an output class should be shaped into an append-only ledger the agent cannot promote from; an administrator promotes it portal-side, and it refuses capture on a tainted turn or from anyone not on `scope.admins`. **Record stores** (`hermes-smd-record-store`) give a seat that authors `record_stores` in `customer.yaml` three tools to list, read, and write records inside those authored directories only, never by path, with writes refused on a tainted turn and optional per-person privacy. A store authored with `partition: sender` is walled per person: each person's records live in their own directory, named by code from the verified sender of the email that opened the turn, and a turn lists, reads and writes only that directory; a turn with no verified sender, or a sender no longer on the seat's roster, gets nothing. A store authored with `managed: true` is written only by code; the model's write tool refuses it (`operator/hermes-smd-overlay/shared/record_store.py`). A read from a walled store is recorded as that turn's provenance, so a reply that repeats the person's own stored figures and dates is not held as invented, and the model is handed dollar figures in words (`40,000 dollars`). On a guide seat whose `rep-desk` skill names such a store as its `reminder_store`, the `reminder_set` tool keeps a person's dated reminder there, the date worked out and checked in code, and an hourly job sends each person a digest of what is due, rendered by code from that person's records only and addressed to them alone (`operator/hermes-smd-overlay/shared/reminders.py`, `operator/hermes-smd-overlay/shared/person_digest.py`). The learned lane itself can be switched off per seat: `memory.peer_memory_enabled: false` registers no capture tool, no hook and nothing in the prompt (`operator/hermes-smd-overlay/plugins/hermes-smd-peer-memory/__init__.py`).

A note on what the learned lane is **not**: an earlier design modeled it as a draft-diff "style/correction" lane that captured how a message reads. That was retracted on 2026-06-16 - diffing corrected drafts captures voice, not personality, which is the wrong surface (ADR 0048 amendment banner). Voice is a separate concern handled by the voice layer. The relationship lane is about how a person wants to be worked with, not how a message reads.

## The inferred lane: deferred to Phase 2

The inferred lane would surface unstated patterns the agent infers from history. It is built on **Honcho**, the memory-inference engine Hermes ships first-class, which builds a per-peer model from session messages via LLM-driven reasoning loops (ADR 0016).

Honcho is **not running today.** ADR 0016's 2026-05-30 revision deferred the inference engine to Phase 2 behind the owned-memory file; the in-container version was never booted, and a memory export on the live customer-zero Machine returns an empty set (ADR 0048 §Context; ADR 0016 Revision). So inferring unstated preferences from conversation is configured per engagement: SMD stands it up for a seat when an engagement calls for it, as a separate, heavy, per-Machine infrastructure effort (it requires a pgvector Postgres, a deriver worker, and a continuous-LLM-spend cost line that has to be priced).

When Honcho does land, the disposition is fixed: **mirror, don't gate.** Honcho runs from a pinned upstream image, byte-for-byte unmodified (preserving the AGPL safe harbor and zero rebase cost), and an overlay mirror plugin (the first one built, hermes-smd-memory-mirror, was removed 2026-11-10 unused and is rebuilt with Phase 2) copies its conclusions to the seat's Machine-local `persona_observations` store with full provenance and an `evidence_status` flag. The evidence flag is the defense against Honcho's documented hallucination failure mode (issue #626, where one mention of a dog produces "the user has a dog"): a fabricated conclusion has no valid source-message provenance and surfaces in a prominent Captain review queue before it can shape a draft. Captain dismissal physically deletes the conclusion from Honcho (working around Honcho's temporal-awareness bug, #658, by removal rather than contradiction), and a TTL archival job caps unbounded growth (ADR 0016).

Two binding policies carry across all three lanes (ADR 0048 §2): the overlay captures only deterministic signals Honcho will never compute (no heuristic dressed as a fact), and `persona_observations` stays non-runtime-read - the agent never reads inferred conclusions at runtime, because an unreviewed inference must not silently shape drafts.

## Why the memory is part of the moat

Why this matters beyond engineering: the memory is one of the three things that are scarce and compound (ADR 0037, Tenet 4). A human hire starts over at offboarding and exits with everything they learned. The Operator's per-customer operating memory deepens with every session and raises switching cost over time. Competitors will have configurable agents; they will not easily have the accumulated, legible, correctable memory of a specific business - and they will not have the guide who authored the seed well. The harness, the guide, and the memory are the system; no single feature is the moat (ADR 0037; see `/admin/playbook/operator-platform`).
