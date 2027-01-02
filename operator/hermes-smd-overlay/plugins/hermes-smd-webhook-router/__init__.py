"""hermes-smd-webhook-router: where Hermes asks the Gatekeeper about each webhook delivery.

``pre_gateway_dispatch`` runs before the gateway starts a turn; ``core.gatekeeper.dispatch`` decides what happens to
the delivery. ``pre_llm_call`` notes that a re-wake's turn has started. This file binds the seat's settings at load
and holds them; the calendar plugin registers the same hook first, on purpose (the root ``__init__.py``).

Two toolsets are also made here, because a toolset made after Hermes has listed a turn's tools is never seen."""

import logging
import os
from pathlib import Path
from typing import Any

from core.gatekeeper import daily_limit, dispatch, inbound, inbound_message, recovered, router
from core.gatekeeper import hop as verify
from core.gatekeeper.replay import ReplayCache
from core.gatekeeper.seat import Seat
from core.recorder.client import audit_client_from_env

from shared import agentmail_broker, gateway_threads, request_index, rewake_outcome, seat_layout
from shared.couples_surface import register_couples_toolset
from shared.secrets import get_secret, require
from shared.webhook_read_surface import WEBHOOK_READ_TOOLSET, register_webhook_read_toolset

__all__ = [
    "WEBHOOK_READ_TOOLSET",
    "agentmail_broker",
    "daily_limit",
    "inbound_message",
    "on_pre_gateway_dispatch",
    "on_pre_llm_call",
    "register",
    "verify",
]

logger = logging.getLogger(__name__)

_DEFAULT_CUSTOMER_YAML_PATH = seat_layout.VOLUME_CUSTOMER_YAML
_YAML_PATH = Path(_DEFAULT_CUSTOMER_YAML_PATH)
_CUSTOMER_SLUG: str | None = None
_D1_CLIENT: Any | None = None
# None means nothing can be verified: every delivery is fenced and none is routed.
_SIGNING_SECRET: str | None = None
_REPLAY = ReplayCache()


def on_pre_gateway_dispatch(**hook: Any) -> dict | None:
    """What Hermes is to do with this delivery: None runs the turn as it stands."""
    seat = Seat(_YAML_PATH, _CUSTOMER_SLUG, _D1_CLIENT, _SIGNING_SECRET, _REPLAY)
    return dispatch.dispatch(seat, hook)


def on_pre_llm_call(**hook: Any) -> None:
    """Note that a dispatched re-wake's turn has started. Adds nothing to the turn and never raises."""
    session_id = hook.get("session_id")
    rewake_outcome.claim_turn(
        session_id if isinstance(session_id, str) else "",
        platform=hook.get("platform"),
        is_first_turn=hook.get("is_first_turn", True),
    )


def _register_toolsets() -> None:
    """``read_file`` for a webhook turn, and the file-writing set a couples seat switches off. One that cannot be made
    is refused at the activation gate, which reads what the seat really offers."""
    try:
        register_webhook_read_toolset()
    except Exception:  # noqa: BLE001 - the activation gate refuses to serve without it
        logger.warning("router: the webhook read toolset could not be created", exc_info=True)
    try:
        register_couples_toolset()
    except Exception:  # noqa: BLE001 - the activation gate refuses to serve without it
        logger.warning("router: the couples toolset could not be created", exc_info=True)


def _bind_seat() -> None:
    global _YAML_PATH, _CUSTOMER_SLUG, _D1_CLIENT, _SIGNING_SECRET
    try:
        _CUSTOMER_SLUG = require("SMD_CUSTOMER_SLUG", "SMD_D1_AUDIT_BINDING")["SMD_CUSTOMER_SLUG"]
        _D1_CLIENT = audit_client_from_env(customer_slug=_CUSTOMER_SLUG)
    except KeyError as exc:
        _CUSTOMER_SLUG = _D1_CLIENT = None
        logger.warning("router: env not configured (%s); routing works without the Record", exc)
    try:
        _SIGNING_SECRET = get_secret("SMD_WEBHOOK_SIGNING_SECRET")
    except KeyError:
        _SIGNING_SECRET = None
        logger.warning(
            "router: SMD_WEBHOOK_SIGNING_SECRET not set; no webhook is routed until it is"
        )
    _YAML_PATH = Path(os.environ.get("SMD_CUSTOMER_YAML_PATH") or _DEFAULT_CUSTOMER_YAML_PATH)
    inbound.recover_origin = recovered.resolver(_YAML_PATH)


def register(ctx) -> None:
    """Plugin entry point."""
    _register_toolsets()
    # Now, not at the next email: the gate reads this file on every tick and needs a newer image's columns in it.
    if not request_index.converge():
        logger.warning("router: the request index did not converge to the current schema")
    gateway_threads.start_all()
    _bind_seat()
    logger.info(
        "hermes-smd-webhook-router registered (customer=%s, routing_table_size=%d)",
        _CUSTOMER_SLUG,
        router.build_routing_table(_YAML_PATH).size(),
    )
    ctx.register_hook("pre_gateway_dispatch", on_pre_gateway_dispatch)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
