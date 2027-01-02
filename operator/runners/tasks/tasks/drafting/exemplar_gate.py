"""No first draft is laid out on SMD's starter Word file (the Captain's rule,
2026-12-03): every document the Operator drafts is made in the firm's own file
and written in the firm's own voice, the first time. A kind of document the
firm has given no file for is a gap SMD builds, never a fallback.

``report`` names, for a firm's settings file, each class with no usable file of
the firm's (:func:`main` prints it). A class listed in ``EXEMPLARS_REQUIRED``
also needs the firm's finished documents pinned (``classes.<class>.exemplars``).
"""

from __future__ import annotations

from typing import Any


#: The classes whose first draft also needs the firm's finished documents pinned
#: (``classes.<class>.exemplars``). Closed and in code; empty until the firm's
#: finals are pinned, because a listed class with none stops every request of it.
EXEMPLARS_REQUIRED: tuple[str, ...] = ()


def report(data: dict[str, Any]) -> list[str]:
    """One line per class of a firm's drafting file (its parsed YAML): whether
    the class's file is pinned, how many finished documents it pins, and whether
    the gate passes on the pin alone (a class may also pass on a file accepted
    in the firm's library, which only the seat can read). Class names and
    counts only: never a path, a name or a source."""
    bases = (data.get("format") or {}).get("firm_bases") or {}
    out = []
    for cls in sorted(data.get("classes") or {}):
        pin = bases.get(cls)
        contract = (pin.get("contract") or "marked") if isinstance(pin, dict) else ""
        pinned = contract in ("marked", "styles")
        n = len((data["classes"][cls] or {}).get("exemplars") or [])
        passes = pinned and (cls not in EXEMPLARS_REQUIRED or n > 0)
        base = f"yes ({contract})" if pinned else "no"
        out.append(f"{cls}: base pinned {base}, exemplars {n}, passes {'yes' if passes else 'no'}")
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m tasks.drafting.exemplar_gate <drafting-firm.yaml>``: the
    ``report`` lines; exit 1 when a class does not pass on its pin."""
    import sys

    import yaml

    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m tasks.drafting.exemplar_gate <drafting-firm.yaml>", file=sys.stderr)
        return 2
    with open(args[0], encoding="utf-8") as fh:
        lines = report(yaml.safe_load(fh) or {})
    print("\n".join(lines))
    return 0 if lines and all(x.endswith("passes yes") for x in lines) else 1


__all__ = ["EXEMPLARS_REQUIRED", "main", "report"]

if __name__ == "__main__":
    raise SystemExit(main())
