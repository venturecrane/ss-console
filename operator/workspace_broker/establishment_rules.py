"""The rule lifecycle, and the outcome report the acts and operations requests share.

Split out of ``establishment_store.py`` (2026-09-11); see
:mod:`.establishment_lifecycle` for the shape. ``propose`` has one caller, the
rule record step (``rule_record_verbs``), in this process: a rule is recorded from its
author's own email and committed in the same step, so nobody is shown one to
confirm and no verb of the wire reaches it.
"""

from __future__ import annotations

import json
import time
from typing import Any

from .establishment_constants import (
    OPS_REQUEST_KIND,
    OPS_REQUEST_LAPSED_ACTION_TYPE,
    RULE_LAPSED_ACTION_TYPE,
    RULE_PROPOSED_ACTION_TYPE,
    _MAX_SHORT_TEXT,
)
from .establishment_lifecycle import ProposalLifecycle
from .establishment_validation import (
    EstablishmentValidationError,
    _require_proposal_id,
    _require_text,
    normalize_rule_text,
    proposal_state,
    readback_for,
    require_address,
)
from core.knowledge_base import rule_held
from core.knowledge_base.rule_reach import firm_subject


#: The scope of a rule row: one sentence about how the firm's documents are written.
RULE_SCOPE = "firm_adjust"


def duplicate_answer(
    pending: Any,
    instructed_by: str,
    scope: str,
    text: str,
    exclude: frozenset[str] = frozenset(),
    subject: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The committed rule a sentence this person already stated has, or None.
    Nothing is written for one. An open row is no rule: the sweep ends it."""
    done = pending.find_committed_duplicate(
        instructed_by=instructed_by, scope=scope, text=text, exclude=exclude, subject=subject
    )
    if done is None:
        return None
    return {
        "ok": True,
        "already_recorded": True,
        "duplicate_of": done["proposal_id"],
        "proposal_id": done["proposal_id"],
        "scope": done["scope"],
        "subject": done["subject"],
        "text": done["text"],
    }


class RuleProposals(ProposalLifecycle):
    """propose / lapse_notified / pending_rules (ss-console#2529, #2546)."""

    def propose(
        self, request: dict[str, Any], *, replacing: frozenset[str] = frozenset(), held: str = ""
    ) -> dict[str, Any]:
        """Store one firm rule, about to be committed by the caller.

        ``replacing`` (2026-12-02): committed rules the caller's record
        replaces, which are not duplicates of it. ``held``: the row that already
        holds the rule (``rule_held``), which becomes this one under its own id.
        Nothing is installed here and nothing is in effect.
        """
        pending = self._require_pending()
        instructed_by = require_address(request.get("instructed_by"), "instructed_by")
        source_ref = _require_text(request.get("source_ref"), "source_ref", _MAX_SHORT_TEXT)
        subject_raw = request.get("subject")
        if not isinstance(subject_raw, dict):
            raise EstablishmentValidationError("subject must be an object: {output_class, property}")
        subject = firm_subject(subject_raw)

        text = normalize_rule_text(request.get("text"))
        # The same person, the same sentence, already committed: hand back that
        # row and write NOTHING (:func:`duplicate_answer`).
        if (same := duplicate_answer(pending, instructed_by, RULE_SCOPE, text, replacing, subject)) is not None:
            return same
        if held:
            row = rule_held.becomes(pending, held, subject, text)
        else:
            row = pending.create(scope=RULE_SCOPE, subject=subject, text=text, instructed_by=instructed_by)

        metadata = {
            "proposal_id": row["proposal_id"],
            "scope": RULE_SCOPE,
            "instructed_by": instructed_by,
            "source_ref": source_ref,
            # The rule's TEXT is not here and must never be. A proposal is a
            # sentence a person typed in an email, retained rows carry ids,
            # names, and counts (ADR 0083's posture), and the digest is what
            # makes the committed text checkable against the proposed one
            # without keeping a second copy of it in the ledger.
            "text_sha256": row["text_sha256"],
        }
        metadata.update(subject)
        self.ledger.append(
            {
                "action_type": RULE_PROPOSED_ACTION_TYPE,
                # Recorded from a client's own email (rule_record_verbs.py), not
                # confirmed by anyone; the feed reads the actor to say so.
                "actor": "smd",
                "actor_role": "captain",
                "metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
            }
        )
        return {
            "ok": True,
            # Always present, so a caller reads one field rather than testing
            # for a key's absence to decide whether it just created something.
            "duplicate_of": None,
            "proposal_id": row["proposal_id"],
            "scope": RULE_SCOPE,
            "subject": subject,
            "expires_at": row["expires_at"],
        }

    # ------------------------------------------------------------------
    # establish_lapse_notified  (ss-console#2546)
    # ------------------------------------------------------------------

    def lapse_notified(self, request: dict[str, Any]) -> dict[str, Any]:
        """Record that the person who asked has been told how their act or
        operations request ended.

        Called by the seat AFTER the note is away, so a send that failed leaves
        the row unmarked and the next attributed turn tries again. Marking first
        would trade a duplicate note for a silence.

        A lapse has no other row anywhere, so it is recorded here, under one
        pinned type per kind: RULE_LAPSED for an act (its name since #2546) and
        OPS_REQUEST_LAPSED. Every other ending already wrote its own row. A RULE
        is refused by name: nobody is written to about how one ended, and the
        sweep marks it so.
        """
        pending = self._require_pending()
        proposal_id = _require_proposal_id(request.get("proposal_id"))
        row = pending.get(proposal_id)
        if row is None:
            raise EstablishmentValidationError(f"nothing was proposed under {proposal_id}; nothing to report")
        if row["kind"] in ("rule", rule_held.KIND):
            raise EstablishmentValidationError(f"{proposal_id} is a rule; nobody is written to about how one ended")
        noun = "operations request" if row["kind"] == OPS_REQUEST_KIND else "act"
        if row["declined_at"] is None and row["lapsed_at"] is None and row.get("installed_at") is None:
            raise EstablishmentValidationError(
                f"{noun} {proposal_id} has no outcome to report; it is still open"
                if row["consumed_at"] is None
                else f"{noun} {proposal_id} was committed; there is nothing to report"
            )
        if not pending.mark_outcome_reported(proposal_id):
            raise EstablishmentValidationError(
                f"the outcome of {noun} {proposal_id} was already reported; nothing was changed"
            )
        state = proposal_state(pending.get(proposal_id) or row)
        if state == "lapsed":
            # Chosen from the STORED kind, so no caller can pick which row it writes.
            lapsed_type = OPS_REQUEST_LAPSED_ACTION_TYPE if row["kind"] == OPS_REQUEST_KIND else RULE_LAPSED_ACTION_TYPE
            self.ledger.append(
                {
                    "action_type": lapsed_type,
                    "actor": "operator",
                    "actor_role": "agent",
                    "metadata": json.dumps(
                        {
                            "proposal_id": proposal_id,
                            "scope": row["scope"],
                            "instructed_by": row["instructed_by"],
                            "text_sha256": row["text_sha256"],
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                }
            )
        return {"ok": True, "proposal_id": proposal_id, "state": state}

    # ------------------------------------------------------------------
    # establish_pending  (ss-console#2529)
    # ------------------------------------------------------------------

    def pending_rules(self, request: dict[str, Any]) -> dict[str, Any]:
        """Held acts and operations requests, never a rule. Read-only, so no audit row.

        Two shapes. By ``sender``: their own open acts, plus every open act when
        ``for_administrator`` is set (the sender is one of the firm's
        administrators; the seat decides that). By ``proposal_id``:
        that one row if it is still open, an empty list otherwise — a lookup, not
        an assertion that it can be confirmed.
        """
        pending = self._require_pending()
        outcomes_raw = request.get("include_outcomes", False)
        if not isinstance(outcomes_raw, bool):
            raise EstablishmentValidationError("include_outcomes must be a boolean")
        proposal_id_raw = request.get("proposal_id")
        if proposal_id_raw is not None:
            proposal_id = _require_proposal_id(proposal_id_raw)
            row = pending.get(proposal_id)
            # Under ``include_outcomes`` this lookup answers "what became of this
            # row", so it returns it in ANY state and lets ``state`` say which.
            # Without the flag it answers "can this still be confirmed".
            visible = (
                row is not None
                and row["kind"] not in ("rule", rule_held.KIND)
                and (outcomes_raw or (row["consumed_at"] is None and row["expires_at"] >= time.time()))
            )
            open_rows = [row] if row is not None and visible else []
            return {"ok": True, "pending": [self._pending_view(r) for r in open_rows]}
        if request.get("sender") is None and outcomes_raw:
            # THE SWEEPER'S QUERY, and the only shape with no sender. A lapse
            # has nobody in front of it by definition, so the seat's sweeper
            # asks what ended unreported and tells each row's own author. It
            # returns terminal rows only: nothing here can be confirmed, so it
            # cannot become a second way to release a rule.
            return {
                "ok": True,
                "pending": [self._pending_view(r) for r in pending.unreported_outcomes_for(None)],
            }
        sender = require_address(request.get("sender"), "sender")
        administrator_raw = request.get("for_administrator", False)
        if not isinstance(administrator_raw, bool):
            raise EstablishmentValidationError("for_administrator must be a boolean")
        rows = pending.open_for(sender, administrator_raw)
        # Opt-in: a caller that did not ask must never find an ended row in a
        # list whose every other member can be confirmed.
        if outcomes_raw:
            rows = rows + pending.unreported_outcomes_for(sender)
        return {"ok": True, "pending": [self._pending_view(r) for r in rows]}

    @staticmethod
    def _pending_view(row: dict[str, Any]) -> dict[str, Any]:
        """One row as the seat sees it, readback included.

        The readback is re-rendered from the stored text rather than stored
        alongside it, so a row can never carry a readback that disagrees with the
        sentence it holds.
        """
        return {
            "proposal_id": row["proposal_id"],
            "scope": row["scope"],
            "kind": row["kind"],
            "subject": row["subject"],
            "text": row["text"],
            "readback": readback_for(row["proposal_id"], row["text"], row["kind"]),
            "payload": row["payload"],
            # The tool an act row names, at the top level, because that is where
            # the seat reads it (hermes-smd-establishment._act_confirmation_note:
            # ``row.get("tool")``). It also lives inside ``subject``; read live on
            # pilot-smokeball 2026-08-22, a confirmed act came back "no longer
            # held" because this view left the top-level key out and the seat
            # took the empty string as "names no tool".
            "tool": (row["subject"] or {}).get("tool") if row["kind"] == "tool_call" else None,
            "instructed_by": row["instructed_by"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            # ss-console#2546. A row is no longer only "here to be confirmed":
            # it can be one the seat must REPORT, and the seat has to be able to
            # tell those apart without inferring it from timestamps.
            "state": proposal_state(row),
            "declined_by": row.get("declined_by"),
            "lapse_notified": row.get("lapse_notified_at") is not None,
            # ss-console#2546 (the operations half). Who at SMD answered, what
            # they wrote, and whether they have already been asked once for an
            # answer in the two words the parser reads. The seat needs all three
            # to compose the notice and to avoid re-asking; none of them means
            # anything on a rule or an act row, where they read back as
            # None/None/False.
            "resolved_by": row.get("resolved_by"),
            "outcome_reason": row.get("outcome_reason"),
            "ask_sent": row.get("ask_sent_at") is not None,
            # An operations request SMD made the change for (``resolve_ops``).
            "installed": row.get("installed_at") is not None,
            # ss-console#2546 (the duplicate-letter fix). Whether SOME observer
            # currently holds the right to send this row's outcome letter. It is
            # the raw column, not a freshness judgement: a claim older than
            # NOTIFY_CLAIM_STALE_SECONDS still reads True here and is still
            # takeable by claim_notify. Nothing may decide whether to send from
            # this field -- that is what the claim verb is for; it is here so a
            # seat can SAY why it is sending nothing.
            "notify_claimed": row.get("notify_claimed_at") is not None,
            "notify_claimed_by": row.get("notify_claimed_by"),
        }
