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
  else the one with a proof of service, served no earlier, is the set.

Every name, number and date is invented; the read is injected (no model).
"""

from __future__ import annotations


import pytest
from served_set_kit import CLIENT, DEF


# ---- review findings (2026-12-03): where a settlement could pick a wrong set ---------------------

ZETA = "Zeta Example"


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


# ---- the same set served on two parties is two papers, never a copy (2026-12-03) ---------------
#
# The real miss (invented values here): the other side served one form set and one special set,
# word for word, on our client and on another party. Each of ours was marked a copy of the other
# party's twin and never read; the twin was then held as not ours. Which one survived turned on the
# file order alone (the production set's twin came second, so ours was kept).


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
