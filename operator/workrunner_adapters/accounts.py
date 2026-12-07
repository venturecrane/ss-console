"""The agent program's accounts on an ops machine: which one a run goes on, and marking one used up.

On smd-ops and every client workspace ``claude`` is SMD's shim (ops-machine/bin/claude), which runs
Claude on the first of the Machine's subscription accounts that ``ops-claude-accounts`` does not
have marked exhausted. In print mode the shim has no failover of its own: a run that meets the
account's limit ends with the limit message. This module uses the same three documented interfaces
the interactive failover watcher uses (ops-machine/bin/ops-claude-failover), so a work run and a
window learn of a used-up account from each other:

- ``OPS_CLAUDE_LIST_ACCOUNTS=1 claude``: the Machine's account order, names only;
- ``ops-claude-accounts pick <acct>...``: the first not exhausted (exit 3 when every one is);
- ``ops-claude-accounts mark <acct> <limit text>``: exhausted until the reset the text names.

A run is pinned to one account by ``OPS_CLAUDE_ACCOUNT_ORDER=<acct>``, the shim's own setting.

The walled agent (bin/workrunner-agent) does not run through the shim: it runs the real program as
the unix user ``finisher`` on the client's own metered key, with no subscription token in reach (the
finisher's fence), so it has no account order and nothing here applies to it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Protocol

ACCOUNTS_TOOL = "ops-claude-accounts"
#: Every account the shim lists is one letter, or ``login`` (the stored /login).
LOGIN = "login"
TIMEOUT_S = 30


class Accounts(Protocol):
    def next(self, tried: list[str]) -> str | None:
        """The first account in the order, not tried yet and not marked used up, or None."""
        ...

    def mark(self, account: str, text: str) -> None:
        """Record ``account`` used up until the reset ``text`` names."""
        ...

    def env(self, account: str) -> dict[str, str]:
        """The environment a run on ``account`` gets."""
        ...


class MachineAccounts:
    def __init__(self, order: list[str], tool: str) -> None:
        self.order, self.tool = order, tool

    @classmethod
    def detect(cls) -> MachineAccounts | None:
        """The Machine's accounts when there is more than one to move between; otherwise None."""
        tool = shutil.which(ACCOUNTS_TOOL)
        claude = shutil.which("claude")
        if tool is None or claude is None:
            return None
        listed = subprocess.run(  # noqa: S603 - the shim on PATH with its documented listing setting; no shell
            [claude],
            env={**os.environ, "OPS_CLAUDE_LIST_ACCOUNTS": "1"},
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        order = [a for a in listed.stdout.split() if a == LOGIN or (len(a) == 1 and a.isupper())]
        return cls(order, tool) if listed.returncode == 0 and len(order) > 1 else None

    def next(self, tried: list[str]) -> str | None:
        left = [a for a in self.order if a not in tried]
        if not left:
            return None
        done = subprocess.run(  # noqa: S603 - the Machine's own account tool and account names; no shell
            [self.tool, "pick", *left], capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
        picked = done.stdout.strip()
        return picked if done.returncode == 0 and picked in left else None  # exit 3: every one is used up

    def mark(self, account: str, text: str) -> None:
        subprocess.run(  # noqa: S603 - the Machine's own account tool, an account name and the limit message
            [self.tool, "mark", account, text[:400]], capture_output=True, timeout=TIMEOUT_S, check=False
        )

    def env(self, account: str) -> dict[str, str]:
        return {**os.environ, "OPS_CLAUDE_ACCOUNT_ORDER": account}
