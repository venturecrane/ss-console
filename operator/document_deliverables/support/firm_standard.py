"""One named person's papers stand as the firm's own where the firm has none of a kind (workspaces.json
``workrunner.firm_standard_attorney``, a name; absent is off).

A pass over the seat's library answer, before anything is picked from it (seat_calls.py ``op_library``): where neither
the signer nor the firm holds a paper pick.py would take, that person's are added again as firm-wide entries, each
marked ``standard_of``. The falling order (pick.py) is as it was, so the firm's own paper and the signer's, one that
names no kind of set included, stay ahead of a stand-in. Nothing here holds a task.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from document_deliverables.library.by_hand.library_choice import Whose

SETTING = "firm_standard_attorney"
#: Whose a stand-in is, in its file's name (seat_calls.library_name).
LABEL = "firm standard"
MALFORMED = (
    f"FIRM STANDARD NOT SET: workrunner.{SETTING} is not one person's name, so no one's papers stand for the firm's"
)


def setting(repo: Path | None, seat_app: str) -> Any:
    """What this workspace's entry names, as written; None when absent."""
    from document_deliverables.support.firm_answer import (
        workrunner_settings,
    )  # it imports seat_calls, which imports this

    return workrunner_settings(repo, seat_app).get(SETTING) if repo is not None else None


def _standing(got: dict[str, Any], key: str, signer: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The entries of ``key``'s that stand for the firm's, for ``signer`` (None: not settled): (examples, forms)."""
    examples, base = list(got.get("examples") or []), list(got.get("base") or [])
    own = [e for e in examples if signer and e.get("attorney") == signer]  # finished papers: a blank form is none
    firm = [e for e in examples if e.get("attorney") is None]

    def held(set_type: str | None) -> bool:
        """Whether the signer or the firm has a paper for it; one of no kind of set never stands beside the signer's."""
        if set_type is None and own:
            return True
        return any(e.get("set_type") in (set_type, None) for e in own + firm)

    more = [e for e in examples if e.get("attorney") == key and not held(e.get("set_type"))]
    # A form is drafted from only where there is no finished paper, so one stands in only where neither has anything.
    form_held = any(e.get("attorney") is None or (signer and e.get("attorney") == signer) for e in base)
    return more, [] if own or firm or form_held else [e for e in base if e.get("attorney") == key]


def _said(entries: list[dict[str, Any]], named: str, kind: str) -> str:
    kinds = dict.fromkeys(str(e.get("set_type") or kind.replace(".", " ")).replace("_", " ") for e in entries)
    return f"FIRM STANDARD of {', '.join(kinds)}: from {named}'s paper"


def stand_in(got: dict[str, Any], who: Whose | None, named: Any, kind: str) -> tuple[dict[str, Any], list[str]]:
    """The library answer with the named person's papers standing for the firm's, and what is said of it. With no
    choice of whose (``who`` None) every attorney's are laid out as they are, and nothing is added (:func:`unsigned`)."""
    from operator_connector_sdk.library.caller import attorney_key  # pyright: ignore[reportMissingImports] - the tasks venv's

    if named is None:
        return got, []
    if not isinstance(named, str) or not (key := attorney_key(named)):
        return got, [MALFORMED]
    named = " ".join(named.split())
    if key not in got.get("attorneys", [key]):  # an answer that does not list them says nothing
        return got, [f"FIRM STANDARD: {named} is named for it and the library holds no paper of theirs"]
    if who is None:
        return got, []
    found = _standing(got, key, who.key)
    if not any(found):
        return got, []
    more, forms = ([{**e, "attorney": None, "standard_of": named} for e in entries] for entries in found)
    signer = who.name or "the signer"
    line = (
        f"{_said(more + forms, named, kind)}; the caption, signature block and any personal details are {signer}'s, "
        f"not {named}'s"
    )
    return {**got, "examples": [*(got.get("examples") or []), *more], "base": [*(got.get("base") or []), *forms]}, [
        line
    ]


def unsigned(got: dict[str, Any], named: Any, kind: str, folders: tuple[Path, ...]) -> list[str]:
    """With nobody settled to sign, which of the files laid in ``folders`` are the firm standard. Told by their bytes:
    a file two attorneys share is laid out once, under either's name."""
    from operator_connector_sdk.library.caller import attorney_key  # pyright: ignore[reportMissingImports] - the tasks venv's

    if not isinstance(named, str) or not (key := attorney_key(named)):
        return []
    more, forms = _standing(got, key, None)
    data = {base64.b64decode(e["data"]) for e in more + forms}
    files = sorted(p.name for folder in folders for p in folder.glob("*.docx") if p.read_bytes() in data)
    return [f"{_said(more + forms, ' '.join(named.split()), kind)}, {', '.join(files)}"] if files else []


__all__ = ["LABEL", "MALFORMED", "SETTING", "setting", "stand_in", "unsigned"]
