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

On a client workspace (one whose tool secrets hold the client's own key) there are no accounts:
Claude runs on that key (the Captain, 2026-12-11: "yes, move the workspace to API billing", reversing
2026-12-07 for client workspaces). The shim lists no account, so ``MachineAccounts.detect`` is None,
and the walled agent's wrapper answers ``--accounts`` with its metered usage line, so ``probe_wall``
says METERED and a run is given a dollar budget and its cost counted; no usage-limit failover applies.

Elsewhere the walled agent (bin/workrunner-agent) runs on the same subscription accounts, never a
metered key. It does not run through the shim: the root wrapper runs the real program as the unix
user ``finisher``, handing it the one account token it is told to use. ``WallAccounts`` asks the wrapper
which accounts it holds a token for (``workrunner-agent --accounts``, names only, in the Machine's
order), and picks and marks them with ``ops-claude-accounts`` as the shim and the watcher do, so a
window and a walled run learn of a used-up account from each other. Only lettered accounts: the stored
``/login`` is a refreshing login the wall cannot share without handing over ops's own credentials.

A metered wrapper (a client workspace's, or any image's from before 2026-12-07) answers ``--accounts``
with its own usage line; ``probe_wall`` tells the two apart.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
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
    def __init__(self, order: list[str], tool: str | None) -> None:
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
        if self.tool is None:
            return left[0]  # no memory of used-up accounts on this Machine: the order alone
        done = subprocess.run(  # noqa: S603 - the Machine's own account tool and account names; no shell
            [self.tool, "pick", *left], capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
        picked = done.stdout.strip()
        return picked if done.returncode == 0 and picked in left else None  # exit 3: every one is used up

    def mark(self, account: str, text: str) -> None:
        if self.tool is None:
            return
        subprocess.run(  # noqa: S603 - the Machine's own account tool, an account name and the limit message
            [self.tool, "mark", account, text[:400]], capture_output=True, timeout=TIMEOUT_S, check=False
        )

    def env(self, account: str) -> dict[str, str]:
        return {**os.environ, "OPS_CLAUDE_ACCOUNT_ORDER": account}


#: Every account a token can be handed over for: one capital letter (``CLAUDE_OAUTH_TOKEN_<letter>``).
def lettered(names: Sequence[str]) -> list[str]:
    return [a for a in names if len(a) == 1 and "A" <= a <= "Z"]


#: The only variables a walled run's caller hands on: none is a credential, whatever else its own
#: environment holds (the client's metered key is in ops's environment on a workspace).
KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "USER", "LOGNAME")


#: What the installed wrapper is, as ``--accounts`` shows it. SUBSCRIPTION: it answers with the accounts
#: it holds a token for (none is still this kind). METERED: a client workspace's wrapper (2026-12-11), or
#: one of an image from before 2026-12-07, which refuses ``--accounts`` with its usage line naming a dollar
#: budget, and runs the agent on the client's key. UNKNOWN: no answer either way (sudo refused, the
#: wrapper absent, a timeout).
SUBSCRIPTION, METERED, UNKNOWN = "subscription", "metered", "unknown"
#: The metered wrapper's usage line, in its answer to ``--accounts``.
METERED_USAGE = "<budget_usd> <timeout_s>"


class WallAccounts(MachineAccounts):
    """The subscription accounts the walled agent may run on: those the root wrapper holds a token for."""

    @classmethod
    def probe_wall(cls, agent: Sequence[str]) -> tuple[str, WallAccounts | None]:
        """What the installed wrapper ``agent`` (its sudo command) is, and on SUBSCRIPTION the accounts it
        lists, in order (None when it lists none)."""
        try:
            listed = subprocess.run(  # noqa: S603 - the root wrapper through its one sudo rule; no shell
                [*agent, "--accounts"], capture_output=True, text=True, timeout=TIMEOUT_S, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return UNKNOWN, None
        if listed.returncode == 2 and METERED_USAGE in listed.stdout:
            return METERED, None
        if listed.returncode != 0:
            return UNKNOWN, None
        lines = listed.stdout.strip().splitlines()
        order = lettered(lines[-1].split()) if lines else []
        return SUBSCRIPTION, (cls(order, shutil.which(ACCOUNTS_TOOL)) if order else None)

    def env(self, account: str) -> dict[str, str]:
        """``KEEP`` from the caller's environment and nothing else: sudo keeps none of it either, and the
        wrapper takes the account from its argument, never from here."""
        return {k: v for k, v in os.environ.items() if k in KEEP}
