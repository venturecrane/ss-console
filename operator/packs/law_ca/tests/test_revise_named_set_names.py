"""A revision request names its sets by the one grammar (records_contract/set_names.py, PR #4611).

revise/named.py kept its own table of set names; it now reads the grammar, and runs the grammar's own variant
table (connectors/_contract/tests/test_set_names.py) through itself. Every name invented.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents.revise import named
from records_contract import set_names

FROGS, SROGS = set_names.FROGS, set_names.SROGS


def _contract_table() -> Any:
    """The grammar's own variant table and must-not-read list, loaded by path."""
    path = Path(__file__).resolve().parents[3] / "connectors" / "_contract" / "tests" / "test_set_names.py"
    spec = importlib.util.spec_from_file_location("contract_set_names_table", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TABLE = _contract_table()
VARIANTS: list[tuple[str, tuple[str, ...]]] = list(_TABLE.VARIANTS)
NOT_A_SET: list[str] = list(_TABLE.NOT_A_SET)
#: The bare noun: of papers already filed, either interrogatories set.
BARE = ("rogs", "interrogatories", "interrogs")


def _of_filed(words: str, want: tuple[str, ...]) -> set[str]:
    """What a spelling names of papers already filed: its sets, a bare interrogatories noun either one."""
    bare = any(m.bare for m in set_names.mentions(words))
    return {SROGS, FROGS} if bare and set(want) == {SROGS} else set(want)


@pytest.mark.parametrize(("spelling", "want"), VARIANTS)
def test_every_spelling_reads_as_its_set(spelling: str, want: tuple[str, ...]) -> None:
    kinds = _of_filed(spelling, want)
    assert named.named_set_types(f"Please fix the answer to the {spelling}, No. 4.") == kinds
    assert named.set_type_in(f"Responses to {spelling}, Set One") == (next(iter(kinds)) if len(kinds) == 1 else None)


@pytest.mark.parametrize("bare", BARE)
def test_a_bare_noun_names_either_interrogatories_set_and_a_typed_one_wins(bare: str) -> None:
    """A form interrogatory response is asked as "interrogatory 2.1": the bare noun keeps both, as before."""
    assert named.named_set_types(f"Fix the {bare}, No. 2.1.") == {SROGS, FROGS}
    assert named.named_set_types(f"Fix the {bare} and the form rogs.") == {FROGS}
    assert named.set_type_in(f"Responses to {bare}") is None  # a title naming neither type pins none


@pytest.mark.parametrize("word", NOT_A_SET)
def test_a_word_that_is_no_set_names_none(word: str) -> None:
    assert named.named_set_types(f"Please fix the {word}.") == set()


def test_an_aside_or_a_reference_still_names_no_set() -> None:
    assert named.named_set_types("Fix No. 3 (see the FROGs).") == set()
    assert named.named_set_types("Fix No. 3, the date identified in the RFAs") == set()
