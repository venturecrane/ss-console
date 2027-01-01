"""No first draft is laid out on SMD's starter Word file (the Captain's rule,
2026-12-03): every document the Operator drafts is made in the firm's own file
and written in the firm's own voice, the first time. A kind of document the
firm has given no file for is a gap SMD builds, never a fallback.

``require`` runs on every attempt right after the matter's facts and destination
are read and before the pull, the transcription and the digest (``run._walk``),
so a class with no usable file of the firm's stops before anything is paid:
``no_firm_exemplar``, failed, SMD's, resumable once the file is pinned or
accepted, the firm told nothing (``endings.py``). It asks nothing that costs:
the resolver reads the seat's ledger and kept copies.

The gate asks the one rule the file is chosen by at render
(``library_pick.refusal``), so every file the render would refuse is refused
here first: no pin and nothing accepted, a pin or an accepted file that is SMD's
starter or made from it (by the marks the starter writes into its properties,
never by the role styles every render adds), an accepted file
the seat holds no copy of or whose contract the task cannot read, a ledger that
cannot be read (``firm_base_unfit``, the code the render stops with). A class
listed in ``EXEMPLARS_REQUIRED`` also needs the firm's finished documents
pinned (``classes.<class>.exemplars``); it stops with the detail ``voice``
without them.

A revision of a brief is made in the filed document itself and never reaches
this gate (``revise/run.py``). A revision of a form set lays its paper out in
the class's file again, so its walk asks the gate before its paid call
(``forms/revise_hook.py``).
"""

from __future__ import annotations

from typing import Any

from operator_connector_sdk.library import Attorney

from .outcome import DraftingFailed

CODE = "no_firm_exemplar"
#: The detail after the code: which of the firm's own files is missing.
BASE, VOICE = "base", "voice"
#: The classes whose first draft also needs the firm's finished documents pinned
#: (``classes.<class>.exemplars``). Closed and in code; empty until the firm's
#: finals are pinned, because a listed class with none stops every request of it.
EXEMPLARS_REQUIRED: tuple[str, ...] = ()
#: What was done before the gate stops a task: on its first attempt nothing was
#: paid or filed; on a resume, what was paid before stays paid and nothing more is.
BEFORE_SPEND = "nothing was started"
ON_RESUME = "nothing more was started and nothing was filed"


def refused(cls: str, detail: str, *, why: str = "", tail: str = BEFORE_SPEND) -> DraftingFailed:
    """The failure for a class with no file of the firm's: never client text.
    ``tail`` is what was done before the stop, true where it is raised."""
    if detail == VOICE:
        why = why or f"the firm has no finished document of its own pinned for {cls} (classes.{cls}.exemplars is empty)"
    else:
        why = why or (
            f"the firm has no Word file of its own for {cls}: none pinned in format.firm_bases "
            "and none accepted in its library"
        )
    return DraftingFailed(f"{CODE}: {detail}: {why}; {tail}")


def require(run: Any, attorney: Attorney | None, *, tail: str = BEFORE_SPEND) -> None:
    """Raise ``no_firm_exemplar`` (or ``firm_base_unfit``) unless the class's
    file is one the render will lay the document out in: the rule
    ``library_pick.refusal`` holds for both. A listed class
    (``EXEMPLARS_REQUIRED``) also needs the firm's finished documents."""
    from . import library_pick

    placing = getattr(run, "placing", None)
    marked_ok = not (placing() if callable(placing) else False)  # the placing path lays no marked file
    res = library_pick.ask(run, attorney)
    library_pick.stop_if_refused(run, res, marked_ok=marked_ok, tail=tail)
    if run.cls in EXEMPLARS_REQUIRED and not run.firm.exemplar_paths(run.cls):
        raise refused(run.cls, VOICE, tail=tail)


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


__all__ = [
    "BASE",
    "BEFORE_SPEND",
    "CODE",
    "ON_RESUME",
    "EXEMPLARS_REQUIRED",
    "VOICE",
    "main",
    "refused",
    "report",
    "require",
]

if __name__ == "__main__":
    raise SystemExit(main())
