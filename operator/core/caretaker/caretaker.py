"""The Caretaker's two acts: bring the Operator something, and report its health.

``apply(kind)`` is one pass of one installer: look in the vault, and install what
is there if it is new and proves to be what was promised. The root loop makes the
same pass on a timer, and the boot makes it once before the services start.

``report(...)`` starts the beat that tells SMD the Operator is healthy.

The installers load here only when one is asked for: the gate's process reports
and never installs, and the root loop installs and never reports.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from core.caretaker.heartbeat import HeartbeatEmitter


class Installer(Protocol):
    def run_once(self) -> Any: ...


class Poller(Installer, Protocol):
    def run_forever(self, stop: Callable[[], bool]) -> None: ...


def _settings() -> Poller:
    from core.caretaker.settings_loop import build_loop

    return build_loop()


def _skills() -> Poller:
    from core.caretaker.skills_loop import build_loop

    return build_loop(with_audit=True)


def _firm_files() -> Poller:
    from core.caretaker.firm_files_loop import build_loop

    return build_loop()


def _firm_inputs() -> Poller:
    from core.caretaker.firm_inputs_loop import build_loop

    return build_loop(with_audit=True)


def _tasks_bundle() -> Installer:
    from core.caretaker.bundle_boot import TasksBundle

    return TasksBundle()


#: The kinds the root loop looks for on a timer.
POLLED: dict[str, Callable[[], Poller]] = {
    "settings": _settings,
    "skills": _skills,
    "firm_files": _firm_files,
    "firm_inputs": _firm_inputs,
}
#: Every kind. The tasks bundle is looked for at boot only: a new one under a
#: running task would change that task's code half way.
KINDS: dict[str, Callable[[], Installer]] = {**POLLED, "tasks_bundle": _tasks_bundle}


def apply(kind: str) -> Any:
    """One pass of one installer, as root. Returns that installer's own outcome,
    or None when there was nothing new or the vault could not be read."""
    return KINDS[kind]().run_once()


def report(audit_db_path: Callable[[], Any]) -> HeartbeatEmitter:
    """Start the health report; ``audit_db_path`` says where the Record is."""
    from core.caretaker.heartbeat import emitter_from_env

    emitter = emitter_from_env(audit_db_path)
    emitter.start()
    return emitter
