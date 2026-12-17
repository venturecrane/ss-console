"""One real gateway in its own process: the pinned Hermes webhook adapter, its
durable admission ledger and its agent, with the overlay's webhook router
registered as the dispatch hook, and the turn hooks of its inbound and reply
plugins.

``test_email_exactly_once.py`` runs it, freezes its event loop at a named point
and kills it, the way a seat's watchdog does, then starts another over the same
home. Nothing of Hermes is re-implemented; the freeze is a blocking wait placed
on the loop at that point. Boot is the two calls a gateway makes: connect the
adapter, then ``recover_profile_native_sessions``.

``freeze`` is ``arrival`` (before anything is read), ``hook`` (our router has
seen the email, nothing is committed), ``committed`` (admitted, no turn),
``storage`` (no freeze: the first admission write fails) or ``none``.

Arguments: a JSON object ``{home, seat, port, secret, prompt, freeze, overlay}``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import time
from pathlib import Path
from typing import Any


def _freeze_once(home: Path, point: str) -> None:
    """Block this thread (the event loop) until ``thaw`` appears or we are killed."""
    marker = home / f"frozen-{point}"
    if marker.exists():
        return
    marker.touch()
    while not (home / "thaw").exists():
        time.sleep(0.02)


def _plugin(overlay: str, name: str) -> Any:
    path = Path(overlay) / "plugins" / f"hermes-smd-{name}" / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        f"peer_{name.replace('-', '_')}", path, submodule_search_locations=[str(path.parent)]
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


async def serve(cfg: dict[str, Any]) -> None:
    from gateway.config import Platform, PlatformConfig
    from gateway.platforms.webhook import WebhookAdapter
    from gateway.run import GatewayRunner
    from gateway.run_runtime import recover_profile_native_sessions
    from gateway.session_authority import initialize_session_authority
    from hermes_cli import plugins

    from bootstrap.translate import _INBOUND_EMAIL_PROMPT

    home, freeze = Path(cfg["home"]), cfg["freeze"]
    # What the seat's supervisor exports: this process IS the gateway.
    from shared import gateway_identity, lost_turns

    os.environ[gateway_identity.GATEWAY_PID_ENV] = str(os.getpid())

    lost_turns.EVERY_S = 0.5

    class Hooks:
        def register_hook(self, name: str, callback: Any) -> None:
            plugins.get_plugin_manager()._hooks.setdefault(name, []).append(callback)

    _plugin(cfg["overlay"], "webhook-router").register(Hooks())
    # The two plugins that know an email's turn when it starts and when it ends.
    Hooks().register_hook("pre_llm_call", _plugin(cfg["overlay"], "inbound").on_pre_llm_call)
    reply = _plugin(cfg["overlay"], "reply")
    reply._YAML_PATH, reply._INFRA_READY = Path(cfg["seat"]), True
    Hooks().register_hook("post_llm_call", reply.on_post_llm_call)
    Hooks().register_hook("on_session_end", reply.on_turn_end)
    if freeze == "hook":

        def after_router(**_kwargs: Any) -> None:
            _freeze_once(home, "hook")

        Hooks().register_hook("pre_gateway_dispatch", after_router)

    runner = GatewayRunner()
    authority = await initialize_session_authority(
        runner, profile_id="default", instance_id="e2e-peer"
    )
    adapter = WebhookAdapter(
        PlatformConfig(
            enabled=True,
            extra={
                "host": "127.0.0.1",
                "port": cfg["port"],
                "secret": cfg["secret"],
                "rate_limit": 1000,
                "routes": {
                    "msgraph": {"prompt": cfg["prompt"], "deliver": "log"},
                    "agentmail": {"prompt": _INBOUND_EMAIL_PROMPT, "deliver": "log"},
                },
            },
        )
    )
    adapter.gateway_runner = runner
    runner.adapters[Platform.WEBHOOK] = adapter
    runner._wire_adapter_handlers(adapter)
    if freeze == "arrival":
        read = adapter._read_authenticated_body

        async def frozen_read(*args: Any) -> Any:
            _freeze_once(home, "arrival")
            return await read(*args)

        adapter._read_authenticated_body = frozen_read
    if freeze == "committed":
        schedule = authority._schedule

        def frozen_schedule(ref: Any) -> None:
            _freeze_once(home, "committed")
            schedule(ref)

        authority._schedule = frozen_schedule
    if freeze == "storage":
        write, marker = authority._admit_native_write, home / "failed-storage"

        def failing_write(**kwargs: Any) -> Any:
            if not marker.exists():
                marker.touch()
                raise OSError("disk I/O error")
            return write(**kwargs)

        authority._admit_native_write = failing_write
    assert await adapter.connect()
    recovered = await recover_profile_native_sessions(runner, authority)
    (home / "ready").write_text(json.dumps(recovered, default=str))
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(serve(json.loads(sys.argv[1])))
