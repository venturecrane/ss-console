"""What the pages say of the rules laid for a paper: every paper worked on is brought up to all of them, not only to the
one asked about; which rule gives way, and what a paper already used keeps. One test for each instruction, by the words
that carry it."""

from __future__ import annotations

from document_deliverables.agents import PAGES


def page(name: str) -> str:
    return " ".join((PAGES / name).read_text(encoding="utf-8").split())


def test_the_lead_lays_every_paper_for_its_own_kind_and_the_person_whose_it_is() -> None:
    lead = page("lead.md")
    assert "Ask `library` for every paper the request has us work on, a new version included" in lead
    assert "by its kind and the person at the client whose paper it is" in lead


def test_a_paper_somebody_outside_the_client_signs_is_laid_for_the_clients_person_on_it() -> None:
    """Two witnesses' papers for one person at the client are one person's: both are made."""
    lead = page("lead.md")
    assert "One that a party, a witness or anyone else outside the client signs is laid for the person at the" in lead
    assert "different signers" not in lead


def test_a_signed_or_sworn_paper_is_spared_when_a_fault_is_put_right_everywhere() -> None:
    lead = page("lead.md")
    assert "or signed or sworn unless they asked for that paper to be changed" in lead
    assert "look for a signed, stamped or sent copy of the same paper under another name first" in lead
    assert "One of them left with it, except one the plan leaves as it is, or changed" in page("checker.md")


def test_the_lead_plans_one_persons_papers_of_a_kind_and_names_the_others_as_left() -> None:
    lead = page("lead.md")
    assert "Only where papers of one kind are for different people at the client, plan one person's" in lead
    assert "The others go in the plan as not made here, for the reply and `left`." in lead


def test_the_worker_brings_a_paper_up_to_every_rule_laid_for_it_and_says_so() -> None:
    worker = page("worker.md")
    assert "Bring each paper you work on up to every rule laid for it, not only the one asked about" in worker
    assert "the reply says what you changed unasked, never that anything was learned" in worker


def test_the_worker_looks_on_the_matter_before_making_a_paper_that_goes_with_another() -> None:
    worker = page("worker.md")
    assert "Where a rule has another paper go with this one, `list` the matter first" in worker
    assert "make that paper only where there is none" in worker
    assert "ask `library` for its kind before you make it, and follow the rules laid there" in worker


def test_the_worker_leaves_what_a_used_paper_states_and_the_reply_names_the_rule() -> None:
    worker = page("worker.md")
    assert "would change what a signed, sworn, filed, served or sent paper states" in worker
    assert "is left alone there unless the request asks for that change" in worker
    assert "If somebody stated the rule, the reply names it and why it was left" in worker
    assert 'one under "Learned from" is not mentioned' in worker


def test_the_persons_own_change_stands_against_a_rule_and_the_rest_of_the_paper_is_still_held_to_it() -> None:
    """Kept, it was NOT FOLLOWED; put right, it was a change dropped: no version of the paper passed."""
    worker, checker = page("worker.md"), page("checker.md")
    assert "A change the person made themselves in the paper stays as they made it, even where a rule says" in worker
    assert "for the place where the person's own change to the paper departs from the rule: say it is their" in checker
    assert "The rest of the paper is still held to the rule." in checker
    assert "A new version that dropped a change the person made is WRONG." in checker


def test_the_checker_writes_one_line_for_each_rule_for_each_paper() -> None:
    assert (
        "write one line for each rule, stated or learned, for each finished paper it is laid for, naming the paper"
        in page("checker.md")
    )


def test_a_rule_another_rule_wins_over_does_not_apply() -> None:
    checker = page("checker.md")
    assert "DOES NOT APPLY is also the mark for a rule another rule wins over, in the order rules.txt gives" in checker
    assert "say which one wins" in checker


def test_a_rule_that_would_change_what_a_used_paper_states_does_not_apply_and_the_reply_names_it() -> None:
    checker = page("checker.md")
    assert "for one that would change what a signed, sworn, filed, served or sent paper states" in checker
    assert "when the request did not ask for that change" in checker
    assert "say which paper; a reply that does not name a stated one and why is WRONG" in checker
    assert "and one that mentions a learned one is too" in checker


# -- what the other lines of the pages must not take back --------------------------------------------------------------


def test_the_checker_never_calls_a_change_a_rule_called_for_one_too_many() -> None:
    """A rule that touches every paragraph makes many changes the person did not ask for by name."""
    checker = page("checker.md")
    assert "many changes that neither the request nor a rule laid for the paper calls for are WRONG" in checker
    assert "many changes that nobody asked for are WRONG" not in checker


def test_a_paper_put_right_for_one_broken_rule_is_brought_up_to_the_others_too() -> None:
    """The plan and the check allow the same, or no version of the paper passes both."""
    assert "plainly set, or another rule laid for that paper calls for" in page("lead.md")
    assert "plainly set or another rule laid for that paper calls for, is WRONG" in page("checker.md")


def test_a_paper_that_goes_with_another_is_not_asked_for_twice() -> None:
    checker = page("checker.md")
    assert "has another paper go with this one is FOLLOWED where that paper is on the matter already" in checker
    assert "a second one nobody asked for is WRONG" in checker
