"""shared/rule_reading.py: what the model is shown, and what code lets its answer be. No test calls a model."""

from __future__ import annotations

import json

import pytest
from core.knowledge_base import wording_rules_store

from shared import reply_reader, rule_reading, stated_rules
from tests.reply_reader import rule_run

OWN = "Hi,\n\nThings I do not want in demand letters\n- Bold headings\n"
ITEM = {
    "rule": "Do not bold the headings.",
    "proof": ["Things I do not want in demand letters", "- Bold headings"],
    "about": "layout",
    "kinds": ["demand_letter"],
    "whose": "sender",
    "reader": "adjuster",
}
THEIRS = [
    {"id": "9a000001", "text": "Date it on the right.", "how": "stated"},
    {"id": "9a000002", "text": "Use short headings.", "how": "learned"},
]
UNREAD = rule_reading.Reading(rule_reading.UNREAD)


@pytest.fixture
def model(monkeypatch):
    """``reply_reader.call`` with the test's own answer; ``asked`` keeps what it was given."""

    class Model:
        says: object = {"answer": "right", "why": ""}

        def __init__(self):
            self.asked: list = []

        def call(self, message, prompt):
            self.asked.append((message, prompt))
            if isinstance(self.says, Exception):
                raise self.says
            return self.says if isinstance(self.says, str) else json.dumps(self.says)

    made = Model()
    monkeypatch.setattr(reply_reader, "call", made.call)
    return made


def _shown(model) -> dict[str, str]:
    """The parts of what the model was last shown, by name."""
    parts = model.asked[-1][0].split("\n\n")
    return dict(p.split("\n", 1) for p in parts)


def test_the_model_sees_the_email_the_rule_its_proof_and_only_that_persons_items(model):
    assert rule_reading.read(OWN, ITEM, THEIRS) == rule_reading.Reading(rule_reading.RIGHT)
    assert model.asked[0][1] == rule_reading.PROMPT
    shown = _shown(model)
    assert set(shown) == {"EMAIL", "HOW", "RULE", "PROOF", "COVERS", "THEIR ITEMS"}
    assert shown["EMAIL"] == "Hi,\nThings I do not want in demand letters\n- Bold headings"
    assert (shown["HOW"], shown["RULE"]) == ("stated", ITEM["rule"])
    assert shown["PROOF"] == "- Things I do not want in demand letters\n- - Bold headings"
    assert json.loads(shown["COVERS"]) == {
        "about": "how they are written",
        "documents": "demand letters",
        "whose": "the sender's own",
        "written to": "an adjuster",
        "matters": "every matter",
    }
    want = "1: (stated) Date it on the right.\n2: (learned) Use short headings."
    assert shown["THEIR ITEMS"] == want


def test_the_model_is_told_what_each_of_their_items_covers_when_that_is_known(model):
    """FALSIFIER: shown words alone, it answered that one attorney's rule replaces the whole firm's."""
    covers = {"kinds": ["demand_letter"], "whose": "Blake Orr", "matter": "9001"}
    rule_reading.read(OWN, ITEM, [{**THEIRS[0], "covers": covers}, THEIRS[1]])
    first, second = _shown(model)["THEIR ITEMS"].split("\n")
    assert first.startswith("1: (stated; covers {") and first.endswith("}) Date it on the right.")
    for part in ('"demand letters"', '"Blake Orr"', '"anybody"', '"this one alone"'):
        assert part in first
    assert second == "2: (learned) Use short headings."


@pytest.mark.parametrize("kinds", [[], ["demand_letter"]])
def test_how_to_work_with_a_person_covers_everything_made_for_them(model, kinds):
    """FALSIFIER: it was shown as how one kind of document is written, and read as wrong or no rule."""
    rule_reading.read(OWN, {**ITEM, "about": stated_rules.ABOUT_PERSON, "kinds": kinds}, [])
    covers = json.loads(_shown(model)["COVERS"])
    assert covers["about"] == "how the assistant works with this person"
    assert covers["documents"] == "every reply and document made for this person"
    assert f'"about" is "{covers["about"]}"' in rule_reading.PROMPT.read_text("utf-8")


def test_every_part_the_model_is_shown_is_named_in_its_prompt(model):
    rule_reading.read("", {**ITEM, "how": "learned", "matter": "9001"}, [])
    prompt = rule_reading.PROMPT.read_text("utf-8")
    shown = _shown(model)
    assert all(f"- {name}:" in prompt for name in shown)
    assert shown["HOW"] == "learned" and shown["THEIR ITEMS"] == "(none)"
    assert json.loads(shown["COVERS"])["matters"] == "this one alone"
    assert "changed the document and wrote nothing" in shown["EMAIL"]
    emails = wording_rules_store.kinds_said([wording_rules_store.OPERATOR_EMAILS])
    assert emails in prompt


@pytest.mark.parametrize(
    ("more", "said"),
    [
        (
            {
                "changed": "CHANGED, body 2: Facts NOW: What happened",
                "evidence": [{"kind": "edit"}],
            },
            f"{rule_reading.CHANGED}\nCHANGED, body 2: Facts NOW: What happened",
        ),
        ({"evidence": [{"kind": "asked"}]}, rule_reading.ASKED),
        ({"evidence": [{"kind": "said"}]}, None),
        ({}, None),
    ],
)
def test_the_model_is_shown_what_a_lesson_nobody_stated_came_from(model, more, said):
    """FALSIFIER: an edit has no words of theirs, so without its lines the reading judges the rule against nothing."""
    rule_reading.read("", {**ITEM, "proof": [], "how": "learned", **more}, [])
    shown = _shown(model)
    assert shown.get("LEARNED FROM") == said
    assert all(f"- {name}:" in rule_reading.PROMPT.read_text("utf-8") for name in shown)
    rule_reading.read(OWN, {**ITEM, **more}, [])
    assert "LEARNED FROM" not in _shown(model), "a stated rule is read as it always was"


@pytest.mark.parametrize(
    ("reader", "said"),
    [("adjuster", "an adjuster"), ("board_members", "board members"), (None, "anybody")],
)
def test_the_reader_is_said_as_a_person_says_it_whoever_the_seat_lists(model, reader, said):
    """FALSIFIER: a reader of the seat's own list was shown as ``board_members``."""
    rule_reading.read(OWN, {**ITEM, "reader": reader}, [])
    assert json.loads(_shown(model)["COVERS"])["written to"] == said


@pytest.mark.parametrize("about", ["files", "something_else"])
def test_the_model_is_told_a_rule_is_not_about_how_they_are_written(model, about):
    """FALSIFIER: "save each and email a copy to Robin", declared as files, was kept and no copy ever went."""
    rule_reading.read(OWN, {**ITEM, "about": about}, [])
    said = json.loads(_shown(model)["COVERS"])["about"]
    assert said == rule_reading.ABOUT[about] != "how they are written"


@pytest.mark.parametrize(
    ("says", "want"),
    [
        ("not_a_rule", ("not_a_rule", "", "")),
        ("same_as 1", ("same_as", "9a000001", "")),
        ("replaces 2", ("replaces", "9a000002", "")),
        ("wrong", ("wrong", "", "Say it is for memos.")),
    ],
)
def test_each_answer_it_may_give_comes_back_with_the_item_it_names(model, says, want):
    model.says = {"answer": says, "why": "Say it  is\nfor memos."}
    got = rule_reading.read(OWN, ITEM, THEIRS)
    assert (got.answer, got.rule_id, got.why) == want
    assert got.said == " ".join(w for w in want[:2] if w), "as the broker is handed it"


@pytest.mark.parametrize(
    "says",
    [
        RuntimeError("at its cap"),
        "yes",
        {"answer": "yes"},
        {"answer": "same", "lines": []},
        {"answer": "wrong", "why": " "},
        {"answer": "same_as"},
        {"answer": "same_as 0"},
        {"answer": "same_as 3"},
        {"answer": "replaces 9a000001"},
        {"answer": "replaces 1 and 2"},
        {"answer": ["right"]},
        {"why": "x"},
    ],
)
def test_anything_but_a_whole_answer_about_their_own_items_is_unread(model, says):
    model.says = says
    assert rule_reading.read(OWN, ITEM, THEIRS) == UNREAD


@pytest.mark.parametrize(("n", "want"), [(1, "not_a_rule"), (2, "replaces")])
def test_a_learned_item_never_replaces_a_stated_one(model, n, want):
    model.says = {"answer": f"replaces {n}"}
    assert rule_reading.read(OWN, {**ITEM, "how": "learned"}, THEIRS).answer == want


def test_an_email_past_the_limit_is_not_sent_to_the_model(model):
    long = "a" * (reply_reader.MAX_REPLY_CHARS + 1)
    assert rule_reading.read(long, ITEM, []) == UNREAD and model.asked == []


def test_every_saved_case_is_one_the_operator_could_send():
    """Its proof is their words, and the answer wanted is one the reader may give for the items it shows."""
    ids = [case["id"] for case in rule_run.cases()]
    assert len(set(ids)) == len(ids)
    for case in rule_run.cases():
        email = "\n".join(case["email"])
        assert all(stated_rules.own_words(p, email) for p in case["proof"]), case["id"]
        answer = json.dumps({"answer": case["want"], "why": case["why"]})
        got = rule_reading.checked(answer, rule_run.theirs(case), case.get("how"))
        assert got.said == rule_run.wanted(case), case["id"]
