"""Which arguments of a tool can carry free text: the one rule, read by the connector conformance suite and by the
overlay's tests over its own tools. Stdlib only, no imports, so the overlay's tests can load this file by path.

An argument can carry free text when its JSON schema (or one branch of an ``anyOf``/``oneOf``) is an unbounded
string (no ``enum``, ``const`` or ``maxLength``), an array or an object. Every tool with such an argument declares
whether it makes a whole document, and under which argument (a connector's ``manifest.toml`` ``tool_documents``,
the overlay's ``shared/tool_documents.py``): the declaration is read, never guessed from an argument's name.
"""

from __future__ import annotations

from typing import Any

#: The declared value of a tool that takes free text and makes no whole document.
NO_DOCUMENT = "none"


def _types(prop: Any) -> set[str]:
    if not isinstance(prop, dict):
        return set()
    found: set[str] = set()
    kind = prop.get("type")
    if isinstance(kind, str):
        found.add(kind)
    elif isinstance(kind, list):
        found.update(k for k in kind if isinstance(k, str))
    for branch in ("anyOf", "oneOf"):
        for sub in prop.get(branch) or []:
            found |= _types(sub)
    return found


def _bounded(prop: dict[str, Any]) -> bool:
    return any(key in prop for key in ("enum", "const", "maxLength"))


def free_text_args(input_schema: Any) -> list[str]:
    """The arguments of a tool's input schema that can carry free text, in schema order."""
    props = input_schema.get("properties") if isinstance(input_schema, dict) else None
    if not isinstance(props, dict):
        return []
    out: list[str] = []
    for name, prop in props.items():
        kinds = _types(prop)
        if kinds & {"array", "object"} or ("string" in kinds and not _bounded(prop)):
            out.append(name)
    return out


__all__ = ["NO_DOCUMENT", "free_text_args"]
