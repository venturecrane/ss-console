#!/usr/bin/env python3
"""Counts-only replay of the borrowed-data filing check on delivered Word files (records_contract/borrowed.py).

``refused`` and ``classes`` are the earlier rule (7b00be0ff: a displayed field showing a hidden value, unless a
base's standard property held it), mirrored here; ``proposed_refused`` is the real ``borrowed.findings`` of this
branch (a displayed field showing removed data refused unless an accepted base's same field shows the same words;
one showing another matter's id always). For each ``.docx`` under ``--files`` it
runs the real ``borrowed.findings`` exactly as the shared check does
(records_contract/filing_check.py ``check``: the pack's ready scrub ``file_marks.scrub_ours`` first, then
``findings(made, matter, revises, bases, since)``), twice: with the firm's accepted bases under ``--bases`` and with
none. It prints, per file, an opaque index and counts only: refused or not, the class of each refusal, what the reset
removes (as codes), and the verdict of the real code. Then totals.

It prints nothing read from a document (no name, path, id, text or property value), writes nothing (no file, no
bytecode), uses no network and no model. ``--matter`` is the matter the files were filed on (one run per matter);
without it every file is read as another matter's (the strictest reading). ``--self-test`` runs it on invented files.

    python3 -B operator/bin/borrowed-replay.py --files DIR --bases DIR [--matter ID] [--since ISO]
    python3 -B operator/bin/borrowed-replay.py --rows ~/workrunner/*/
    python3 -B operator/bin/borrowed-replay.py --self-test

``--rows`` takes delivered workspace row homes (``~/workrunner/<row>/``) and reads each as the workspace code
writes it (:func:`_row_home`): its matter and staged Word files from ``staged/``, its bases from its ``library/``.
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


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def _firm_shown(bases: tuple[bytes, ...]) -> frozenset[str]:
    """The earlier rule's base evidence (borrowed.py at 7b00be0ff, ``_firm_shown``, deleted since): the words a base
    holds in a core or app property with no case-system id, which excused a displayed field showing them."""
    found = (borrowed._pairs(read[1]) for b in bases if (read := borrowed._parts(b)) is not None)
    return frozenset(_fold(v) for pairs in found for p, _k, v in pairs
                     if p in (borrowed.CORE, borrowed.APP) and not borrowed.CASE_ID.search(v))  # fmt: skip


def _field_classes(made: bytes, matter: str, bases: tuple[bytes, ...], revises: bool = False) -> list[str]:
    """The class of each displayed field the earlier rule (7b00be0ff) refused, mirrored here: a file not this
    matter's own whose field shows a value its hidden data holds, unless a base's standard property holds it."""
    read = borrowed._parts(made)
    if read is None or borrowed.own(made, matter, revises):
        return []
    parts = read[1]
    where: dict[str, set[str]] = {}
    for part, _key, value in borrowed._pairs(parts):
        where.setdefault(_fold(value), set()).add(part)
    firm, out = _firm_shown(bases), []
    for name in sorted(word_parts.read(parts).story):
        if xml := parts[name]:
            for f in [*word_elements.fields(name, xml), *word_elements.bound(name, xml)]:
                shows = _fold(f.shows)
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


def _verdict(made: bytes, matter: str, bases: tuple[bytes, ...], since: str, revises: bool) -> dict[str, object]:
    found = borrowed.findings(made, matter, revises, bases, since)  # the real code: the rule now on this branch
    fields = _field_classes(made, matter, bases, revises)  # the earlier rule, mirrored
    left = [f for f in found if f["code"] == borrowed.LEFT]
    return {
        "refused": bool(left) or bool(fields),
        "classes": dict(Counter(fields + ["cannot_reset"] * len(left))),
        "proposed_refused": bool(found),
    }


def replay(files: list[bytes], bases: tuple[bytes, ...], matter: str = UNSET, since: str = "",
           revises: list[bool] | None = None) -> list[dict]:  # fmt: skip
    """One counts-only row per file, in the order given."""
    rows = []
    for i, data in enumerate(files):
        try:
            made = file_marks.scrub_ours(data)
            rev = bool(revises[i]) if revises else False
            mine = borrowed.own(made, matter, rev)
            removes = Counter(_slug(x) for x in borrowed.left(made, own_file=mine, since=since))
            changes, comments = borrowed.removed(made, own=mine, since=since)
            rows.append({
                "file": i, "own": mine, "removes": dict(removes), "tracked_changes": changes, "comments": comments,
                "with_bases": _verdict(made, matter, bases, since, rev), "no_bases": _verdict(made, matter, (), since, rev),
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


def _row_home(home: Path) -> tuple[list[bytes], list[bool], tuple[bytes, ...], str] | str:
    """A delivered workspace row home's (Word files as staged, whether each is a new version, bases, matter), or why
    it cannot be read as a code (no_staged / no_matter / no_docx / unreadable). Read as the workspace code writes it:

    * ``staged/staged.json`` (handover_staged.py:161-182 ``stage``: ``matter_id``), under ``staged/`` (``OUT``, :46);
    * the held filings in ``staged/dry-manifest.json`` ``filings`` (handover_staged.py:157-159; ``FINISH``,
      dry_sitting.py:631), else ``staged/held.json`` (:47, :100), each kept as ``staged/filed/<kept>``
      (handover_staged.py:87-102 ``_hold``) with ``kind`` ``version`` for a new version of a matter file (:119-124);
    * the bases as the lead's check resolves them before filing (result_check.py:480 -> result_format.py:118-132
      ``filing_checks``: ``paper_slot.own(home, row).bases``). The row itself is a seat read (handover_from_worker.py:98)
      kept nowhere in the home, so ``row`` is ``{}``: paper_slot.py:117-140 then takes the slots the lead's own
      ``library`` calls laid in ``library/`` (``pulled``). The row's start (``claimed_at``) is not on disk either, so
      every tracked change and comment counts as the source's (the strictest reading)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from workrunner_adapters import paper_slot  # the one home of a row's slot and its bases

    out = home / "staged"
    if not (out / "staged.json").is_file():
        return "no_staged"
    try:
        staged = json.loads((out / "staged.json").read_text(encoding="utf-8"))
        if (out / "dry-manifest.json").is_file():
            filings = json.loads((out / "dry-manifest.json").read_text(encoding="utf-8")).get("filings") or []
        else:
            filings = list(json.loads((out / "held.json").read_text(encoding="utf-8")).values())
    except (OSError, ValueError, AttributeError):
        return "unreadable"
    matter = str(staged.get("matter_id") or "")
    if not matter:
        return "no_matter"
    word = [f for f in filings if isinstance(f, dict) and str(f.get("kept") or "").lower().endswith(".docx")]
    try:
        files = [(out / "filed" / str(f["kept"])).read_bytes() for f in word]
    except OSError:
        return "unreadable"
    if not files:
        return "no_docx"
    bases: list[bytes] = []
    for folder in paper_slot.own(home, {}).bases:
        try:
            bases += [p.read_bytes() for p in sorted(folder.iterdir()) if p.suffix.lower() == ".docx"]
        except OSError:
            continue
    return files, [f.get("kind") == "version" for f in word], tuple(bases), matter


def _rows(homes: list[Path]) -> tuple[list[dict], Counter[str]]:
    """Every staged Word file of the row homes, each row by its index; why each unread row was not read, counted."""
    rows: list[dict] = []
    why: Counter[str] = Counter()
    for n, home in enumerate(homes):
        try:
            got = _row_home(home)
        except Exception as e:  # noqa: BLE001 - one row the reader cannot walk is counted, never stops the replay
            got = f"unreadable_{type(e).__name__}"
        if isinstance(got, str):
            why[got] += 1
            print(json.dumps({"row": n, "unread": got}))
            continue
        files, revises, bases, matter = got
        rows += [{**r, "file": len(rows) + i, "row": n, "bases": len(bases)}
                 for i, r in enumerate(replay(files, bases, matter, "", revises))]  # fmt: skip
    return rows, why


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
        (False, {}, False, False, {}, False),
        (False, {}, False, True, {STANDARD: 1}, True),
        (True, {CUSTOM: 1}, True, True, {CUSTOM: 1}, True),
        (True, {VARIABLE: 1}, True, True, {VARIABLE: 1}, True),
        (True, {OTHER_ID: 1}, True, True, {OTHER_ID: 1}, True),
        (False, {}, False, False, {}, False),
    ]
    for row, (ref, cls, prop, ref0, cls0, prop0) in zip(rows, want, strict=True):
        got = (row["with_bases"]["refused"], row["with_bases"]["classes"], row["with_bases"]["proposed_refused"],
               row["no_bases"]["refused"], row["no_bases"]["classes"], row["no_bases"]["proposed_refused"])  # fmt: skip
        assert got == (ref, cls, prop, ref0, cls0, prop0), (row["file"], got)
    cleaned = replay([files[1]], (borrowed.reset(base),), A_ID)[0]  # a base the reset cleaned excuses as the raw one
    assert not cleaned["with_bases"]["proposed_refused"], cleaned
    assert "document_properties" in rows[0]["removes"] and rows[5]["removes"] == {}
    printed = json.dumps([rows, totals(rows)])
    for secret in ("Sample", A_ID, B_ID, "Ref"):
        assert secret not in printed, secret  # nothing read from a document is printed
    homes = _self_test_rows(base, files)
    assert homes == (3, {"no_staged": 1, "no_matter": 1, "no_docx": 1, "unreadable": 1}), homes
    print(json.dumps({"self_test": "passed", "files": len(rows), "row_files": homes[0]}))


def _self_test_rows(base: bytes, files: list[bytes]) -> tuple[int, dict[str, int]]:
    """Fake delivered row homes in the workspace's layout (:func:`_row_home`), in a folder removed after: one good
    row (three staged Word files, one a new version, and a PDF; the lead's library slot holding the base), and one row
    for each reason a row is not read. Returns (files read, why rows were not read)."""
    import contextlib
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def row(name: str, staged: dict | None, filings: list[dict], kept: dict[str, bytes]) -> Path:
            home = root / name
            for d in ("matter", "finish", "library/brief/examples", "library/brief/base", "staged/filed"):
                (home / d).mkdir(parents=True, exist_ok=True)
            for f in ("check.json", "checked.json", "delivered.json", "library/brief/examples/choice.json"):
                (home / f).write_text("{}", encoding="utf-8")
            (home / "library/brief/base/base.docx").write_bytes(base)
            if staged is not None:
                (home / "staged/staged.json").write_text(json.dumps(staged), encoding="utf-8")
            (home / "staged/dry-manifest.json").write_text(json.dumps({"filings": filings}), encoding="utf-8")
            for k, v in kept.items():
                (home / "staged/filed" / k).write_bytes(v)
            return home

        good = [{"kept": "staged-a-1.docx", "kind": "new"}, {"kept": "staged-b-2.docx", "kind": "new"},
                {"kept": "version-c-3.docx", "kind": "version"}, {"kept": "staged-d-4.pdf", "kind": "new"}]  # fmt: skip
        kept = {
            "staged-a-1.docx": files[1],
            "staged-b-2.docx": files[4],
            "version-c-3.docx": files[4],
            "staged-d-4.pdf": b"%PDF",
        }
        homes = [
            row("r1", {"matter_id": A_ID}, good, kept),
            row("r2", None, good, kept),
            row("r3", {"matter_id": ""}, good, kept),
            row("r4", {"matter_id": A_ID}, good[3:], kept),
            row("r5", {"matter_id": A_ID}, good[:1], {}),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            rows, why = _rows(homes)
    first, second, version = rows
    assert not first["with_bases"]["refused"] and first["no_bases"]["refused"] and first["bases"] == 1
    assert second["with_bases"]["classes"] == {OTHER_ID: 1} and version["own"]
    assert not version["with_bases"]["refused"]  # a new version of a matter file is its own: nothing refuses
    return len(rows), dict(why)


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
        rows, why = _rows(a.rows)
        print(json.dumps({"rows": len(a.rows), "rows_unreadable": dict(why)}, sort_keys=True))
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
