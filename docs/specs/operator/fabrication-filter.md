# Fabrication filter

**Status:** current, checked against the code 2026-12-30.

The outbound integrity gate (ADR 0028). Before a draft is written or a message is sent, the gate reads the text the tool is about to carry and blocks three kinds of fabrication. It runs in code on the trust plugin's `pre_tool_call` hook, after the permission check, so the model cannot skip it.

## What it blocks

1. **Fabrication markers.** Banned phrases and tells. The list is `operator/hermes-smd-overlay/shared/fabrication_markers.json`, read by `shared/fabrication_markers.py`. An identical copy sits at `operator/safety_substrate/fabrication_markers.json`. A dash is not one of them: before the scan, in the body of a message to a person, a spaced em dash between two plain words becomes a comma, unless its paragraph holds a quotation, a link or a file name; every other dash goes as written (`shared/report_render.py`, `normalize_dashes`; 2026-12-30).
2. **Fabricated legal citations.** Case names, reporter cites and statute references that the matter's records do not support (`shared/citation_filter.py`). This tier runs for the law vertical, and for any seat whose vertical cannot be read.
3. **Unverified identifiers.** Account, case and phone-shaped numbers, dates and the like that cannot be traced to a source (`shared/identifier_filter.py`). Every kind except a person's name blocks. `SMD_IDENTIFIER_GATE_MODE=report` turns blocking off fleet-wide as an incident rollback; it is never a client setting.

The policy is `shared/outbound_gate.py` (`evaluate`). The wiring is `plugins/hermes-smd-trust/outbound.py`:

- `check_outbound_draft` covers prose-bearing internal-write draft tools. A draft tool that must carry a body and has none is blocked.
- `check_outbound_send` covers every tool mapped as an outside send, and scans every body field (subject, text, html, body and the rest). A mail send whose body it cannot find is blocked.
- `check_outbound_attachment` covers the text of a file attached to `smd_send_message`.

The reply path's end-of-turn text goes through the same gate (`shared/tool_gate.py`).

## What it records

- A marker or citation block writes `FABRICATION_FILTER_TRIGGERED`.
- An identifier hit writes `IDENTIFIER_UNVERIFIED`, in block or report mode. The row carries the shape of the number, never the number.
- The tool call's own row records `outcome: blocked` ([audit-emit-points.md](audit-emit-points.md)).

The gate fails closed. A gate that cannot decide, or a body it cannot find on a tool that must have one, is a block. A failed audit write still blocks.

## What it does not do

It does not check that every fact in a draft is sourced. A per-field source-tag model (`client_facing_fields` in each skill, with a source-existence check) was designed and set aside by the Captain on 2026-07-04 (issue #1687): it would add cost and false refusals on every draft. It resumes only if real drafts show unsupported claims that these three checks miss. The field-level citation function that was built for it is described in [safety-invariants.md](safety-invariants.md) and is not called on real drafts.

The public description of the gate is `src/pages/ai-disclosure.astro` ("What it never does"). It names these three kinds and no others.

## Tests

`operator/hermes-smd-overlay/tests/` (`test_outbound_gate.py`, `test_outbound_send.py`, `test_identifier_filter.py`) and the boot check `operator/safety_substrate/tests/test_invariant_6_no_citations.py`.
