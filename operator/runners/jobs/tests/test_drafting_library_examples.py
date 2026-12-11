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
import hashlib
import io
import json
from dataclasses import replace
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import pytest

import library_testkit as lt
from operator_connector_sdk.library import EXAMPLE, STYLES, Entry, MemoryLibrary
from operator_connector_sdk.library.ledger import (
    TYPED_EXAMPLE_KINDS,
    AcceptanceInvalid,
    Ledger,
    dump_ledger,
    parse_ledger,
)
from operator_connector_sdk.library.caller import EXAMPLES, record_problems
from jobs.drafting import compose, firm_rules, library_examples as LE, library_pick, set_items
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.set_types import SET_TYPES
from jobs.library_setup import stock
from test_drafting_exemplars_by_set_type import _composes, _firm, _notes, _set_job, _text, pricing  # noqa: F401 - pytest fixture used by name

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


def _run(tmp_path: Path, firm: Any, cls: str) -> SimpleNamespace:
    data = tmp_path / "job-data"
    data.mkdir(exist_ok=True)
    return SimpleNamespace(firm=firm, cls=cls, seat=None, data=data)


def _drafter(run: SimpleNamespace, set_type: str | None, unit: str = "u1") -> compose.Drafter:
    d = run.data / unit
    d.mkdir(exist_ok=True)
    return compose.Drafter(d, None, run.firm, run.cls, "the request", [], 1, print, skeleton="SKEL", set_type=set_type)


def _attached(run: SimpleNamespace, set_type: str | None, unit: str = "u1") -> compose.Drafter:
    return LE.attach(_drafter(run, set_type, unit), run, unit)


# ---- which example ------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", list(SET_TYPES))
def test_a_response_reads_the_librarys_response_of_its_own_set_type_and_never_another(tmp_path, spec, lib, kind):
    others = [t for t in SET_TYPES if t != kind]
    lt.install(spec, *(_ex(lib, f"lib-{t}", RESPONSE, t) for t in [*others, kind]))
    ex = _attached(_run(tmp_path, _firm(tmp_path, {}), RESPONSE), kind).exemplars()
    assert "LIBRARY EXAMPLE lib-" + kind in ex
    assert not any(f"LIBRARY EXAMPLE lib-{t}\n" in ex for t in others)
    assert ex.startswith(f"=== EXEMPLAR: the firm's Document Library file lib-{kind} (the firm's own document")


@pytest.mark.parametrize("kind", list(set_items.WORDS))
def test_a_propounded_set_reads_the_librarys_set_of_its_own_type(tmp_path, spec, lib, kind):
    lt.install(spec, *(_ex(lib, f"lib-{t}", PROPOUNDED, t) for t in set_items.WORDS))
    ex = _attached(_run(tmp_path, _firm(tmp_path, {}), PROPOUNDED), kind).exemplars()
    assert f"LIBRARY EXAMPLE lib-{kind}\n" in ex
    assert [w for w in set_items.WORDS if f"lib-{w}" in ex] == [kind]


@pytest.mark.parametrize("cls", [RESPONSE, PROPOUNDED])
def test_a_discovery_example_that_names_no_set_type_is_never_accepted(spec, lib, cls):
    with pytest.raises(AcceptanceInvalid, match="set_type is required"):
        lt.install(spec, _ex(lib, "lib-any", cls, None))


def test_an_untyped_example_stands_in_for_a_typed_unit_only_where_no_example_of_its_type_is():
    """A ledger built by hand, past the checks: the falling order (library.pick) reaches an example that names
    no set type only when none of the unit's type is there, and never another type's."""
    untyped = replace(_ex(MemoryLibrary(), "lib-any", RESPONSE, SROG), set_type=None)
    typed = _ex(MemoryLibrary(), "lib-rfa", RESPONSE, RFA)
    other = _ex(MemoryLibrary(), "lib-srog", RESPONSE, SROG)
    assert LE.candidates(Ledger(entries=(untyped,)), RESPONSE, RFA, None) == [untyped]
    assert LE.candidates(Ledger(entries=(untyped, typed)), RESPONSE, RFA, None) == [typed]
    assert LE.candidates(Ledger(entries=(other,)), RESPONSE, RFA, None) == []
    assert LE.candidates(Ledger(entries=(untyped,)), RESPONSE, None, None) == [untyped]


def test_a_retired_example_is_never_picked_and_the_ledger_carrying_it_still_reads(tmp_path, spec, lib):
    """SMD retired an old example (establish_intake/library_retire.py, 2026-12-08): it sits in the ledger's
    superseded list with who, when and why, and no draft follows it; the ledger is still read."""
    kept, old = _ex(lib, "lib-kept", RESPONSE, RFA), _ex(lib, "lib-old", RESPONSE, RFA)
    mark = {"by": "Pat SMD", "at": "2026-12-08T17:00:00Z", "why": "an old format"}
    ledger = Ledger(entries=(kept,), superseded=(replace(old, retired=mark),))
    assert LE.candidates(ledger, RESPONSE, RFA, None) == [kept]
    lt.install(spec, kept)
    with_retired = parse_ledger(dump_ledger(ledger))
    assert with_retired.superseded[0].retired == mark and with_retired.entries == (kept,)


def test_the_matter_attorneys_own_example_comes_first(tmp_path, spec, lib, monkeypatch):
    lt.install(spec, _ex(lib, "lib-firm", RESPONSE, RFA), _ex(lib, "lib-own", RESPONSE, RFA, attorney="jdoe"))
    monkeypatch.setattr(library_pick, "matter_attorney_or_stop", lambda _run: SimpleNamespace(key="jdoe"))
    run = _run(tmp_path, _firm(tmp_path, {}), RESPONSE)
    assert "LIBRARY EXAMPLE lib-own\n" in _attached(run, RFA).exemplars()
    assert [f["file_id"] for f in json.loads((run.data / "u1" / LE.CHOICE).read_text())["files"]] == [
        "lib-own",
        "lib-firm",
    ]


def test_a_library_example_wins_over_the_firm_files_path_and_names_it(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-rfa", RESPONSE, RFA))
    run = _run(tmp_path, _firm(tmp_path, {RESPONSE: [(f"r-{RFA}", RFA), "r-plain"]}), RESPONSE)
    ex = _attached(run, RFA).exemplars()
    assert "LIBRARY EXAMPLE lib-rfa" in ex and "EXEMPLAR TEXT" not in ex
    choice = json.loads((run.data / "u1" / LE.CHOICE).read_text())
    assert choice["source"] == LE.LIBRARY
    assert choice["replaced"] == [f"exemplars/r-{RFA}.md", "exemplars/r-plain.md"]


def test_with_only_other_types_in_the_library_the_firm_files_own_type_is_read(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-srog", RESPONSE, SROG))
    firm = _firm(tmp_path, {RESPONSE: [(f"r-{RFA}", RFA)]})
    run = _run(tmp_path, firm, RESPONSE)
    d = _attached(run, RFA)
    assert d.library is None and _text(f"r-{RFA}") in d.exemplars() and "lib-srog" not in d.exemplars()
    assert LE.notes(run, run.data / "u1", firm.exemplar_note(RESPONSE, RFA)) == []


def test_with_nothing_of_the_type_anywhere_no_example_and_one_notes_line(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-srog", RESPONSE, SROG))
    run = _run(tmp_path, _firm(tmp_path, {}), RESPONSE)
    d = _attached(run, RFA)
    assert d.exemplars() == "" and "## EXEMPLARS" not in d.compose_system()
    assert LE.notes(run, run.data / "u1", []) == [
        "The firm's own files had no finished responses to requests for admission to model this draft on, "
        "so it follows the house style alone."
    ]


# ---- the library holds no example: today, byte for byte ---------------------------------------
@pytest.mark.parametrize("held", ["absent", "empty", "base_only", "other_class"])
def test_with_no_example_of_the_class_nothing_changes(tmp_path, spec, lib, held):
    if held in ("empty",):
        lt.state(spec, held)
    elif held == "base_only":
        lt.install(spec, lt.entry(lib, "base-1", RESPONSE, _paper("base"), contract=STYLES))
    elif held == "other_class":
        lt.install(spec, _ex(lib, "lib-memo", "memo", None))
    firm = _firm(tmp_path, {RESPONSE: [(f"r-{RFA}", RFA), "r-plain"]})
    run = _run(tmp_path, firm, RESPONSE)
    before = _drafter(run, RFA, "u0")
    after = _attached(run, RFA)
    assert after.library is None and after.exemplars() == before.exemplars()
    assert after.compose_system() == before.compose_system()
    assert not (run.data / "u1" / LE.CHOICE).exists()
    assert LE.notes(run, run.data / "u1", ["firm line"]) == ["firm line"]


# ---- reading the bytes ---------------------------------------------------------------------------
def test_a_stocked_example_is_read_from_the_seats_copy_with_no_library_call(tmp_path, spec, monkeypatch):
    m = MemoryLibrary()
    lt.install(spec, _ex(m, "lib-rfa", RESPONSE, RFA, stocked=True))

    def no_store(_seat):
        raise AssertionError("a stocked example never opens the library")

    monkeypatch.setattr(library_pick, "open_store", no_store)
    assert "LIBRARY EXAMPLE lib-rfa" in _attached(_run(tmp_path, _firm(tmp_path, {}), RESPONSE), RFA).exemplars()


def test_a_firm_accepted_example_is_read_once_the_library_still_holds_it(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-rfa", RESPONSE, RFA, stocked=False))
    assert "LIBRARY EXAMPLE lib-rfa" in _attached(_run(tmp_path, _firm(tmp_path, {}), RESPONSE), RFA).exemplars()


def test_a_missing_or_changed_copy_stops_the_job_never_the_firm_files_path(tmp_path, spec, lib):
    e = _ex(lib, "lib-rfa", RESPONSE, RFA)
    lt.install(spec, e)
    lt.spoil_copy(spec, _paper("lib-rfa"), _paper("something else"))
    run = _run(tmp_path, _firm(tmp_path, {RESPONSE: [(f"r-{RFA}", RFA)]}), RESPONSE)
    with pytest.raises(DraftingFailed, match="firm_base_unfit: the firm's document library cannot give"):
        _attached(run, RFA)


def test_a_torn_ledger_stops_the_job_as_the_base_does(tmp_path, spec, lib, monkeypatch):
    lt.install(spec, _ex(lib, "lib-rfa", RESPONSE, RFA))
    (spec / "library" / "accepted.json").write_bytes(b"{}")
    asked = []
    monkeypatch.setattr(library_pick, "pick_base", lambda run: asked.append(run))
    run = _run(tmp_path, _firm(tmp_path, {}), RESPONSE)
    with pytest.raises(DraftingFailed, match="firm_base_unfit"):
        _attached(run, RFA)
    assert asked == [run]  # the base's own stop is tried first, word for word


def test_the_choice_is_kept_so_a_resumed_unit_reads_the_same_files(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-first", RESPONSE, RFA))
    run = _run(tmp_path, _firm(tmp_path, {}), RESPONSE)
    first = _attached(run, RFA).exemplars()
    lt.install(spec, _ex(lib, "lib-first", RESPONSE, RFA), _ex(lib, "lib-later", RESPONSE, RFA))
    again = _attached(run, RFA).exemplars()
    assert again == first and "lib-first" in again


# ---- the record and the notes ------------------------------------------------------------------
def test_the_record_names_every_units_files_and_the_paths_they_replaced(tmp_path, spec, lib):
    lt.install(spec, _ex(lib, "lib-rfa", RESPONSE, RFA), _ex(lib, "lib-srog", RESPONSE, SROG))
    run = _run(tmp_path, _firm(tmp_path, {RESPONSE: ["r-plain"]}), RESPONSE)
    _attached(run, RFA, "u-rfa")
    _attached(run, SROG, "u-srog")
    rec = {"schema_version": 1, "path": "drafting_job", "kind": RESPONSE, "resolution": {"kind": RESPONSE},
           "base": {"source": "starter", "sha256": None, "name": "", "contract": ""}, "overridden": None}  # fmt: skip
    (run.data / "library-resolution.json").write_text(json.dumps(rec))
    line = LE.notes(run, run.data / "u-rfa", [])
    assert line == [
        "Written in the wording and voice of the firm's own responses to requests for admission from its Document Library."
    ]
    got = json.loads((run.data / "library-resolution.json").read_text())
    assert record_problems(got) == []
    assert set(got[EXAMPLES]) == {"u-rfa", "u-srog"}
    rfa = got[EXAMPLES]["u-rfa"]
    assert rfa["files"][0]["file_id"] == "lib-rfa" and rfa["replaced"] == ["exemplars/r-plain.md"]
    assert rfa["files"][0]["sha256"] == hashlib.sha256(_paper("lib-rfa")).hexdigest()
    assert "lib-rfa" not in " ".join(line)  # the notes never name another matter's paper


# ---- a whole job ---------------------------------------------------------------------------------
def test_a_set_job_composes_from_the_librarys_example_of_its_type(tmp_path, pricing, monkeypatch, spec, lib):
    lt.install(spec, _ex(lib, "lib-srog", PROPOUNDED, SROG), _ex(lib, "lib-rfa", PROPOUNDED, RFA))
    r, v, client = _set_job(tmp_path, pricing, [("p-srog", SROG)], monkeypatch)
    assert v.outcome == "delivered", (v.stage, v.reason)
    composes = _composes(client)
    assert composes and all("LIBRARY EXAMPLE lib-srog" in s and "lib-rfa" not in s for s in composes)
    assert not any("EXEMPLAR TEXT P-SROG" in s for s in composes)  # the library wins over the firm file
    assert (
        "Written in the wording and voice of the firm's own special interrogatories from its Document Library."
        in _notes(r)
    )
    rec = lt.record(r.data)
    assert [b["files"][0]["file_id"] for b in rec[EXAMPLES].values()] == ["lib-srog"]


def test_a_set_job_with_no_example_of_the_class_is_unchanged(tmp_path, pricing, monkeypatch, spec, lib):
    lt.install(spec, _ex(lib, "lib-memo", "memo", None))
    r, v, client = _set_job(tmp_path, pricing, [("p-srog", SROG)], monkeypatch)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert all("EXEMPLAR TEXT P-SROG" in s for s in _composes(client))
    assert EXAMPLES not in lt.record(r.data) and not list(r.data.rglob(LE.CHOICE))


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


def test_stocking_an_untyped_example_of_a_kind_with_no_set_types_is_made():
    made, _ = stock.example_made("memo", _paper("filed"), None)
    assert made is not None and made.set_type is None


# A demand's example is its variant's own since 2026-12-09 (test_demand_firm_example_format.py); a
# demand with no variant, or a plain letter, still takes none.
@pytest.mark.parametrize("kind", ["letter", "demand_letter"])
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
