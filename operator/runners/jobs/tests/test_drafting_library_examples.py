"""A first draft follows the firm's own finished document of its kind, read
from the firm's Document Library (``drafting/library_examples.py``).

An example is accepted into the library whole (ledger contract ``example``),
for a class and a set type. A unit reads its own type's examples, never
another type's; one used wins over the firm file's exemplar paths and the
record names the paths it replaced; with no example of the class the job is
exactly as before. The library is a fake (``MemoryLibrary``); every name and
every word of every example is invented.
"""

from __future__ import annotations

import ast
import io
import zipfile
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import docx
import pytest

import library_testkit as lt
from operator_connector_sdk.library import EXAMPLE, Entry, MemoryLibrary
from operator_connector_sdk.library.ledger import (
    TYPED_EXAMPLE_KINDS,
    AcceptanceInvalid,
)
from jobs.drafting import firm_rules, library_pick, set_items
from jobs.drafting.set_types import SET_TYPES
from jobs.library_setup import stock
from test_drafting_exemplars_by_set_type import _composes, _firm, _text, pricing  # noqa: F401 - pytest fixture used by name

RESPONSE, PROPOUNDED = "discovery_response", "discovery_set"
RFA, SROG = "requests_for_admission", "special_interrogatories"
STOCKED = "smd:from-firm-filing"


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


@pytest.fixture
def lib(monkeypatch) -> MemoryLibrary:
    m = MemoryLibrary()
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: m)
    return m


def _ex(lib: MemoryLibrary, fid: str, cls: str, set_type: str | None, *, attorney=None, stocked=True) -> Entry:
    e = lt.entry(lib, fid, cls, _paper(fid), attorney=attorney)
    by = f"{STOCKED}:{fid}" if stocked else "admin@firm.example"
    return replace(e, contract=EXAMPLE, set_type=set_type, accepted_by=by)


# ---- which example ------------------------------------------------------------------------------


@pytest.mark.parametrize("cls", [RESPONSE, PROPOUNDED])
def test_a_discovery_example_that_names_no_set_type_is_never_accepted(spec, lib, cls):
    with pytest.raises(AcceptanceInvalid, match="set_type is required"):
        lt.install(spec, _ex(lib, "lib-any", cls, None))


# ---- the library holds no example: today, byte for byte ---------------------------------------


# ---- reading the bytes ---------------------------------------------------------------------------


# ---- the record and the notes ------------------------------------------------------------------


# ---- a whole job ---------------------------------------------------------------------------------


def test_an_example_of_the_same_file_is_not_in_the_bases_acceptance_chain(spec, lib):
    """Layout precedence reads who accepted the base file and when; the same file
    also accepted as an example is not a later acceptance of the base."""
    from jobs.drafting import layout_facts

    base = lt.entry(lib, "f-base", "discovery_set", _paper("base"))
    lt.install(
        spec,
        base,
        replace(
            base, contract=EXAMPLE, set_type=RFA, accepted_by=f"{STOCKED}:f-base", accepted_at="2026-12-02T10:00:00Z"
        ),
    )
    assert layout_facts._chain(spec, "f-base") == ((base.accepted_by, base.accepted_at),)


# ---- the set types the root writer accepts are the ones the job drafts -------------------------
def test_the_root_writers_example_set_types_are_the_jobs():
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
    assert made is not None and made.set_type == RFA
    # Kept whole: its words and look byte for byte; only hidden data of its matter goes (firmbase.library_clean).
    from jobs.firmbase import library_clean, library_hidden

    assert made.data == library_clean(blob) and library_hidden(made.data) == []
    with zipfile.ZipFile(io.BytesIO(blob)) as a, zipfile.ZipFile(io.BytesIO(made.data)) as b:
        assert all(a.read(n) == b.read(n) for n in ("word/document.xml", "word/styles.xml"))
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
    from jobs.firmbase import adopt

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
