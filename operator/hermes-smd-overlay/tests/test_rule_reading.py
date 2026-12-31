"""shared/rule_reading.py: what the model is shown, and what code lets its answer be. No test calls a model."""

from __future__ import annotations

import json

import pytest

from shared import reply_reader, rule_reading, stated_rules
from tests.reply_reader import rule_run

OWN = "Hi,\n\nThings I do not want in demand letters\n- Bold headings\n"
DECLARED = {
    "about": "layout",
    "doc_kinds": ["demand_letter"],
    "whose": "sender",
    "reader": "adjuster",
}


@pytest.fixture
def model(monkeypatch):
    """``reply_reader.call`` with the test's own answer; ``asked`` keeps what it was given."""

    class Model:
        says: object = {"answer": "same", "lines": []}
        asked: list = []

        def call(self, message, prompt):
            self.asked.append((message, prompt))
            if isinstance(self.says, Exception):
                raise self.says
            return self.says if isinstance(self.says, str) else json.dumps(self.says)

    made = Model()
    made.asked = []
    monkeypatch.setattr(reply_reader, "call", made.call)
    return made


def test_the_model_sees_their_lines_the_rule_and_what_it_covers(model):
    assert rule_reading.read(OWN, "Bold headings", DECLARED) == (rule_reading.SAME, [])
    [(message, prompt)] = model.asked
    assert prompt == rule_reading.PROMPT
    email, rest = message.split("\n\nRULE\n")
    rule, covers = rest.split("\n\nCOVERS\n")
    assert email == ("EMAIL\n1: Hi,\n2: Things I do not want in demand letters\n3: - Bold headings")
    assert rule == "Bold headings"
    assert json.loads(covers) == {
        "about": "how they are written",
        "documents": "demand letters",
        "whose": "the sender's own",
        "written to": "an adjuster",
    }


def test_the_model_is_told_when_only_the_rules_words_say_which_documents(model):
    rule_reading.read(OWN, "Bold headings", {**DECLARED, "doc_kinds": ["named_in_the_rule"]})
    [(message, prompt)] = model.asked
    covers = json.loads(message.split("\n\nCOVERS\n")[1])
    assert (
        covers["documents"] in prompt.read_text("utf-8")
        and covers["documents"] == "the documents the rule itself names"
    )


@pytest.mark.parametrize("about", ["files", "something_else"])
def test_the_model_is_told_a_rule_is_not_about_how_they_are_written(model, about):
    """FALSIFIER: "save each and email a copy to Robin", declared as files, was kept and no copy ever went."""
    rule_reading.read(OWN, "Bold headings", {**DECLARED, "about": about})
    [(message, _prompt)] = model.asked
    said = json.loads(message.split("\n\nCOVERS\n")[1])["about"]
    assert said == rule_reading.ABOUT[about] != "how they are written"


def test_missing_gives_the_lines_as_they_wrote_them(model):
    model.says = {"answer": "missing", "lines": [2]}
    assert rule_reading.read(OWN, "Bold headings", DECLARED) == (
        rule_reading.MISSING,
        ["Things I do not want in demand letters"],
    )


@pytest.mark.parametrize(
    "says",
    [
        RuntimeError("at its cap"),
        "yes",
        {"answer": "yes", "lines": []},
        {"answer": "missing", "lines": []},
        {"answer": "missing", "lines": [4]},
        {"answer": "missing", "lines": [0]},
        {"answer": "missing", "lines": ["2"]},
        {"lines": [1]},
    ],
)
def test_anything_but_a_whole_answer_is_unread(model, says):
    model.says = says
    assert rule_reading.read(OWN, "Bold headings", DECLARED) == (rule_reading.UNREAD, [])


def test_an_email_past_the_limit_is_not_sent_to_the_model(model):
    long = "a" * (reply_reader.MAX_REPLY_CHARS + 1)
    assert rule_reading.read(long, "a", DECLARED)[0] == rule_reading.UNREAD and model.asked == []


def test_every_saved_case_is_one_the_operator_could_send():
    """Its pieces stand in the email in order, and a missing one names lines the pieces do not all have."""
    for case in rule_run.cases():
        email = "\n".join(case["email"])
        assert stated_rules.own_words(case["quote"], email), case["id"]
        assert bool(case.get("lines")) == (case["want"] == rule_reading.MISSING), case["id"]
        assert all(1 <= n <= len(case["email"]) for n in case.get("lines", [])), case["id"]
