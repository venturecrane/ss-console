"""The trust plugin's post-gate html attach for report sends (moved out of ``__init__``).

``_attach_html_body`` gives a report send its html half after every gate has
allowed; ``_registered_schema_takes_html`` decides, on the live tool path,
whether Hermes v1.0's argument check would still run the call with ``html``
added. ``__init__`` imports both by these names, so its call sites and the
tests that patch ``mod._attach_html_body`` are unchanged.
"""

from __future__ import annotations

import logging

from shared import report_render

from . import outbound

logger = logging.getLogger(__name__)


def _attach_html_body(tool_name: str, args: dict) -> bool:
    """Give a report send an html half, rendered from the markdown it already wrote.

    **Call this ONLY after every gate has returned allow.** The ordering is the
    safety argument, not an implementation detail:

    The ceiling, the taint gate, the content floor, and the fabrication scan all
    read the send body — ``enforce._SEND_BODY_ARG_KEYS`` and
    ``outbound._SEND_SCAN_KEYS`` both include ``html``, so an html body IS
    scannable and a fabricated citation could not hide in one. We render after
    those gates anyway, because the html is a PURE presentational transform of
    the ``text`` they just scanned (``report_render`` purity invariant, held by
    ``tests/test_report_render.py``). It therefore introduces no token of content
    any gate has not already evaluated, and rendering before the gates would only
    feed them the same content twice wearing markup.

    If the purity invariant is ever weakened so the renderer can ADD content,
    this call must move ahead of the gates or the argument collapses.

    Idempotent and non-destructive: a model-authored html body is never
    clobbered, and a send with no markdown block structure is left untouched.

    RETURNS whether the html+plain pair was attached — i.e. whether ``text``
    now holds the ``render_plain`` down-render rather than the bytes the caller
    passed in. Every early return below is a case where it does NOT, and the
    two mutations are inseparable (one statement apart, no branch between), so
    one boolean answers honestly for both halves. The dispatch site reads it to
    decide whether a ``plain_body_sha256`` stamp would be a fact or a lie; it is
    a return value rather than a predicate re-derived at the call site because a
    copy of this function's trigger conditions would be free to drift away from
    them (and would do so silently, in a stamp nobody reads until a reconciler
    disagrees).
    """
    if not outbound._is_gated_send_tool(tool_name):
        return False
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        return False
    existing = args.get("html")
    if isinstance(existing, str) and existing.strip():
        return False  # the composer supplied its own html; it wins
    if not report_render.looks_like_report(text):
        return False  # prose reply, not a report — leave the send exactly as it was
    args["html"] = report_render.render_markdown(text)
    # The text/plain half of the same fix (WS-RENDER): a reader whose client
    # shows the text part must not see raw markdown. render_plain is strictly
    # MARKER-SUBTRACTIVE (purity test), so the safety argument above covers it
    # identically: it introduces no token the gates did not already scan.
    args["text"] = report_render.render_plain(text)
    return True


def _registered_schema_takes_html(tool_name: str, args: dict) -> bool:
    """Whether Hermes' dispatch would still run ``tool_name`` with an ``html`` key added.

    Hermes v1.0 checks every call's arguments against the tool's registered
    schema before the handler runs (``tools/arg_validation.py``
    ``check_tool_args``, from ``tools/registry.py`` ``dispatch``). A third-party
    schema that closes its object (``additionalProperties: false``) and does not
    declare ``html`` makes the call a refusal, "The tool was NOT invoked": an
    AgentMail send the gates allowed would not go out. So the live tool path adds
    ``html`` only when that same check, run at call time on the registered entry
    with ``html`` added, passes: the schema declares ``html``, is not closed, or
    its served (dynamic) schema adds it. Otherwise the send goes exactly as the
    model wrote it, markdown and all, rather than not at all.

    A runtime without the check (before v1.0) and a tool with no registered
    entry (dispatch answers "Unknown tool" either way) refuse nothing: True.
    The out-of-band dispatch paths send through broker verbs, not this check,
    and keep attaching unconditionally.
    """
    try:
        from tools.arg_validation import check_tool_args
        from tools.registry import registry
    except ImportError:
        return True
    try:
        entry = registry.get_entry(tool_name)
        if entry is None:
            return True
        refusal, _unknown, _valid = check_tool_args(entry, {**args, "html": ""})
    except Exception:  # noqa: BLE001 - a schema we cannot read must not block the send
        logger.warning(
            "hermes-smd-trust: could not read %s's schema; sending without html", tool_name
        )
        return False
    return refusal is None


def _attach_html_body_if_dispatchable(tool_name: str, args: dict) -> bool:
    """``_attach_html_body`` on the live pre_tool_call path, only when the tool's
    registered schema takes ``html``: this call goes on to Hermes' dispatch, whose
    argument check refuses a key a closed schema does not declare (see
    ``_registered_schema_takes_html``). Returns whether the pair was attached."""
    if not _registered_schema_takes_html(tool_name, args):
        return False
    return _attach_html_body(tool_name, args)
