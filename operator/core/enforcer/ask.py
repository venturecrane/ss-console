"""Ask whether an act may happen: every check on the seat, in order, and the one answer.

Hermes asks the seat's plugins before each tool call. Each plugin registers its own check in its own words; the
overlay's loader (``hermes-smd-overlay/__init__.py``) collects them in load order into one :class:`Enforcer` and gives
Hermes that alone. Nothing here names a check: the order is the order they registered in, and an :class:`Enforcer`
belongs to one load and is kept by no module.

Every check runs on every act, even after one has refused, because a check also writes what it saw to the Record. The
first refusal in order is the answer. Each rule below is the pinned Hermes's own (v1.0.1, ``1432f26b``), so an act is
answered as it was when Hermes ran the checks one by one:

* **What counts as a refusal** is ``_get_pre_tool_call_directive_details`` (``hermes_cli/plugins.py``): a dict whose
  ``action`` is ``block`` and whose ``message`` is text that is not empty. Anything else is no answer, and a later
  check's refusal stands. Hermes also knows ``approve`` and ``modify``; no check here returns one.
* **A check that raises has refused, in its place, and the rest run**: ``_run_hook_callbacks``
  (``hermes_cli/plugins_dispatch.py``), in the words of its ``_policy_error_block_directive``.
* **Each check runs on a thread of its own, in a copy of the caller's context**: ``_run_hook_callback_bounded``, the
  same file. Checks keep things on their thread (``shared/provenance.py`` the session it works under,
  ``shared/trust_decision.py`` its last decision), and one check must not find what another left.

Hermes stops waiting for a callback after 30 seconds and refuses the act. That is now one wait for all the checks.
"""

from __future__ import annotations

import contextvars
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

logger = logging.getLogger(__name__)

#: The moment Hermes asks at, and the name its words for a check that raised begin with.
HOOK = "pre_tool_call"

Check = Callable[..., Any]


class Act(NamedTuple):
    """What the Operator is about to do: the tool, and what it was called with."""

    tool_name: Any
    args: Any


class Row(NamedTuple):
    """One check: the plugin folder and function it is, and the function itself as it was registered."""

    name: str
    check: Check


class Decision(NamedTuple):
    """The answer. ``refusal`` is the refusing check's own, unchanged, for Hermes; ``row`` names that check."""

    refusal: dict[str, Any] | None = None
    row: str = ""

    @property
    def allowed(self) -> bool:
        return self.refusal is None


def row_name(plugin: str, check: Check) -> str:
    """``<plugin folder>/<file in it>.<function>``, with no file for a check in the plugin's ``__init__.py`` or from
    outside the folder."""
    package = "hermes_plugins." + plugin.replace("-", "_") + "."
    module = getattr(check, "__module__", None) or ""
    inside = module.removeprefix(package) + "." if module.startswith(package) else ""
    return f"{plugin}/{inside}{getattr(check, '__name__', repr(check))}"


def _refuses(said: Any) -> bool:
    if not isinstance(said, dict) or said.get("action") != "block":
        return False
    message = said.get("message")
    return isinstance(message, str) and bool(message)


def _on_its_own_thread(check: Check, facts: dict[str, Any]) -> Any:
    """What ``check`` returns or raises."""
    returned: list[Any] = []
    raised: list[BaseException] = []

    def run() -> None:
        try:
            returned.append(check(**facts))
        except BaseException as exc:  # noqa: BLE001 - carried to the caller, which decides
            raised.append(exc)

    thread = threading.Thread(target=contextvars.copy_context().run, args=(run,), name="smd-enforcer", daemon=True)
    thread.start()
    thread.join()
    if raised:
        raise raised[0]
    return returned[0]


@dataclass
class Enforcer:
    """The checks of one load of the overlay, in the order they registered. ``owner`` is the plugin Hermes knows."""

    owner: str = ""
    rows: list[Row] = field(default_factory=list)

    def add(self, plugin: str, check: Check) -> None:
        self.rows.append(Row(row_name(plugin, check), check))

    def ask(self, act: Act, context: Mapping[str, Any]) -> Decision:
        """Every check, then the first refusal. ``context`` is the rest of what Hermes says of the call."""
        answer = Decision()
        for row in self.rows:
            said = self._one(row, act, context)
            if answer.allowed and _refuses(said):
                answer = Decision(said, row.name)
        return answer

    def _one(self, row: Row, act: Act, context: Mapping[str, Any]) -> Any:
        try:
            return _on_its_own_thread(row.check, {**context, **act._asdict()})
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - a check that raised decided nothing: refused
            logger.warning("check %s raised; the act is refused", row.name, exc_info=True)
            owner = f" (plugin '{self.owner}')" if self.owner else ""
            name = getattr(row.check, "__name__", repr(row.check))
            said = f"{HOOK} plugin callback {name}{owner} raised {type(exc).__name__}: {str(exc)[:200]}"
            return {"action": "block", "message": said}

    def on_pre_tool_call(self, *, tool_name: Any = "", args: Any = None, **context: Any) -> dict[str, Any] | None:
        """The one callback Hermes holds."""
        return self.ask(Act(tool_name, args), context).refusal


__all__ = ["HOOK", "Act", "Decision", "Enforcer", "Row", "row_name"]
