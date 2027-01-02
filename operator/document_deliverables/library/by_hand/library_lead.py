"""The firm's Document Library laid out for the workspace's lead (``row_tools library``): each file once, and, where
the signer and the firm have none of a kind, what the firm's other attorneys have of it, named and kept apart.

WHY (2026-12-16). The lead was given one firm file four times, once as itself and three times standing in for other
kinds of set (pick.py's last tier, which is for the format checks), and nothing said that another attorney had an
example of each of those kinds. So it told the attorney the library held none.

The drafting tasks' own layout (seat_calls.py ``op_library`` with no ``others_dir``) and pick.py's order are as they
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

from document_deliverables.library.by_hand import library_choice, library_who

Entry = dict[str, Any]
#: The folder beside a kind's ``base`` and ``examples`` that the other attorneys' files go in.
OTHERS = "others"
OTHER_ATTORNEY = "other_attorney"  # such a file's tier in the record


def _rank(tier: str) -> int:
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the tasks venv's

    order = (pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET, pick.OTHER_SET_TYPE)
    return order.index(tier) if tier in order else len(order)


def _of_its_kind(set_type: str | None, tier: str | None) -> bool:
    """Whether the files taken for a kind of set are of that kind, by the signer or the firm."""
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the tasks venv's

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
    """What the lead was last given of each kind it asked for, for the task's kept record (handed_staged.py): who it
    was chosen for and why, each file's name, kind of set and tier, and the voice's code for each kind of set (None:
    no voice was laid out with it, which the hourly check names for a delivered new document). Names and codes only."""
    from document_deliverables.support import handed  # beside the seat's reads, which this module is laid out by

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


# -- whose examples stay in the row -----------------------------------------------------------------------------

#: In a slot's choice record (library_choice ``CHOICE``): how many other attorneys' examples laid out with the row at
#: the claim were taken out of it, and that the signer could not be read, so every attorney's stand.
REMOVED, UNREAD = "others_removed", "signer_unread"
#: Beside a slot's folders (``library/<slot>/``): the count of what was taken out, kept whatever a later call answers.
COUNT = "others_removed.json"
PRESENT, WHOSE_UNREAD = "other_attorney_examples_present", "whose_signer_unread"
PRESENT_SAY = (
    "Another attorney's finished examples of this kind are still in inputs/examples, beside the signer's own or the "
    "firm's in library/. Run row_tools library again for the kind (with --for the signer), which takes them out, and "
    "draft this document again from library/<kind>/ only."
)
UNREAD_SAY = (
    "The signer could not be read, so every attorney's examples of this kind are laid out: this document follows one "
    "of them. Make sure it is the signer's own, or run row_tools library again with --for the signer."
)


def _own_tiers() -> frozenset[str]:
    """The tiers that are the signer's own or the firm's paper of the document's kind (pick.py's first four)."""
    from operator_connector_sdk.library import pick  # pyright: ignore[reportMissingImports] - the tasks venv's

    return frozenset((pick.ATTORNEY, pick.FIRM, pick.ATTORNEY_ANY_SET, pick.FIRM_ANY_SET))


def _choice(folder: Path) -> dict[str, Any]:
    """``folder/examples``'s choice record (``folder`` a row's ``library/<slot>``), {} for none."""
    from packs.law_ca.documents import chosen

    return chosen.read(folder / "examples")


def settled(folder: Path) -> str:
    """The attorney key a slot's last ``library`` answer chose files for, when it gave the signer's own or the firm's
    examples of the kind; "" for no answer, no signer, a hold, or none of either (the ``others/`` fallback)."""
    doc = _choice(folder)
    who = doc.get("attorney")
    key = str(who.get("key") or "") if isinstance(who, dict) and not who.get("hold") else ""
    tiers = {str(e.get("tier")) for e in doc.get("examples") or [] if isinstance(e, dict)}
    return key if key and tiers & _own_tiers() else ""


def claimed(row: dict[str, Any], folder: Path) -> str | None:
    """The sub-folder of ``inputs/examples`` and ``inputs/base`` the claim laid out every attorney's files of
    ``folder``'s slot in ("" the folders themselves): the row's slot that stands for the same library slot as the
    folder's name (handover_job.same_slot, by the names the lead may ask by); None for a slot the claim laid nothing
    of."""
    from document_deliverables.support.handed_task import library_slots, same_slot

    subs = [sub for kind, sub in library_slots(row) if (sub or kind) == folder.name or same_slot(kind, folder.name)]
    return subs[0] if subs else None


def _claimed_files(home: Path, row: dict[str, Any], folder: Path, key: str) -> list[Path]:
    """The other attorneys' examples and forms the claim laid out of ``folder``'s slot, for signer ``key``."""
    sub = claimed(row, folder)
    if sub is None:
        return []
    return [p for top in ("examples", "base") for p in others_laid(home / "inputs" / top / sub, key)]


def answered(home: Path, row: dict[str, Any]) -> set[Path]:
    """The claim's folders (``inputs/examples[/x]`` and ``inputs/base[/x]``) of every slot ``library`` has answered
    for: once it has, what it gave is the answer, and nothing the claim laid out of that slot is read."""
    out: set[Path] = set()
    for record in sorted((home / "library").glob(f"*/examples/{library_choice.CHOICE}")):
        if (sub := claimed(row, record.parent.parent)) is not None:
            out |= {home / "inputs" / top / sub for top in ("examples", "base")}
    return out


def others_laid(examples: Path | None, key: str) -> list[Path]:
    """The Word files in ``examples`` that another attorney than ``key`` signed: neither theirs nor the firm's, by
    the names the claim gave them (seat_calls.library_name). Any other file is kept."""
    from document_deliverables.seat.calls.seat_calls import library_whose, whose_word

    if examples is None or not key or not examples.is_dir():
        return []
    mine = tuple(f" - {w} - " for w in (whose_word(key), whose_word(None)))
    names = sorted(p for p in examples.iterdir() if p.suffix.lower() == ".docx")
    # A name is the signer's or the firm's when it ENDS with that word and a number: a key that itself holds the
    # separator is still matched whole, where reading the word out of the name would cut it short.
    return [
        p
        for p in names
        if library_whose(p.name) is not None and not any(p.stem.rpartition(" - ")[0].endswith(m[:-3]) for m in mine)
    ]


def removed(folder: Path) -> int:
    """How many other attorneys' files of the slot the row's earlier ``library`` calls took out (``COUNT`` beside the
    slot's folders, which no later call rewrites, whatever it answers)."""
    try:
        n = json.loads((folder / COUNT).read_text(encoding="utf-8")).get(REMOVED)
    except (OSError, ValueError, AttributeError):
        return 0
    return n if isinstance(n, int) and n > 0 else 0


def retire(home: Path, row: dict[str, Any], folder: Path, *, unread: bool) -> int:
    """Once ``library`` has answered for ``folder``'s slot with the signer's own or the firm's examples, the other
    attorneys' examples and forms the claim laid out of it are no longer the row's: removed, and their count kept
    beside the slot (``COUNT``) and in its choice record. Nothing is removed when the signer was not read or has
    neither, and a second call finds nothing more. The number removed now."""
    key = "" if unread else settled(folder)
    gone = _claimed_files(home, row, folder, key) if key else []
    for p in gone:
        p.unlink(missing_ok=True)
    total = removed(folder) + len(gone)
    if total:
        (folder / COUNT).write_text(json.dumps({REMOVED: total}), encoding="utf-8")
    doc = _choice(folder)
    if doc and (total or unread):
        doc |= ({REMOVED: total} if total else {}) | ({UNREAD: True} if unread else {})
        (folder / "examples" / library_choice.CHOICE).write_text(json.dumps(doc, indent=2, sort_keys=True))
    return len(gone)


def whose_findings(
    home: Path, row: dict[str, Any], new: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """For a row's NEW drafted Word documents (``new``, their names) of a drafting kind: a refusal of each while a
    slot's ``library`` answer gave the signer's own or the firm's examples and another attorney's are still laid out
    with the row (an older row, a copy put back), and one note when the signer could not be read and every
    attorney's are laid out. (findings, notes)."""
    from packs.law_ca.discovery import companion
    from records_contract import exhibits

    from document_deliverables.support import handed
    from document_deliverables.support.handed_task import named_slots

    drafted = [n for n in new if not companion.is_note(n) and exhibits.number_of(n) is None]
    records = sorted((home / "library").glob(f"*/examples/{library_choice.CHOICE}"))
    folders = [
        r.parent.parent
        for r in records
        if claimed(row, r.parent.parent) is not None
        and any(handed.drafting(k) for k, _sub in named_slots(r.parent.parent.name)[0])
    ]
    if not drafted or not folders:
        return [], []
    if any(_claimed_files(home, row, f, settled(f)) for f in folders):
        return [{"code": PRESENT, "file": n, "say": PRESENT_SAY} for n in drafted], []
    if any(_choice(f).get(UNREAD) for f in folders):
        return [], [{"code": WHOSE_UNREAD, "say": UNREAD_SAY}]
    return [], []


__all__ = [
    "OTHERS",
    "COUNT",
    "OTHER_ATTORNEY",
    "PRESENT",
    "answered",
    "REMOVED",
    "UNREAD",
    "WHOSE_UNREAD",
    "lay_out",
    "others_laid",
    "record",
    "retire",
    "said",
    "settled",
    "whose_findings",
]
