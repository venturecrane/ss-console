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


# -- dismissals: read A's claim, a blind second read, and what code verifies (two-read design of #4611, section 6) --

STAMPS = [
    "ELECTRONICALLY FILED Superior Court of California, County of Example 10/01/2026 08:00:00 AM",
    "FILED\nSuperior Court of California\nCounty of Example\nOCT 01 2026",
    "FILED\nEXAMPLE COUNTY SUPERIOR COURT\n10/01/2026",
    "ENDORSED FILED\nEXAMPLE COUNTY\nOCT 1 2026\nClerk of the Superior Court",
    "Dismissal entered as requested on (date): 10/01/2026",
]
#: A request for dismissal (the court's form), its printed clerk's line blank unless a test fills it in.
CIV110 = (
    "REQUEST FOR DISMISSAL\nPLAINTIFF: OMEGA EXAMPLE DEFENDANT: DANA ROE, et al.\n1. TO THE CLERK: Please dismiss "
    "this action as follows: (6) Other (specify): as to defendant LEE PARK only.\n(To be completed by clerk) 5. "
    "Dismissal entered as requested on (date): 6. Dismissal entered on (date): as to only (name):"
)
ASKED = "Please dismiss this action as follows: (6) Other (specify): as to defendant LEE PARK only"
SECOND_REQ = {
    "quote": "dismiss this action as follows: (6) Other (specify): as to defendant LEE PARK only",
    "act": r.REQUEST,
    "signed_quote": None,
    "filed_quote": None,
}
#: The dismissal read A cites and its second read, for a court's order (both quote the signing words).
ORDER_PAGE = (
    "FILED Superior Court of California, County of Example 11/05/2026\nORDER ON STIPULATION\nIT IS HEREBY ORDERED "
    "that defendant LEE PARK is dismissed with prejudice.\nDated: 11/04/2026 /s/ Judge of the Superior Court"
)
ORDER_A = {"file_id": "o", "page": 1, "quote": "IT IS HEREBY ORDERED that defendant LEE PARK is dismissed with prejudice.",
           "filed_quote": "FILED Superior Court of California, County of Example 11/05/2026", "act": r.ORDER,
           "signed_quote": "Dated: 11/04/2026 /s/ Judge of the Superior Court"}  # fmt: skip
ORDER_B = {"quote": "defendant LEE PARK is dismissed with prejudice", "act": r.ORDER,
           "signed_quote": "Dated: 11/04/2026", "filed_quote": None}  # fmt: skip


def _req(page: str, **a: object) -> tuple[dict, dict]:
    return {"file_id": "d", "page": 1, "quote": ASKED, "act": r.REQUEST, **a}, {"d": [page]}


@pytest.mark.parametrize("stamp", STAMPS)
def test_a_request_for_dismissal_with_each_filed_mark_is_dismissed(stamp: str) -> None:
    """The five forms a court's filed mark takes, each verbatim in the file and in the stamp grammar."""
    cite, pages = _req(f"{CIV110}\n{stamp}", filed_quote=stamp)
    assert r.dismissal(cite, pages, "LEE PARK", SECOND_REQ) == r.DISMISSED
    # The second read may be the one that quotes the mark.
    cite, pages = _req(f"{CIV110}\n{stamp}")
    assert r.dismissal(cite, pages, "LEE PARK", {**SECOND_REQ, "filed_quote": stamp}) == r.DISMISSED


def test_no_verified_mark_leaves_a_request_unknown_and_the_blank_clerk_line_is_no_mark() -> None:
    cite, pages = _req(CIV110)
    assert r.dismissal(cite, pages, "LEE PARK", SECOND_REQ) == r.FILED_UNKNOWN
    blank = {**cite, "filed_quote": "Dismissal entered as requested on"}
    assert r.dismissal(blank, pages, "LEE PARK", SECOND_REQ) == r.FILED_UNKNOWN
    # A mark the file does not hold is no mark.
    assert r.dismissal({**cite, "filed_quote": "ENDORSED FILED"}, pages, "LEE PARK", SECOND_REQ) == r.FILED_UNKNOWN
    # A stamp on the page that neither read quotes verifies nothing: code reads no meaning off a page by itself.
    _, stamped = _req(f"{CIV110}\nENDORSED FILED Superior Court 10/02/2026")
    assert r.dismissal(cite, stamped, "LEE PARK", SECOND_REQ) == r.FILED_UNKNOWN
    assert "{name}" in r.FILED_UNKNOWN_NOTE and "could not be confirmed" in r.FILED_UNKNOWN_NOTE
    assert r.NOTES[r.FILED_UNKNOWN] == r.FILED_UNKNOWN_NOTE and r.NOTES[r.UNFILED] == r.UNFILED_NOTE


def test_a_court_order_is_dismissed_only_signed_by_both_reads_and_filed() -> None:
    pages = {"o": [ORDER_PAGE]}
    assert r.dismissal(ORDER_A, pages, "LEE PARK", ORDER_B) == r.DISMISSED
    # A stamp alone on an order is not enough: one read gives no signing words, or gives words not printed there.
    assert r.dismissal(ORDER_A, pages, "LEE PARK", {**ORDER_B, "signed_quote": None}) == r.FILED_UNKNOWN
    assert r.dismissal({**ORDER_A, "signed_quote": "Signed 11/04/2026"}, pages, "LEE PARK", ORDER_B) == r.FILED_UNKNOWN
    # Signed, with no filed mark verified.
    assert r.dismissal({**ORDER_A, "filed_quote": None}, pages, "LEE PARK", ORDER_B) == r.FILED_UNKNOWN


#: An unsigned stipulation with its [PROPOSED] ORDER: no judge's signature, no filed mark.
PROPOSED = (
    "STIPULATION FOR DISMISSAL OF DEFENDANT LEE PARK; [PROPOSED] ORDER. The parties stipulate as follows. "
    "[PROPOSED] ORDER. Pursuant to the stipulation, IT IS HEREBY ORDERED that defendant LEE PARK is dismissed "
    "with prejudice. Dated: ____________ ______________________ Judge of the Superior Court"
)


def test_an_unsigned_proposed_order_dismisses_nobody_and_the_same_order_signed_and_filed_does() -> None:
    """Addendum B1 (reviewer's p_proposed.py). The honest second read finds no act done: the claim is dropped.
    A second read that wrongly calls it a signed order quotes only the blank line, which is no signature: never
    dismissed. FALSIFIER: accept a blank "Dated: ____" as signing words and the wrong read dismisses him."""
    pages = {"p": [PROPOSED]}
    cite = {"file_id": "p", "page": 1, "act": r.ORDER, "quote": "IT IS HEREBY ORDERED that defendant LEE PARK is dismissed",
            "signed_quote": "Dated: ____________ ______________________ Judge of the Superior Court"}  # fmt: skip
    honest = {"quote": None, "act": r.NO_ACT, "signed_quote": None, "filed_quote": None}
    assert r.dismissal(cite, pages, "LEE PARK", honest) is None
    wrong = {"quote": "defendant LEE PARK is dismissed with prejudice", "act": r.ORDER,
             "signed_quote": "Dated: ____________", "filed_quote": "[PROPOSED] ORDER"}  # fmt: skip
    assert r.dismissal(cite, pages, "LEE PARK", wrong) == r.FILED_UNKNOWN
    signed = (
        PROPOSED.replace("[PROPOSED] ORDER. Pursuant", "ORDER. Pursuant").replace(
            "Dated: ____________ ______________________", "Dated: 11/04/2026 /s/"
        )
        + " ENDORSED FILED Superior Court of California 11/05/2026"
    )
    both = {"quote": "defendant LEE PARK is dismissed with prejudice", "act": r.ORDER, "signed_quote": "Dated: 11/04/2026",
            "filed_quote": "ENDORSED FILED Superior Court of California 11/05/2026"}  # fmt: skip
    a = {**cite, "signed_quote": "Dated: 11/04/2026 /s/"}
    assert r.dismissal(a, {"p": [signed]}, "LEE PARK", both) == r.DISMISSED


@pytest.mark.parametrize(
    ("page", "quote", "emails"),
    [
        ("FILED Superior Court 10/01/2026\nORDER\nIT IS ORDERED that defendant LEE PARK's motion to dismiss is DENIED.",
         "IT IS ORDERED that defendant LEE PARK's motion to dismiss is DENIED.", ()),
        ("FILED Superior Court 10/01/2026\nORDER\nThe Court DENIES defendant LEE PARK's motion to dismiss.",
         "The Court DENIES defendant LEE PARK's motion to dismiss.", ()),
        ("Dear counsel, plaintiff refuses to dismiss LEE PARK at this time.",
         "plaintiff refuses to dismiss LEE PARK at this time.", ("o",)),
        ("Email: Re: Quill\n\nTo be clear, we will not dismiss Lee Park at this time.", "we will not dismiss Lee Park", ("o",)),
    ],
)  # fmt: skip
def test_words_that_dismiss_nobody_are_dropped_by_the_second_read(page: str, quote: str, emails: tuple) -> None:
    """A denied motion, a refusal, a negation: the second read, asked which sentence dismisses the party as an act
    done, quotes none, and the claim is dropped (the party planned, no note). Code reads no negation itself."""
    cite = {"file_id": "o", "page": 1, "quote": quote, "act": r.ORDER, "filed_quote": "FILED Superior Court 10/01/2026"}
    for none in ({"quote": None, "act": r.NO_ACT}, {"quote": "", "act": r.ORDER}, {"act": r.NO_ACT}):
        assert r.dismissal(cite, {"o": [page]}, "LEE PARK", none, emails) is None


def test_two_reads_on_different_words_or_acts_do_not_agree_and_no_second_read_confirms_nothing() -> None:
    page = ("REQUEST FOR DISMISSAL\nPlaintiff dismisses defendant LEE PARK with prejudice. Earlier, the motion to dismiss "
            "LEE PARK was continued.\nENDORSED FILED Superior Court 10/02/2026")  # fmt: skip
    cite = {"file_id": "f", "page": 1, "quote": "the motion to dismiss LEE PARK was continued", "act": r.REQUEST,
            "filed_quote": "ENDORSED FILED Superior Court 10/02/2026"}  # fmt: skip
    other = {"quote": "Plaintiff dismisses defendant LEE PARK with prejudice.", "act": r.REQUEST}
    assert r.dismissal(cite, {"f": [page]}, "LEE PARK", other) == r.FILED_UNKNOWN  # two sentences
    same = {**cite, "quote": "Plaintiff dismisses defendant LEE PARK with prejudice."}
    assert r.dismissal(same, {"f": [page]}, "LEE PARK", other) == r.DISMISSED
    assert r.dismissal(same, {"f": [page]}, "LEE PARK", {**other, "act": r.ORDER}) == r.FILED_UNKNOWN  # two acts
    assert r.dismissal(same, {"f": [page]}, "LEE PARK", None) == r.FILED_UNKNOWN  # no second read
    # A second quote not printed on the cited page or the next is a read that erred.
    assert r.dismissal(same, {"f": [page]}, "LEE PARK", {**other, "quote": "LEE PARK is dismissed"}) == r.FILED_UNKNOWN
    # A dismissal of another party shows none of this one.
    assert r.dismissal(same, {"f": [page]}, "DANA ROE", other) is None


def test_an_email_is_never_a_court_mark_and_says_unfiled_only_through_read_a() -> None:
    page = "Email: Re: Quill\n\nWe have signed the request for dismissal of Lee Park and will file it next week."
    cite = {"file_id": "e", "page": 1, "quote": "the request for dismissal of Lee Park", "act": r.REQUEST,
            "effect": r.SAID_NOT_FILED}  # fmt: skip
    second = {"quote": "signed the request for dismissal of Lee Park", "act": r.REQUEST}
    assert r.dismissal(cite, {"e": [page]}, "LEE PARK", second, ["e"]) == r.UNFILED
    filed = "Email: Re: Quill\n\nThe request for dismissal of Lee Park was ELECTRONICALLY FILED 11/02/2026."
    said = {**cite, "effect": "dismisses", "filed_quote": "ELECTRONICALLY FILED 11/02/2026"}
    assert (
        r.dismissal(said, {"e": [filed]}, "LEE PARK", second | {"quote": "dismissal of Lee Park"}, ["e"])
        == r.FILED_UNKNOWN
    )


def test_unfiled_leaves_out_on_a_general_ask_and_plans_on_a_named_one() -> None:
    defendants = ["DANA ROE", "LEE PARK"]
    assert not r.unfiled_planned("LEE PARK", "all", defendants)
    assert r.unfiled_planned("LEE PARK", ["Lee Park"], defendants)
    assert r.unfiled_planned("LEE PARK", ["Dana Roe", "PARK"], defendants)
    assert not r.unfiled_planned("LEE PARK", ["Dana Roe"], defendants)
    assert "{name}" in r.UNFILED_NOTE


def test_no_negation_or_promise_reader_is_left_in_the_rules() -> None:
    """Design section 6: meaning is the reads'. FALSIFIER: bring back a negator or a promise reader."""
    for gone in ("negated", "conditional", "ordered", "_NEGATOR", "_YET", "_IF", "_ORDERED", "_SAYS_FILED",
                 "_SAYS_UNFILED", "_CLAUSE", "_PART", "_account", "_says_unfiled_beside"):  # fmt: skip
        assert not hasattr(r, gone), gone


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
    pages = {"o": [ORDER_PAGE]}
    for a, second in ((ORDER_A, ORDER_B), (ORDER_A, None), ({**ORDER_A, "signed_quote": None}, ORDER_B)):
        got = r.dismissal(a, pages, "LEE PARK", second)
        again = r.dismissal(_renamed(a), _renamed(pages), str(_renamed("LEE PARK")), _renamed(second))  # type: ignore[arg-type]
        assert got == again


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
