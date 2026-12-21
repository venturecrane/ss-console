"""The firm's Document Library laid out for the workspace's lead (``row_tools library``): each file once, and, where
the signer and the firm have none of a kind, what the firm's other attorneys have of it, named and kept apart.

WHY (2026-12-16). The lead was given one firm file four times, once as itself and three times standing in for other
kinds of set (pick.py's last tier, which is for the format checks), and nothing said that another attorney had an
example of each of those kinds. So it told the attorney the library held none.

The drafting jobs' own layout (seat_calls.py ``op_library`` with no ``others_dir``) and pick.py's order are as they
were. Here:

* files of the same bytes are laid out once, under the nearest tier any of them has; the record beside the examples
  (library_choice ``CHOICE``) has a row for each kind of set the one file stands for;
* a kind of set, or a kind of document with none, that neither the signer nor the firm has an example of is named in
  ``missing``, with the other attorneys' examples of that same kind laid out in ``others_dir``: for content and
  structure only. Nothing there is read by the format check (result_format.py ``examples_dirs``).
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters import library_choice, library_who

Entry = dict[str, Any]
#: The folder beside a kind's ``base`` and ``examples`` that the other attorneys' files go in.
OTHERS = "others"
OTHER_ATTORNEY = "other_attorney"  # such a file's tier in the record


def _rank(tier: str) -> int:
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the jobs venv's

    order = (pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET, pick.OTHER_SET_TYPE)
    return order.index(tier) if tier in order else len(order)


def _of_its_kind(set_type: str | None, tier: str | None) -> bool:
    """Whether the files taken for a kind of set are of that kind, by the signer or the firm."""
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the jobs venv's

    own = (pick.ATTORNEY, pick.FIRM) if set_type is not None else (pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET)
    return tier in own


def _bytes(entry: Entry) -> bytes:
    return base64.b64decode(entry["data"])


def _once(taken: list[tuple[str | None, str, Entry]]) -> list[tuple[Entry, list[tuple[str | None, str]]]]:
    """Each file once by its bytes, in the order first taken: (the entry of its nearest tier, the (kind of set, tier)
    of everything it stands for)."""
    same: dict[bytes, list[tuple[str | None, str, Entry]]] = {}
    for row in taken:
        same.setdefault(_bytes(row[2]), []).append(row)
    return [(min(rows, key=lambda r: _rank(r[1]))[2], [(s, t) for s, t, _e in rows]) for rows in same.values()]


def _others(entries: list[Entry], set_type: str | None, signer: str | None) -> list[tuple[Entry, list[str]]]:
    """The other attorneys' files of one kind of set, each once by its bytes, with everyone whose it is."""
    same: dict[bytes, list[Entry]] = {}
    for e in entries:
        if e.get("set_type") == set_type and e.get("attorney") not in (None, signer):
            same.setdefault(_bytes(e), []).append(e)
    return [(rows[0], list(dict.fromkeys(str(e["attorney"]) for e in rows))) for rows in same.values()]


def lay_out(
    got: dict[str, Any],
    who: library_choice.Whose | None,
    folders: tuple[Path, Path, Path],
    name: Callable[[str, int, Entry], str],
) -> dict[str, Any]:
    """The seat's library answer (``got``) written into (base, examples, others): ``{"ok", "base", "examples",
    "missing"}``, and ``kinds`` when nothing at all was laid out. ``who`` None: every attorney's, each file once.
    ``name``: seat_calls.library_name."""
    kept: dict[str, list[dict[str, Any]]] = {}
    files: dict[str, list[Entry]] = {}
    missing: list[dict[str, Any]] = []
    for folder, key in zip(folders, ("base", "examples"), strict=False):
        entries = list(got.get(key) or [])
        sets = (
            library_choice.by_set(entries, who) if who is not None else [(e.get("set_type"), "", [e]) for e in entries]
        )
        once = _once([(s, str(tier or ""), e) for s, tier, found in sets for e in found])
        kept[key], files[key] = [], [e for e, _stands in once]
        for i, (entry, stands) in enumerate(once, 1):
            file = name(key, i, entry)
            (folder / file).write_bytes(_bytes(entry))
            kept[key] += [{"name": file, "set_type": s, "tier": tier} for s, tier in stands]
        if who is not None:
            # A signer with examples of named kinds of set lacks nothing for want of one that names none.
            named = any(e.get("attorney") == who.key and e.get("set_type") is not None for e in entries)
            none = [s for s, tier, _found in sets if not _of_its_kind(s, tier) and not (s is None and named)]
            missing += [{"what": key, "set_type": s, "found": _others(entries, s, who.key)} for s in none]
    # A form matters only where there is no finished paper, so one is missed only there.
    missing = [m for m in missing if m["what"] == "examples" or not (files["base"] or files["examples"])]
    n = 0
    for m in missing:
        laid = []
        for entry, attorneys in m.pop("found"):
            n += 1
            file = name(m["what"], n, entry)
            (folders[2] / file).write_bytes(_bytes(entry))
            laid.append({"name": file, "attorneys": attorneys})
        m["others"] = laid
    kept[OTHERS] = [
        {"name": f["name"], "set_type": m["set_type"], "tier": OTHER_ATTORNEY, "attorneys": f["attorneys"]}
        for m in missing for f in m["others"]
    ]  # fmt: skip
    library_choice.write_choice(folders[1], who or library_choice.Whose(), kept)
    out = {
        "ok": bool(got.get("ok")),
        "base": len(files["base"]),
        "examples": len(files["examples"]),
        "missing": missing,
    }
    if not files["base"] and not files["examples"] and not n:
        out["kinds"] = [str(k) for k in got.get("kinds") or []]
    return out


def said(kind: str, signer: str, folder: Path, missing: list[dict[str, Any]]) -> list[str]:
    """What the lead is told of each kind the signer and the firm have none of: that, by name, and then each other
    attorney's file of it, whose it is and what it is for."""
    out = []
    for m in missing:
        what = {"base": "FORM", "examples": "EXAMPLE"}[m["what"]]
        kind_of = str(m["set_type"] or kind.replace(".", " ")).replace("_", " ")
        out.append(f"NO {what} of {kind_of} by {signer} or the firm")
        for f in m["others"]:
            whose = " and ".join(a.title() for a in f["attorneys"])
            out.append(
                f"OTHER ATTORNEY'S {what} {folder / f['name']}: {kind_of}, by {whose}; for content and structure only:"
                f" format and voice follow {signer}'s own or the firm's"
            )
    return out


def record(home: Path) -> list[dict[str, Any]]:
    """What the lead was last given of each kind it asked for, for the job's kept record (handover_staged.py): who it
    was chosen for and why, each file's name, kind of set and tier, and the voice's code for each kind of set (None:
    no voice was laid out with it, which the hourly check names for a delivered new document). Names and codes only."""
    from workrunner_adapters import handed  # beside the seat's reads, which this module is laid out by

    out = []
    for path in sorted((home / "library").glob(f"*/examples/{library_choice.CHOICE}")):
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            who = got.get("attorney") or {}
            source = str(who.get("source") or library_choice.NOBODY)
            named = library_who.KEPT.get(source, source)
            files = {k: got[k] for k in ("base", "examples", OTHERS) if got.get(k)}
            out.append(
                {
                    "kind": path.parent.parent.name,
                    "chosen_for": who.get("name"),
                    "why": named,
                    **files,
                    "voice": handed.record(path.parent),
                }
            )
        except (OSError, ValueError, AttributeError):
            continue
    return out


__all__ = ["OTHERS", "OTHER_ATTORNEY", "lay_out", "record", "said"]
