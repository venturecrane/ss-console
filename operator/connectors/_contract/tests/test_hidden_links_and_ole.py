"""Another matter's data riding in a part nobody displays, past the reset of records_contract.borrowed: a link out
of the package the document never shows, and a Word file inside an embedded OLE object (follow-up to #4869).
Every name, id and path here is invented."""

from __future__ import annotations

import random
import struct

from records_contract import borrowed, ole, word_parts
from test_borrowed import DOC_RELS, MAIN, OTHER, OWN, W, _docx, _edit, _parts

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
LINKED = f"file:///\\\\files\\matters\\{OTHER}\\exhibit.png"


def _codes(found):
    return [f["code"] for f in found]


def _rel(rid: str, kind: str, target: str) -> str:
    return f'<Relationship Id="{rid}" Type="{REL}/{kind}" Target="{target}" TargetMode="External"/>'


def _with_rels(data: bytes, extra: str, body: str = "") -> bytes:
    doc = _parts(data)["word/document.xml"].replace(b"</w:body>", body.encode() + b"</w:body>")
    rels = DOC_RELS.split('<Relationship Id="rId9')[0] + extra + "</Relationships>"
    return _edit(data, {"word/document.xml": doc, "word/_rels/document.xml.rels": rels.encode()})


# -- (1) a link out of the package is checked like any other hidden value ------------------------------------------


def test_an_unshown_external_link_naming_another_matter_is_stripped_and_a_shown_hyperlink_kept():
    shown = f"https://example.test/{OTHER}/shown"
    data = _with_rels(
        _docx(shows="Lee Sample", hidden=False),
        _rel("rId30", "hyperlink", f"https://example.test/{OTHER}/never-shown") + _rel("rId31", "hyperlink", shown),
        f'<w:p><w:hyperlink {f"xmlns:r={chr(34)}{REL}{chr(34)}"} r:id="rId31"><w:r><w:t>see</w:t></w:r></w:hyperlink></w:p>',
    )
    assert "an external link the document does not show (word/_rels/document.xml.rels)" in borrowed.left(data)
    rels = _parts(borrowed.reset(data))["word/_rels/document.xml.rels"]
    assert b"never-shown" not in rels and shown.encode() in rels
    assert borrowed.findings(data, OWN) == []  # the shown hyperlink is the document's: nothing refuses


def test_a_linked_picture_the_document_shows_from_another_matters_path_is_refused_to_smd():
    data = _with_rels(
        _docx(shows="Lee Sample", hidden=False),
        _rel("rId32", "image", LINKED),
        f'<w:p><w:r><w:t>pic</w:t></w:r><w:r><w:pict><v:imagedata xmlns:v="urn:v" r:link="rId32" xmlns:r="{REL}"/>'
        "</w:pict></w:r></w:p>",
    )
    found = borrowed.findings(data, OWN)
    assert _codes(found) == [borrowed.LEFT] and "naming a case-system id" in str(found[0]["what"])
    assert found[0]["fixable"] is False
    plain = _with_rels(_docx(shows="Lee Sample", hidden=False), _rel("rId32", "image", "file:///c:/pics/logo.png"),
                       f'<w:p><w:r><v:imagedata xmlns:v="urn:v" r:link="rId32" xmlns:r="{REL}"/></w:r></w:p>')  # fmt: skip
    assert borrowed.findings(plain, OWN) == []  # a linked picture naming no matter is the document's


def test_unseen_an_unreferenced_link_in_a_footers_relationships_goes_and_this_matters_own_keeps_it():
    """A part the change was not built from: a footer (found by content type) whose relationships carry an attached
    object's path no part names."""
    data = _docx(shows="Lee Sample", hidden=False)
    types = _parts(data)["[Content_Types].xml"].replace(
        b"</Types>", f'<Override PartName="/word/foot9.xml" ContentType="{MAIN}.footer+xml"/></Types>'.encode()
    )
    footer_rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + _rel("rId1", "oleObject", f"file:///d:/cases/{OTHER.upper()}/cover.xlsx")
        + "</Relationships>"
    )
    data = _edit(data, {
        "[Content_Types].xml": types, "word/foot9.xml": f'<w:ftr {W}><w:p><w:r><w:t>page</w:t></w:r></w:p></w:ftr>'.encode(),
        "word/_rels/foot9.xml.rels": footer_rels.encode(),
    })  # fmt: skip
    after = _parts(borrowed.reset(data))
    assert OTHER.upper().encode() not in after["word/_rels/foot9.xml.rels"]
    assert borrowed.left(borrowed.reset(data)) == [] and borrowed.findings(data, OWN) == []
    assert OTHER.upper().encode() in _parts(borrowed.reset(data, own=True))["word/_rels/foot9.xml.rels"]


def test_a_hyperlink_relationship_nothing_names_no_longer_keeps_its_hlinks_copy():
    hl = (
        '<HLinks><vt:vector size="2" baseType="variant"><vt:variant><vt:lpwstr>https://example.test/x</vt:lpwstr>'
        "</vt:variant><vt:variant><vt:i4>5</vt:i4></vt:variant></vt:vector></HLinks>"
    )
    data = _with_rels(_docx(shows="x", app_extra=hl), _rel("rId7", "hyperlink", "https://example.test/x"))
    assert b"example.test/x" not in _parts(borrowed.reset(data))["docProps/app.xml"]


# -- (2) a Word file inside an embedded OLE object -----------------------------------------------------------------

_END, _FREE = 0xFFFFFFFE, 0xFFFFFFFF


def _cfb(streams: list[tuple[str, bytes]], cutoff: int = 4096) -> bytes:
    """A version 3 compound file holding ``streams``, small ones in the mini stream, as Word's packager writes."""
    size, mini = 512, 64
    small = [(n, b) for n, b in streams if len(b) < cutoff]
    ministream, minifat, starts = b"", [], {}
    for n, b in small:
        k = -(-len(b) // mini)
        starts[n] = len(minifat) if b else _END
        minifat += [len(minifat) + i + 1 for i in range(k - 1)] + ([_END] if k else [])
        ministream += b.ljust(k * mini, b"\0")
    blobs: list[bytes] = []

    def lay(blob: bytes) -> list[bytes]:
        return [blob[i : i + size].ljust(size, b"\0") for i in range(0, len(blob), size)]

    entries = [("Root Entry", 5, ministream)] + [(n, 2, b) for n, b in streams]
    dir_blob_len = -(-len(entries) * 128 // size) * size
    minifat_blob = b"".join(struct.pack("<I", v) for v in minifat)
    chunks = [("dir", lay(b"\0" * dir_blob_len)), ("minifat", lay(minifat_blob)), ("Root Entry", lay(ministream))]
    chunks += [(n, lay(b)) for n, b in streams if len(b) >= cutoff]
    total = sum(len(c) for _n, c in chunks)
    n_fat = 1
    while n_fat * 128 < total + n_fat:
        n_fat += 1
    fat, at, place = [0xFFFFFFFD] * n_fat, n_fat, {}
    for name, sectors in chunks:
        place[name] = at if sectors else _END
        fat += [at + i + 1 for i in range(len(sectors) - 1)] + ([_END] if sectors else [])
        at += len(sectors)
        blobs += sectors
    fat += [_FREE] * (n_fat * 128 - len(fat))
    directory = b""
    for i, (name, kind, blob) in enumerate(entries):
        raw = name.encode("utf-16-le") + b"\0\0"
        start = place[name] if kind == 5 or len(blob) >= cutoff else starts[name]
        child = 1 if kind == 5 and len(entries) > 1 else _FREE
        right = i + 1 if kind == 2 and i + 1 < len(entries) else _FREE
        directory += (raw.ljust(64, b"\0") + struct.pack("<HBBIII", len(raw), kind, 1, _FREE, right, child)
                      + b"\0" * 36 + struct.pack("<IQ", start, len(blob)) + b"\0" * 0)[:128].ljust(128, b"\0")  # fmt: skip
    blobs[place["dir"] - n_fat : place["dir"] - n_fat + len(lay(directory))] = lay(directory.ljust(dir_blob_len, b"\0"))
    header = (ole.MAGIC + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 10
              + struct.pack("<IIIIIIII", n_fat, place["dir"], 0, cutoff, place["minifat"] if minifat else _END,
                            len(lay(minifat_blob)), _END, 0)
              + struct.pack("<109I", *(list(range(n_fat)) + [_FREE] * (109 - n_fat))))  # fmt: skip
    fat_blob = b"".join(struct.pack("<I", v) for v in fat)
    return header.ljust(512, b"\0") + fat_blob + b"".join(blobs)


def _native(package: bytes) -> bytes:
    """The packager's ``Ole10Native`` stream around a file: a size, a label, paths, then the file."""
    head = b"\x02\x00" + b"Draft.docx\0" + b"C:\\tmp\\Draft.docx\0" + b"\0\0\x03\0" + b"C:\\tmp\\Draft.docx\0"
    body = head + struct.pack("<I", len(package)) + package
    return struct.pack("<I", len(body)) + body


OLE_TYPE = "application/vnd.openxmlformats-officedocument.oleObject"


def _with_object(data: bytes, name: str, blob: bytes, typed: bool = True) -> bytes:
    types = _parts(data)["[Content_Types].xml"]
    if typed:
        types = types.replace(b"</Types>", f'<Default Extension="bin" ContentType="{OLE_TYPE}"/></Types>'.encode())
    return _edit(data, {"[Content_Types].xml": types, name: blob})


def test_the_reader_finds_a_word_file_in_a_package_stream_through_the_regular_sectors():
    inner = _docx(matter=OTHER) + b"\0" * 5000  # past the mini-stream cutoff; the trailing bytes ride after the zip
    found = ole.read(_cfb([("\x01CompObj", b"x" * 40), ("Package", inner)]))
    assert found is not None and [n for n, _p in found.packages] == ["Package"] and found.word97 == ()
    assert OTHER.encode() in b"".join(_parts(found.packages[0][1]).values())
    sheet = _edit(  # a workbook-shaped package: no Word document part
        b"PK\x05\x06" + b"\0" * 18, {"xl/workbook.xml": b"<workbook/>"}
    )
    assert ole.read(_cfb([("Package", sheet + b"\0" * 5000)])).packages == ()


def test_a_word_file_inside_an_embedded_object_carrying_another_matters_data_is_refused_and_a_clean_one_files():
    bad = _with_object(_docx(shows="Lee Sample", hidden=False), "word/embeddings/oleObject1.bin",
                       _cfb([("Package", _docx(matter=OTHER) + b"\0" * 5000)]))  # fmt: skip
    found = borrowed.findings(bad, OWN)
    assert _codes(found) == [borrowed.LEFT] and "word/embeddings/oleObject1.bin/Package: " in str(found[0]["what"])
    clean = _with_object(_docx(shows="Lee Sample", hidden=False), "word/embeddings/oleObject1.bin",
                         _cfb([("Package", _docx(hidden=False) + b"\0" * 5000)]))  # fmt: skip
    assert borrowed.findings(clean, OWN) == []


def test_unseen_a_small_word_file_wrapped_by_the_packager_at_a_path_no_type_names_is_found_by_its_bytes():
    """Not built from: the packager's Ole10Native stream, small enough for the mini stream, at ``word/media/obj7``
    with no content type naming it, found only because its bytes are a compound file."""
    package = _docx(matter=OTHER)
    assert len(_native(package)) < 4096
    data = _with_object(_docx(shows="Lee Sample", hidden=False), "word/media/obj7",
                        _cfb([("\x01Ole10Native", _native(package))]), typed=False)  # fmt: skip
    assert "word/media/obj7" in word_parts.read(_parts(data)).objects
    assert any(w.startswith("word/media/obj7/\x01Ole10Native: ") for w in borrowed.left(borrowed.reset(data)))


def test_a_word_97_file_in_an_object_of_a_borrowed_file_is_refused_and_this_matters_own_keeps_it():
    data = _with_object(_docx(shows="Lee Sample", hidden=False), "word/embeddings/oleObject2.bin",
                        _cfb([("WordDocument", b"\xec\xa5" + b"\0" * 600)]))  # fmt: skip
    assert "word/embeddings/oleObject2.bin: a Word 97 file inside, which cannot be reset" in borrowed.left(data)
    assert borrowed.left(data, own_file=True) == []


def test_an_object_that_cannot_be_read_safely_is_refused_and_nothing_crashes():
    good = _cfb([("Package", _docx(matter=OTHER) + b"\0" * 5000), ("\x01Ole10Native", _native(_docx()))])
    looped = bytearray(good)
    looped[512 : 512 + 8] = struct.pack("<II", 1, 0)  # sector 0 and 1 point at each other: a chain that loops
    for blob in (b"", b"not an object", good[:700], bytes(looped), ole.MAGIC + b"\xff" * 600):
        assert ole.read(blob) is None or isinstance(ole.read(blob), ole.Found)
    data = _with_object(_docx(shows="Lee Sample", hidden=False), "word/embeddings/oleObject3.bin", good[:700])
    assert borrowed.left(data) == ["word/embeddings/oleObject3.bin: an embedded object that could not be read"]
    assert _codes(borrowed.findings(data, OWN)) == [borrowed.LEFT]
    typed = _with_object(_docx(shows="Lee Sample", hidden=False), "word/embeddings/oleObject4.bin", b"no header")
    assert borrowed.left(typed) == ["word/embeddings/oleObject4.bin: an embedded object that could not be read"]
    rng = random.Random(7)
    for _ in range(300):  # any damage to a real object: an answer every time, never an exception
        damaged = bytearray(good)
        for _k in range(rng.randint(1, 12)):
            damaged[rng.randrange(len(damaged))] = rng.randrange(256)
        assert ole.read(bytes(damaged)) is None or isinstance(ole.read(bytes(damaged)), ole.Found)
