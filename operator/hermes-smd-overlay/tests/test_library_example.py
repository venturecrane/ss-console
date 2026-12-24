"""An EXAMPLE in the firm's Document Library (2026-12-03): one of the firm's own
finished documents, accepted whole, whose wording and voice a first draft of the
kind follows. The root writer exempts this contract alone from the no-client-text
check (a finished document holds its case's words by design), keeps every base
under it, and adds examples to a slot without replacing anything. It accepts
none while the seat's ``logic_in_code.library_examples`` switch is off.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from establish_intake import library_accept as LA
from establish_intake import library_stock as S
from shared import library_ledger as L
from spec_applier import library as lib
from tests.library_fixtures import FIXED, FakeVault, docx, p, sha

SLUG = "example-firm"
NOW = "2026-12-03T17:00:00Z"
#: A finished response: a made-up party's name and facts, as a filed paper holds them.
FINISHED = docx(p("Responding party Pat Example answers Request No. 1: Admit."))
OTHER = docx(p("Responding party Pat Example answers Request No. 1: Deny."))


def _acc(data: bytes = FINISHED, **over) -> LA.Acceptance:
    base = LA.Acceptance(
        kind="discovery_response",
        attorney=None,
        file_id="f-filed",
        version="filed",
        contract=L.EXAMPLE,
        accepted_by="smd:from-firm-filing:f-filed",
        accepted_at=NOW,
        data=data,
        fixed_strings=(),
        set_type="requests_for_admission",
    )
    return replace(base, **over)


def _switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str | None) -> None:
    """The seat's customer.yaml as ``text`` (None: no file at all)."""
    path = tmp_path / "customer.yaml"
    path.unlink(missing_ok=True)
    if text is not None:
        path.write_text(text)
    for name in ("SMD_CUSTOMER_YAML_PATH", "SMD_CUSTOMER_YAML"):
        monkeypatch.setenv(name, str(path))


@pytest.fixture(autouse=True)
def examples_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _switch(tmp_path, monkeypatch, "logic_in_code:\n  library_examples: enforce\n")


def _vault(tmp_path: Path, fake: FakeVault) -> LA.Vault:
    spec_dir = tmp_path / "specs"

    def sleep(_s: float) -> None:
        lib.apply_library(s3_client=fake, bucket=fake.bucket, slug=SLUG, spec_dir=spec_dir)

    clock = iter(range(1000))
    return LA.Vault(
        fake,
        fake.bucket,
        SLUG,
        spec_dir,
        sleep_fn=sleep,
        now_fn=lambda: next(clock),
        converge_timeout=5,
    )


def _ledger(fake: FakeVault) -> L.Ledger:
    return L.parse_ledger(fake.objects[lib.ledger_key(SLUG)])


def test_a_finished_document_is_accepted_whole_as_an_example(tmp_path: Path) -> None:
    fake = FakeVault()
    out = LA.accept_file(_acc(), _vault(tmp_path, fake))
    assert out.status == "installed", out.reasons
    (e,) = _ledger(fake).examples_for("discovery_response", "requests_for_admission", None)
    assert (e.sha256, e.contract, e.set_type) == (
        sha(FINISHED),
        L.EXAMPLE,
        "requests_for_admission",
    )
    assert fake.objects[lib.copy_key(SLUG, sha(FINISHED))] == FINISHED
    assert _ledger(fake).entry_for("discovery_response", None) is None  # an example is never a base


@pytest.mark.parametrize("contract", [L.STYLES, L.MARKED])
def test_a_base_holding_the_same_words_is_still_refused_by_the_no_client_text_check(
    tmp_path: Path, contract: str
) -> None:
    fake = FakeVault()
    out = LA.accept_file(
        _acc(contract=contract, set_type=None, fixed_strings=FIXED), _vault(tmp_path, fake)
    )
    assert out.status == "rejected"
    assert any("no-client-text check" in r for r in out.reasons), out.reasons
    assert lib.ledger_key(SLUG) not in fake.objects


def test_an_example_must_still_be_a_word_package(tmp_path: Path) -> None:
    out = LA.accept_file(_acc(data=b"plain text"), _vault(tmp_path, FakeVault()))
    assert out.status == "rejected" and any("Word document package" in r for r in out.reasons)


@pytest.mark.parametrize(
    ("over", "why"),
    [
        (
            {"set_type": "requests_for_inspection"},
            "is not one a discovery_response example may name",
        ),
        (
            {"kind": "memo", "set_type": "requests_for_admission"},
            "is not one a memo example may name",
        ),
        (
            {"kind": "discovery_set", "set_type": "form_interrogatories"},
            "is not one a discovery_set example",
        ),
        (
            {"contract": L.STYLES, "fixed_strings": FIXED, "data": docx()},
            "only an example names a set type",
        ),
        ({"set_type": None}, "a discovery_response example must say which kind of set it is"),
        (
            {"kind": "discovery_set", "set_type": None},
            "a discovery_set example must say which kind of set it is",
        ),
        (
            # a demand's example is its variant's own since 2026-12-09: the bare kind takes none. Every
            # registry slot takes one since 2026-12-22 (a letter, a complaint: the workspace's lead reads them)
            {"kind": "demand_letter", "set_type": None},
            "no document of kind 'demand_letter' is drafted from an example",
        ),
    ],
)
def test_a_set_type_is_checked(tmp_path: Path, over: dict, why: str) -> None:
    out = LA.accept_file(_acc(**over), _vault(tmp_path, FakeVault()))
    assert out.status == "rejected" and any(why in r for r in out.reasons), out.reasons


def test_several_examples_join_one_slot_in_order_and_replace_nothing(tmp_path: Path) -> None:
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    base = docx()
    assert LA.accept_file(
        _acc(contract=L.STYLES, set_type=None, fixed_strings=FIXED, data=base), vault
    ).status == ("installed")
    for data, fid in ((FINISHED, "f-1"), (OTHER, "f-2"), (FINISHED, "f-1")):
        assert LA.accept_file(_acc(data=data, file_id=fid), vault).status == "installed"
    ledger = _ledger(fake)
    got = ledger.examples_for("discovery_response", "requests_for_admission", None)
    assert [e.sha256 for e in got] == [
        sha(FINISHED),
        sha(OTHER),
    ]  # the same file again is not a second
    assert ledger.entry_for("discovery_response", None).sha256 == sha(base)  # the base is untouched
    assert ledger.superseded == ()


def test_a_submission_without_a_set_type_reads_as_none() -> None:
    sub = {
        "scope": LA.SCOPE,
        "phase": "install",
        "run_id": "run-1",
        "created_at": NOW,
        "acceptance": {
            "kind": "memo",
            "attorney": None,
            "file_id": "f-memo",
            "version": "v1",
            "contract": L.EXAMPLE,
            "accepted_by": "admin@firm.example",
            "accepted_at": NOW,
            "fixed_strings": [],
            "replaces": None,
            "sha256": sha(FINISHED),
        },
    }
    acc, problems = LA.parse_submission(sub, FINISHED)
    assert problems == [] and acc is not None and acc.set_type is None and acc.contract == L.EXAMPLE


def _made(tmp_path: Path, name: str, data: bytes, set_type: str | None) -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / S.MADE).write_bytes(data)
    side = {
        "kind": "discovery_response",
        "attorney": None,
        "source_file_id": name,
        "source_version": "filed",
        "contract": L.EXAMPLE,
        "fixed_strings": [],
        "set_type": set_type,
    }
    (d / S.SIDECAR).write_text(json.dumps(side), encoding="utf-8")
    return d


def test_smd_stocks_examples_from_filed_papers_without_replace_current(tmp_path: Path) -> None:
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    base = _acc(contract=L.STYLES, set_type=None, fixed_strings=FIXED, data=docx())
    assert LA.accept_file(base, vault).status == "installed"  # the slot already holds its base
    for name, data in (("file-1", FINISHED), ("file-2", OTHER)):
        out = S.stock(_made(tmp_path, name, data, "requests_for_admission"), vault, replace_current=False,
                      check_only=False, now=NOW)  # fmt: skip
        assert out["status"] == "installed", out
    got = _ledger(fake).examples_for("discovery_response", "requests_for_admission", None)
    assert [e.accepted_by for e in got] == [
        "smd:from-firm-filing:file-1",
        "smd:from-firm-filing:file-2",
    ]


def test_a_frame_sidecars_set_type_is_not_a_slot(tmp_path: Path) -> None:
    """A styles frame's sidecar names the set type it was made from; that never
    makes the base a typed slot (only an example's set type is)."""
    d = _made(tmp_path, "frame", docx(), "requests_for_admission")
    side = json.loads((d / S.SIDECAR).read_text())
    (d / S.SIDECAR).write_text(
        json.dumps({**side, "contract": L.STYLES, "fixed_strings": list(FIXED)})
    )
    fake = FakeVault()
    out = S.stock(d, _vault(tmp_path, fake), replace_current=False, check_only=False, now=NOW)
    assert out["status"] == "installed", out
    assert _ledger(fake).entry_for("discovery_response", None).set_type is None


# ---- the hold: none is accepted until the seat's switch is an exact enforce ---------------------


@pytest.mark.parametrize(
    "text",
    [
        None,
        "client_name: Example\n",
        "logic_in_code:\n  library_examples: observe\n",
        "logic_in_code:\n  library_examples: on\n",
        "logic_in_code: [unreadable\n",
    ],
    ids=["no-file", "absent", "observe", "not-a-mode", "unparseable"],
)
def test_an_example_is_refused_and_nothing_written_until_the_switch_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str | None
) -> None:
    _switch(tmp_path, monkeypatch, text)
    fake = FakeVault()
    out = LA.accept_file(_acc(), _vault(tmp_path, fake))
    assert out.status == "rejected" and LA.EXAMPLES_HELD in out.reasons
    assert fake.objects == {}
    for check_only in (True, False):
        got = S.stock(_made(tmp_path, f"file-{check_only}", FINISHED, "requests_for_admission"),
                      _vault(tmp_path, fake), replace_current=False, check_only=check_only,
                      now=NOW)  # fmt: skip
        assert got["status"] == "rejected" and LA.EXAMPLES_HELD in got["reasons"], got
    assert fake.objects == {}


def test_a_base_is_accepted_with_the_switch_off(tmp_path: Path, monkeypatch) -> None:
    _switch(tmp_path, monkeypatch, None)
    fake = FakeVault()
    base = _acc(contract=L.STYLES, set_type=None, fixed_strings=FIXED, data=docx())
    assert LA.accept_file(base, _vault(tmp_path, fake)).status == "installed"


@pytest.mark.parametrize(
    "kind", ["memo", "complaint", "cross_complaint", "answer", "letter", "motion_package"]
)
def test_an_untyped_example_of_a_kind_with_no_set_types_is_accepted(
    tmp_path: Path, kind: str
) -> None:
    """Every registry slot takes the firm's finished paper since 2026-12-22: a complaint had no slot, so the
    firm's own filed complaints could never be stocked and three were drafted from none."""
    fake = FakeVault()
    out = LA.accept_file(_acc(kind=kind, set_type=None), _vault(tmp_path, fake))
    assert out.status == "installed", out.reasons
    assert [e.kind for e in _ledger(fake).examples_for(kind, None, None)] == [kind]


def test_a_chronology_base_and_a_finished_chronology_are_accepted_for_the_firm(
    tmp_path: Path,
) -> None:
    """``medical_chronology`` is a slot: a blanked base under ``styles`` and the firm's finished
    chronology as an untyped example, both in the firm's slot, the way a memo's are."""
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    base = _acc(
        kind="medical_chronology",
        contract=L.STYLES,
        set_type=None,
        fixed_strings=FIXED,
        data=docx(),
    )
    assert LA.accept_file(base, vault).status == "installed"
    out = LA.accept_file(_acc(kind="medical_chronology", set_type=None, file_id="f-chron"), vault)
    assert out.status == "installed", out.reasons
    ledger = _ledger(fake)
    assert ledger.entry_for("medical_chronology", None).contract == L.STYLES
    assert [e.sha256 for e in ledger.examples_for("medical_chronology", None, None)] == [
        sha(FINISHED)
    ]
    typed = LA.accept_file(_acc(kind="medical_chronology", file_id="f-typed"), vault)
    assert typed.status == "rejected"  # a chronology names no set type
    held = LA.accept_file(
        _acc(kind="medical_chronology", contract=L.STYLES, set_type=None, file_id="f-b2"), vault
    )
    assert held.status == "rejected"  # a base with the case's words is refused, as every base is


def test_the_ledgers_typed_kinds_are_the_writers() -> None:
    assert tuple(LA.EXAMPLE_SET_TYPES) == L.TYPED_EXAMPLE_KINDS
    assert set(L.TYPED_EXAMPLE_KINDS) <= set(LA.EXAMPLE_KINDS)


def test_an_example_of_a_kind_the_firms_papers_named_is_accepted(tmp_path: Path) -> None:
    """Which kinds exist is the firm's papers' to say, never a list's (2026-12-22): an example of a kind no
    registry names, well formed, is kept in its own slot and read back by it. The name here is invented."""
    fake = FakeVault()
    out = LA.accept_file(_acc(kind="notice_of_lien_example", set_type=None), _vault(tmp_path, fake))
    assert out.status == "installed", out.reasons
    got = _ledger(fake).examples_for("notice_of_lien_example", None, None)
    assert [e.kind for e in got] == ["notice_of_lien_example"]


@pytest.mark.parametrize(
    ("kind", "contract"),
    [
        (
            "Notice Of Lien",
            L.EXAMPLE,
        ),  # not a key: the reader's words are normalised before they come here
        ("../escape", L.EXAMPLE),
        ("x" * 60, L.EXAMPLE),
        (
            "demand_letter",
            L.EXAMPLE,
        ),  # a registry kind's base name keeps its own rule: its slots are its variants
        (
            "notice_of_lien_example",
            L.STYLES,
        ),  # only an example opens a slot; a base still needs a registry kind
    ],
)
def test_an_open_kind_is_only_a_well_formed_example_kind(
    tmp_path: Path, kind: str, contract: str
) -> None:
    over = {"kind": kind, "set_type": None, "contract": contract}
    if contract != L.EXAMPLE:
        over |= {"fixed_strings": FIXED, "data": docx()}
    out = LA.accept_file(_acc(**over), _vault(tmp_path, FakeVault()))
    assert out.status == "rejected", out.reasons


@pytest.mark.parametrize(
    "kind",
    [
        "discovery_responses",
        "complaints",
        "medical_chronologies",
        "demand_letters",
        "depo_outlines",
    ],
)
def test_a_spelling_of_a_registry_kind_is_refused_as_an_open_kind(
    tmp_path: Path, kind: str
) -> None:
    """FALSIFIER: an open kind spelled like a registry kind (a plural, a separator) dodged that kind's rules
    (its set type, its variant, its cap) in a slot of its own. The root, the last gate, compares one form."""
    out = LA.accept_file(_acc(kind=kind, set_type=None), _vault(tmp_path, FakeVault()))
    assert out.status == "rejected" and any("kind_is_a_registry_kind" in r for r in out.reasons), (
        out.reasons
    )


def _distinct(i: int) -> bytes:
    return docx(p(f"Finished paper number {i} of an invented firm."))


def test_a_slot_holds_three_examples_at_the_root(tmp_path: Path) -> None:
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    for i in range(LA.EXAMPLES_PER_SLOT):
        assert (
            LA.accept_file(_acc(data=_distinct(i), file_id=f"f-{i}"), vault).status == "installed"
        )
    out = LA.accept_file(_acc(data=_distinct(9), file_id="f-9"), vault)
    assert out.status == "rejected" and out.reasons[0].startswith("slot_full"), out.reasons
    again = LA.accept_file(
        _acc(data=_distinct(0), file_id="f-0"), vault
    )  # one it holds is not a fourth
    assert again.status == "installed"


def test_one_file_is_never_an_example_of_two_kinds_and_a_second_spelling_is_refused(
    tmp_path: Path,
) -> None:
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    assert (
        LA.accept_file(_acc(kind="notice_of_lien_example", set_type=None), vault).status
        == "installed"
    )
    two = LA.accept_file(_acc(kind="lien_letter_example", set_type=None), vault)
    assert two.status == "rejected" and two.reasons[0].startswith("sha_held_under_another_kind"), (
        two.reasons
    )
    spelt = LA.accept_file(_acc(kind="notices_of_lien_example", set_type=None, data=OTHER), vault)
    assert spelt.status == "rejected" and spelt.reasons[0].startswith("kind_is_a_held_kind"), (
        spelt.reasons
    )


def test_the_open_kinds_are_capped_at_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(LA, "MAX_OPEN_KINDS", 2)
    fake = FakeVault()
    vault = _vault(tmp_path, fake)
    for i, kind in enumerate(("alpha_paper_example", "beta_paper_example")):
        assert (
            LA.accept_file(_acc(kind=kind, set_type=None, data=_distinct(i)), vault).status
            == "installed"
        )
    out = LA.accept_file(_acc(kind="gamma_paper_example", set_type=None, data=_distinct(5)), vault)
    assert out.status == "rejected" and out.reasons[0].startswith("kinds_cap"), out.reasons
    held = LA.accept_file(_acc(kind="alpha_paper_example", set_type=None, data=_distinct(6)), vault)
    assert held.status == "installed"  # a kind it holds is not a new one


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
#: A form's stored answer and a tracked deletion: hidden data another matter's file carries, invented here.
_DOC_VARS = {
    "word/settings.xml": f'<w:settings xmlns:w="{_W}"><w:docVars><w:docVar w:name="Q1" w:val="Zed 9"/>'
    "</w:docVars></w:settings>"
}
_STRUCK = p("Responding party answers.").replace(
    "</w:p>",
    '<w:del w:id="1" w:author="Ivy" w:date="2020-01-01T00:00:00Z"><w:r><w:delText>Zed 9</w:delText>'
    "</w:r></w:del></w:p>",
)


@pytest.mark.parametrize(
    "data",
    [docx(p("Responding party answers."), extra_parts=_DOC_VARS), docx(_STRUCK)],
    ids=["document_variables", "tracked_deletion"],
)
@pytest.mark.parametrize("contract", [L.EXAMPLE, L.STYLES])
def test_a_file_still_carrying_hidden_data_is_refused_and_nothing_written(
    tmp_path: Path, data: bytes, contract: str
) -> None:
    """The root writer's last gate reads hidden data the filing check's way (``records_contract.borrowed``),
    for every contract: a file it accepts is never refused at filing for what it came with."""
    fake = FakeVault()
    over = {} if contract == L.EXAMPLE else {"set_type": None, "fixed_strings": FIXED}
    out = LA.accept_file(_acc(data=data, contract=contract, **over), _vault(tmp_path, fake))
    assert out.status == "rejected"
    assert any(r.startswith(LA.HIDDEN_DATA_LEFT) for r in out.reasons), out.reasons
    assert "Zed" not in " ".join(out.reasons)  # kinds of data, never a value
    assert lib.ledger_key(SLUG) not in fake.objects
