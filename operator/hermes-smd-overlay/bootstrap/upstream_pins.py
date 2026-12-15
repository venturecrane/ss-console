"""Pins for Hermes defaults that changed at the v0.22.5 (ss-console#3564) and
v1.0.1 promotions, written last into each profile's config.yaml by
``bootstrap.translate._persona_config``. Split out of translate.py so that
module does not grow past its size baseline (tests/operator-module-size.test.ts).
"""

from __future__ import annotations

import copy
from typing import Any

from bootstrap import plugin_selection


def pin_upstream_defaults(config: dict[str, Any]) -> None:
    """Write the plugins, sessions, prompt_caching and security pins, in that
    order (the key order is pinned by tests/test_bootstrap_translate.py), for
    Hermes defaults that changed at v0.22.5 and v1.0.1. Each pin's reason is
    beside it."""
    # plugins.load_timeout_seconds: 0. v0.22 gives every plugin's import and
    #   register() a 10s deadline and skips a plugin that overruns it
    #   (hermes_cli/plugins_loader.py). A 1 GB seat's cold plugin crawl takes
    #   minutes (the 2026-09-01 incident measured about four), so the trust,
    #   audit and inbound plugins could be skipped on a slow boot and the
    #   activation gate would then refuse to serve. 0 loads inline with no
    #   deadline, which is what v2026.9.14 did.
    # sessions.auto_prune: true. v2026.9.14 pruned ended sessions past
    #   retention_days (90) by default; v0.22.5 turns that off and, while the key
    #   is unset, posts a "prune old sessions?" question to each served profile's
    #   home channel when the disk holding state.db runs low
    #   (gateway/run_housekeeping_disk.py). A seat has no one to answer it, and
    #   its home channel can be a client's. The key keeps v2026.9.14's pruning
    #   and asks nothing.
    # plugins.isolation: "in_process" (Hermes v1.0.1 promotion). v1.0 adds a
    #   "host" mode that loads third-party plugins in a separate process and
    #   hands pre_gateway_dispatch placeholders for the gateway and session
    #   store (hermes_cli/plugin_isolation.py HOST_DEGRADED_HOOKS). The overlay
    #   wraps Hermes functions in the gateway process and reads the live
    #   gateway in that hook, so it works only in-process. in_process is v1.0's
    #   default (hermes_cli/config_defaults.py); the pin keeps it if that moves.
    config["plugins"] = {
        "load_timeout_seconds": 0,
        "isolation": "in_process",
        **copy.deepcopy(plugin_selection.OVERLAY_SELECTION),
    }
    config["sessions"] = {"auto_prune": True}
    # prompt_caching.cache_ttl: "5m" (Hermes v1.0.1 promotion). v1.0's default
    #   is "auto" (agent/prompt_caching.py auto_cache_ttl_for_source): machine-
    #   paced sources (webhook, cron, subagent) stay on 5m, but every messaging
    #   platform a person types into (telegram on a couples seat) moves to the
    #   1h tier, whose cache writes cost 2x base instead of 1.25x. v0.22.5 wrote
    #   5m for every source; this keeps that cost exactly.
    config["prompt_caching"] = {"cache_ttl": "5m"}
    # plugins.enabled / plugins.entries and security.allow_lazy_installs
    # (ss-console#3564 re-promotion): the overlay is SELECTED here, in the file,
    # instead of by `hermes plugins enable`. From v0.22 that command runs the
    # package manager's admission, which commits an empty dependency generation
    # under /opt/data/installs; every later hermes process then drops the venv's
    # site-packages from sys.path, and the gateway booted without yaml, aiohttp,
    # anthropic or the overlay's own packages (the reverted #3567, upstream
    # NousResearch/hermes-agent#136015). The loader reads only this list
    # (hermes_cli/plugins_discovery.py gate_manifest), and allow_lazy_installs:
    # false stops any non-explicit dependency sync, read from the ACTIVE home's
    # config (pm/install.py lazy_installs_allowed). See bootstrap/plugin_selection.py.
    security = config.get("security")
    config["security"] = {
        **(security if isinstance(security, dict) else {}),
        **copy.deepcopy(plugin_selection.SECURITY_PIN),
    }
