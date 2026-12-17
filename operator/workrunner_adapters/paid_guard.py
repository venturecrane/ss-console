"""The one guard every replay, rehearsal and score tool runs before it can start a model run.

WHY (2026-12-14). Since 2026-12-11 every model run code starts on a client workspace is billed to that firm's
own metered API key: the walled agent (ops-machine/bin/workrunner-agent: "ON A CLIENT WORKSPACE THE AGENT RUNS
ON THAT CLIENT'S OWN METERED API KEY"), the default agent through the claude shim (ops-machine/bin/claude:
anything but a hand-work session runs on the client's key) and the direct calls (``workrunner-agent --api``).
Tools written before that still said their real worker ran on the subscription at no cost (handover_score
``--read``, the rehearsals' default agent), so a proving run on a client workspace was a paid run on the
firm's key. The rule is no paid proving runs: a replay, rehearsal or score is $0 or it does not start.

HOW THE RUN WOULD BE BILLED is read from the sources the wrapper and the shim themselves decide by, and any
one of them saying "client key" refuses (fail closed):

- the tool secrets file (``~/.ops-secrets``) holds the client's key line (``export <key name>=<value>``): the line the
  wrapper's ``client_key`` and the shim read (``KEY_LINE`` is the wrapper's own pattern);
- the client-workspace marker (``/etc/smd-ops-workspace``, or ``SMD_OPS_WORKSPACE_MARKER`` as the shim reads
  it) is there: on such a Machine the shim runs everything code starts on the client's key, or refuses;
- the installed wrapper, when there is one, answers ``--accounts`` with its metered usage line
  (accounts ``probe_wall``).

Only the paid route itself (the real job a firm's request starts: seat_job, handover_job, seat_chron_job,
litigation_sitting) runs a model on the key; it does not call this guard and says so in its module
(``PAID_ROUTE = True``). Every other module that builds a real worker calls ``refuse_on_client_key`` first
(tests/test_paid_guard.py holds every module of this package to that). There is no override: the $0 ways
are the stub worker (saved answers, stub_worker.py) or the work done by hand on the subscription, in a
hand-work session the claude shim puts on the Captain's plan accounts.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path

from workspace_broker.model_call import KEY_ENV

#: The wrapper's own line for the client's key in the tool secrets file (workrunner-agent ``KEY_LINE``;
#: tests/test_paid_guard.py runs both on the same lines).
KEY_LINE = re.compile(rf"^export {KEY_ENV}=(.+)$")
#: The tool secrets file, ops's own on a workspace (workrunner-agent ``SECRETS``, the shim's ``~/.ops-secrets``).
SECRETS_NAME = ".ops-secrets"
#: The client-workspace marker, as the shim reads it (bin/claude ``SMD_OPS_WORKSPACE_MARKER``).
MARKER_ENV, MARKER_DEFAULT = "SMD_OPS_WORKSPACE_MARKER", "/etc/smd-ops-workspace"
#: The $0 ways, named in every refusal unless the tool names its own.
DEFAULT_INSTEAD = (
    "the stub worker (--worker stub: the job's saved answers), or the work done by hand on the subscription "
    "in a hand-work session (ops-start)"
)


class PaidRunRefused(SystemExit):
    """A replay, rehearsal or score tool refused before any model run, because it would bill a client key."""


def _secrets_hold_key(secrets: Path) -> bool:
    try:
        lines = secrets.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    for line in lines:
        found = KEY_LINE.match(line.strip())
        if found and found.group(1).strip().strip("'\""):
            return True
    return False


def _wrapper_metered(agent: Sequence[str]) -> bool:
    """Whether the installed wrapper answers metered. Asked only when its program is on this Machine."""
    if not agent or not Path(agent[-1]).is_file():
        return False
    from workrunner_adapters.accounts import METERED, WallAccounts

    return WallAccounts.probe_wall(agent)[0] == METERED


def client_key_billing(
    *, secrets: Path | None = None, marker: Path | None = None, agent: Sequence[str] | None = None
) -> str:
    """Why a model run started here would be billed to a client's own key, or "" when it would not.

    ``secrets``, ``marker`` and ``agent`` are the test seams; by default the Machine's own."""
    if _secrets_hold_key(secrets if secrets is not None else Path.home() / SECRETS_NAME):
        return "the tool secrets file holds the client's API key"
    if (marker if marker is not None else Path(os.environ.get(MARKER_ENV) or MARKER_DEFAULT)).exists():
        return "this Machine is marked a client workspace"
    if agent is None:
        from workrunner_adapters.worker_cli import WALLED_AGENT

        agent = WALLED_AGENT
    if _wrapper_metered(agent):
        return "the walled agent's wrapper runs on the client's metered key"
    return ""


def refuse_on_client_key(
    tool: str,
    instead: str = DEFAULT_INSTEAD,
    *,
    secrets: Path | None = None,
    marker: Path | None = None,
    agent: Sequence[str] | None = None,
) -> None:
    """Raise ``PaidRunRefused`` before ``tool`` starts a model run that would bill a client's key; else nothing."""
    why = client_key_billing(secrets=secrets, marker=marker, agent=agent)
    if why:
        raise PaidRunRefused(
            f"{tool} refused: a model run here is billed to the firm's own API key ({why}), and a replay, "
            f"rehearsal or score is never a paid run. At $0 instead: {instead}."
        )


__all__ = ["DEFAULT_INSTEAD", "PaidRunRefused", "client_key_billing", "refuse_on_client_key"]
