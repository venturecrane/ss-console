#!/usr/bin/env python3
"""Counts-only replay of the borrowed-data filing check on delivered Word files (records_contract/borrowed.py).

For each ``.docx`` under ``--files`` it runs the real ``borrowed.findings`` exactly as the shared check does
(records_contract/filing_check.py ``check``: the pack's ready scrub ``file_marks.scrub_ours`` first, then
``findings(made, matter, revises, bases, since)``), twice: with the firm's accepted bases under ``--bases`` and with
none. It prints, per file, an opaque index and counts only: refused or not, the class of each refusal, what the reset
removes (as codes), and the verdict under the proposed rule "refuse a displayed field only when its value names
another matter's id". Then totals.

It prints nothing read from a document (no name, path, id, text or property value), writes nothing (no file, no
bytecode), uses no network and no model. ``--matter`` is the matter the files were filed on (one run per matter);
without it every file is read as another matter's (the strictest reading). ``--self-test`` runs it on invented files.

    python3 -B operator/bin/borrowed-replay.py --files DIR --bases DIR [--matter ID] [--since ISO]
    python3 -B operator/bin/borrowed-replay.py --rows HOME [HOME ...]
    python3 -B operator/bin/borrowed-replay.py --self-test

``--rows`` takes workspace row homes (``<home>/work/<slug>/handover-<id>``, as rehearse_lead lays them) and reads
each as the lead's check does: its matter and start from ``row.json`` (``matter_id``, ``claimed_at``), its Word
files from ``staged/staged.json`` else ``result.json`` (``files[].path``, check_dry ``RESULTS``), and its bases from
``paper_slot.own(home, row).bases`` (result_format ``filing_checks``).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402 - after the bytecode switch, so the replay writes no file
import io  # noqa: E402 - after the bytecode switch, so the replay writes no file
import json  # noqa: E402 - after the bytecode switch, so the replay writes no file
import zipfile  # noqa: E402 - after the bytecode switch, so the replay writes no file
from collections import Counter  # noqa: E402 - after the bytecode switch, so the replay writes no file
from pathlib import Path  # noqa: E402 - after the bytecode switch, so the replay writes no file

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "connectors" / "_contract"))

from records_contract import borrowed, file_marks, word_elements, word_parts  # noqa: E402 - path set just above

UNSET = "00000000-0000-4000-8000-000000000000"  # no matter given: no file is this matter's own by its data
STANDARD, CUSTOM, VARIABLE, OTHER_ID, OTHER = (
    "displayed_standard_property_no_base", "displayed_custom_property", "displayed_document_variable",
    "displayed_value_with_another_matters_id", "other",
)  # fmt: skip


def _slug(label: str) -> str:
    """A ``left`` label as a code: an embedded part's name is dropped, never printed."""
    inner = label.rsplit(": ", 1)[-1] if ": " in label else label
    code = "".join(c if c.isalnum() else "_" for c in inner.lower()).strip("_")
    return ("embedded_" if ": " in label else "") + code


def _field_classes(made: bytes, matter: str, bases: tuple[bytes, ...]) -> list[str]:
    """The class of each displayed field ``findings`` refuses, read by the same rule it uses (borrowed.py)."""
    read = borrowed._parts(made)
    if read is None or borrowed.own(made, matter):
        return []
    parts = read[1]
    where: dict[str, set[str]] = {}
    for part, _key, value in borrowed._pairs(parts):
        where.setdefault(borrowed._fold(value), set()).add(part)
    firm, out = borrowed._firm_shown(bases), []
    for name in sorted(word_parts.read(parts).story):
        if xml := parts[name]:
            for f in [*word_elements.fields(name, xml), *word_elements.bound(name, xml)]:
                shows = borrowed._fold(f.shows)
                if not shows or shows not in where or shows in firm:
                    continue
                ids = {i.lower() for i in borrowed.CASE_ID.findall(f.shows)} - {matter.lower()}
                held = where[shows]
                if ids:
                    out.append(OTHER_ID)
                elif held & {borrowed.CORE, borrowed.APP}:
                    out.append(STANDARD)
                elif held & {borrowed.CUSTOM, borrowed.CUSTOM_XML}:
                    out.append(CUSTOM)
                elif held & set(word_parts.read(parts).settings):
                    out.append(VARIABLE)
                else:
                    out.append(OTHER)
    return out


def _verdict(made: bytes, matter: str, bases: tuple[bytes, ...], since: str) -> dict[str, object]:
    found = borrowed.findings(made, matter, False, bases, since)
    fields = _field_classes(made, matter, bases)
    left = [f for f in found if f["code"] == borrowed.LEFT]
    return {
        "refused": bool(found),
        "classes": dict(Counter(fields + ["cannot_reset"] * len(left))),
        "proposed_refused": bool(left) or OTHER_ID in fields,
    }


def replay(files: list[bytes], bases: tuple[bytes, ...], matter: str = UNSET, since: str = "") -> list[dict]:
    """One counts-only row per file, in the order given."""
    rows = []
    for i, data in enumerate(files):
        try:
            made = file_marks.scrub_ours(data)
            mine = borrowed.own(made, matter)
            removes = Counter(_slug(x) for x in borrowed.left(made, own_file=mine, since=since))
            changes, comments = borrowed.removed(made, own=mine, since=since)
            rows.append({
                "file": i, "own": mine, "removes": dict(removes), "tracked_changes": changes, "comments": comments,
                "with_bases": _verdict(made, matter, bases, since), "no_bases": _verdict(made, matter, (), since),
            })  # fmt: skip
        except Exception as e:  # noqa: BLE001 - one unreadable file is counted, never stops the replay
            rows.append({"file": i, "error": type(e).__name__})
    return rows


def totals(rows: list[dict]) -> dict[str, object]:
    out: dict[str, object] = {"files": len(rows), "errors": sum("error" in r for r in rows)}
    for run in ("with_bases", "no_bases"):
        got = [r[run] for r in rows if run in r]
        classes: Counter[str] = Counter()
        for g in got:
            classes.update(g["classes"])
        out[run] = {"refused": sum(g["refused"] for g in got), "proposed_refused": sum(g["proposed_refused"] for g in got),
                    "classes": dict(classes)}  # fmt: skip
    removes: Counter[str] = Counter()
    for r in rows:
        removes.update(r.get("removes", {}))
    out["removes"] = dict(removes)
    return out


def _row_home(home: Path) -> tuple[list[bytes], tuple[bytes, ...], str, str] | None:
    """A row home's (Word files, bases, matter, start) as the lead's check reads them (module doc); None: unreadable."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from workrunner_adapters import paper_slot  # the one home of a row's slot and its bases

    try:
        row = json.loads((home / "row.json").read_text(encoding="utf-8"))
        given = next(home / r for r in ("staged/staged.json", "result.json") if (home / r).is_file())
        result = json.loads(given.read_text(encoding="utf-8"))
    except (OSError, ValueError, StopIteration):
        return None
    paths = [Path(str(f.get("path") or "")) for f in result.get("files") or [] if isinstance(f, dict)]
    files = [p.read_bytes() for p in paths if p.suffix.lower() == ".docx" and p.is_file()]
    bases: list[bytes] = []
    for folder in paper_slot.own(home, row).bases:
        try:
            bases += [p.read_bytes() for p in sorted(folder.iterdir()) if p.suffix.lower() == ".docx"]
        except OSError:
            continue
    return files, tuple(bases), str(row.get("matter_id") or UNSET), str(row.get("claimed_at") or "")


def _read(folder: Path) -> list[bytes]:
    return [p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() == ".docx"]


# -- the self-test, on invented files ------------------------------------------------------------------------------

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml"
A_ID, B_ID = "11111111-2222-4333-8444-555555555555", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def _field(prop: str, shows: str) -> str:
    return (f'<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> DOCPROPERTY {prop} </w:instrText></w:r>'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>{shows}</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>')  # fmt: skip


def _invented(footer: str = "", company: str = "Sample Firm", custom: str = "", var: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   f'<Override PartName="/word/document.xml" ContentType="{MAIN}.document.main+xml"/>'
                   f'<Override PartName="/word/footer1.xml" ContentType="{MAIN}.footer+xml"/>'
                   f'<Override PartName="/word/settings.xml" ContentType="{MAIN}.settings+xml"/></Types>')  # fmt: skip
        z.writestr(
            "word/document.xml", f"<w:document {W}><w:body><w:p><w:r><w:t>Body</w:t></w:r></w:p></w:body></w:document>"
        )
        z.writestr("word/footer1.xml", f"<w:ftr {W}><w:p>{footer}</w:p></w:ftr>")
        z.writestr("word/settings.xml", f'<w:settings {W}><w:docVars><w:docVar w:name="V" w:val="{var}"/></w:docVars></w:settings>'
                   if var else f"<w:settings {W}/>")  # fmt: skip
        z.writestr("docProps/core.xml", '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
                   'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Sample Author'
                   "</dc:creator></cp:coreProperties>")  # fmt: skip
        z.writestr("docProps/app.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
                   f'extended-properties"><Company>{company}</Company></Properties>')  # fmt: skip
        if custom:
            z.writestr("docProps/custom.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
                       f'custom-properties"><property name="P"><lpwstr>{custom}</lpwstr></property></Properties>')  # fmt: skip
    return buf.getvalue()


def self_test() -> None:
    base = _invented(_field("Company", "Sample Firm"))
    files = [
        _invented(),  # 0: hidden data only: reset, filed
        _invented(_field("Company", "Sample Firm")),  # 1: the firm's footer: filed with the base, refused without
        _invented(_field("P", "Sample Client"), custom="Sample Client"),  # 2: a custom property shown
        _invented(_field("V", "Sample Value"), var="Sample Value"),  # 3: a document variable shown
        _invented(_field("P", f"Ref {B_ID}"), custom=f"Ref {B_ID}"),  # 4: another matter's id shown
        b"not a Word file",  # 5: not a package: nothing to check
    ]
    rows = replay(files, (base,), A_ID)
    want = [
        (False, {}, False, False, {}),
        (False, {}, False, True, {STANDARD: 1}),
        (True, {CUSTOM: 1}, False, True, {CUSTOM: 1}),
        (True, {VARIABLE: 1}, False, True, {VARIABLE: 1}),
        (True, {OTHER_ID: 1}, True, True, {OTHER_ID: 1}),
        (False, {}, False, False, {}),
    ]
    for row, (ref, cls, prop, ref0, cls0) in zip(rows, want, strict=True):
        got = (row["with_bases"]["refused"], row["with_bases"]["classes"], row["with_bases"]["proposed_refused"],
               row["no_bases"]["refused"], row["no_bases"]["classes"])  # fmt: skip
        assert got == (ref, cls, prop, ref0, cls0), (row["file"], got)
    assert "document_properties" in rows[0]["removes"] and rows[5]["removes"] == {}
    printed = json.dumps([rows, totals(rows)])
    for secret in ("Sample", A_ID, B_ID, "Ref"):
        assert secret not in printed, secret  # nothing read from a document is printed
    print(json.dumps({"self_test": "passed", "files": len(rows)}))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--files", type=Path)
    ap.add_argument("--bases", type=Path)
    ap.add_argument("--matter", default=UNSET)
    ap.add_argument("--since", default="")
    ap.add_argument("--rows", type=Path, nargs="+")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    if a.rows:
        rows, unread = [], 0
        for home in a.rows:
            got = _row_home(home)
            if got is None:
                unread += 1
                continue
            for r in replay(got[0], got[1], got[2], got[3]):
                rows.append({**r, "file": len(rows), "row": a.rows.index(home), "bases": len(got[1])})
        print(json.dumps({"rows": len(a.rows), "rows_unreadable": unread}))
    elif a.files is None:
        ap.error("--files or --rows is required")
    else:
        rows = replay(_read(a.files), tuple(_read(a.bases)) if a.bases else (), a.matter, a.since)
    for r in rows:
        print(json.dumps(r, sort_keys=True))
    print(json.dumps({"totals": totals(rows)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
