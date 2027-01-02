"""A first draft follows the firm's own finished document of its kind, read
from the firm's Document Library (``drafting/library_examples.py``).

An example is accepted into the library whole (ledger contract ``example``),
for a class and a set type. A unit reads its own type's examples, never
another type's; one used wins over the firm file's exemplar paths and the
record names the paths it replaced; with no example of the class the task is
exactly as before. The library is a fake (``MemoryLibrary``); every name and
every word of every example is invented.
"""

from __future__ import annotations

import ast
import io
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import docx
import pytest

from operator_connector_sdk.library.ledger import (
    TYPED_EXAMPLE_KINDS,
)
from tasks.drafting import firm_rules, set_items
from tasks.drafting.set_types import SET_TYPES
from tasks.library_setup import stock

RESPONSE, PROPOUNDED = "discovery_response", "discovery_set"
RFA, SROG = "requests_for_admission", "special_interrogatories"


@cache  # one paper per words: a docx package stamps the time it is saved
def _paper(words: str) -> bytes:
    d = docx.Document()
    d.core_properties.author = d.core_properties.last_modified_by = "Firm Staff"  # the firm's own paper
    d.add_paragraph(f"LIBRARY EXAMPLE {words}")
    d.add_paragraph(f"The invented firm's finished words for {words}.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture
def spec(tmp_path, monkeypatch) -> Path:
    s = tmp_path / "specs"
    s.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(s))
    return s


# ---- the set types the root writer accepts are the ones the task drafts -------------------------
def test_the_root_writers_example_set_types_are_the_tasks():
    src = Path(__file__).resolve().parents[3] / "hermes-smd-overlay" / "establish_intake" / "library_accept.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    node = next(
        n for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "EXAMPLE_SET_TYPES"
    )
    got = ast.literal_eval(node.value)
    assert got == {"discovery_set": tuple(set_items.WORDS), "discovery_response": tuple(SET_TYPES)}
    kinds = next(
        n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "EXAMPLE_KINDS"
    )
    assert ast.literal_eval(kinds.value) == stock.EXAMPLE_KINDS
    assert tuple(got) == TYPED_EXAMPLE_KINDS, "the ledger's typed kinds are the ones that name a set type"


# ---- stocking an example -----------------------------------------------------------------------
def test_stocking_keeps_the_filed_paper_whole_and_names_its_type():
    blob = _paper("filed")
    made, answer = stock.example_made(RESPONSE, blob, RFA)
    assert made is not None and made.data == blob and made.set_type == RFA
    assert answer == {"status": "made", "contract": "example", "set_type": RFA}


@pytest.mark.parametrize(("kind", "set_type"), [(RESPONSE, "requests_for_inspection"), ("memo", RFA)])
def test_stocking_refuses_a_set_type_the_kind_has_not(kind, set_type):
    assert stock.example_made(kind, _paper("filed"), set_type) == (
        None,
        {"status": "refused", "code": "set_type_not_for_kind"},
    )


@pytest.mark.parametrize("kind", [RESPONSE, PROPOUNDED])
def test_stocking_refuses_a_discovery_example_that_names_no_set_type(kind):
    assert stock.example_made(kind, _paper("filed"), None) == (None, {"status": "refused", "code": "set_type_required"})


@pytest.mark.parametrize("kind", ["memo", "letter", "complaint", "cross_complaint", "answer", "motion_package"])
def test_stocking_an_untyped_example_of_a_kind_with_no_set_types_is_made(kind):
    made, _ = stock.example_made(kind, _paper("filed"), None)
    assert made is not None and made.set_type is None


# A demand's example is its variant's own since 2026-12-09; a demand with no
# variant, or a name that is not a kind's key, still takes none. A kind no list
# names takes one since 2026-12-22 (test_the_open_kind_is_the_root_writers_own).
@pytest.mark.parametrize("kind", ["demand_letter", "Pleading Index"])
def test_stocking_refuses_an_example_of_a_kind_nothing_drafts_from(kind, tmp_path, monkeypatch):
    assert stock.example_made(kind, _paper("filed"), None)[1]["code"] == "kind_has_no_examples"
    paper = tmp_path / "d.docx"
    paper.write_bytes(_paper("filed"))
    monkeypatch.setattr(stock.accept_mod, "attorney_blocks", lambda _i: {})
    monkeypatch.setattr(stock.accept_mod, "identity", lambda _i: None)
    args = SimpleNamespace(
        inputs=None, kind=kind, example=True, set_type=None, layout="house", docx=str(paper),
        source_file_id="s-1", source_version="filed", attorney=None, out=str(tmp_path / "out"), allow_partial=False,
    )  # fmt: skip
    assert stock.cmd(args) == 1 and not (tmp_path / "out").exists()


def test_stocking_refuses_a_paper_the_operator_wrote(monkeypatch):
    from tasks.firmbase import adopt

    monkeypatch.setattr(adopt, "operator_authored", lambda _b: True)
    assert stock.example_made(RESPONSE, _paper("ours"), RFA)[1]["code"] == "operator_authored"


def test_the_open_kind_is_the_root_writers_own():
    """The stock's pattern for a kind no list names is the root writer's, as written (both read it as a string)."""
    src = Path(__file__).resolve().parents[3] / "hermes-smd-overlay" / "establish_intake" / "library_accept.py"
    found = {
        n.targets[0].id: n.value.value
        for n in ast.parse(src.read_text("utf-8")).body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant)
    }
    assert found["OPEN_EXAMPLE_KIND"] == stock.OPEN_EXAMPLE_KIND
    assert stock.example_kind("notice_of_lien_example") and not stock.example_kind("demand_letter")
    made, answer = stock.example_made("Notice Of Lien", b"", None)
    assert made is None and answer["code"] == "kind_has_no_examples"
