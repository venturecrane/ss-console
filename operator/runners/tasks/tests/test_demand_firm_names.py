"""A client's name stays out of a firm's demand settings: a file name is
excluded by its hash, and a layout takes only a name in the catalogue."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import demand_boxed_testkit as BK
from tasks.demand import firm as F, pull


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _loaded(root: Path, **selection: list[str]) -> F.DemandFirm:
    BK.make_boxed_inputs(root)
    BK.edit_config(root, lambda d: {**d, "selection": {**d["selection"], **selection}})
    return F.load(str(root))


def test_a_name_listed_by_its_hash_is_left_out_in_any_case_and_its_neighbours_stay(tmp_path):
    firm = _loaded(tmp_path, exclude_name_patterns=[], exclude_name_sha256=[_sha("demand.example")])
    names = ["Demand.Example", "DEMAND.EXAMPLE", "Demand.Example 2", "Re Demand.Example", "Demand.Examples", ""]
    docs = [{"name": n, "ext": ".pdf", "folderId": "f"} for n in names]
    assert [d["name"] for d in pull.select(docs, {"f": "/Letters"}, firm)] == names[2:]
    # The same answers as the anchored pattern it stands for.
    by_pattern = _loaded(tmp_path, exclude_name_patterns=[r"(?i)^Demand\.Example$"], exclude_name_sha256=[])
    assert [d["name"] for d in pull.select(docs, {"f": "/Letters"}, by_pattern)] == names[2:]


@pytest.mark.parametrize("bad", ["Demand.Example", "abc123", _sha("x").upper(), _sha("x") + "\n"])
def test_an_entry_that_is_not_a_sha256_is_refused(tmp_path, bad):
    with pytest.raises(F.DemandConfigError, match="exclude_name_sha256"):
        _loaded(tmp_path, exclude_name_sha256=[bad])


def test_a_name_no_layout_ever_had_is_refused(tmp_path):
    root = BK.make_boxed_inputs(tmp_path)

    def rename(data):
        data["variants"]["pre_suit"]["layout"] = "oldbox"
        return data

    BK.edit_config(root, rename)
    with pytest.raises(F.DemandConfigError, match="layout: expected one of"):
        F.load(str(root))
