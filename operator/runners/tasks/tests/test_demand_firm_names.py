"""Two rules that keep a client's name out of a firm's demand settings: a file
name excluded by its hash, and a layout's former name read as its present one."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

import demand_boxed_testkit as BK
from tasks.demand import firm as F, house_boxed, pull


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


@pytest.mark.parametrize("default", [True, False])
def test_a_layouts_former_name_loads_the_same_firm_and_writes_the_same_document(tmp_path, monkeypatch, default):
    """The former name is held as a hash, so a stand-in takes its place here."""
    monkeypatch.setattr(F, "FORMER_LAYOUTS", {_sha("oldbox"): "boxed"})

    def rename(data):
        variants = data["variants"] if default else data["formats"]["boxed"]
        assert variants["pre_suit"]["layout"] == "boxed"
        variants["pre_suit"]["layout"] = "oldbox"
        return data

    root = BK.make_boxed_inputs(tmp_path / "in", default=default)
    now = F.load(str(root))
    BK.edit_config(root, rename)
    before = F.load(str(root))
    assert "oldbox" in (root / F.CONFIG_NAME).read_text(encoding="utf-8")
    assert before.data == now.data and "oldbox" not in str(before.data)

    def words(firm: F.DemandFirm, out: Path) -> bytes:
        chosen = firm.select("pre_suit", firm.attorney_for("Gamma Counsel"))
        path, _notes = house_boxed.render(
            BK.BOXED_DRAFT,
            chosen.input_path("house_reference"),
            out,
            variant=chosen.variant,
            signature=chosen.get("format", "firm_signature"),
            signer=chosen.attorney["signer"],
            signer_title=chosen.attorney["title"],
            author="Example",
        )
        with zipfile.ZipFile(path) as z:
            return z.read("word/document.xml")

    assert words(before, tmp_path / "a") == words(now, tmp_path / "b")


def test_a_name_no_layout_ever_had_is_refused(tmp_path):
    root = BK.make_boxed_inputs(tmp_path)

    def rename(data):
        data["variants"]["pre_suit"]["layout"] = "oldbox"
        return data

    BK.edit_config(root, rename)
    with pytest.raises(F.DemandConfigError, match="layout: expected one of"):
        F.load(str(root))
