"""What the files and the reply say: quotes, sums, other people, ours, numbers and walled papers. All invented."""

from __future__ import annotations

from dataclasses import replace

import pytest

from control import checklist_run as cr
from control import code_items
from control.items import code_tables
from control.tests.test_items_code_result import ROW, Desk
from control.tests.test_items_code_result import desk as desk
from control.tests.test_supervisor import docx


def page(desk: Desk, file_id: str, name: str, n: int, text: str) -> None:
    desk.lay(f"pages/{file_id}/{n}.txt", f"=== {name} | page {n} ===\n{text}\n")


def table(*rows: tuple[str, ...]) -> str:
    def line(cells: tuple[str, ...]) -> str:
        return "".join(f"<w:tc><w:p><w:r><w:t>{x}</w:t></w:r></w:p></w:tc>" for x in cells)

    return f"<w:tbl>{''.join(f'<w:tr>{line(r)}</w:tr>' for r in rows)}</w:tbl>"


# -- quotes ----------------------------------------------------------------------------------------------------


def test_a_quote_is_on_the_page_it_names(desk: Desk) -> None:
    page(desk, "f1", "Boat log.pdf", 2, "Painted\nred in May.")
    good = {"text": "It was red.", "file": "Boat log.pdf", "page": 2, "quote": "painted red"}
    desk.result["claims"] = [good, good | {"file": "f1"}]
    assert desk.ok(code_items.quotes)
    for bad in ({"quote": "painted blue"}, {"page": 3}, {"file": "Else.pdf"}, {"quote": ""}, {"page": "2"}):
        desk.result["claims"] = [good, good | bad]
        assert len(desk.wrong(code_items.quotes)) == 1, bad


def test_a_bill_and_a_page_of_the_law_are_looked_up_too(desk: Desk) -> None:
    desk.result["bills"] = [{"amount": "$5.00", "file": "Bill.pdf", "page": 1, "quote": "$5.00"}]
    desk.result["claims"] = [{"text": "So it is.", "url": "https://example.com/law", "quote": "it is so"}]
    assert len(desk.wrong(code_items.quotes)) == 2


# -- sums ------------------------------------------------------------------------------------------------------

BILLS = [{"amount": "$1,200.00", "quote": "Due $1,200.00"}, {"amount": "300.50", "quote": "300.50"}]


def test_a_sum_is_its_bills(desk: Desk) -> None:
    desk.result |= {"bills": BILLS, "sums": [{"amount": "$1,500.50", "add": [0, 1], "less": []}]}
    assert desk.ok(code_items.totals)
    for bad in ({"amount": "$1,500.00"}, {"add": [0, 0, 1]}, {"add": [0, 7]}, {"less": [1]}, {"add": []}):
        desk.result["sums"] = [{"amount": "$1,500.50", "add": [0, 1], "less": [], **bad}]
        assert len(desk.wrong(code_items.totals)) == 1, bad


def test_a_bill_says_its_amount(desk: Desk) -> None:
    desk.result["bills"] = [{"amount": "$12.00", "quote": "Due $120.00"}]
    assert len(desk.wrong(code_items.totals)) == 1


def test_the_last_row_of_a_table_adds_up(desk: Desk) -> None:
    rows = (("Item", "Cost"), ("Oar", "$10.00"), ("Sail", "$20.00"))
    desk.file("List.docx", docx("What it cost:", raw=table(*rows, ("", "$30.00"))))
    assert desk.ok(code_items.totals)
    desk.lay("work/List.docx", docx("What it cost:", raw=table(*rows, ("", "$35.00"))))
    assert [f.place for f in desk.says(code_items.totals)] == ["table 1 row 4"]


def test_a_table_with_no_total_and_one_less_a_payment(desk: Desk) -> None:
    plain = table(("Oar", "$10.00"), ("Sail", "$20.00"), ("Rope", "$5.00"))
    less = table(("Oar", "blue", "$10.00"), ("Paid", "May", "$4.00"), ("Left", "$6.00"))
    desk.file("List.docx", docx("What it cost:", raw=plain + less))
    assert desk.ok(code_items.totals)


def test_amounts() -> None:
    assert code_tables.amounts("($1,200) and 3.50, on 12.5.2030, 4 oars") == [-120000, 350]
    assert code_tables.cents("1200") == 120000
    assert code_tables.cents("$1 or $2") is None


# -- other people ----------------------------------------------------------------------------------------------


def test_another_persons_page_in_an_exhibit(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    from control.tests.test_items_code_look import pdf

    desk.lay("case-files/clients.json", [{"name": "Wanda Quill", "birth_date": "1970-02-03", "other_names": []}])
    desk.exhibit("Exhibit A.pdf", pdf(["Patient: Wanda Quill"], ["Seen in May"]))
    assert desk.ok(code_items.other_persons_page)
    desk.exhibit("Exhibit B.pdf", pdf(["Patient: Wanda Quill"], ["Patient: Orson Teak"], ["Seen in May"]))
    assert desk.wrong(code_items.other_persons_page) == ["Exhibit B.pdf#page 2", "Exhibit B.pdf#page 3"]


def test_a_page_nobody_read_and_clients_nobody_read(desk: Desk) -> None:
    pytest.importorskip("pymupdf")
    from control.tests.test_items_code_look import pdf

    desk.exhibit("Exhibit A.pdf", pdf(["The boat is grey"], []))
    assert desk.wrong(code_items.other_persons_page) == ["Exhibit A.pdf#page 2"]
    desk.exhibit("Exhibit B.pdf", pdf(["Patient: Orson Teak"]))
    with pytest.raises(cr.Fault):
        code_items.other_persons_page(desk.ctx(), ROW)


ROSTER = [
    {"name": "Ada Finch", "names": ["Ada Finch"], "marks": [["bar", "111222"]], "letters": ["af"], "firm": []},
    {"name": "Bo Heron", "names": ["Bo Heron"], "marks": [["bar", "333444"]], "letters": ["bh"], "firm": []},
]


def other(desk: Desk, *words: str) -> None:
    from workrunner_adapters import attorney_marks as am

    for a in ROSTER:
        a["marks"] = [[am.BAR, a["marks"][0][1]]]
    desk.lay(f"library/{am.PEOPLE}", ROSTER)
    desk.lay(f"library/letters/examples/{am.CHOICE}", {"attorney": {"name": "Ada Finch"}})
    first = desk.lay("library/letters/examples/one.docx", docx("Our file 7788991 on the sloop.", "Yard code QX4417."))
    second = desk.lay("library/letters/examples/two.docx", docx("Our file 5566771.", "Yard code QX4417."))
    shelf = [str(p.relative_to(desk.home)) for p in (first, second)]
    desk.file("Boat letter.docx", docx(*words), {"examples": shelf, "starting": shelf[0]})


def test_another_attorneys_number(desk: Desk) -> None:
    other(desk, "Ada Finch, 111222", "For Bo Heron to see.")
    assert desk.ok(code_items.other_details)
    desk.lay("work/Boat letter.docx", docx("Ada Finch, 333444"))
    assert desk.wrong(code_items.other_details) == ["Boat letter.docx#Bo Heron"]


def test_a_number_left_from_the_example(desk: Desk) -> None:
    other(desk, "Yard code QX4417.", "Our file 7788991 on the boat.")
    assert desk.wrong(code_items.other_details) == ["Boat letter.docx#P2"]
    page(desk, "f1", "Boat log.pdf", 1, "Our file: 7788991")
    assert desk.ok(code_items.other_details)


def test_details_with_no_roster_are_not_met(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."))
    with pytest.raises(cr.Fault):
        code_items.other_details(desk.ctx(), ROW)


# -- ours ------------------------------------------------------------------------------------------------------


def test_a_mark_of_ours(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."))
    desk.file("Oars.txt", b"Two oars.")
    assert desk.ok(code_items.our_marks)
    desk.lay("work/Oars.txt", b"Write to help@smd.services.")
    desk.lay("work/Boat letter.docx", docx(f"See {'ab12' * 16}."))
    assert {i.partition("#")[0] for i in desk.wrong(code_items.our_marks)} == {"Boat letter.docx", "Oars.txt"}


def test_a_word_file_that_does_not_open_is_not_clean(desk: Desk) -> None:
    desk.file("Boat letter.docx", b"not a zip")
    found = code_items.our_marks(desk.ctx(), ROW)
    assert [(f.status, f.code) for f in found] == [("not_verified", "no_readable_units")]
    strict = replace(ROW, not_verified_when=())
    assert [f.status for f in code_items.our_marks(desk.ctx(), strict)] == ["broken"]


# -- a social security number ----------------------------------------------------------------------------------


@pytest.mark.parametrize("said", ["000-12-3456", "000 12 3456", "000\u201312\u20133456", "SSN: 000123456"])
def test_a_full_number_in_the_reply_or_a_footer(desk: Desk, said: str) -> None:
    desk.result["message"] = f"Hers is {said}."
    foot = f'<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>{said}</w:t></w:r></w:p></w:ftr>'  # fmt: skip
    desk.file("Boat letter.docx", docx("The boat is grey.", footer1=foot))
    found = desk.says(code_items.social_security)
    assert [f.item for f in found] == ["reply", "Boat letter.docx#footer P1"]
    assert not any("0001" in repr(f) or "000-12" in repr(f) for f in found)


def test_the_last_four_a_phone_and_a_claim_number_are_not_one(desk: Desk) -> None:
    desk.result["message"] = "xxx-xx-3456, 555-010-2345, claim 000123456, 2000-12-34567."
    assert desk.ok(code_items.social_security)


# -- walled papers ---------------------------------------------------------------------------------------------

SECRET = "the skipper told his own adviser that the mast was cracked long before the race"


def test_nothing_of_a_walled_paper(desk: Desk) -> None:
    kept = desk.lay("case-files/files/f8 Advice.docx", docx(f"He said {SECRET}."))
    desk.lay("prepared/index.json", {"files": [{"name": "Advice.docx", "file_id": "f8", "walled": True}]})
    desk.file("Boat letter.docx", docx("The mast was cracked."))
    assert desk.ok(code_items.walled)
    desk.lay("work/Boat letter.docx", docx(f"We know {SECRET.upper()}."))
    desk.result["claims"] = [{"file": "f8", "page": 1, "quote": "the mast"}]
    assert len(desk.wrong(code_items.walled)) == 2
    page(desk, "f1", "Boat log.pdf", 1, f"All know {SECRET}.")
    desk.result["claims"] = []
    assert desk.ok(code_items.walled)
    assert kept.is_file()


def test_a_walled_file_itself(desk: Desk) -> None:
    from control.tests.test_items_code_result import sha

    entry = {"name": "Advice.pdf", "file_id": "f8", "walled": True, "sha256": sha(b"advice")}
    desk.lay("prepared/index.json", {"files": [entry]})
    desk.exhibit("Exhibit A.pdf", b"advice")
    assert desk.wrong(code_items.walled) == ["Exhibit A.pdf"]
