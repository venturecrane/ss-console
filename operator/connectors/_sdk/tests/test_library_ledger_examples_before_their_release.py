"""The drafting lane's "example" entries, read by a release from before that contract.

A seat rolled back past the release that accepts examples reads each one, typed
or not, as a later release's entry: kept as written, never a base and never a
refusal of the whole ledger. The release that knows the contract replaces this
file with its own checks.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from operator_connector_sdk.library import ledger as L

SHA_A = hashlib.sha256(b"a").hexdigest()
SHA_B = hashlib.sha256(b"b").hexdigest()


def _raw(**kw) -> dict:
    raw = {
        "kind": "discovery_response",
        "attorney": None,
        "file_id": "f-1",
        "version": "filed",
        "sha256": SHA_A,
        "contract": "styles",
        "accepted_by": "admin@firm.example",
        "accepted_at": "2026-12-01T17:00:00Z",
        "replaces": None,
    }
    raw.update(kw)
    return raw


@pytest.mark.parametrize("set_type", ["requests_for_admission", None, "absent"])
def test_an_example_typed_or_not_is_kept_and_never_the_slots_base(set_type) -> None:
    ex = _raw(file_id="f-ex", sha256=SHA_B, contract="example", set_type=set_type)
    if set_type == "absent":
        del ex["set_type"]
    blob = json.dumps({"schema_version": 1, "entries": [_raw(), ex], "superseded": []}).encode()
    led = L.parse_ledger(blob)
    assert led.others == (ex,)
    assert led.entry_for("discovery_response", None).file_id == "f-1"  # type: ignore[union-attr]
    assert json.loads(L.dump_ledger(led))["entries"][-1] == ex
