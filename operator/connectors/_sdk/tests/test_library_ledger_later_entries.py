"""A later release's ledger entry is kept, not refused (2026-12-03).

A seat rolled back past the release that wrote an entry of a contract this code
does not know (here a made-up ``letterhead``), or a ``set_type`` key, must keep
drafting on its bases: the ledger still reads, the unknown entry is never read or
counted in a slot, a rewrite keeps it as written, and its copy is still named so
the spec applier does not prune it.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from operator_connector_sdk.library import ledger as L

SHA_A = hashlib.sha256(b"a").hexdigest()
SHA_B = hashlib.sha256(b"b").hexdigest()
SHA_C = hashlib.sha256(b"c").hexdigest()
#: A contract no release has: the shape a later release's word takes.
LATER = "letterhead"


def _base(**kw) -> dict:
    raw = {
        "kind": "discovery_set",
        "attorney": None,
        "file_id": "f-1",
        "version": "f-1-v1",
        "sha256": SHA_A,
        "contract": "styles",
        "accepted_by": "admin@firm.example",
        "accepted_at": "2026-12-01T17:00:00Z",
        "replaces": None,
    }
    raw.update(kw)
    return raw


def _later(**kw) -> dict:
    return _base(
        **{
            "file_id": "f-ex",
            "version": "f-ex-v1",
            "sha256": SHA_B,
            "contract": LATER,
            "set_type": "rfa",
            "accepted_by": "smd:from-firm-filing:f-ex",
            **kw,
        }
    )


def _doc(entries: list, superseded: list | None = None) -> bytes:
    doc = {"schema_version": 1, "entries": entries, "superseded": superseded or []}
    return json.dumps(doc).encode()


def test_an_unknown_contract_entry_reads_and_is_never_a_slots_entry() -> None:
    led = L.parse_ledger(_doc([_base(), _later(), _later(sha256=SHA_C, file_id="f-ex2")]))
    assert [e.file_id for e in led.entries] == ["f-1"]
    assert [r["file_id"] for r in led.others] == ["f-ex", "f-ex2"]
    assert led.entry_for("discovery_set", None).file_id == "f-1"  # type: ignore[union-attr]
    assert L.validate_ledger(json.loads(_doc([_base(), _later()]))) == []


def test_a_ledger_of_only_later_entries_reads_with_no_base() -> None:
    led = L.parse_ledger(_doc([_later()], [_later(sha256=SHA_C)]))
    assert led.entries == () and led.superseded == ()
    assert led.entry_for("discovery_set", None) is None
    assert len(led.others_superseded) == 1


def test_two_later_entries_on_one_slot_are_not_two_accepted_files() -> None:
    problems = L.validate_ledger(json.loads(_doc([_base(), _later(), _later(sha256=SHA_C)])))
    assert problems == []
    twice = L.validate_ledger(json.loads(_doc([_base(), _base(sha256=SHA_C)])))
    assert twice and "two accepted files" in twice[0], "a base slot is still unique"


def test_a_rewrite_keeps_the_later_entries_as_written() -> None:
    blob = _doc([_base(), _later()], [_later(sha256=SHA_C)])
    led = L.parse_ledger(blob)
    again = L.parse_ledger(L.dump_ledger(led))
    assert again.others == led.others and again.others_superseded == led.others_superseded
    out = json.loads(L.dump_ledger(led))
    assert out["entries"][1] == _later(), "kept key for key, set_type included"


def test_accepting_a_base_keeps_the_later_entries() -> None:
    led = L.parse_ledger(_doc([_base(), _later()]))
    acc = L.Entry(**{**_base(file_id="f-2", sha256=SHA_C), "replaces": None})
    after = L.accept(led, acc)
    assert after.entry_for("discovery_set", None).file_id == "f-2"  # type: ignore[union-attr]
    assert after.others == led.others
    assert json.loads(L.dump_ledger(after))["entries"][-1] == _later()


def test_file_shas_names_a_later_entrys_copy_and_skips_a_malformed_digest() -> None:
    led = L.parse_ledger(_doc([_base(), _later(), _later(sha256="../../x", file_id="f-bad")]))
    assert led.file_shas() == {SHA_A, SHA_B}


def test_a_set_type_key_on_a_base_is_refused_now_this_release_knows_it() -> None:
    """The release before the example contract read past a base's set_type; this one
    knows the key and holds it to an example (``test_library_examples_ledger.py``)."""
    with pytest.raises(L.LedgerInvalid) as exc:
        L.parse_ledger(_doc([_base(set_type="rfa")]))
    assert "set_type is for an example only" in str(exc.value)


def test_a_known_entry_is_still_checked_in_full() -> None:
    with pytest.raises(L.LedgerInvalid) as exc:
        L.parse_ledger(_doc([_base(sha256="nope")]))
    assert "sha256" in str(exc.value)
    with pytest.raises(L.LedgerInvalid):
        L.parse_ledger(_doc([_base(color="red")]))


@pytest.mark.parametrize("contract", [None, "", 7, [LATER]])
def test_an_entry_with_no_contract_word_is_still_invalid(contract) -> None:
    with pytest.raises(L.LedgerInvalid):
        L.parse_ledger(_doc([_base(contract=contract)]))


def test_an_acceptance_of_an_unknown_contract_is_still_refused() -> None:
    acc = L.Entry(**{**_base(contract=LATER), "replaces": None})
    with pytest.raises(L.AcceptanceInvalid):
        L.accept(L.Ledger(), acc)


def test_a_ledger_with_no_later_entry_dumps_as_before() -> None:
    led = L.parse_ledger(_doc([_base()]))
    expected = {"schema_version": 1, "entries": [_base()], "superseded": []}
    assert L.dump_ledger(led) == json.dumps(expected, indent=2, sort_keys=True).encode() + b"\n"


@pytest.mark.parametrize("word", ["Styles", "styles ", " styles", "STYLES", "style", "styles\n", "Marked", "prototype"])
def test_a_near_miss_of_a_known_contract_is_checked_and_refused_never_a_later_entry(word) -> None:
    with pytest.raises(L.LedgerInvalid) as exc:
        L.parse_ledger(_doc([_base(contract=word)]))
    assert "contract must be one of" in str(exc.value)


@pytest.mark.parametrize("word", ["Letterhead", "letterhead ", "letter-head", "1letterhead"])
def test_a_contract_that_is_not_a_lowercase_word_is_never_a_later_entry(word) -> None:
    with pytest.raises(L.LedgerInvalid):
        L.parse_ledger(_doc([_base(), _later(contract=word)]))


def test_a_digest_with_a_trailing_newline_is_not_a_sha256() -> None:
    with pytest.raises(L.LedgerInvalid):
        L.parse_ledger(_doc([_base(sha256=SHA_A + "\n")]))
    led = L.parse_ledger(_doc([_base(), _later(sha256=SHA_B + "\n")]))
    assert led.file_shas() == {SHA_A}


def test_a_ledger_holding_a_later_entry_is_still_hashable() -> None:
    led = L.parse_ledger(_doc([_base(), _later()]))
    assert hash(led) == hash(L.parse_ledger(_doc([_base(), _later()])))
