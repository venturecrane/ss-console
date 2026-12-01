"""audit_accept: two audit false positives a response set looped on.

Synthetic text in the shape of the 2026-11-30 case (a firm's responses to
requests for production; every name, phrase and value here is invented)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from jobs.demand import draft as d
from jobs.drafting import audit_accept as aa
from jobs.drafting import compose
from jobs.firm_wording import FILE as WORDING_FILE

SERVED = "REQUEST FOR PRODUCTION OF DOCUMENTS, SET NO. ONE"
DRAFTED = "PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR PRODUCTION"


def _row(claim: str, detail: str) -> str:
    return f"- {claim} | DRIFTS | {detail}"


# ---- FP1: the response title form ----------------------------------------------------


def test_the_firms_response_title_is_not_a_drift():
    row = _row(f'Preamble title "{DRAFTED}"', f'the served set is titled "{SERVED}"; the title must match exactly')
    assert aa.title_row_accepted(row)


def test_the_set_number_in_words_is_not_a_drift():
    assert aa.title_row_accepted(_row('Set number "SET NO: One"', 'the served set states "SET NO. ONE"'))


def test_the_verification_title_is_not_a_drift():
    row = _row(f"Verification names `{DRAFTED}, SET NO: One`", f"served title is `{SERVED}`")
    assert aa.title_row_accepted(row)


def test_a_wrong_set_number_still_drifts():
    wrong = DRAFTED.replace("FIRST", "SECOND")
    assert not aa.title_row_accepted(_row(f'Preamble title "{wrong}"', f'the served set is titled "{SERVED}"'))
    assert not aa.title_row_accepted(_row('Set number "SET NO: Two"', 'the served set states "SET NO. ONE"'))


def test_a_wrong_kind_still_drifts():
    wrong = DRAFTED.replace("REQUESTS FOR PRODUCTION", "SPECIAL INTERROGATORIES")
    assert not aa.title_row_accepted(_row(f'Preamble title "{wrong}"', f'the served set is titled "{SERVED}"'))


def test_a_wrong_propounding_party_still_drifts():
    served = "DEFENDANT ACME CO.'S REQUEST FOR PRODUCTION OF DOCUMENTS, SET NO. ONE"
    wrong = "PLAINTIFF'S RESPONSES TO PLAINTIFF'S FIRST SET OF REQUESTS FOR PRODUCTION"
    assert not aa.title_row_accepted(_row(f'Title "{wrong}"', f'served title "{served}"'))
    ok = "PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR PRODUCTION"
    assert aa.title_row_accepted(_row(f'Title "{ok}"', f'served title "{served}"'))


def test_a_row_about_something_else_is_untouched():
    assert not aa.title_row_accepted(_row('"the ER visit on 3/4"', '"the record says 3/5"'))
    assert not aa.title_row_accepted(_row(f'Title "{DRAFTED}"', "the propounding party is wrong"))


def test_accepted_rows_leave_the_count_and_the_tally():
    section = (
        "## AUDIT: Preamble\n\n"
        + _row(f'Title "{DRAFTED}"', f'served "{SERVED}"')
        + "\n- the date | DRIFTS | digest says 1/16\n"
        + "SUPPORTED=4 DRIFTS=2 INVENTED=0 ARITHMETIC=0\n"
    )
    out = aa.accept_title_rows(section)
    assert "SUPPORTED=5 DRIFTS=1" in out
    rows = compose.strict_rows("# Audit v1\n\n" + out)
    assert [r[1] for r in rows] == ["the date"]
    assert aa.accept_title_rows("## AUDIT: X\n\n- a | DRIFTS | b\nSUPPORTED=1 DRIFTS=1\n").count("DRIFTS=1") == 1


# ---- FP2: the firm's phrases quoted inside a marker ----------------------------------

PHRASES = [
    "After a diligent search and a reasonable inquiry, Responding Party has no such documents in its possession.",
    "Responding Party believes the documents were lost in a flood and cannot be located after a diligent search.",
    "Responding Party has never had possession, custody, or control of documents responsive to this {item}.",
]
NOT_FIRM = "Responding Party will produce the full billing ledger from the clinic once received from the provider."
CORPUS = "Records of the clinic, visit on 2026-01-02. Patient reported neck pain after the collision."


class _Firm:
    def __init__(self, root: Path) -> None:
        rows = [
            {"key": f"np{i}", "kind": "disposition", "text": t, "names": [], "sets": [], "source": "seen in 4 finals"}
            for i, t in enumerate(PHRASES)
        ]
        (root / "book.json").write_text(json.dumps(rows), encoding="utf-8")
        self.root = root
        self.data = {"phrase_book": {"path": "book.json", "stages": ["revise"]}}

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")


def _marker(*quoted: str) -> str:
    return "{{CLIENT: which applies: " + ", or ".join(f'"{q}"' for q in quoted) + "}}"


def _unfound(doc: str, firm: object, data: Path | None = None) -> list[str]:
    clean = aa.unquote_firm_phrases(doc, aa.firm_phrases(firm, data))
    return [c["quote"] for c in d.mechanical_checks(CORPUS, clean)["quotes"] if not c["found"]]


def test_a_firm_phrase_quoted_in_a_marker_is_not_a_finding(tmp_path):
    item = PHRASES[2].replace("{item}", "request")
    doc = f"RESPONSE TO REQUEST NO. 3:\n\n{_marker(PHRASES[0], PHRASES[1], item)}\n"
    firm = _Firm(tmp_path)
    assert _unfound(doc, firm) == []
    assert len(_unfound(doc, SimpleNamespace(data={}))) == 3  # no phrase book: flagged as before


def test_a_non_firm_sentence_in_a_marker_is_still_a_finding(tmp_path):
    doc = f"RESPONSE TO REQUEST NO. 3:\n\n{_marker(PHRASES[0], NOT_FIRM)}\n"
    assert _unfound(doc, _Firm(tmp_path)) == [NOT_FIRM[:120]]


def test_a_firm_phrase_quoted_outside_a_marker_is_checked_as_today(tmp_path):
    doc = f'RESPONSE TO REQUEST NO. 3:\n\nThe clinic wrote "{PHRASES[0]}" in its letter.\n'
    assert len(_unfound(doc, _Firm(tmp_path))) == 1


def test_a_confirmed_rules_quoted_words_are_firm_phrases(tmp_path):
    words = "Responding Party has no responsive documents after a diligent search of its files."
    (tmp_path / WORDING_FILE).write_text(
        json.dumps({"rules": [{"text": f'For no documents always write "{words}"', "wording": []}]}), encoding="utf-8"
    )
    doc = f'RESPONSE TO REQUEST NO. 1:\n\n{{{{ATTORNEY: use "{words}"?}}}}\n'
    assert _unfound(doc, SimpleNamespace(data={}), tmp_path) == []
    assert len(_unfound(doc, SimpleNamespace(data={}))) == 1
