"""A demand's honest amounts the check admits (result_check.py, result_cites.py, result_law.py): identical charges
printed on one page, sums the letter works out from listed bills, and a figure the law fixes, cited to an official
law page code fetches itself. Built from one counter-demand refused run after run (2026-12-17); every name, amount,
file and url path here is invented, and no test reaches the network."""

from __future__ import annotations

import urllib.request
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import handover_from_worker, handover_staged, result_law
from document_deliverables.support.tests.test_result_check import (
    BILLS,
    CLAIMS,
    GOOD_TEXT,
    _brief,
    _check,
    _codes,
    _home,
    _new,
    _row,
    _stage,
    _two_files,
)

IMAGING = "Invented Imaging report.pdf"
LEDGER_A, LEDGER_B = "Invented Therapy ledger one.pdf", "Invented Therapy ledger two.pdf"
LAW_URL = "https://www.revisor.mn.gov/statutes/cite/99Z.417"  # an invented section on an official source
LAW_PAGE = (
    "<html><head><style>p{}</style><script>var x = 1;</script></head><body><h1>99Z.417 INVENTED BENEFITS</h1>"
    "<p>Reimbursement for all loss shall be limited to &#36;7,500 per person.</p></body></html>"
)
LAW_CLAIM = {"text": "$7,500", "url": LAW_URL, "quote": "limited to $7,500 per person"}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a test reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def _ends(tmp_path: Path, home: Path, letter: tuple[str, ...], monkeypatch, **more: Any) -> str:
    result = _new(tmp_path, _brief(*letter), more.pop("claims", CLAIMS), **more)
    end, _seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
    return end


# -- identical charges on one page ------------------------------------------------------------------------------


def test_identical_charges_printed_on_one_page_are_admitted_as_often_as_printed(tmp_path, monkeypatch) -> None:
    """Root cause: a bill was keyed by file, page and amount, so a page printing the same charge twice could list
    it once. Varied here: a page printing one line three times, and a page with two different lines of one amount.
    FALSIFIER: key bills by (file, page, amount) again and the second identical listing is ``bill_duplicate``."""
    home = _home(tmp_path)
    page_1 = "Scan of the knee $215.00. Scan of the knee $215.00. Scan of the knee $215.00. Reading $40.00."
    _two_files(home, {IMAGING: [page_1, "Contrast $60.00. Supplies $60.00."]})
    scan = {"amount": "$215.00", "file": IMAGING, "page": 1, "quote": "Scan of the knee $215.00."}
    two_lines = [
        {"amount": "$60.00", "file": IMAGING, "page": 2, "quote": q} for q in ("Contrast $60.00.", "Supplies $60.00.")
    ]
    bills = [*BILLS, scan, scan, scan, *two_lines]  # 1,284.50 + 3 x 215.00 + 2 x 60.00
    end = _ends(tmp_path, home, (*GOOD_TEXT, "The bills total $2,049.50."), monkeypatch, bills=bills)
    assert end == handover_staged.ENDING, _check(home)
    # One more listing than the page prints is still refused.
    end = _ends(tmp_path, home, (*GOOD_TEXT, "The bills total $2,264.50."), monkeypatch, bills=[*bills, scan])
    assert end == handover_from_worker.CHECK_FAILED and "bill_duplicate" in _codes(home)
    # A shorter quote of the same charge shares its printings: it is not a fourth charge.
    short = {**scan, "quote": "$215.00"}
    end = _ends(tmp_path, home, (*GOOD_TEXT, "The bills total $2,264.50."), monkeypatch, bills=[*bills, short])
    assert end == handover_from_worker.CHECK_FAILED and "bill_duplicate" in _codes(home)


# -- sums the letter works out ------------------------------------------------------------------------------------


def _ledgers(home: Path) -> list[dict[str, Any]]:
    _two_files(home, {LEDGER_A: ["Charge $120.00."], LEDGER_B: ["Charge $80.00.", "Payment received $50.00."]})
    return [
        *BILLS,
        {"amount": "$120.00", "file": LEDGER_A, "page": 1, "quote": "Charge $120.00."},
        {"amount": "$80.00", "file": LEDGER_B, "page": 1, "quote": "Charge $80.00."},
        {"amount": "$50.00", "file": LEDGER_B, "page": 2, "quote": "Payment received $50.00."},
    ]


def test_a_declared_sum_across_files_and_a_balance_pass_when_they_add_up(tmp_path, monkeypatch) -> None:
    """Root cause: only one file's bills or all of them added up were admitted, so one provider's charges over two
    files, and charges less a payment, were refused. A payment taken off is not a charge in code's total.
    FALSIFIER: drop the declared sums from the amounts admitted and $200.00 and $150.00 are refused."""
    home = _home(tmp_path)
    bills = _ledgers(home)
    sums = [{"amount": "$200.00", "add": [1, 2]}, {"amount": "$150.00", "add": [1, 2], "less": [3]}]
    letter = (*GOOD_TEXT, "Therapy came to $200.00; less $50.00 paid, $150.00 is owed.", "The bills total $1,484.50.")
    end = _ends(tmp_path, home, letter, monkeypatch, bills=bills, sums=sums)
    assert end == handover_staged.ENDING, _check(home)


@pytest.mark.parametrize(
    ("sum_", "why"),
    [
        ({"amount": "$210.00", "add": [1, 2]}, "come to $200.00"),  # does not add up
        ({"amount": "$240.00", "add": [1, 1]}, "more than once"),  # a bill twice
        ({"amount": "$200.00", "add": [1, 9]}, "not bills that passed"),  # no such bill
        ({"amount": "$200.00", "add": [1, 4]}, "not bills that passed"),  # a bill whose quote is not on its page
        ({"amount": "$200.00"}, "at least one bill"),  # nothing added
    ],
)
def test_a_declared_sum_that_does_not_hold_is_a_finding_and_admits_nothing(tmp_path, monkeypatch, sum_, why) -> None:
    home = _home(tmp_path)
    bills = [*_ledgers(home), {"amount": "$80.00", "file": LEDGER_A, "page": 1, "quote": "Charge $80.00."}]
    said = f"Therapy came to {sum_['amount']}."
    end = _ends(tmp_path, home, (*GOOD_TEXT, said), monkeypatch, bills=bills, sums=[sum_])
    assert end == handover_from_worker.CHECK_FAILED
    found = [f for f in _check(home)["findings"] if f["code"] == "sum_not_admitted"]
    assert len(found) == 1 and why in found[0]["say"] and found[0]["sum"] == 0
    assert "amount_not_admitted" in _codes(home)  # the sum's amount is never admitted


# -- a figure the law fixes ---------------------------------------------------------------------------------------


def test_a_figure_the_law_fixes_passes_cited_to_an_official_page_code_fetched(tmp_path, monkeypatch) -> None:
    """Root cause: a statute's figure is printed in no matter document, so nothing admitted it. Code fetches the
    page itself, once per row, and holds the quote to its text. FALSIFIER: a claim with no file is malformed again."""
    fetched: list[str] = []

    def fetch(url: str) -> str:
        fetched.append(url)
        return result_law.text_of(LAW_PAGE)

    monkeypatch.setattr(result_law, "fetch_text", fetch)
    home = _home(tmp_path)
    letter = (*GOOD_TEXT, "The law limits these benefits to $7,500.")
    for _ in range(2):
        end = _ends(tmp_path, home, letter, monkeypatch, claims=[*CLAIMS, LAW_CLAIM], bills=BILLS)
        assert end == handover_staged.ENDING, _check(home)
    assert fetched == [LAW_URL]  # kept under the row's home, fetched once
    (kept,) = (home / result_law.LAW).glob("*.url")
    assert kept.read_text() == LAW_URL and "<script>" not in kept.with_suffix(".txt").read_text()


@pytest.mark.parametrize(
    ("claim", "code"),
    [
        (
            {**LAW_CLAIM, "url": "https://statutes.invented-publisher.test/99Z.417"},
            "law_not_fetched",
        ),  # no official source
        ({**LAW_CLAIM, "url": "https://www.revisor.mn.gov.invented.test/99Z.417"}, "law_not_fetched"),  # lookalike host
        ({**LAW_CLAIM, "url": "http://www.revisor.mn.gov/statutes/cite/99Z.417"}, "law_not_fetched"),  # not https
        ({**LAW_CLAIM, "url": "https://leginfo.legislature.ca.gov/invented/gone"}, "law_not_fetched"),  # fetch fails
        ({**LAW_CLAIM, "quote": "limited to $9,500 per person"}, "quote_not_on_page"),
        ({**LAW_CLAIM, "text": "$9,500"}, "value_not_in_quote"),
    ],
)
def test_a_law_claim_off_the_list_unfetched_or_unquoted_fails(tmp_path, monkeypatch, claim, code) -> None:
    def fetch(url: str) -> str:
        if url.endswith("/gone"):
            raise OSError("invented outage")
        return result_law.text_of(LAW_PAGE)

    monkeypatch.setattr(result_law, "fetch_text", fetch)
    home = _home(tmp_path)
    letter = (*GOOD_TEXT, f"The law limits these benefits to {claim['text']}.")
    end = _ends(tmp_path, home, letter, monkeypatch, claims=[*CLAIMS, claim], bills=BILLS)
    assert end == handover_from_worker.CHECK_FAILED
    assert code in _codes(home) and "amount_not_admitted" in _codes(home), _check(home)
    assert not list((home / result_law.LAW).glob("*.txt")) or code != "law_not_fetched"


def test_only_https_on_an_official_host_is_fetched() -> None:
    assert result_law.official("https://leginfo.legislature.ca.gov/faces/codes.xhtml")
    assert result_law.official("https://revisor.mn.gov/statutes/cite/99Z.417")
    for url in ("https://revisor.mn.gov.invented.test/x", "file:///etc/hosts", "ftp://revisor.mn.gov/x",
                "https://invented-revisor.mn.gov/x", "not a url"):  # fmt: skip
        assert not result_law.official(url), url
        with pytest.raises(ValueError):
            result_law.fetch_text(url)
