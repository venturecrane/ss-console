"""A discovery set made from the firm's example for a party in that party's role (PR #4611, design D (b)).

The order carries each planned party's verified roles (records_contract.order_rules ``roles``: driver, owner,
employer, each with a quote on its page). The drafter is told them by name (``brief_name``: "ROE HAULING, INC.
(the owner and employer)"), and its result names, per set, the firm example it started from and a quote of that
example showing the role (``example`` and ``example_role_quote``). Code checks the claim (``confirmed``): the
quote is in that example, and it holds a word of one of the party's roles (order_rules ``ROLE_WORDS``). A claim
that fails, or a set with no claim, was made from the firm's general example: a note line says so
(``ROLE_EXAMPLE_UNCONFIRMED``), never a hold. No paid call; no rule names a party, a matter or a document.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from records_contract import order_rules, set_names

#: The note's code for a set whose role example code could not confirm.
ROLE_EXAMPLE_UNCONFIRMED = "role_example_unconfirmed"
NOTE = (
    "The {set_name} for {name} were made from the firm's general example: no example of the firm's for a party "
    "who is {roles} could be confirmed."
)


def brief_name(name: str, roles: Iterable[str]) -> str:
    """A party as the drafter's brief names it: the name as printed, then its verified roles, if any."""
    phrase = order_rules.role_phrase(roles)
    return f"{name} ({phrase})" if phrase else name


def confirmed(example_text: Any, quote: Any, roles: Iterable[str]) -> bool:
    """Whether ``quote`` is in the example's text (normalised) and holds a word of one of ``roles``."""
    if not isinstance(example_text, str) or not isinstance(quote, str):
        return False
    q = set_names.norm(quote)
    if not q or q not in set_names.norm(example_text):
        return False
    words = [order_rules.ROLE_WORDS[r] for r in dict.fromkeys(roles) if r in order_rules.ROLE_WORDS]
    return any(re.search(rf"(?<![a-z0-9])(?:{w})(?![a-z0-9])", q) for w in words)


def check(
    made: Iterable[Mapping[str, Any]],
    examples: Mapping[str, str],
    roles: Mapping[str, Iterable[str]],
) -> list[dict[str, str]]:
    """The note lines for the sets made (``made``: each ``{"party", "set_type", "example", "example_role_quote"}``
    as the drafter's result gives it). ``examples``: each example's name -> its text; ``roles``: each party ->
    its verified roles. A party with no verified role needs no example in a role, so it gets no line."""
    out = []
    for s in made:
        party = str(s.get("party") or "")
        wanted = [r for r in roles.get(party, ()) if r in order_rules.ROLES]
        if not wanted:
            continue
        text = examples.get(str(s.get("example") or ""))
        if confirmed(text, s.get("example_role_quote"), wanted):
            continue
        set_name = set_names.NAMES.get(str(s.get("set_type")), "sets")
        line = NOTE.format(set_name=set_name, name=party, roles=order_rules.role_phrase(wanted))
        out.append({"code": ROLE_EXAMPLE_UNCONFIRMED, "party": party, "line": line})
    return out


__all__ = ["NOTE", "ROLE_EXAMPLE_UNCONFIRMED", "brief_name", "check", "confirmed"]
