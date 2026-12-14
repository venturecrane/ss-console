"""The request planner's party rules (records_contract.order_rules): Does, roles, typed doubts, dismissals and a
caption cut at a page break. Every name invented; no rule may depend on one (the structure tests at the end).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from records_contract import order_rules as r

PACKAGE = Path(__file__).resolve().parents[1]
NAMES = ["DANA ROE", "ROE HAULING, INC.", "LEE PARK"]


# -- Does ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["DOES 1 through 50, inclusive", "ROE 3", "MOES 1-10", "and DOES 1 to 25", "DOES I through X, inclusive, Defendants.",
     "Roes 1 thru 20", "DOE 7", "DOES ONE through FIFTY, inclusive", "DOE 1 through DOE 50", "ROES I-X"],
)  # fmt: skip
def test_a_doe_designation_reads_as_a_doe(name: str) -> None:
    assert r.doe(name)


@pytest.mark.parametrize(
    "name",
    ["JANE DOE", "DOE, JANE", "John Doe", "DOE 1 (now known as ACME TOWING)", "Doe", "MOE HOLDINGS LLC", "ROE",
     "ROE, C.", "DOE, VIC", "MOE, LI", "MOE LI"],
)  # fmt: skip
def test_a_person_named_doe_and_a_doe_amendments_true_name_are_parties(name: str) -> None:
    assert not r.doe(name)


def test_a_doe_is_never_planned_asked_or_told() -> None:
    caption = ["DANA ROE", "ROES 1 through 20, inclusive", "JANE DOE", "DOES 1-50"]
    # Never planned or accounted for: only the named parties remain, Jane Doe among them.
    assert r.named(caption) == ["DANA ROE", "JANE DOE"]
    assert r.does(caption) == ["ROES 1 through 20, inclusive", "DOES 1-50"]
    # Never asked: a doubt about the Does is typed and does not hold the request.
    assert not r.holds([{"about": "doe", "text": "whether the Does get sets"}])
    # Never told by name: the reply's note says one fixed line, naming none of them.
    assert "DOES" not in r.DOE_NOTE and "unnamed Doe" in r.DOE_NOTE


# -- roles ---------------------------------------------------------------------------------------------------

PAGES = {
    "c1": [
        "PAT QUILL, Plaintiff, v. DANA ROE; ROE HAULING, INC.; LEE PARK; and DOES 1 through 50, Defendants.",
        "4. Defendant DANA ROE was operating a truck owned by Defendant ROE HAULING, INC. 5. ROE HAULING, INC. was "
        "the employer of DANA ROE. 6. Defendant LEE PARK was the owner and the driver of the second vehicle.",
    ]
}


def _role(value: object, quote: str, page: int = 2) -> dict[str, object]:
    return {"value": value, "file_id": "c1", "page": page, "quote": quote}


def test_a_party_holds_two_roles_and_a_bad_role_is_dropped_not_held() -> None:
    park = {"name": "LEE PARK", "roles": [_role("owner", "LEE PARK was the owner and the driver"),
                                         _role("driver", "LEE PARK was the owner and the driver")]}  # fmt: skip
    kept, dropped = r.roles(park, PAGES, NAMES)
    assert [k["value"] for k in kept] == ["owner", "driver"] and dropped == []
    hauling = {"name": "ROE HAULING, INC.", "roles": [
        _role("owner", "a truck owned by Defendant ROE HAULING, INC."),
        _role("employer", "ROE HAULING, INC. was the employer of DANA ROE"),
        _role("registered owner", "ROE HAULING, INC. was the employer"),   # not on the closed list
        _role("entity", "ROE HAULING, INC."),                               # a kind, not a role
        _role("driver", "ROE HAULING, INC. was the employer of DANA ROE"),  # no word of driving
        _role("owner", "ROE HAULING, INC. owns the fleet"),                 # not on its page
    ]}  # fmt: skip
    kept, dropped = r.roles(hauling, PAGES, NAMES)
    assert [k["value"] for k in kept] == ["owner", "employer"]
    assert [d["why"] for d in dropped] == ["not_a_role", "not_a_role", "role_word_missing", "quote_not_found"]


def test_a_role_word_sits_with_its_own_partys_name() -> None:
    quote = "DANA ROE was operating a truck owned by Defendant ROE HAULING, INC."
    assert r.role_holds("driver", "DANA ROE", quote, NAMES)
    assert r.role_holds("owner", "ROE HAULING, INC.", quote, NAMES)
    assert not r.role_holds("owner", "DANA ROE", quote, NAMES)
    assert not r.role_holds("driver", "ROE HAULING, INC.", quote, NAMES)
    # "the employer of X" is the subject's role; "course and scope of employment with X" is X's.
    assert r.role_holds("employer", "ROE HAULING, INC.", "ROE HAULING, INC. was the employer of DANA ROE", NAMES)
    assert not r.role_holds("employer", "DANA ROE", "ROE HAULING, INC. was the employer of DANA ROE", NAMES)
    scope = "DANA ROE acted within the course and scope of employment with ROE HAULING, INC."
    assert r.role_holds("employer", "ROE HAULING, INC.", scope, NAMES)
    assert not r.role_holds("employer", "DANA ROE", scope, NAMES)


def test_a_v3_single_role_is_a_one_item_list() -> None:
    roe = {"name": "DANA ROE", "role": _role("driver", "Defendant DANA ROE was operating a truck")}
    kept, dropped = r.roles(roe, PAGES, NAMES)
    assert [k["value"] for k in kept] == ["driver"] and not dropped
    assert r.role_phrase(["owner", "employer"]) == "the owner and employer"
    assert r.role_phrase([]) == ""


# -- typed doubts --------------------------------------------------------------------------------------------


def test_only_party_and_other_doubts_hold() -> None:
    for about in ("role", "doe", "dismissal", "caption"):
        assert not r.holds([{"about": about, "text": "a doubt"}])
    assert r.holds([{"about": "party", "text": "who LEE PARK is"}])
    assert r.holds(["a plain string is other"])
    assert r.holds([{"about": "something new", "text": "untyped"}])
    assert not r.holds([]) and not r.holds(None)
    assert r.unsure_of([{"about": " Role ", "text": "t"}, "s"]) == [
        {"about": "role", "text": "t"}, {"about": "other", "text": "s"}]  # fmt: skip


# -- dismissals ----------------------------------------------------------------------------------------------

DISMISSAL_PAGES = {
    "d1": ["REQUEST FOR DISMISSAL\nDismissal of LEE PARK only, with prejudice.\nENDORSED FILED Superior Court"],
    "d2": ["REQUEST FOR DISMISSAL\nDismissal of LEE PARK only, with prejudice.\nSigned by counsel for plaintiff."],
    "d3": ["ELECTRONICALLY FILED 03/04/2026\nSTIPULATION\nLEE PARK will be dismissed if he signs the release."],
    "e1": ["Email: Re: Quill\n\nWe have signed the dismissal of Lee Park and will file it next week."],
    "e2": ["Email: Re: Quill\n\nTo be clear, we will not dismiss Lee Park at this time."],
}


def test_a_dismissal_without_a_filed_mark_is_unknown_never_unfiled() -> None:
    filed = {"file_id": "d1", "page": 1, "quote": "Dismissal of LEE PARK only", "filed_quote": "ENDORSED FILED"}
    assert r.dismissal(filed, DISMISSAL_PAGES, "LEE PARK") == r.DISMISSED
    # The stamp code finds on the page itself counts though the read quoted none.
    assert r.dismissal({**filed, "filed_quote": None}, DISMISSAL_PAGES, "LEE PARK") == r.DISMISSED
    unmarked = {"file_id": "d2", "page": 1, "quote": "Dismissal of LEE PARK only", "filed_quote": "Signed by counsel"}
    assert r.dismissal(unmarked, DISMISSAL_PAGES, "LEE PARK") == r.FILED_UNKNOWN
    # A filed mark the file does not hold is no mark.
    assert r.dismissal({**unmarked, "filed_quote": "ENDORSED FILED"}, DISMISSAL_PAGES, "LEE PARK") == r.FILED_UNKNOWN
    # An email saying signed and will be filed is unfiled: positive evidence.
    email = {"file_id": "e1", "page": 1, "quote": "signed the dismissal of Lee Park", "filed_quote": "file it"}
    assert r.dismissal(email, DISMISSAL_PAGES, "LEE PARK", email_ids=["e1"]) == r.UNFILED
    # A dismissal of another party shows none of this one.
    assert r.dismissal(filed, DISMISSAL_PAGES, "DANA ROE") is None


#: A request for dismissal the court filed, its stamp and the clerk's date only an image: the form's printed
#: words alone are in the text layer (the clerk's "Dismissal entered as requested on (date):" line blank).
CIV110 = (
    "REQUEST FOR DISMISSAL\nPLAINTIFF: OMEGA EXAMPLE DEFENDANT: DANA ROE, et al.\n1. TO THE CLERK: Please dismiss "
    "this action as follows: (6) Other (specify): as to defendant LEE PARK only.\n(To be completed by clerk) 5. "
    "Dismissal entered as requested on (date): 6. Dismissal entered on (date): as to only (name):"
)
ASKED = "Please dismiss this action as follows: (6) Other (specify): as to defendant LEE PARK only"


def test_an_image_stamped_request_for_dismissal_is_unknown_and_the_blank_clerk_line_is_no_mark() -> None:
    pages = {"d": [CIV110]}
    cite = {"file_id": "d", "page": 1, "quote": ASKED}
    assert r.dismissal(cite, pages, "LEE PARK") == r.FILED_UNKNOWN
    blank_line = {**cite, "filed_quote": "Dismissal entered as requested on"}
    assert r.dismissal(blank_line, pages, "LEE PARK") == r.FILED_UNKNOWN
    # The clerk's line with its date filled in is a mark; so is a stamp a page read added (a variation).
    dated = {"d": [CIV110.replace("as requested on (date):", "as requested on (date): 10/02/2026")]}
    assert r.dismissal(blank_line, dated, "LEE PARK") == r.DISMISSED
    read = {"d": [CIV110 + "\nENDORSED FILED Superior Court of California 10/02/2026"]}
    assert r.dismissal(cite, read, "LEE PARK") == r.DISMISSED
    assert "{name}" in r.FILED_UNKNOWN_NOTE and "could not be confirmed" in r.FILED_UNKNOWN_NOTE
    assert r.NOTES[r.FILED_UNKNOWN] == r.FILED_UNKNOWN_NOTE and r.NOTES[r.UNFILED] == r.UNFILED_NOTE


def test_a_filed_mark_or_a_court_order_dismisses_whatever_the_wording() -> None:
    order_page = ("ORDER\nAfter hearing on defendant's motion, the Court ORDERS that the action against LEE PARK is "
                  "dismissed with prejudice.")  # fmt: skip
    quote = "After hearing on defendant's motion, the Court ORDERS that the action against LEE PARK is dismissed"
    assert r.dismissal({"file_id": "o", "page": 1, "quote": quote}, {"o": [order_page]}, "LEE PARK") == r.DISMISSED
    shall = ("FILED Superior Court of California, County of Example 11/05/2026. STIPULATION AND ORDER. IT IS HEREBY "
             "ORDERED that defendant LEE PARK shall be dismissed from this action with prejudice. Each party shall "
             "bear its own costs.")  # fmt: skip
    cite = {"file_id": "f", "page": 1, "filed_quote": "FILED Superior Court of California, County of Example",
            "quote": "IT IS HEREBY ORDERED that defendant LEE PARK shall be dismissed from this action with prejudice."}  # fmt: skip
    assert r.dismissal(cite, {"f": [shall]}, "LEE PARK") == r.DISMISSED
    after = "FILED Superior Court 11/05/2026. REQUEST FOR DISMISSAL. Plaintiff dismisses defendant LEE PARK with prejudice after settlement."
    cite2 = {"file_id": "f", "page": 1, "quote": "Plaintiff dismisses defendant LEE PARK with prejudice after settlement.",
             "filed_quote": "FILED Superior Court"}  # fmt: skip
    assert r.dismissal(cite2, {"f": [after]}, "LEE PARK") == r.DISMISSED
    # A filed stipulation's promise is a dismissal made too: the filed mark comes first.
    cond = {
        "file_id": "d3",
        "page": 1,
        "quote": "LEE PARK will be dismissed if he signs",
        "filed_quote": "ELECTRONICALLY FILED",
    }
    assert r.dismissal(cond, DISMISSAL_PAGES, "LEE PARK") == r.DISMISSED
    # With no filed mark, a conditional dismissal is unfiled: positive evidence of an act yet to come.
    draft = {"x": ["STIPULATION (unsigned draft)\nLEE PARK will be dismissed once the release is signed."]}
    cite3 = {"file_id": "x", "page": 1, "quote": "LEE PARK will be dismissed once the release is signed"}
    assert r.dismissal(cite3, draft, "LEE PARK") == r.UNFILED


def test_an_email_is_read_for_what_it_says_was_filed() -> None:
    pages = {
        "a": ["Email: Re: Quill\n\nAttached is the conformed dismissal of Lee Park, filed today."],
        "b": ["Email: Re: Quill\n\nThe dismissal of Lee Park has not been filed yet; we expect to do so Monday."],
        "c": ["Email: Re: Quill\n\nHere is the dismissal of Lee Park for your records."],
        "d": ["Email: Re: Quill\n\nThe request for dismissal of LEE PARK was filed on 11/02/2026."],
    }
    emails = list(pages)
    assert (
        r.dismissal({"file_id": "a", "page": 1, "quote": "conformed dismissal of Lee Park"}, pages, "LEE PARK", emails)
        == r.DISMISSED
    )
    assert (
        r.dismissal({"file_id": "b", "page": 1, "quote": "The dismissal of Lee Park"}, pages, "LEE PARK", emails)
        == r.UNFILED
    )
    assert (
        r.dismissal({"file_id": "c", "page": 1, "quote": "the dismissal of Lee Park"}, pages, "LEE PARK", emails)
        == r.FILED_UNKNOWN
    )
    assert (
        r.dismissal({"file_id": "d", "page": 1, "quote": "dismissal of LEE PARK"}, pages, "LEE PARK", emails)
        == r.DISMISSED
    )


def test_unfiled_leaves_out_on_a_general_ask_and_plans_on_a_named_one() -> None:
    defendants = ["DANA ROE", "LEE PARK"]
    assert not r.unfiled_planned("LEE PARK", "all", defendants)
    assert r.unfiled_planned("LEE PARK", ["Lee Park"], defendants)
    assert r.unfiled_planned("LEE PARK", ["Dana Roe", "PARK"], defendants)
    assert not r.unfiled_planned("LEE PARK", ["Dana Roe"], defendants)
    assert "{name}" in r.UNFILED_NOTE


def test_a_negated_dismissal_dismisses_nobody() -> None:
    cite = {"file_id": "e2", "page": 1, "quote": "we will not dismiss Lee Park"}
    assert r.dismissal(cite, DISMISSAL_PAGES, "LEE PARK", email_ids=["e2"]) is None
    assert r.negated("No dismissal of PARK has been filed.")
    assert not r.negated("Plaintiff dismisses PARK, not ROE.")


# -- a caption across one page break -------------------------------------------------------------------------


def test_a_caption_quote_may_cross_one_page_break() -> None:
    pages = ["PAT QUILL, Plaintiff, v. DANA ROE; ROE HAULING, INC., a California", "corporation; LEE PARK; and DOES",
             "COMPLAINT"]  # fmt: skip
    assert r.spans(pages, 1, "ROE HAULING, INC., a California corporation; LEE PARK")
    assert r.spans(pages, 2, "LEE PARK")
    assert not r.spans(pages, 1, "LEE PARK")  # wholly on the next page: the cite is wrong
    assert not r.spans(pages, 1, "a California corporation; LEE PARK; and DOES COMPLAINT")  # two breaks
    assert not r.spans(pages, 3, "COMPLAINT and more") and not r.spans(pages, 4, "x")
    assert r.cite_spans({"c": pages}, {"file_id": "c", "page": 1, "quote": "California corporation"})


# -- structure: no rule depends on a typed-in name, matter or document --------------------------------------

RENAMED = {"DANA ROE": "KIT VALE", "ROE HAULING, INC.": "VALE FREIGHT, INC.", "LEE PARK": "OLA MARSH",
           "Lee Park": "Ola Marsh", "PARK": "MARSH", "ROE": "VALE", "PAT QUILL": "SAM IVES"}  # fmt: skip


def _renamed(value: object) -> object:
    if isinstance(value, str):
        for a, b in RENAMED.items():
            value = value.replace(a, b)
        return value
    if isinstance(value, list):
        return [_renamed(v) for v in value]
    if isinstance(value, dict):
        return {k: _renamed(v) for k, v in value.items()}
    return value


def test_every_rule_decides_the_same_with_every_party_renamed() -> None:
    names = _renamed(NAMES)
    assert isinstance(names, list)
    for d in ({"name": "LEE PARK", "roles": [_role("owner", "LEE PARK was the owner and the driver")]},
              {"name": "ROE HAULING, INC.", "roles": [_role("owner", "a truck owned by Defendant ROE HAULING, INC.")]}):  # fmt: skip
        before = r.roles(d, PAGES, NAMES)
        after = r.roles(_renamed(d), _renamed(PAGES), names)  # type: ignore[arg-type]
        assert [k["value"] for k in before[0]] == [k["value"] for k in after[0]]
    for fid, name in (("d1", "LEE PARK"), ("e1", "LEE PARK"), ("e2", "LEE PARK")):
        cite = {"file_id": fid, "page": 1, "quote": DISMISSAL_PAGES[fid][0].split("\n")[-1].split(", ")[-1][:40]}
        got = r.dismissal(cite, DISMISSAL_PAGES, name, ["e1", "e2"])
        assert got == r.dismissal(_renamed(cite), _renamed(DISMISSAL_PAGES), str(_renamed(name)), ["e1", "e2"])  # type: ignore[arg-type]


def test_the_rules_hold_no_proper_name() -> None:
    """Outside docstrings and the fixed note lines, no string the rules compare against holds a capitalised
    word: every word list is the law's vocabulary, matched in lower case after normalising."""
    tree = ast.parse((PACKAGE / "records_contract" / "order_rules.py").read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}  # fmt: skip
    notes = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id.endswith("_NOTE") for t in n.targets)}  # fmt: skip
    import re

    loud = [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs | notes
        and re.search(r"\b(?:[A-Z][a-z]{2,}|[A-Z]{3,})\b", n.value) and n.value not in r.__all__
    ]  # fmt: skip
    assert loud == []


def test_imports_with_no_site_packages() -> None:
    code = f"import sys; sys.path.insert(0, {str(PACKAGE)!r}); import records_contract.order_rules"
    subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True)  # noqa: S603 - our own interpreter, a fixed argv
