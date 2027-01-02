"""The firm's request-count targets for a propounded set, and the statutory limit.

The firm's targets are an optional section of ``drafting-firm.yaml``::

    discovery_counts: {<variant>: {min?, max?}}

``<variant>`` is a propounded set's key (``sets.VARIANTS``); each target names
a minimum, a maximum or both, whole numbers. The statutory 35 stays a constant
in code, never config. ``declaration`` is the one decision of whether a
set over the statutory limit needs its declaration.
"""

from __future__ import annotations


from . import sets as sets_mod

KEY = "discovery_counts"
BOUNDS = ("min", "max")
#: The count over which a declaration is attached (Code Civ. Proc. 2030.050, 2033.050).
STATUTORY_LIMIT = 35
#: The declaration each set type needs over the limit (``attachments`` keys).
DECLARATIONS = {"special_interrogatories": "decl_2030_050", "requests_for_admission": "decl_2033_050"}


def _whole(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def validate(body: object) -> list[str]:
    """The section's closed shape: each variant maps to ``{min?, max?}``, whole
    numbers, at least one bound, min not above max."""
    keys = [k for k, _label, _pat in sets_mod.VARIANTS]
    if not isinstance(body, dict) or not body:
        return [f"{KEY}: expected a map of {keys} to {{min?, max?}}"]
    out: list[str] = []
    for variant, target in body.items():
        where = f"{KEY}.{variant}"
        if variant not in keys:
            out.append(f"{where}: unknown set (expected one of {keys})")
            continue
        if not isinstance(target, dict) or not target or not set(target) <= set(BOUNDS):
            out.append(f"{where}: expected {{min?, max?}} with at least one")
            continue
        out += [
            f"{where}.{b}: expected a whole number above 0" for b in BOUNDS if b in target and not _whole(target[b])
        ]
        if _whole(target.get("min")) and _whole(target.get("max")) and target["min"] > target["max"]:
            out.append(f"{where}: min is above max")
    return out


def declaration(variant: str, count: int, prior: int = 0) -> str | None:
    """The one decision ``render.attach``, ``format_check`` and ``review``
    share: the attachment key of the declaration a set needs, or None. A set of
    special interrogatories or of requests for admission needs its section's
    declaration when this set's requests plus the PROVEN prior requests of that
    kind to the same party exceed 35. Every request counts; no kind of request
    for admission is left out of the count."""
    key = DECLARATIONS.get(variant)
    if key is None or count <= 0 or count + max(prior, 0) <= STATUTORY_LIMIT:
        return None
    return key


# ---- the request's own number ---------------------------------------------------------


# ---- the four call sites -----------------------------------------------------------------
