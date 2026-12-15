# hermes-smd-hook-probe

Runtime verification probe for the documented Hermes hook surface. Installs against a stock Hermes container, fires a test scenario, and emits structured JSON log lines that prove each documented hook fires in the expected order.

This is the belt-and-suspenders companion to the static-analysis citations in `docs/hook-surface.md`. If the probe runs and the expected log lines appear in the expected order against an unmodified Hermes container, the citations are load-bearing.

This probe is a diagnostic, not a production plugin. It runs as-is.

## Hooks attached

All six hooks the SMD overlay depends on, at Hermes pinned ref `v1.0.1` (commit `1432f26bd6df5474ce36fb3c77acf4555de283c7`), re-verified 2026-12-10 at the v1.0.1 promotion (at the candidate rc.2-v1.0.1, then at the final tag) (before that 2026-10-27 at v0.22.5, ss-console#3564). Each hook's kwargs at v1.0.1 are a superset of the ones listed (v1.0 adds `turn_id`, `api_request_id` and `conversation_id` to the tool hooks). `docs/hook-surface.md` carries the full citations and the v2026.5.16 sites they replaced.

| Hook | Firing site (Hermes v1.0.1) | Kwargs |
|---|---|---|
| `pre_tool_call` | `hermes_cli/plugins.py:1321`, via `_dispatch_pre_tool_call_hooks` from `tools/calls.py:266` and `agent/tool_executor.py:673` | `tool_name, args, task_id, session_id, tool_call_id, turn_id, api_request_id, middleware_trace` |
| `post_tool_call` | `tools/calls.py:126-131` | `tool_name, args, result, task_id, session_id, tool_call_id, duration_ms` |
| `pre_llm_call` | `agent/turn_context.py:948` (in `_collect_pre_llm_call_context`, :934) | `session_id, user_message, conversation_history, is_first_turn, model, platform, sender_id` |
| `post_llm_call` | `agent/turn_finalizer.py:506-508` | `session_id, user_message, assistant_response, conversation_history, model, platform` |
| `transform_tool_result` | `tools/calls.py:373-377` | `tool_name, args, result, task_id, session_id, tool_call_id, duration_ms` |
| `on_session_end` | `agent/turn_finalizer.py:928` (primary) + `hermes_cli/cli_shutdown.py:206` (safety net) | `session_id, completed, interrupted, model, platform` |

## What it does

On every hook firing the probe emits exactly one JSON-encoded log line at `INFO` level via the standard `logging` module. The shape:

```json
{
  "event": "hermes_smd_hook_probe",
  "hook_name": "post_tool_call",
  "sequence": 42,
  "timestamp_iso": "2026-05-24T14:42:00.123456+00:00",
  "kwargs_digest": {"tool_name": "str", "args": "dict", "result": "str", "...": "..."},
  "kwargs_seen": ["args", "duration_ms", "result", "session_id", "task_id", "tool_call_id", "tool_name"]
}
```

- `sequence` is monotonically incremented on every firing, guarded by a `threading.Lock`. Sorting log lines by `sequence` gives strict firing order.
- `kwargs_digest` records the Python type name of each received kwarg, never the value.
- `kwargs_seen` is the sorted list of kwarg key names, used by the verification step to confirm the kwargs match the citations.

The probe is observer-only. Every callback returns `None` and wraps its body in `try/except`; any exception is logged at `WARNING` and never propagates into Hermes.

## Install

The probe is one of the overlay's sub-plugins (`plugin.yaml` `plugins:`), so it loads whenever the overlay is selected. The overlay pack is a directory under `$HERMES_HOME/plugins` (a seat's `bootstrap.sh` copies it there from the image) and is selected by writing `plugins.enabled` into the home's `config.yaml`:

```bash
python3 -m bootstrap.plugin_selection "$HERMES_HOME/config.yaml"
```

On a profile home, translate already writes the same keys. **Never run `hermes plugins enable` on a seat.** From Hermes v0.22 it runs the package manager's admission, which records a dependency environment under `/opt/data/installs`. Every later hermes process then drops the image venv's `site-packages`, and the gateway boots without yaml, aiohttp or the overlay. That is how the first v0.22.5 promotion failed on smd-staging (ss-console#3564; `bootstrap/plugin_selection.py` has the detail).

The probe ships with no env requirements (`requires_env: []` in `plugin.yaml`), so it has no provisioning prerequisites beyond a working Hermes install.

## Reading the output

The probe logs through Python's standard `logging` module at `INFO`. By default Hermes writes that to `~/.hermes/logs/hermes.log` (verify against your local Hermes config; CLI runs may also stream to stderr).

Filter for probe events and sort by sequence:

```bash
grep '"event": "hermes_smd_hook_probe"' ~/.hermes/logs/hermes.log | jq -s 'sort_by(.sequence)'
```

## Ordering invariants the probe verifies

After a test scenario runs, the sorted output must satisfy all of the following:

- `pre_tool_call` MUST fire before `post_tool_call` for the same `tool_call_id`.
- `post_tool_call` and `transform_tool_result` BOTH fire for the same `tool_call_id`, in EITHER order. This used to read "post MUST fire before transform"; on the agent executor's path at the pinned Hermes the terminal `post_tool_call` fires after `transform_tool_result` (probe, 2026-10-05: transform seq 23, post seq 24), so no plugin may depend on the order.
- `pre_llm_call` MUST fire before `post_llm_call` for the same `session_id` within a turn.
- `on_session_end` MAY fire from either the primary site (per-turn, `run_agent.py:16016-16024`) or the safety-net site (interrupted CLI exit, `cli.py:13831-13839`) but NOT both for the same turn.

Any violation is a hook-surface regression. Stop and reconcile against `docs/hook-surface.md` before shipping.

## Re-verification

This probe is co-maintained with `docs/hook-surface.md`. On every Hermes pinned-ref bump:

1. Re-install the overlay against the new ref.
2. Re-run the probe with the standard test scenario.
3. Confirm the ordering invariants above still hold.
4. Update the citation line numbers in both `docs/hook-surface.md` and this README's hook table.

If any kwarg shape changes (a key is added, removed, or renamed in `kwargs_seen` between two runs), treat that as a breaking change and notify the overlay maintainers before bumping the pin.
