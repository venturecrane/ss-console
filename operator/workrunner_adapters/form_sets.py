"""The Doorway's ``form_sets`` read: a discovery-set job's form interrogatories, filled on the firm's own served
copy of the court's form by the jobs runner's code (2026-12-13).

THE STOCKED COPIES. The firm's served copies of DISC-001 kept in its Document Library are the library ledger's
``court_form`` entries; the seat lays each copy down by its digest (spec_applier/library.py). The library read
(seat_calls ``op_library``, its script seat_scripts ``LIBRARY_SCRIPT``) lists them beside the bases and
examples, and ``write_stocked`` lays them out in the job's inputs as ``court_forms/<sha256>.pdf`` with an index
(``forms.json``) of what the ledger says of each: form, revision, kind of case, kind of party asked, attorney.
A rehearsal is handed the same folder. ``counts`` is what the kind's library step reads: how many copies, and
whether one is on the revision the filler fills (``forms_ready``).

THE READ. ``serve`` takes the kind's query (documents/forms_step.py: each form line's party as printed and its
kind, our client(s), the caption the planner quoted and code checked on the page, who also gets requests for
admission) and the job's responsible attorney, which the Doorway knows (the lay-out's ``whose.json``), and calls
``jobs.drafting.forms.propound.fill_sets``: the boxes, the caption, the set number counted from the matter's
own files, the fill and the gate. Each filled PDF is kept in ``out_dir``; each line answers its path, sha256,
file name ("Form Interrogatories, Set <N> - <PARTY>.pdf"), set number, earlier sets found and the boxes, or a
hold code and its words (codes, boxes and roles only, never a client's value). Nothing is filed here: the
kind files what it keeps. A pack never imports the jobs runner: this module is the bridge.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

#: The job's inputs folder key and the index beside the copies.
FOLDER = "court_forms"
INDEX = "forms.json"
#: The court form and the revision the filler fills, as the ledger spells them.
FORM = "DISC-001"
CURRENT = "2024-01-01"
TARGET = "form_sets"
#: The key a filing record keeps a filed form's fill fingerprint under (jobs/drafting/forms/propound.py
#: ``FINGERPRINT_KEY``, which a test holds this to; restated: the bare suite cannot import the jobs runner).
FINGERPRINT = "form_fingerprint"
#: The answer's code when the query itself cannot be used (no line, a line with no party).
BAD_QUERY = "form_sets_unusable"


def _obj(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def write_stocked(folder: Path, entries: list[dict[str, Any]]) -> int:
    """The library read's court-form entries (``{"data": base64, "sha256", "court_form": {...}, "attorney"}``)
    laid out as ``<sha256>.pdf`` with their index; an entry whose bytes do not hash to its digest is left out.
    Returns how many were laid out."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for e in entries:
        try:
            data = base64.b64decode(str(e.get("data") or ""), validate=True)
        except ValueError:
            continue
        sha = hashlib.sha256(data).hexdigest()
        desc = _obj(e.get("court_form"))
        if not data or (e.get("sha256") and e["sha256"] != sha):
            continue
        (folder / f"{sha}.pdf").write_bytes(data)
        rows.append({
            "file": f"{sha}.pdf", "sha256": sha, "form": desc.get("form"), "revision": desc.get("revision"),
            "case_class": desc.get("case_class"), "answering_kind": desc.get("answering_kind"),
            "attorney": e.get("attorney"),
        })  # fmt: skip
    (folder / INDEX).write_text(json.dumps(rows, indent=1, sort_keys=True), encoding="utf-8")
    return len(rows)


def rows(folder: Path | None) -> list[dict[str, Any]]:
    """The laid-out copies' index; [] for no folder or an unreadable index."""
    if folder is None:
        return []
    try:
        got = json.loads((folder / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in got if isinstance(r, dict) and r.get("file")] if isinstance(got, list) else []


def attorney_has_copy(folder: Path | None, attorney: str) -> bool:
    """Whether a stocked copy on the current form would give this attorney's block to a new set: the one test
    the fill itself makes (``jobs.drafting.forms.caption.attorney_block``, by the attorney's printed name), so a
    firm-level copy that prints the attorney's name counts as much as one kept under their name."""
    from jobs.drafting.forms import caption  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.drafting.forms.stocked import Hold  # pyright: ignore[reportMissingImports]

    current = [s for s in stocked_of(folder) if s.revision == CURRENT]
    return bool(current) and not isinstance(caption.attorney_block(current, attorney), Hold)


def counts(folder: Path | None, attorney: str | None = None) -> dict[str, Any]:
    """What the kind's library step reads: how many court-form copies, and whether the library is ready for the
    form for this matter: a copy of DISC-001 on the revision the filler fills that would give the matter
    attorney's block (``attorney``, their printed name; ``attorney_has_copy``). With no responsible attorney
    known, any current copy: the fill then holds as ``form_attorney_block_missing``, as designed, rather than
    asking the firm for a copy it already gave. One home for op_library and both doorways.

    ``forms_state`` says which of two different facts stands behind "not ready" (second review of #4611): the
    library holds no copy on the current form (``none_current``), or it holds current copies and none gives this
    attorney's block (``none_for_attorney``). Neither is said to the firm: the forms step reads ``forms_ready``
    alone (documents/forms_step.py)."""
    have = rows(folder)
    current = [r for r in have if r.get("form") == FORM and r.get("revision") == CURRENT]
    if not current:
        state = NONE_CURRENT
    elif not str(attorney or "").strip() or attorney_has_copy(folder, str(attorney)):
        state = READY
    else:
        state = NONE_FOR_ATTORNEY
    return {"forms": len(have), "forms_ready": state == READY, "forms_state": state}


#: What the library holds of the court's form for this matter (``counts``).
READY, NONE_CURRENT, NONE_FOR_ATTORNEY = "ready", "none_current", "none_for_attorney"


class MatterPdfs(Sequence[bytes]):
    """The matter's PDFs, read one at a time when the set count reads them, never all held at once."""

    def __init__(self, folder: Path | None) -> None:
        found = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf") if folder else []
        self.paths = found

    def __len__(self) -> int:
        return len(self.paths)

    def __getitem__(self, i: Any) -> Any:
        if isinstance(i, slice):
            return [p.read_bytes() for p in self.paths[i]]
        return self.paths[i].read_bytes()

    def __iter__(self) -> Iterator[bytes]:
        return (p.read_bytes() for p in self.paths)


def _checked(case: dict[str, Any], key: str) -> Any:
    from jobs.drafting.forms import caption  # pyright: ignore[reportMissingImports] - the jobs runner

    got = case.get(key)
    if not isinstance(got, dict) or not isinstance(got.get("value"), str):
        return None
    return caption.Checked(str(got["value"]), got.get("verified") is True)


def _verified(case: dict[str, Any], key: str) -> str | None:
    got = case.get(key)
    return str(got["value"]) if isinstance(got, dict) and got.get("verified") is True and got.get("value") else None


def _hold(n: Any, code: str, why: str) -> dict[str, Any]:
    return {"n": n, "hold": code, "why": why[:300]}


def stocked_of(folder: Path | None) -> list[Any]:
    """The laid-out copies as the forms package takes them (``jobs.drafting.forms.stocked.Stocked``)."""
    from jobs.drafting.forms.stocked import Stocked  # pyright: ignore[reportMissingImports] - the jobs runner

    out = []
    for r in rows(folder):
        if r.get("form") != FORM or folder is None:
            continue
        try:
            data = (folder / Path(str(r["file"])).name).read_bytes()
        except OSError:
            continue
        if hashlib.sha256(data).hexdigest() != r.get("sha256"):
            continue
        out.append(Stocked(data, str(r.get("revision") or ""), str(r.get("case_class") or ""),
                           r.get("answering_kind"), r.get("attorney")))  # fmt: skip
    return out


def serve(query: dict[str, Any], folders: dict[str, Path], out_dir: Path, attorney: str | None) -> dict[str, Any]:
    """The filled forms, one answer per line of the query, in its order (module doc)."""
    from jobs.drafting.forms import caption, catalog, checked, propound  # pyright: ignore[reportMissingImports]

    lines = [ln for ln in query.get("lines") or [] if isinstance(ln, dict)]
    if not lines or any(not str(ln.get("party") or "").strip() for ln in lines):
        return {"lines": [_hold(ln.get("n"), BAD_QUERY, "a form line names no party") for ln in lines]}
    case, cap = _obj(query.get("case")), _obj(query.get("caption"))
    clients = tuple(str(c) for c in query.get("clients") or [] if str(c).strip())
    inputs = caption.CaptionInputs(
        attorney=str(attorney or ""),
        county=_checked(case, "county"),
        case_number=_checked(case, "case_number"),
        clients=clients,
        plaintiff=_verified(case, "plaintiff_first") or "",
        first_defendant=str(cap.get("first_defendant") or ""),
        et_al=int(cap.get("names") or 0) > 1,
    )
    matter = propound.MatterInputs(
        case_class=_verified(case, "case_class"),
        caption=inputs,
        matter_files=MatterPdfs(folders.get("matter_files")),  # type: ignore[arg-type] - read lazily, in order
    )
    plan = [
        propound.PlanLine(str(ln["party"]), ln.get("answering_kind") if ln.get("answering_kind") in ("person", "company") else None)
        for ln in lines
    ]  # fmt: skip
    got = propound.fill_sets(plan, stocked_of(folders.get(FOLDER)), matter)
    cur = catalog.load()
    out_dir.mkdir(parents=True, exist_ok=True)
    answers = []
    for ln, one in zip(lines, got, strict=True):
        if not isinstance(one, propound.Filled):
            answers.append(_hold(ln.get("n"), one.code, one.why()))
            continue
        path = out_dir / f"line-{int(ln.get('n') or 0)}.pdf"
        path.write_bytes(one.pdf)
        numbers = [b for b in one.boxes if b in cur.numbers]
        definition = [b for b in one.boxes if b in cur.definition_boxes]
        answers.append({
            "n": ln.get("n"), "path": str(path), "sha256": hashlib.sha256(one.pdf).hexdigest(), "name": one.name,
            "set_number": one.set_number, "earlier": one.set_number - 1, "boxes": list(one.boxes),
            # What the form says, the attorney's date and signature aside: the filing record keeps it, so the
            # stock tool refuses our own set served back signed (library_setup/filed_records.py).
            FINGERPRINT: str(getattr(one, "fingerprint", "") or ""),
            "boxes_compact": "; ".join(x for x in (checked.compact(numbers, cur),
                                                    *(f"INCIDENT as defined in Sec. {d}" for d in definition)) if x),
        })  # fmt: skip
    return {"lines": answers}


def attorney_of(inputs: Path) -> str | None:
    """The job's responsible attorney by name, as its lay-out chose it (seat_job ``WHOSE``); None when not known."""
    try:
        whose = json.loads((inputs / "whose.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name = whose.get("name") if isinstance(whose, dict) else None
    return str(name) if name else None


__all__ = [
    "BAD_QUERY",
    "FINGERPRINT",
    "CURRENT",
    "FOLDER",
    "FORM",
    "INDEX",
    "TARGET",
    "MatterPdfs",
    "attorney_has_copy",
    "attorney_of",
    "counts",
    "rows",
    "serve",
    "stocked_of",
    "write_stocked",
]
