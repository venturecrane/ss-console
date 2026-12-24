"""One named person's papers stand as the firm's own where the firm has none of a kind (workspaces.json
``workrunner.firm_standard_attorney``, a name; absent is off).

A pass over the seat's library answer, before anything is picked from it (seat_calls.py ``op_library``): where neither
the signer nor the firm holds a paper pick.py would take, that person's are added again as firm-wide entries, each
marked ``standard_of``. The falling order (pick.py) is as it was, so the firm's own paper and the signer's, one that
names no kind of set included, stay ahead of a stand-in. Nothing here holds a job.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters.library_choice import Whose

SETTING = "firm_standard_attorney"
#: Whose a stand-in is, in its file's name (seat_calls.library_name).
LABEL = "firm standard"
MALFORMED = (
    f"FIRM STANDARD NOT SET: workrunner.{SETTING} is not one person's name, so no one's papers stand for the firm's"
)


def setting(repo: Path | None, seat_app: str) -> Any:
    """What this workspace's entry names, as written; None when absent."""
    from workrunner_adapters.firm_answer import workrunner_settings  # it imports seat_calls, which imports this

    return workrunner_settings(repo, seat_app).get(SETTING) if repo is not None else None


def stand_in(got: dict[str, Any], who: Whose | None, named: Any, kind: str) -> tuple[dict[str, Any], list[str]]:
    """The library answer with the named person's papers standing for the firm's, and what is said of it. With no
    choice of whose (``who`` None) every attorney's are laid out as they are, and nothing is added."""
    from operator_connector_sdk.library.caller import attorney_key  # pyright: ignore[reportMissingImports] - the jobs venv's

    if named is None:
        return got, []
    if not isinstance(named, str) or not (key := attorney_key(named)):
        return got, [MALFORMED]
    named = " ".join(named.split())
    if key not in got.get("attorneys", [key]):  # an answer that does not list them says nothing
        return got, [f"FIRM STANDARD: {named} is named for it and the library holds no paper of theirs"]
    if who is None:
        return got, []
    examples, base = list(got.get("examples") or []), list(got.get("base") or [])
    own = [e for e in examples + base if who.key and e.get("attorney") == who.key]
    firm = [e for e in examples if e.get("attorney") is None]

    def held(set_type: str | None) -> bool:
        """Whether the signer or the firm has a paper for it; one of no kind of set never stands beside the signer's."""
        if set_type is None and own:
            return True
        return any(e.get("set_type") in (set_type, None) for e in own + firm)

    def standing(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{**e, "attorney": None, "standard_of": named} for e in entries if e.get("attorney") == key]

    more = standing([e for e in examples if not held(e.get("set_type"))])
    # A form is drafted from only where there is no finished paper, so one stands in only where neither has anything.
    forms = [] if own or firm or any(e.get("attorney") is None for e in base) else standing(base)
    if not more and not forms:
        return got, []
    kinds = dict.fromkeys(str(e.get("set_type") or kind.replace(".", " ")).replace("_", " ") for e in more + forms)
    signer = who.name or "the signer"
    line = (
        f"FIRM STANDARD of {', '.join(kinds)}: from {named}'s paper; the caption, signature block and any personal "
        f"details are {signer}'s, not {named}'s"
    )
    return {**got, "examples": examples + more, "base": base + forms}, [line]


__all__ = ["LABEL", "MALFORMED", "SETTING", "setting", "stand_in"]
