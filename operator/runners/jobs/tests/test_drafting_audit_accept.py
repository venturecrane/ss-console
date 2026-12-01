"""audit_accept: the firm's own sentences quoted inside a question to the
attorney are not "quotations not found in the corpus".

Synthetic text in the shape of the 2026-11-30 case (a firm's responses to
requests for production; every name, phrase and value here is invented)."""

from __future__ import annotations

import json
from pathlib import Path

from jobs.demand import draft as d
from jobs.drafting import audit_accept as aa
from jobs.firm_wording import FILE as WORDING_FILE

PHRASES = [
    "After a diligent search and a reasonable inquiry, Responding Party has no such documents in its possession.",
    "Responding Party believes the documents were lost in a flood and cannot be located after a diligent search.",
    "Responding Party has never had possession, custody, or control of any documents of the kind described.",
]
SLOTTED = "Responding Party objects to this {item} as it seeks documents protected from disclosure by law."
NOT_FIRM = "Responding Party will produce the full billing ledger from the clinic once received from the provider."
CORPUS = "Records of the clinic, visit on 2026-01-02. Patient reported neck pain after the collision."


class _Firm:
    """The firm's ``drafting-firm.yaml`` reader (``firm.DraftingFirm``): ``data`` and ``read``."""

    def __init__(self, root: Path, texts: list[str] | None = None, book: bool = True) -> None:
        rows = [
            {"key": f"np{i}", "kind": "disposition", "text": t, "names": [], "sets": [], "source": "seen in 4 finals"}
            for i, t in enumerate(PHRASES + [SLOTTED] if texts is None else texts)
        ]
        (root / "book.json").write_text(json.dumps(rows), encoding="utf-8")
        self.root = root
        self.data = {"phrase_book": {"path": "book.json", "stages": ["revise"]}} if book else {}

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")


def _marker(*quoted: str) -> str:
    return "{{CLIENT: which applies: " + ", or ".join(f'"{q}"' for q in quoted) + "}}"


def _unfound(doc: str, firm: object, data: Path | None = None) -> list[str]:
    clean = aa.unquote_firm_phrases(doc, aa.firm_phrases(firm, data))
    return [c["quote"] for c in d.mechanical_checks(CORPUS, clean)["quotes"] if not c["found"]]


def _rules(root: Path, *rules: dict[str, object]) -> None:
    (root / WORDING_FILE).write_text(json.dumps({"rules": list(rules)}), encoding="utf-8")


def test_firm_phrases_quoted_in_a_marker_are_not_findings(tmp_path):
    doc = f"RESPONSE TO REQUEST NO. 3:\n\n{_marker(*PHRASES)}\n"
    assert _unfound(doc, _Firm(tmp_path)) == []
    assert len(_unfound(doc, _Firm(tmp_path, book=False))) == 3  # no phrase book: flagged as before


def test_the_match_is_folded_and_never_longer_than_the_firms_sentence(tmp_path):
    folded = PHRASES[0].upper().replace(" a reasonable", "  a reasonable").rstrip(".")
    assert _unfound(f"X\n\n{_marker(folded)}\n", _Firm(tmp_path)) == []
    longer = PHRASES[0] + " Discovery continues."
    assert len(_unfound(f"X\n\n{_marker(longer)}\n", _Firm(tmp_path))) == 1


#: An invented entry the way the firm's book holds its no-production sentences:
#: the statement the marker quotes is a clause inside a longer sentence.
ENTRY = (
    "In response to this demand, after a diligent search and a reasonable inquiry made in an effort to comply, "
    "Responding Party is unable to comply because the documents have never been in the possession, custody, "
    "or control of Responding Party, and believes they are held by the treating clinic."
)
CLAUSE = (
    "Responding Party is unable to comply because the documents have never been in the possession, "
    "custody, or control of Responding Party"
)


def test_a_clause_of_a_firm_sentence_is_a_firm_phrase(tmp_path):
    firm = _Firm(tmp_path, texts=[ENTRY])
    assert _unfound(f"X\n\n{_marker(CLAUSE)}\n", firm) == []
    assert _unfound(f"X\n\n{_marker(CLAUSE.upper() + '.')}\n", firm) == []


def test_a_short_fragment_is_still_flagged(tmp_path):
    fragment = "possession"
    assert len(fragment) == 10 and fragment in ENTRY
    phrases = aa.firm_phrases(_Firm(tmp_path, texts=[ENTRY]), None)
    assert not aa.is_firm_phrase(fragment, phrases)
    doc = f'X {{{{CLIENT: is it "{fragment}"?}}}}'
    assert aa.unquote_firm_phrases(doc, phrases) == doc


def test_a_clause_one_word_off_is_still_flagged(tmp_path):
    off = CLAUSE.replace("never", "not")
    assert len(_unfound(f"X\n\n{_marker(off)}\n", _Firm(tmp_path, texts=[ENTRY]))) == 1


def test_a_clause_cut_mid_word_is_still_flagged(tmp_path):
    phrases = aa.firm_phrases(_Firm(tmp_path, texts=[ENTRY]), None)
    # Only a whole clause is the firm's words: a piece that starts inside one
    # is flagged, whether it starts on a word or mid-word.
    inside = CLAUSE.index("the documents")
    assert not aa.is_firm_phrase(CLAUSE[inside:], phrases)  # "the documents have never ..."
    assert not aa.is_firm_phrase(CLAUSE[inside + 5 :], phrases)  # "ocuments have never ..."


def test_a_non_firm_sentence_in_a_marker_is_still_a_finding(tmp_path):
    doc = f"RESPONSE TO REQUEST NO. 3:\n\n{_marker(PHRASES[0], NOT_FIRM)}\n"
    assert _unfound(doc, _Firm(tmp_path)) == [NOT_FIRM[:120]]


def test_a_slotted_entry_lets_no_words_through(tmp_path):
    for fill in ("request", "request and every other thing the clinic ever wrote"):
        doc = f"X\n\n{_marker(SLOTTED.replace('{item}', fill))}\n"
        assert len(_unfound(doc, _Firm(tmp_path))) == 1


def test_a_firm_phrase_quoted_outside_a_marker_is_checked_as_today(tmp_path):
    doc = f'RESPONSE TO REQUEST NO. 3:\n\nThe clinic wrote "{PHRASES[0]}" in its letter.\n'
    assert len(_unfound(doc, _Firm(tmp_path))) == 1


def test_a_confirmed_rules_phrases_are_firm_sentences_read_at_the_job_root(tmp_path):
    words = "Responding Party has no responsive documents after a diligent search of its files."
    _rules(
        tmp_path,
        {"rule_id": "r1", "text": "For no documents use the firm's sentence.", "wording": ["x"], "phrases": [words]},
    )
    unit = tmp_path / "set-1"
    unit.mkdir()
    doc = f'RESPONSE TO REQUEST NO. 1:\n\n{{{{ATTORNEY: use "{words}"?}}}}\n'
    firm = _Firm(tmp_path, texts=[], book=False)
    assert _unfound(doc, firm, unit) == []  # a unit's directory finds the job root's rules
    assert _unfound(doc, firm, tmp_path) == []
    assert len(_unfound(doc, firm)) == 1


def test_a_forbidding_rules_quoted_words_are_still_findings(tmp_path):
    banned = "Responding Party refuses to produce anything at all in response to this request."
    text = f'Never write "{banned}" in a response.'
    _rules(tmp_path, {"rule_id": "r2", "text": text, "wording": [text]})
    doc = f'X\n\n{{{{ATTORNEY: may we say "{banned}"?}}}}\n'
    assert len(_unfound(doc, _Firm(tmp_path, texts=[], book=False), tmp_path)) == 1


def test_a_piece_cut_from_inside_a_clause_is_not_the_firms_words():
    # Invented firm sentences. A piece that drops a "not" or an "except" says
    # the opposite of the firm's sentence, so it stays flagged.
    from jobs.drafting.rulebook import book

    phrases = frozenset(
        book.fold(t)
        for t in (
            "Responding Party will not produce documents in response to this demand.",
            "Responding Party does not object to this request except as to documents protected by the privilege.",
            "Subject to these objections, Responding Party responds as follows.",
        )
    )
    assert not aa.is_firm_phrase("produce documents in response to this demand", phrases)
    assert not aa.is_firm_phrase("Responding Party does not object to this request", phrases)
    assert not aa.is_firm_phrase("not object to this request except as to documents", phrases)
    assert aa.is_firm_phrase("Responding Party will not produce documents in response to this demand", phrases)
    assert aa.is_firm_phrase("Responding Party responds as follows", phrases)
    assert aa.is_firm_phrase("Subject to these objections", phrases)
