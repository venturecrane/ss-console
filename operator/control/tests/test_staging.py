"""Another matter's hidden values, on invented papers."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

from control import staging
from control.items.reasoning_inputs import paras
from control.tests.test_items_code_result import Desk
from control.tests.test_items_code_result import desk as desk
from control.tests.test_supervisor import NS

TIED = (
    '<w:p><w:sdt><w:sdtPr><w:dataBinding w:xpath="/a/ref" w:storeItemID="{1}"/></w:sdtPr>'
    "<w:sdtContent><w:r><w:t>The boat is grey.</w:t></w:r></w:sdtContent></w:sdt></w:p>"
)


def paper(ref: str, yard: str = "North Yard", title: str = "", variable: str = "", number: int = 0) -> bytes:
    """A Word file with a hidden value in each place one can lie."""
    out = BytesIO()
    vt = 'xmlns:vt="urn:vt"'
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{TIED}</w:body></w:document>")
        z.writestr("docProps/core.xml", f'<cp:p xmlns:cp="c" xmlns:dc="d"><dc:title>{title or ref}</dc:title><cp:revision>4</cp:revision></cp:p>')  # fmt: skip
        z.writestr("docProps/app.xml", f"<P><Company>{yard}</Company><Pages>4</Pages></P>")
        z.writestr("docProps/custom.xml", f'<P {vt}><property pid="2" name="Ref"><vt:lpwstr>{ref}</vt:lpwstr></property>'
                   f'<property pid="3" name="No"><vt:i4>{number or 7}</vt:i4></property></P>')  # fmt: skip
        z.writestr("word/settings.xml", f'<w:settings {NS}><w:docVars><w:docVar w:name="R" w:val="{variable or ref}"/></w:docVars></w:settings>')  # fmt: skip
        z.writestr("customXml/item1.xml", f'<a kind="{yard}" id="{ref}"><ref>{ref}</ref></a>')
    return out.getvalue()


ONE, TWO = paper("Sloop &amp; Co 12", number=12), paper("Ketch 34", number=34)


def lay(desk: Desk, mine: bytes, shelf: tuple[bytes, ...] = (ONE, TWO), **entry: str) -> Path:
    paths = [desk.lay(f"library/letters/examples/{n}.docx", x) for n, x in enumerate(shelf)]
    said = [str(p.relative_to(desk.home)) for p in paths]
    path = desk.file("Boat letter.docx", mine, {"examples": said, "starting": said[0]}, **entry)
    desk.ctx()
    return path


def values(path: Path) -> set[str]:
    return {value for _, value in staging.hidden(path.read_bytes())}


def test_the_examples_matter_goes_and_the_firms_own_stays(desk: Desk) -> None:
    path = lay(desk, ONE)
    assert staging.stage(desk.home) == ["Boat letter.docx"]
    assert values(path) == {"North Yard"}
    with zipfile.ZipFile(path) as z:
        assert b"dataBinding" not in z.read("word/document.xml")
        assert b"<Pages>4</Pages>" in z.read("docProps/app.xml")
        assert b"<cp:revision>4</cp:revision>" in z.read("docProps/core.xml")
    assert [p.text for p in paras("a.docx", path.read_bytes())] == ["The boat is grey."]


def test_a_second_pass_changes_nothing(desk: Desk) -> None:
    path = lay(desk, ONE)
    staging.stage(desk.home)
    once = path.read_bytes()
    assert staging.stage(desk.home) == []
    assert path.read_bytes() == once


def test_a_value_not_from_the_example_is_left_for_the_row_that_looks(desk: Desk) -> None:
    path = lay(desk, paper("Sloop &amp; Co 12", title="Boat letter", variable="python-docx", number=5))
    staging.stage(desk.home)
    assert values(path) == {"North Yard", "Boat letter", "python-docx", "5"}


def test_with_one_example_nothing_shows_a_value_is_the_firms(desk: Desk) -> None:
    path = lay(desk, ONE, (ONE,))
    staging.stage(desk.home)
    assert values(path) == set()


def test_papers_it_does_not_touch(desk: Desk) -> None:
    path = lay(desk, ONE, revises="f1")
    assert staging.stage(desk.home) == []
    desk.result["files"].clear()
    lay(desk, b"not a zip")
    assert staging.stage(desk.home) == []
    assert path.read_bytes() == b"not a zip"


def test_a_result_that_is_not_in_form_is_left_to_the_checklist(desk: Desk) -> None:
    lay(desk, ONE)
    desk.lay("result.json", "{")
    assert staging.stage(desk.home) == []
