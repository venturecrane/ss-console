"""The finder settles by code what the papers themselves decide (2026-12-03).

WHY. 8 of 58 drafting misses (2026-11-21 to 12-01) stopped at the step that
reads which set was served: ``served_ambiguous`` 5, ``served_scan`` 1,
``served_other_set`` 1, ``served_unnumbered`` 1. Where the paper itself
decides the answer, code now takes it from the paper, and keeps the hold only
where it genuinely cannot tell (a wrong served set is worse than a hold):

* a party, set number or date the read names off the page: the paper's own
  party line, the one set number it prints, no date (the listed date stands in);
* a read not in the closed shape: asked once more;
* a count the read could not check (it saw only part of the paper): the
  paper's own unbroken numbering, when it provably ends at the signature;
* two papers under one label: word-for-word the same requests are one set;
  else the one with a proof of service, served no earlier, is the set;
* a scanned discovery paper: transcribed before the read, as the transcription
  stage would anyway, then read as any other.

Every name, number and date is invented; the read is injected (no model).
"""

from __future__ import annotations

import json

import pytest
from test_drafting_served_find import CLIENT, DEF


# ---- a scanned discovery paper: transcribed before the read -------------------------------------


def test_the_early_transcription_reads_only_the_named_papers_and_the_stage_never_pays_for_them_again(tmp_path):
    """The REAL ``transcribe.run`` through the REAL doorway and ledger, at $0 (a fake client)."""
    import pymupdf
    from tasks.demand import transcribe
    from tasks.ledger import Ledger
    from tasks.llm import Doorway
    from test_transcribe_handwriting_field import Client

    data = tmp_path / "data"
    data.mkdir()
    rows = []
    for rid in ("scan-a", "scan-b"):
        pdf = tmp_path / f"{rid}.pdf"
        doc = pymupdf.open()
        doc.new_page()
        doc.save(str(pdf))
        (data / f"{rid}.txt").write_text("[p.1]\n\x01\n", encoding="utf-8")
        rows.append({"id": rid, "name": f"{rid}.pdf", "source_path": str(pdf), "pages": 1, "transcribe": "all",
                     "text_path": str(data / f"{rid}.txt")})  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    client = Client("HANDWRITING: no\nSPECIAL INTERROGATORIES, SET ONE")
    door = Doorway(ledger=Ledger(data / "usage-ledger.jsonl"), client=client, log=lambda _m: None)
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1, only=frozenset({"scan-a"}))
    early = (data / "scan-a.txt").read_text(encoding="utf-8")
    assert client.calls == 1 and "SPECIAL INTERROGATORIES" in early
    assert "\x01" in (data / "scan-b.txt").read_text(encoding="utf-8")  # not named: untouched
    assert not (data / "transcribed.json").exists()  # the full run writes it
    transcribe.run(data, door, "claude-sonnet-5", lambda _m: None, 1)
    assert client.calls == 2  # scan-b only: scan-a's page was checkpointed
    assert (data / "scan-a.txt").read_text(encoding="utf-8") == early
    assert json.loads((data / "transcribed.json").read_text()) == ["scan-a.pdf", "scan-b.pdf"]


# ---- review findings (2026-12-03): where a settlement could pick a wrong set ---------------------

ZETA = "Zeta Example"


def test_a_line_that_merely_contains_our_clients_name_is_not_ours():
    from tasks.drafting import served_page

    assert not served_page.ours("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT])
    assert served_page.ours("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT, ZETA])
    assert served_page.ours("Plaintiff GAMMA EXAMPLE", [CLIENT])
    assert not served_page.ours("", [CLIENT])


# ---- second review (2026-12-03): hold only on positive evidence of a non-client ----------------


def test_our_own_response_with_a_suffix_on_its_responding_line_is_still_ours():
    """``served_find._response`` drops a response whose RESPONDING line is not ours."""
    from tasks.drafting import served_page
    from tasks.drafting.party_lines import names_client

    assert served_page.ours("Plaintiff GAMMA EXAMPLE, JR.", [CLIENT])
    assert served_page.ours("Plaintiff, GAMMA EXAMPLE", [CLIENT])
    # Beside a party the record does not name, the line is not ours alone (a set on it is held),
    # but a response on it still names our client, so it is never dropped as the other side's.
    assert not served_page.ours("Plaintiff GAMMA EXAMPLE, County of Example", [CLIENT])
    assert names_client("Plaintiff GAMMA EXAMPLE, County of Example", [CLIENT])


@pytest.mark.parametrize(
    "line", ["Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE, JR.", "Plaintiffs, GAMMA EXAMPLE and ZETA EXAMPLE"]
)
def test_a_suffix_or_a_comma_after_the_role_never_hides_a_second_party(line):
    """MUTATION: count a line as ours when any client is found (not every word covered, in
    ``party_lines.line_sides``) and our client's response is drafted for both."""
    from tasks.drafting import served_page

    assert not served_page.ours(line, [CLIENT])
    assert served_page.ours(line, [CLIENT, ZETA])


# ---- the party line, read against the matter record (``party_lines``, 2026-12-03) -------------


@pytest.mark.parametrize(
    "line,clients,others,side",
    [
        ("Plaintiff GAMMA EXAMPLE", [CLIENT], [], "ours"),
        ("Plaintiff EXAMPLE, GAMMA Q.", [CLIENT], [], "ours"),  # surname first, a middle initial
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT, ZETA], [], "ours"),
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT], [ZETA], "joint"),  # R1 on the record
        ("Plaintiffs GAMMA EXAMPLE and ZETA EXAMPLE", [CLIENT], [], "unknown"),  # R1 off the record
        ("Defendant DELTA EXAMPLE CORPORATION, a California corporation", [CLIENT], [DEF], "theirs"),
        ("Defendant OMEGA LLC", [CLIENT], [], "unknown"),  # F2: no record party, no evidence
        ("Defendant OMEGA LLC and DOES 1 through 20, inclusive", [CLIENT], ["Omega LLC"], "theirs"),
        ("Plaintiff", [CLIENT], [], "unknown"),
        ("Plaintiff J. D.", ["John D."], ["Acme"], "unknown"),  # initials alone never name a party
    ],
)  # fmt: skip
def test_line_sides_reads_a_party_line_against_the_record(line, clients, others, side):
    """MUTATION: make ``line_sides`` return OURS when any client is found (ignoring uncovered words)
    and the R1 off-record row reads ours; THEIRS on no party found and the F2 row reads theirs."""
    from tasks.drafting.party_lines import line_sides

    assert line_sides(line, clients, others) == side


# ---- third review (2026-12-03): one test of ours, routine caption shapes, labels -----------------

JOHN = "John Doe"


@pytest.mark.parametrize(
    "line,clients,others,side",
    [
        # HIGH 1: a surname is never an initial, and no initial stands without the other side known.
        ("Defendant JOHN D.", [JOHN], ["Acme Corp."], "unknown"),
        ("Defendant J. DOE", [JOHN], [], "unknown"),
        ("Defendant J. DOE", [JOHN], ["Jim Smith"], "ours"),
        # HIGH 2: routine role words and descriptions of our own client.
        ("Defendants and Cross-Complainants JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant/Cross-Complainant JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Cross-Defendant JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Intervenor JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE dba DOE PLUMBING", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, individually and doing business as DOE PLUMBING", [JOHN], ["Acme"], "ours"),
        ("Plaintiff JANE DOE, an individual and as successor in interest to JOHN DOE, deceased",
         ["Jane Doe"], ["Acme"], "ours"),
        ("Defendant JOHN DOE, as Trustee of the DOE FAMILY TRUST", [JOHN], ["Acme"], "ours"),
        ("Real Party in Interest JOHN DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE erroneously sued as JON DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, a.k.a. JACK DOE", [JOHN], ["Acme"], "ours"),
        ("Defendant JOHN DOE, also known as JACK DOE", [JOHN], ["Acme"], "ours"),
        # ...but the phrase stops at " and ": a second responding party after it is never swallowed.
        ("Defendants JOHN DOE dba DOE PLUMBING and JANE ROE", [JOHN], ["Acme"], "unknown"),
        # LOW: a client's name inside a longer other-side name is that party's.
        ("Defendant ACME HOLDINGS CORP.", ["Acme Corp."], ["Acme Holdings Corp."], "theirs"),
        ("Defendant JOHN DOE TRUCKING", [JOHN], ["John Doe Trucking"], "theirs"),
        ("Defendant JOHN DOE", [JOHN], ["John Doe Trucking"], "ours"),
        # A line ending on "and": its second party was never read.
        ("Defendants JOHN DOE and", [JOHN], ["Acme"], "unknown"),
    ],
)  # fmt: skip
def test_line_sides_on_the_third_reviews_shapes(line, clients, others, side):
    """MUTATION: drop a role word or a description from ``party_words`` (its row reads unknown),
    the surname rule or the no-other-side rule from ``party_lines._spans`` (a held row reads ours),
    the longest-match rule from ``party_lines._found`` (a LOW row reads joint), or the dangling
    "and" rule (the last row reads ours)."""
    from tasks.drafting.party_lines import line_sides

    assert line_sides(line, clients, others) == side


def test_a_wrapped_value_never_runs_into_the_next_label():
    """MED 3. MUTATION: drop the label check in ``served_page._value`` and the SET line joins the party."""
    from tasks.drafting.served_page import _value
    from tasks.drafting.served_slice import RESPONDING

    head = "PROPOUNDING PARTY: Plaintiff JANE ROE\nRESPONDING PARTY: Defendant JOHN DOE, an individual,\nSET NO.: ONE\n"
    assert _value(RESPONDING, head) == "Defendant JOHN DOE, an individual,"
    blank = "RESPONDING PARTY: Defendants JOHN DOE and\n\nSET NO.: ONE\n"
    assert _value(RESPONDING, blank) == "Defendants JOHN DOE and"
    assert (
        _value(RESPONDING, "RESPONDING PARTY: Defendants JOHN DOE and\nJANE DOE\n")
        == "Defendants JOHN DOE and JANE DOE"
    )


# ---- the same set served on two parties is two papers, never a copy (2026-12-03) ---------------
#
# The real miss (invented values here): the other side served one form set and one special set,
# word for word, on our client and on another party. Each of ours was marked a copy of the other
# party's twin and never read; the twin was then held as not ours. Which one survived turned on the
# file order alone (the production set's twin came second, so ours was kept).


def test_a_paper_with_no_responding_line_code_can_read_is_never_a_copy():
    """Unread on either paper is no match (``served_fold._same_set``); one party read on both is."""
    from tasks.drafting import served_fold

    key = ("special_interrogatories", 1, "Defendant X", "1,2|a|b", "Plaintiff GAMMA EXAMPLE")
    assert served_fold._same_set(key, key)
    for a, b in (("", ""), ("", key[4]), (key[4], "")):
        assert not served_fold._same_set((*key[:4], a), (*key[:4], b))


# ---- a read that leaves a number empty is not a failed read (2026-12-03) -----------------------
#
# The same task held our special set with "the read did not return its values in the closed shape",
# twice: a read that left the set number or the count empty, or gave one as a word, failed whole,
# though the paper prints its SET line and numbers its own requests.


# ---- one reader of the party lines, in every shape a caption prints (2026-12-03) ---------------
#
# The real miss (invented values here): the other side's production and special sets printed
# "PROPOUNDING PARTIES" and the party with no colon, beside "RESPONDING PARTY:" with one. The asking
# line was no line, so the paper classified as nothing, was held as a title only, and the task
# stopped with no set served. The production requests also sat under "DOCUMENT PRODUCTION", a
# heading the title list does not know, after numbered definitions.


def test_a_no_colon_party_label_in_prose_is_no_party_line():
    """A sentence that opens with the words is no line: only the capitals a caption prints, or a colon."""
    from tasks.drafting import served_page

    for prose in ("Responding Party shall answer each request.\n", "RESPONDING PARTY shall answer.\n"):
        assert served_page._value(served_page._RESPONDING, prose) == ""
    # Prose in capitals (review of #4365): a possessive, a comma, an upper-case verb.
    # MUTATION: let any no-colon capitals label be a line (``(?![ \t]*[a-z:])``) and each reads as one.
    for prose in ("RESPONDING PARTY'S ATTORNEYS OF RECORD AND AGENTS\n", "RESPONDING PARTY, OMEGA SAMPLE, AND AGENTS\n",
                  "RESPONDING PARTY SHALL ANSWER EACH INTERROGATORY\n"):  # fmt: skip
        assert served_page._value(served_page._RESPONDING, prose) == "", prose
    assert served_page._value(served_page._ASKING, "PROPOUNDING PARTY Defendant OMEGA\n") == "Defendant OMEGA"
