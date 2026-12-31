"""The checking agent's results (facts_answer.py, facts_tables ``excerpt``, facts_question ``posture`` and
``confirm``, check_tally.py, facts_plants.py): an answer is read whole or asked again, a row is judged by its whole
page, one call's silence is no reading, and a planted copy reads what its section read. Every name, amount, date
and file here is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import facts_answer, facts_plants, facts_question, facts_sections, facts_tables
from document_deliverables.support.check_questions import Ctx, Unit
from document_deliverables.support.tests.check_support import (
    Confirm,
    Model,
    bill,
    doc,
    file_of,
    home_of,
    numbered,
    run,
    world,
)

__all__ = ["world"]

PAGE = "Statement of account. Valley Imaging billed 50.00 for the study."
SENT = "Valley Imaging billed $500.00 for the study."
GOOD = {"bills": [bill("$500.00", "acct.pdf", 1)]}


def _answer(page: Any, n: Any = 1) -> Any:
    return lambda unit, r: {
        "findings": [
            {
                "n": n,
                "verdict": "wrong",
                "what": "amount",
                "file": "acct.pdf",
                "page": page,
                "prints": "billed 50.00",
                "has": "$500",
            }
        ],
        "asks": [],
    }


@pytest.mark.parametrize(("page", "n"), [(1, 1), ("1", 1), (1, "1"), ("page 1", 1)])
def test_a_page_or_number_written_as_words_is_read_as_the_number(tmp_path: Path, world: Confirm, page: Any,
                                                                  n: Any) -> None:  # fmt: skip
    found, _n, _s = run(home_of(tmp_path, {"acct.pdf": [PAGE]}), [file_of(doc(SENT))], Model(_answer(page, n)), GOOD)
    assert [f["code"] for f in found] == ["fact_differs_from_page"]


def test_an_item_still_malformed_makes_the_answer_malformed_and_the_section_partial(
    tmp_path: Path, world: Confirm
) -> None:
    unit = Unit("k", "", [], {"lines": [None]})
    with pytest.raises(ValueError):
        facts_answer.parse('{"findings":[{"n":1,"verdict":"wrong","file":"acct.pdf","page":"one","prints":"x"}]}', unit)
    found, notes, _s = run(home_of(tmp_path, {"acct.pdf": [PAGE]}), [file_of(doc(SENT))],
                           Model(_answer("the first page")), GOOD)  # fmt: skip
    assert found == [] and {"code": "checker_partial", "at": [0, 1]} in notes  # never a silent pass


def test_the_last_object_is_the_answer_and_an_answer_cut_off_is_malformed() -> None:
    unit = Unit("k", "", [], {"lines": [None]})
    real = ('{"findings": [{"n": 1, "verdict": "wrong", "what": "amount", "file": "acct.pdf", "page": 1, '
            '"prints": "billed 50.00"}], "asks": []}')  # fmt: skip
    text = 'Checking against the format {"findings": [], "asks": []}. Sentence 1 differs.\n' + real
    assert [f["page"] for f in facts_answer.parse(text, unit).findings] == [1]
    with pytest.raises(ValueError):  # the example parses, the real answer does not close
        facts_answer.parse('Format {"findings": []}. ' + real[:60], unit)


def _cell(t: str) -> str:
    return docs.cell(docs.para(docs.run(t)))


def test_a_row_is_judged_by_its_whole_page_and_its_excerpt_keeps_its_amount(tmp_path: Path, world: Confirm) -> None:
    items = "".join(f"03/04/2025 Line item {i} CPT 7{i:04d} charge {40 + i}.00\n" for i in range(30))
    page = "Valley Imaging itemized statement\n" + items + "Total billed this visit 500.00\n"
    home = home_of(tmp_path, {"acct.pdf": [page]})
    data = docs.docx(docs.table([_cell("Provider"), _cell("Date"), _cell("Billed")],
                                [_cell("Valley Imaging"), _cell("03/04/2025"), _cell("$500.00")]))  # fmt: skip
    shown: list[str] = []

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        shown.extend(m.text for m in unit.material)
        return {
            "findings": [
                {
                    "n": n,
                    "verdict": "wrong",
                    "what": "amount",
                    "file": "acct.pdf",
                    "page": 1,
                    "prints": "charge 40.00",
                    "has": "$40",
                }
                for n in numbered(unit.text)
            ],
            "asks": [],
        }

    world.verdict = lambda _st, pg: "states" if "500.00" in pg else "differs"  # a reader that sees the total
    found, notes, _s = run(home, [file_of(data)], Model(rule), {"bills": [bill("$500.00", "acct.pdf", 1)]})
    assert shown and all("500.00" in s for s in shown if s.startswith(facts_tables.EXCERPT_HEAD))
    assert found == [] and "fact_not_confirmed" in [n["code"] for n in notes]  # a true row is not refused
    assert world.calls and all("500.00" in c[1] for c in world.calls)  # the confirm read the whole page


def test_an_excerpt_keeps_every_amount_window_before_dates_and_names() -> None:
    page = "".join(f"03/04/2025 Valley Imaging line {i} charge {40 + i}.00\n" for i in range(60)) + "Total 500.00"
    got = facts_tables.excerpt(page, "Valley Imaging | 03/04/2025 | $500.00")
    assert got.startswith(facts_tables.EXCERPT_HEAD) and "500.00" in got and len(got) < len(page)


def test_one_call_s_silence_never_clears_another_call_s_wrong(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(facts_question, "LEAD_CHARS", 100)  # the sentence's two lead pages in two calls
    home = home_of(tmp_path, {"a.pdf": ["Statement. Billed 900.00 for the study. " + "x" * 80],
                              "b.pdf": ["Receipt. Paid 500.00 by insurer. " + "y" * 80]})  # fmt: skip

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        b = [m.label for m in unit.material if "Paid 500.00" in m.text]
        return {
            "findings": [
                {
                    "n": n,
                    "verdict": "wrong",
                    "what": "amount",
                    "file": "b.pdf",
                    "page": 1,
                    "prints": "Paid 500.00",
                    "has": "$500",
                }
                for n in numbered(unit.text)
                if b
            ]
        }

    good = {"bills": [bill("$500.00", "a.pdf", 1), bill("$500.00", "b.pdf", 1)]}
    found, _n, _s = run(home, [file_of(doc("Harbor billed $500.00 for the study."))], Model(rule), good)
    assert [f["code"] for f in found] == ["fact_differs_from_page"]  # every lead page read by confirm differs


def test_a_planted_copy_reads_exactly_its_real_section_s_pages(tmp_path: Path) -> None:
    from document_deliverables.support.result_check import prepared
    from document_deliverables.support.result_cites import Saved

    home = home_of(tmp_path, {"acct.pdf": ["Cover.", "Harbor Imaging billed 640.00 for the study."]})
    ctx = Ctx(home, {"id": "r"}, {}, [file_of(doc("Harbor Imaging billed $610.00 for the study."))],
              Saved(home, prepared(home)), {"bills": [bill("$610.00", "acct.pdf", 2)]}, {})  # fmt: skip
    (unit,) = facts_question.units(ctx, ctx.files[0])
    plants = facts_plants.plant_units(ctx, unit, "seed") or []
    assert plants and all(p.material == unit.material for p in plants)
    other = file_of(doc("Harbor Imaging billed $610.00 for the study."), name="Copy.docx")  # not a filed file
    assert not any(m.seeded for ms in (s.per for s in facts_sections._seeded(ctx, other)) for m in ms[0])
    facts_question.close(ctx)
