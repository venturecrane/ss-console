"""The broker reads a firm's set names by the one grammar (records_contract/set_names.py, PR #4611).

The broker runs on its own interpreter, which cannot import the records contract (entrypoint.sh
``launch_broker``: ``env -i PYTHONPATH=/opt/workspace-broker``; the broker venv installs only
requirements/broker.txt). So it carries a byte-identical copy, held here. Every reader the broker has of
which set an email names (``drafting_revise_units.set_types_named`` and, through it, ``how_named``,
``kinds_asked``, ``asked_of`` and the filed kinds; ``drafting_new_ask.asks_new``) reads that copy. Every
party, matter and file name is invented.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import drafting_revise_units as revise_units, set_names
from workspace_broker.drafting_ask_words import how_named, kinds_asked
from workspace_broker.drafting_new_ask import asks_new

ROOT = Path(__file__).resolve().parents[2]
FROGS, SROGS = set_names.FROGS, set_names.SROGS
RFAS, RFPS = set_names.RFAS, set_names.RFPS


def _contract_table() -> Any:
    """The grammar's own variant table and must-not-read list (connectors/_contract/tests/test_set_names.py),
    loaded by path: every reader runs the one table through itself."""
    path = ROOT / "connectors" / "_contract" / "tests" / "test_set_names.py"
    spec = importlib.util.spec_from_file_location("contract_set_names_table", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TABLE = _contract_table()
#: Each spelling a firm writes, and the set types it names.
VARIANTS: list[tuple[str, tuple[str, ...]]] = list(_TABLE.VARIANTS)
#: Words that look like a set and are not one.
NOT_A_SET: list[str] = list(_TABLE.NOT_A_SET)
#: The bare noun: special interrogatories in a request; of papers already filed, either interrogatories set.
BARE = ("rogs", "interrogatories", "interrogs")


def _of_filed(words: str, want: tuple[str, ...]) -> set[str]:
    """What a spelling names of papers already filed: its sets, a bare interrogatories noun either one."""
    bare = any(m.bare for m in set_names.mentions(words))
    return {SROGS, FROGS} if bare and set(want) == {SROGS} else set(want)


def _row(names: list[str], *, roles: list[str] | None = None, words: str = "") -> dict:
    roles = roles or ["draft"] * len(names)
    files = [{"name": n, "role": r} for n, r in zip(names, roles, strict=True)]
    return {"request_words": words, "delivery_json": json.dumps({"files": files})}


#: A delivery that filed the three Word sets and no form (the usual discovery to one party).
WORD_ONLY = _row(
    [
        "Special Interrogatories to Lena Ostrova, Set One.docx",
        "Requests for Admission to Lena Ostrova, Set One.docx",
        "Requests for Production to Lena Ostrova, Set One.docx",
    ],
    words="Please send the usual discovery to Lena Ostrova and Quillmark Hauling.",
)
#: One delivery per set type, each filing that set's document alone.
ONE_OF = {
    kind: _row([f"Responses to {set_names.NAMES[kind].title()}, Set One.docx"]) for kind in (FROGS, SROGS, RFAS, RFPS)
}


def test_the_broker_carries_the_contracts_set_names_byte_for_byte() -> None:
    """FALSIFIER: change one character in either file and this fails: the broker would read set names
    differently from the order that decided them."""
    contract = ROOT / "connectors" / "_contract" / "records_contract" / "set_names.py"
    broker = ROOT / "workspace_broker" / "set_names.py"
    assert broker.read_bytes() == contract.read_bytes()


@pytest.mark.parametrize(("spelling", "want"), VARIANTS)
def test_every_spelling_reads_as_its_set(spelling: str, want: tuple[str, ...]) -> None:
    """Each spelling of the grammar's table is its set to every broker reader: the kinds an email names, the
    delivery it names (2 for a delivery of a set it names, 0 for one of another), the kinds a change covers,
    and a new ask on a delivery that filed only the Word sets (new exactly when it names the form alone)."""
    ask, kinds = f"Please revise the {spelling}.", _of_filed(spelling, want)
    assert revise_units.set_types_named(ask) == kinds
    assert kinds_asked(ask) == frozenset(kinds)
    for other, row in ONE_OF.items():
        assert how_named(ask, row) == (2 if other in kinds else 0), other
    assert asks_new(f"Can you add the {spelling} to these?", [WORD_ONLY]) is (kinds == {FROGS})


@pytest.mark.parametrize("bare", BARE)
def test_a_bare_noun_of_filed_papers_names_either_interrogatories_set(bare: str) -> None:
    """A revision of form interrogatory responses is asked as "interrogatory 2.1": the bare noun reaches a
    delivery of either interrogatories set, never one of RFAs."""
    ask = f"Please revise the {bare}."
    assert revise_units.set_types_named(ask) == {SROGS, FROGS}
    assert [how_named(ask, ONE_OF[k]) for k in (FROGS, SROGS, RFAS, RFPS)] == [2, 2, 0, 0]
    assert revise_units.set_types_named(f"Fix the form {bare}.") == {FROGS}  # its type named: that set alone


@pytest.mark.parametrize("word", NOT_A_SET)
def test_a_word_that_is_no_set_names_none(word: str) -> None:
    ask = f"Please revise the {word}."
    assert revise_units.set_types_named(ask) == set()
    assert all(how_named(ask, row) == 0 for row in ONE_OF.values())
    assert asks_new(f"Can you add the {word} to these?", [WORD_ONLY]) is False


@pytest.mark.parametrize(
    "reply",
    [
        "Thanks. Please also do FROGs to both.",
        "Can you add form rogs to these?",
        "Looks good, but we also need the form interrogatories.",
        "Would you mind preparing the F-ROGs too?",
    ],
)
def test_a_reply_asking_for_a_set_never_filed_is_a_new_request(reply: str) -> None:
    """FALSIFIER: drop the never-filed rule in asks_new and "Can you add form rogs to these?" is read as a
    change to the filed Word sets (no cue word, no new party). A delivery that filed the form: not new by
    this rule (the form was filed)."""
    assert asks_new(reply, [WORD_ONLY]) is True
    with_form = _row(
        [f["name"] for f in json.loads(WORD_ONLY["delivery_json"])["files"]]
        + ["Form Interrogatories to Lena Ostrova.pdf"],
        roles=["draft", "draft", "draft", "form"],
        words=WORD_ONLY["request_words"],
    )
    if "also" not in reply:  # a cue word ("also ... FROGs") is a new ask whatever was filed, as before
        assert asks_new(reply, [with_form]) is False


@pytest.mark.parametrize(
    "reply",
    [
        "Fix RFA 5 and add FROGs.",  # changes a filed set: the revision stops on it (forms_step.revise_stop)
        "Please fix the RFAs; the FROGs can wait.",  # names a filed set
        "Change No. 3 and do the form interrogatories.",  # names an item number
        "Thanks!",
    ],
)
def test_a_reply_that_also_names_a_filed_set_or_an_item_is_not_a_new_request(reply: str) -> None:
    assert asks_new(reply, [WORD_ONLY]) is False


def test_an_answer_to_a_job_that_has_filed_nothing_names_no_set_never_filed() -> None:
    """The firm's answer to a waiting job's question (firm_answer.is_new_request: the request, no delivery)
    names the sets it wants: the never-filed rule reads only deliveries that filed something."""
    asked = [{"request_words": "Send discovery to Lena Ostrova. Don't forget the form rogs."}]
    for answer in ("Lena Ostrova", "Yes, send the form rogs too", "Just the RFAs and the FROGs, to Lena Ostrova only."):
        assert asks_new(answer, asked) is False, answer
