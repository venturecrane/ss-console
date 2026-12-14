"""SMD stocks one of a firm's own served form-interrogatory sets (the court's
DISC-001, a fillable PDF) for its document library (2026-12-13): the jobs half
of the root writer ``establish_intake/library_form.py``.

Run in the client's ops workspace by SMD, with a set the firm served
(downloaded from the matter's file)::

    python -m jobs.library_setup.form_stock --form SERVED.pdf --attorney-name NAME \\
        --case-class motor_vehicle|other --answering-kind person|company|unknown \\
        --filed-records WORKRUNNER_HOME [--filed-records ...] --source-folder "MATTER FOLDER" --check-only

then, once the copy is filed, unchanged, into the firm's Document Library
folder (a separate act on the firm's system; this tool never writes there)::

    python -m jobs.library_setup.form_stock --form SERVED.pdf --attorney-name NAME \\
        --case-class ... --answering-kind ... [--attorney KEY] \\
        --file-id LIBRARY_FILE_ID --version V --source-file-id MATTER_FILE_ID --out DIR

It REFUSES, and writes nothing, a copy that: the Operator filed (its sha256 is
in the filing records given with ``--filed-records``, ``filed_records.py``; a
set the Operator fills carries no mark of ours, so this, not the file, is how
one is known; records that cannot be read refuse); sits in a folder the
Operator delivers into or is named as a draft (``served_papers.ours_written``);
prints no catalogued revision on
its form pages; carries a mark of ours in its properties (our sets must never
become the firm's pattern; a set the Operator fills now carries no mark, so the
matter file it came from must be the firm's own: SMD names it); is not a fillable firm copy of the printed form
(``firm_blank.derive``); whose field read and page-image read of its boxes
disagree, or whose pages do not all register; or whose printed attorney is not
the attorney named. The case kind and the answering party's kind come from the
command line (SMD reads them from the matter), never guessed.

It writes ``DIR/court-form.pdf`` (the copy's exact bytes, the file in the
Document Library) and ``DIR/court-form.json`` with exactly the keys the root
writer takes, and prints one JSON object of codes and counts, never a word of
the form.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from ..drafting.forms import caption, disc001, firm_blank, form_fill, propound
from . import filed_records
from ..drafting.forms.catalog import fillable
from ..drafting.forms.form_gate import read_fields
from ..drafting.forms.stocked import ANSWERING_KINDS, CASE_CLASSES, LEDGER_REVISION, catalogue_of

COPY = "court-form.pdf"
SIDECAR = "court-form.json"
FORM = "DISC-001"
SIDECAR_KEYS = (
    "form", "revision", "attorney", "case_class", "answering_kind", "file_id", "version", "source_file_id", "sha256",
)  # fmt: skip


def _refused(code: str, **counts: Any) -> dict[str, Any]:
    return {"status": "refused", "code": code, **counts}


def _attorney_on_free_lines(copy: bytes, name: str) -> bool:
    """A read-only revision prints the attorney block as free lines: the name is
    on one of page 1's text fields."""
    want = " ".join(name.replace(".", " ").replace(",", " ").split()).casefold()
    with form_fill.open_pdf(copy) as doc:
        for w in doc[0].widgets():
            if w.field_type_string == "Text":
                got = " ".join(str(w.field_value or "").replace(".", " ").replace(",", " ").split()).casefold()
                if want and want in got:
                    return True
    return False


def check(copy: bytes, attorney_name: str) -> dict[str, Any]:
    """Every check on a served copy; ``{"status": "ok", ...}`` or a refusal."""
    rev = firm_blank.revision(copy)
    ledger_rev = LEDGER_REVISION.get(rev or "")
    cat = catalogue_of(ledger_rev or "")
    if cat is None or ledger_rev is None:
        return _refused("form_revision_unknown")
    if propound.marked_as_ours(copy):
        return _refused("operator_authored")
    try:
        derived = firm_blank.derive(copy, cat, check=fillable(cat))
    except firm_blank.FirmBlankError:
        return _refused("form_not_fillable")
    fields = read_fields(copy, derived.layout)
    seen = disc001.read_pixels(cat, copy, baseline=derived.blank)
    if seen.unreadable:
        return _refused("form_pages_unread", pages=len(seen.unreadable))
    if fields.on != seen.on:
        return _refused("form_reads_disagree", boxes=len(fields.on ^ seen.on))
    if not fields.on:
        return _refused("form_no_box_checked")
    if fillable(cat):
        same = caption.same_attorney(fields.values.get("attorney_name", ""), attorney_name)
    else:
        same = _attorney_on_free_lines(copy, attorney_name)
    if not same:
        return _refused("form_attorney_mismatch")
    return {"status": "ok", "revision": ledger_rev, "boxes": len(fields.on)}


def sidecar(args: argparse.Namespace, copy: bytes, revision: str) -> dict[str, Any]:
    return {
        "form": FORM,
        "revision": revision,
        "attorney": args.attorney,
        "case_class": args.case_class,
        "answering_kind": None if args.answering_kind == "unknown" else args.answering_kind,
        "file_id": args.file_id,
        "version": args.version,
        "source_file_id": args.source_file_id,
        "sha256": hashlib.sha256(copy).hexdigest(),
    }


def write(out: Path, copy: bytes, side: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / COPY).write_bytes(copy)
    (out / SIDECAR).write_text(json.dumps(side, indent=2, sort_keys=True) + "\n", encoding="utf-8")


NEXT = (
    "file the served copy, unchanged, into the firm's Document Library folder; then run this again with "
    "--file-id and --version of that library file, --source-file-id of the matter file, and --out DIR; "
    "then, as root: python -m establish_intake.library_form --dir DIR --check-only, and without --check-only"
)


def fingerprint_of(copy: bytes) -> str | None:
    """The copy's ``propound.fill_fingerprint`` through its own derived layout,
    or None when it cannot be read (the form checks then refuse it)."""
    cat = catalogue_of(LEDGER_REVISION.get(firm_blank.revision(copy) or "") or "")
    if cat is None:
        return None
    try:
        return propound.fill_fingerprint(copy, firm_blank.derive(copy, cat, check=False).layout)
    except firm_blank.FirmBlankError:
        return None


def provenance(copy: bytes, records: list[Path], source_name: str, source_folder: str) -> dict[str, Any] | None:
    """A refusal when the copy is one the Operator filed (its sha256 in the filing
    records, or its fill fingerprint: the same form served after the attorney
    dated and signed it) or sits where the Operator writes (``served_papers.ours_written``);
    None when neither. Records that cannot be read refuse: never assumed the firm's."""
    from ..drafting.served_papers import ours_written

    try:
        filed = filed_records.read(records)
    except filed_records.RecordsUnreadable:
        return _refused("filing_records_unreadable")
    if hashlib.sha256(copy).hexdigest() in filed.sha256s:
        return _refused("operator_filed")
    if filed.fingerprints and fingerprint_of(copy) in filed.fingerprints:
        return _refused("operator_filed_signed")
    if ours_written(source_name, source_folder):
        return _refused("operator_folder")
    return None


def run(args: argparse.Namespace) -> dict[str, Any]:
    copy = Path(args.form).read_bytes()
    refused = provenance(
        copy, [Path(r) for r in args.filed_records], args.source_name or Path(args.form).name, args.source_folder
    )
    if refused is not None:
        return refused
    answer = check(copy, args.attorney_name)
    if answer["status"] != "ok":
        return answer
    if args.check_only:
        return {**answer, "next": NEXT}
    missing = [f for f in ("file_id", "version", "source_file_id", "out") if not getattr(args, f)]
    if missing:
        return _refused("arguments_missing", missing=missing)
    if args.file_id.strip() == args.source_file_id.strip():
        return _refused("library_file_is_matter_file")
    write(Path(args.out), copy, sidecar(args, copy, answer["revision"]))
    return {**answer, "status": "written", "next": "as root: python -m establish_intake.library_form --dir DIR"}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m jobs.library_setup.form_stock", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("--form", required=True, help="the firm's served DISC-001 (a fillable PDF)")
    p.add_argument("--attorney-name", required=True, help="the attorney printed on it, as the firm prints the name")
    p.add_argument("--attorney", default=None, help="the ledger's attorney key, if the library keys by attorney")
    p.add_argument("--case-class", required=True, choices=CASE_CLASSES)
    p.add_argument("--answering-kind", required=True, choices=(*ANSWERING_KINDS, "unknown"))
    p.add_argument(
        "--filed-records",
        action="append",
        required=True,
        help="a filing record, or a folder of them (the work runner's job homes, seat job folders, an export of "
        "the broker's delivered jobs); repeat for each; every one must read",
    )
    p.add_argument("--source-folder", required=True, help="the matter folder the served copy is filed in")
    p.add_argument("--source-name", default=None, help="the matter file's name (default: the --form file's name)")
    p.add_argument("--check-only", action="store_true", help="run every check; write nothing")
    p.add_argument("--file-id", default=None, help="the copy's file id IN the Document Library folder")
    p.add_argument("--version", default=None, help="that library file's version")
    p.add_argument("--source-file-id", default=None, help="the matter file it was copied from (provenance)")
    p.add_argument("--out", default=None, help="the directory the root writer reads")
    return p


def main(argv: list[str] | None = None) -> int:
    out = run(parser().parse_args(argv))
    print(json.dumps(out, sort_keys=True))
    return 0 if out["status"] in ("ok", "written") else 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["COPY", "SIDECAR", "SIDECAR_KEYS", "check", "main", "run", "sidecar", "write"]
