"""SMD re-cleans the files a library already holds (``establish_intake/library_reclean.py``, 2026-12-23): the
dry run counts and writes nothing; the write keeps every look part byte for byte, puts each cleaned file at its
new sha256 in its place in ONE ledger per batch, retires the old form, and reads each installed copy back; a second
run finds nothing to do. Every name and value is made up."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from records_contract import borrowed, shown_data

from establish_intake import library_accept as LA
from establish_intake import library_reclean as R
from shared import library_ledger as L
from spec_applier import library as lib
from tests.library_fixtures import FakeVault, sha
from tests.test_library_stock import SLUG, _ledger, _vault

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OD = "application/vnd.openxmlformats-officedocument"
WML = f"{OD}.wordprocessingml"
HIDDEN = "Quarrel Bend 5520"
AT = "2026-12-23T17:00:00Z"


def _ct(over: dict[str, str]) -> str:
    rows = "".join(f'<Override PartName="/{n}" ContentType="{t}"/>' for n, t in over.items())
    return (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{rows}</Types>'
    )


def _p(inner: str) -> str:
    return f"<w:p>{inner}</w:p>"


def paper(
    *,
    hidden: str = "all",
    header_field: bool = False,
    n: int = 0,
    foot: str = "<w:r><w:t>Page</w:t></w:r>",
    company: str = "",
    extra: dict[str, tuple[str, str]] | None = None,
) -> bytes:
    """A Word file with styles, numbering, theme, font table, header, footer and settings, and the hidden data
    ``hidden`` names: ``all``, ``variables``, ``tracked``, ``comments``, ``properties`` or ``none``."""
    head = _p(f"<w:r><w:t>Running head {n}</w:t></w:r>")
    if header_field:  # a header showing a property, which the reset locks
        head = _p(
            '<w:fldSimple w:instr=" DOCPROPERTY Company "><w:r><w:t>Tarn Hollow Partners</w:t></w:r></w:fldSimple>'
        )
    body = _p(f"<w:r><w:t>Opening words {n}.</w:t></w:r>")
    if hidden in ("all", "tracked"):
        body += _p(
            '<w:ins w:id="1" w:author="Ivo" w:date="2020-01-01T00:00:00Z"><w:r><w:t>kept insert</w:t></w:r></w:ins>'
            f'<w:del w:id="2" w:author="Ivo" w:date="2020-01-01T00:00:00Z"><w:r><w:delText>{HIDDEN}</w:delText>'
            "</w:r></w:del>"
        )
    if hidden in ("all", "comments"):
        body += _p(
            '<w:commentRangeStart w:id="0"/><w:r><w:t>noted</w:t></w:r><w:commentRangeEnd w:id="0"/>'
            '<w:r><w:commentReference w:id="0"/></w:r>'
        )
    settings = f'<w:settings xmlns:w="{W}"><w:zoom w:percent="100"/>'
    if hidden in ("all", "variables"):
        settings += f'<w:docVars><w:docVar w:name="Q7" w:val="{HIDDEN}"/></w:docVars>'
    settings += '<w:defaultTabStop w:val="720"/></w:settings>'
    over = {
        "word/document.xml": f"{WML}.document.main+xml",
        "word/styles.xml": f"{WML}.styles+xml",
        "word/numbering.xml": f"{WML}.numbering+xml",
        "word/settings.xml": f"{WML}.settings+xml",
        "word/fontTable.xml": f"{WML}.fontTable+xml",
        "word/theme/theme1.xml": f"{OD}.theme+xml",
        "word/header1.xml": f"{WML}.header+xml",
        "word/footer1.xml": f"{WML}.footer+xml",
        "docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml",
        "docProps/app.xml": f"{OD}.extended-properties+xml",
    }
    rels = [
        ("styles", "styles.xml"), ("numbering", "numbering.xml"), ("settings", "settings.xml"),
        ("fontTable", "fontTable.xml"), ("theme", "theme/theme1.xml"), ("header", "header1.xml"),
        ("footer", "footer1.xml"),
    ]  # fmt: skip
    creator = "Ivo Kesh" if hidden in ("all", "properties") else ""
    parts = {
        "word/styles.xml": f'<w:styles xmlns:w="{W}"><w:style w:styleId="Normal"><w:name w:val="Normal"/>'
        "</w:style></w:styles>",
        "word/numbering.xml": f'<w:numbering xmlns:w="{W}"><w:num w:numId="1"/></w:numbering>',
        "word/settings.xml": settings,
        "word/fontTable.xml": f'<w:fonts xmlns:w="{W}"><w:font w:name="Garamond"/></w:fonts>',
        "word/theme/theme1.xml": '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        ' name="Plain"/>',
        "word/header1.xml": f'<w:hdr xmlns:w="{W}">{head}</w:hdr>',
        "word/footer1.xml": f'<w:ftr xmlns:w="{W}">{_p(foot)}</w:ftr>',
        "word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>',
        "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:creator>{creator}</dc:creator></cp:coreProperties>",
        "docProps/app.xml": '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'extended-properties"><Application>Microsoft Office Word</Application><Pages>{n + 1}</Pages>'
        f"{f'<Company>{company}</Company>' if company else ''}</Properties>",
    }
    for name, (ct, text) in (extra or {}).items():
        over[name] = ct
        parts[name] = text
    if hidden in ("all", "comments"):
        over["word/comments.xml"] = f"{WML}.comments+xml"
        rels.append(("comments", "comments.xml"))
        parts["word/comments.xml"] = (
            f'<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Ivo">'
            f"{_p(f'<w:r><w:t>{HIDDEN}</w:t></w:r>')}</w:comment></w:comments>"
        )
    rel_rows = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{t}"'
        f' Target="{target}"/>'
        for i, (t, target) in enumerate(rels, 1)
    )
    pkg = {
        "[Content_Types].xml": _ct(over),
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        'officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        f'relationships">{rel_rows}</Relationships>',
        **parts,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for name, text in pkg.items():
            out.writestr(
                zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), text.encode(), zipfile.ZIP_DEFLATED
            )
    return buf.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _entry(n: int, data: bytes, contract: str = L.EXAMPLE) -> L.Entry:
    return L.Entry(
        kind="memo",
        attorney=None,
        file_id=f"file-{n:04d}",
        version="filed",
        sha256=sha(data),
        contract=contract,
        accepted_by="smd:from-firm-filing:x",
        accepted_at="2026-12-01T17:00:00Z",
    )


def _seat(tmp_path: Path, papers: list[tuple[L.Entry, bytes]]) -> tuple[FakeVault, LA.Vault]:
    fake = FakeVault({lib.copy_key(SLUG, e.sha256): d for e, d in papers})
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(
        L.Ledger(entries=tuple(e for e, _d in papers))
    )
    vault = _vault(tmp_path, fake)
    lib.apply_library(s3_client=fake, bucket=fake.bucket, slug=SLUG, spec_dir=vault.spec_dir)
    return fake, vault


@pytest.mark.parametrize("hidden", ["all", "variables", "tracked", "comments", "properties"])
def test_a_clean_keeps_every_look_part_byte_for_byte(hidden: str) -> None:
    """The look parts (found by content type) are the same bytes after the clean; the settings differ only by the
    document variables removed; the hidden data is gone and a tracked insertion's words kept."""
    before = paper(hidden=hidden)
    after = borrowed.reset(before, own=False)
    old, new = _parts(before), _parts(after)
    look, settings = R.look_parts(old)
    assert {"word/styles.xml", "word/numbering.xml", "word/header1.xml", "word/footer1.xml"} <= look
    assert {"word/theme/theme1.xml", "word/fontTable.xml"} <= look and settings == {
        "word/settings.xml"
    }
    assert all(old[n] == new[n] for n in look), [n for n in look if old[n] != new.get(n)]
    assert not R.look_changed(before, after)
    assert borrowed.left(after) == [] and HIDDEN.encode() not in b"".join(new.values())
    if hidden in ("all", "tracked"):
        assert b"kept insert" in new["word/document.xml"]


def test_a_header_field_the_clean_locks_keeps_its_words_and_counts_look_changed(
    tmp_path: Path,
) -> None:
    """A header showing a property keeps the words it shows (the reset locks the field), and the changed header
    is counted ``look_changed`` and never written unless asked."""
    data = paper(header_field=True)
    clean = _parts(borrowed.reset(data, own=False))["word/header1.xml"]
    assert b"Tarn Hollow Partners" in clean and clean != _parts(data)["word/header1.xml"]
    fake, vault = _seat(tmp_path, [(_entry(1, data), data)])
    dry = R.run(vault, by="Pat SMD", confirm=None, at=AT)
    assert (dry["would_clean"], dry["look_changed"], dry["unchanged"]) == (0, 1, 0), dry
    with_look = R.run(vault, by="Pat SMD", confirm=None, at=AT, with_look=True)
    assert (with_look["would_clean"], with_look["look_changed"]) == (1, 1), with_look
    puts = list(fake.puts)
    out = R.run(vault, by="Pat SMD", confirm=dry["digest"], at=AT)
    assert out["written"] == 0 and fake.puts == puts  # held, not written


def test_the_dry_run_writes_nothing_and_the_write_verifies_and_resumes(tmp_path: Path) -> None:
    clean = borrowed.reset(paper(hidden="none", n=9), own=False)
    datas = [paper(n=0), paper(hidden="variables", n=1), paper(hidden="tracked", n=2), clean]
    papers = [(_entry(i, d, L.STYLES if i == 0 else L.EXAMPLE), d) for i, d in enumerate(datas)]
    fake, vault = _seat(tmp_path, papers)
    gone = _entry(7, b"made-up file the vault does not hold")
    real = fake.objects[lib.ledger_key(SLUG)]
    fake.objects[lib.ledger_key(SLUG)] = L.dump_ledger(
        L.Ledger(entries=(*(e for e, _d in papers), gone))
    )
    puts = list(fake.puts)
    dry = R.run(vault, by="Pat SMD", confirm=None, at=AT, batch=2)
    assert dry["status"] == "dry_run" and fake.puts == puts
    assert (dry["would_clean"], dry["unchanged"], dry["look_changed"]) == (3, 1, 0)
    assert dry["failed"] == {"copy_missing": 1}
    assert R.run(vault, by="Pat SMD", confirm="0" * 16, at=AT)["status"] == "rejected"
    fake.objects[lib.ledger_key(SLUG)] = real
    dry = R.run(vault, by="Pat SMD", confirm=None, at=AT, batch=2)
    out = R.run(vault, by="Pat SMD", confirm=dry["digest"], at=AT, batch=2)
    assert out["status"] == "done" and out["written"] == 3 and out["checked"] == {"verified": 3}, (
        out
    )
    ledger = _ledger(fake)
    assert [e.file_id for e in ledger.entries] == [
        e.file_id for e, _d in papers
    ]  # each in its place
    assert ledger.entries[3] == papers[3][0]  # the clean one untouched
    for (old, data), new in zip(papers[:3], ledger.entries[:3], strict=True):
        assert new.sha256 != old.sha256 and new.sha256 == sha(borrowed.reset(data, own=False))
        assert (new.kind, new.contract, new.version) == (old.kind, old.contract, old.version)
    retired = [e for e in ledger.superseded if e.retired]
    assert sorted(e.sha256 for e in retired) == sorted(e.sha256 for e, _d in papers[:3])
    assert all(e.retired == {"by": "Pat SMD", "at": AT, "why": R.WHY} for e in retired)
    base = ledger.entry_for("memo", None)
    assert (
        base is not None and base.sha256 == ledger.entries[0].sha256
    )  # the base reads its new copy
    again = R.run(vault, by="Pat SMD", confirm=None, at=AT)
    assert (again["would_clean"], again["unchanged"]) == (0, 4)  # resumed: nothing left


def test_a_ledger_changed_since_the_plan_stops_the_write(tmp_path: Path) -> None:
    data = paper()
    fake, vault = _seat(tmp_path, [(_entry(1, data), data)])
    planned = R.plan(vault, with_look=False)[2]
    assert [p.status for p in planned] == ["would_clean"]
    other = L.dump_ledger(L.Ledger())
    fake.objects[lib.ledger_key(SLUG)] = other
    code, _got = R._write_batch(vault, planned, "Pat SMD", AT)  # noqa: SLF001 - the batch's own re-read
    assert code == "ledger_changed" and fake.objects[lib.ledger_key(SLUG)] == other


def test_the_answer_carries_counts_and_codes_only(tmp_path: Path) -> None:
    data = paper()
    _fake, vault = _seat(tmp_path, [(_entry(1, data), data)])
    dry = R.run(vault, by="Pat SMD", confirm=None, at=AT)
    out = R.run(vault, by="Pat SMD", confirm=dry["digest"], at=AT)
    text = repr(dry) + repr(out)
    assert HIDDEN not in text and "file-0001" not in text and "Ivo" not in text


FIRM = "Tarn Hollow Partners"
CLIENT = "Sorrel Fenwick"
CUSTOM_CT = f"{OD}.custom-properties+xml"
CUSTOM = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"'
    ' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="MatterClient">'
    f"<vt:lpwstr>{CLIENT}</vt:lpwstr></property></Properties>"
)


def _field(instr: str, shown: str) -> str:
    return f'<w:fldSimple w:instr=" {instr} "><w:r><w:t>{shown}</w:t></w:r></w:fldSimple>'


def _bound(shown: str) -> str:
    return (
        '<w:sdt><w:sdtPr><w:dataBinding w:xpath="/m:matter[1]/m:client[1]" w:storeItemID="{11111111-2222-3333-'
        f'4444-555555555555}}"/></w:sdtPr><w:sdtContent><w:r><w:t>{shown}</w:t></w:r></w:sdtContent></w:sdt>'
    )


def _dry(
    tmp_path: Path, data: bytes, contract: str = L.STYLES, with_look: bool = True
) -> tuple[dict, FakeVault]:
    fake, vault = _seat(tmp_path, [(_entry(1, data, contract), data)])
    return R.run(vault, by="Pat SMD", confirm=None, at=AT, with_look=with_look), fake


def test_a_base_whose_footer_field_shows_a_matter_property_is_never_cleaned_and_locked(
    tmp_path: Path,
) -> None:
    data = paper(hidden="none", foot=_field("DOCPROPERTY MatterClient", CLIENT), extra={
        "docProps/custom.xml": (CUSTOM_CT, CUSTOM)})  # fmt: skip
    assert shown_data.shows_removed(data)
    dry, fake = _dry(tmp_path, data)
    assert (dry["shows_removed_data"], dry["would_clean"], dry["base_shows_field_text"]) == (
        1,
        0,
        1,
    ), dry
    puts = list(fake.puts)
    vault = _vault(tmp_path, fake)
    out = R.run(vault, by="Pat SMD", confirm=dry["digest"], at=AT, with_look=True)
    assert out["written"] == 0 and fake.puts == puts and CLIENT not in repr(out)
    # the same paper as an example (a finished paper, never a base) is cleaned: an example excuses nothing
    assert _dry(tmp_path / "ex", data, L.EXAMPLE)[0]["would_clean"] == 1


def test_a_bound_control_or_a_case_id_in_a_header_is_matter_data_too() -> None:
    """Variations the rule was not built from: a content control bound to custom XML, and a field showing a
    case-system id whatever property it reads."""
    item = f'<m:matter xmlns:m="urn:invented:matter"><m:client>{CLIENT}</m:client></m:matter>'
    bound = paper(
        hidden="none", foot=_bound(CLIENT), extra={"customXml/item1.xml": ("application/xml", item)}
    )
    assert shown_data.shows_removed(bound)
    guid = paper(hidden="none", foot=_field("TITLE", "Ref 0a1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d"))
    assert shown_data.shows_removed(guid)


def test_a_base_showing_the_firms_company_is_cleaned_and_its_field_excused_in_a_draft(
    tmp_path: Path,
) -> None:
    """The firm's own name shown from a describing property is not matter data: the base is cleaned with the words
    kept (the reset locks the field), counted as showing field text and as a look change; a draft begun from the
    cleaned base that shows the same words in the same field files unrefused, by the base's visible result alone,
    while with no base the field is refused (#4869's rule)."""
    data = paper(hidden="none", foot=_field("DOCPROPERTY Company", FIRM), company=FIRM)
    assert not shown_data.shows_removed(data)
    dry, _fake = _dry(tmp_path, data)
    assert (dry["would_clean"], dry["look_changed"], dry["base_shows_field_text"]) == (1, 1, 1), dry
    clean = borrowed.reset(data, own=False)
    assert FIRM.encode() in _parts(clean)["word/footer1.xml"] and borrowed.left(clean) == []
    draft = paper(hidden="none", n=4, foot=_field("DOCPROPERTY Company", FIRM), company=FIRM)
    assert [f["code"] for f in borrowed.findings(draft, "m-1", bases=())] == [borrowed.FIELD]
    assert borrowed.findings(draft, "m-1", bases=(clean,)) == []
