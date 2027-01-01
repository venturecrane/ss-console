"""Examples in the accepted-file ledger (2026-12-03): contract ``example``, an
optional ``set_type``, several per slot in order, never a base. A ledger with no
example reads and dumps exactly as before; the base resolver never sees one."""

from __future__ import annotations

import hashlib
import json

import pytest

from operator_connector_sdk.library import MemoryLibrary, ledger as L, resolve
from operator_connector_sdk.library.caller import (
    EXAMPLES,
    RECORD_NAME,
    add_to_record,
    examples_problems,
    needs_matter_attorney,
)
from operator_connector_sdk.library.resolver import NONE_ACCEPTED, Attorney

SHA_A = hashlib.sha256(b"a").hexdigest()
SHA_B = hashlib.sha256(b"b").hexdigest()
SHA_C = hashlib.sha256(b"c").hexdigest()


def _e(**kw) -> L.Entry:
    base = dict(
        kind="discovery_response",
        attorney=None,
        file_id="f-1",
        version="filed",
        sha256=SHA_A,
        contract=L.EXAMPLE,
        accepted_by="smd:from-firm-filing:f-1",
        accepted_at="2026-12-03T17:00:00Z",
        set_type="requests_for_admission",
    )
    base.update(kw)
    return L.Entry(**base)


def _base(**kw) -> L.Entry:
    over = dict(contract=L.STYLES, set_type=None, file_id="b-1", sha256=SHA_C, accepted_by="admin@firm.example")
    return _e(**{**over, **kw})


def test_examples_join_their_slot_in_order_and_a_repeat_changes_nothing() -> None:
    led = L.accept(L.Ledger(), _e())
    led = L.accept(led, _e(file_id="f-2", sha256=SHA_B))
    assert L.accept(led, _e()) == led
    got = led.examples_for("discovery_response", "requests_for_admission", None)
    assert [e.file_id for e in got] == ["f-1", "f-2"] and led.superseded == ()


def test_an_example_is_never_the_slots_base_and_never_replaces_it() -> None:
    led = L.accept(L.accept(L.Ledger(), _base()), _e())
    assert led.entry_for("discovery_response", None) == _base()
    led = L.accept(led, _base(version="v2", sha256=SHA_B))
    assert led.examples_for("discovery_response", "requests_for_admission", None) == (_e(),)
    assert led.entry_for("discovery_response", None).sha256 == SHA_B


def test_examples_are_kept_apart_by_set_type_and_attorney() -> None:
    led = L.Ledger()
    for e in (_e(), _e(set_type="requests_for_production", sha256=SHA_B), _e(attorney="jdoe", sha256=SHA_C)):
        led = L.accept(led, e)
    assert [e.sha256 for e in led.examples_for("discovery_response", "requests_for_admission", None)] == [SHA_A]
    assert [e.sha256 for e in led.examples_for("discovery_response", "requests_for_production", None)] == [SHA_B]
    assert [e.sha256 for e in led.examples_for("discovery_response", "requests_for_admission", "jdoe")] == [SHA_C]
    assert led.examples_for("discovery_response", None, None) == ()


def test_an_old_shape_ledger_reads_and_dumps_byte_identical() -> None:
    """A ledger written before examples (bases only, one with a chart source, one
    superseded) parses and dumps to the very bytes it was read from."""
    chart = {"from": "firm_memo", "file_id": "c-1", "sha256": SHA_B}
    led = L.accept(L.accept(L.Ledger(), _base(file_id="b-0", sha256=SHA_A)), _base(kind="memo", chart_source=chart))
    led = L.accept(led, _base(file_id="b-2", version="v2"))
    old = L.dump_ledger(led)
    doc = json.loads(old)
    assert doc["superseded"] and all("set_type" not in e for e in doc["entries"] + doc["superseded"])
    assert L.dump_ledger(L.parse_ledger(old)) == old


def test_a_ledger_with_examples_round_trips_and_one_without_dumps_as_before() -> None:
    led = L.accept(L.accept(L.Ledger(), _base()), _e())
    assert L.parse_ledger(L.dump_ledger(led)) == led
    plain = json.loads(L.dump_ledger(L.accept(L.Ledger(), _base())))
    assert all("set_type" not in e for e in plain["entries"])


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda e: {**e, "contract": "styles"}, "set_type is for an example only"),
        (lambda e: {**e, "set_type": "Requests For Admission"}, "is not a set type word"),
        (lambda e: {**e, "replaces": {"file_id": "x", "version": "v", "sha256": SHA_B}}, "must be null for an example"),
    ],
)
def test_the_validator_refuses_a_malformed_example(change, why) -> None:
    doc = json.loads(L.dump_ledger(L.accept(L.Ledger(), _e())))
    doc["entries"] = [change(doc["entries"][0])]
    assert any(why in p for p in L.validate_ledger(doc)), L.validate_ledger(doc)


def test_the_validator_still_refuses_two_bases_in_one_slot_and_allows_two_examples() -> None:
    doc = json.loads(L.dump_ledger(L.accept(L.accept(L.Ledger(), _base()), _e())))
    doc["entries"].append({**doc["entries"][1], "file_id": "f-2", "sha256": SHA_B})
    assert L.validate_ledger(doc) == []
    doc["entries"].append({**doc["entries"][0], "file_id": "b-2"})
    assert any("two accepted files" in p for p in L.validate_ledger(doc))
    doc["entries"] = doc["entries"][:2] + [doc["entries"][1]]
    assert any("the same example twice" in p for p in L.validate_ledger(doc))


def test_the_base_resolver_and_the_attorney_question_never_see_an_example(tmp_path) -> None:
    led = L.accept(L.Ledger(), _e(attorney="jdoe"))
    read = L.LedgerRead(L.OK, led, "")
    res = resolve(MemoryLibrary(), read, "discovery_response", matter_attorney=Attorney("jdoe", "J. Doe"))
    assert res.status == NONE_ACCEPTED
    assert needs_matter_attorney(read, "discovery_response") is False


def _record(tmp_path) -> None:
    (tmp_path / RECORD_NAME).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "path": "drafting_task",
                "kind": "discovery_response",
                "resolution": {"kind": "discovery_response"},
                "base": {"source": "starter", "sha256": None, "name": "", "contract": ""},
                "overridden": None,
            }
        )
    )


def test_a_record_gains_an_examples_block_and_a_malformed_one_is_refused(tmp_path) -> None:
    _record(tmp_path)
    f = {"file_id": "f-1", "version": "filed", "sha256": SHA_A, "accepted_by": "smd:x", "attorney": None}
    good = {"u1": {"source": "library", "set_type": "requests_for_admission", "files": [f], "replaced": ["ex.md"]}}
    add_to_record(tmp_path, EXAMPLES, good)
    assert json.loads((tmp_path / RECORD_NAME).read_text())[EXAMPLES] == good
    assert examples_problems({"u1": {**good["u1"], "files": []}})  # the library names its files
    assert examples_problems({"u1": {**good["u1"], "source": "firm_inputs"}})  # only the library has files
    assert examples_problems({"u1": {**good["u1"], "files": [{**f, "sha256": "x"}]}})
    with pytest.raises(ValueError):
        add_to_record(tmp_path, EXAMPLES, {"u1": {"source": "elsewhere"}})
