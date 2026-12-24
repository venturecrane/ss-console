"""The kinds-list modules are in sync with operator/contracts/document-kinds.yaml.

operator/bin/gen-kinds-list.py writes one stdlib module per tree (the overlay's
``shared`` package, which the seat image also copies into the workspace broker,
and the jobs runner) from the one list of document kinds. This is the CI guard
that a kind added to the yaml reaches every copy, that nobody edits a copy by
hand, and that the generated values read back as the yaml declares them.

Run::

    cd operator && python3 -m pytest bin/tests/test_kinds_list_generation.py -v
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from bin.lib import kinds_list_gen as gen

ROOT = gen.repo_root()


def _cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_kinds_list_under_test", ROOT / gen.GENERATOR)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module(text: str, tmp_path: Path, name: str) -> ModuleType:
    path = tmp_path / f"{name}.py"
    path.write_text(text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_outputs_are_in_sync() -> None:
    assert _cli().main(["gen-kinds-list.py", "--check"]) == 0


def test_every_copy_is_the_same_module() -> None:
    assert len({(ROOT / rel).read_bytes() for rel in gen.PYTHON_RELS}) == 1


def test_a_hand_edit_to_a_copy_fails_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for rel in (gen.CONTRACT_REL, *gen.PYTHON_RELS):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    monkeypatch.setattr(gen, "repo_root", lambda: tmp_path)
    cli = _cli()
    assert cli.main(["gen-kinds-list.py", "--check"]) == 0
    jobs = tmp_path / gen.PYTHON_RELS[1]
    jobs.write_text(jobs.read_text(encoding="utf-8").replace('    "answer",\n', "", 1), encoding="utf-8")
    assert cli.main(["gen-kinds-list.py", "--check"]) == 1
    assert cli.main(["gen-kinds-list.py"]) == 0
    assert cli.main(["gen-kinds-list.py", "--check"]) == 0


def test_the_generated_module_reads_back_the_yaml(tmp_path: Path) -> None:
    doc = yaml.safe_load((ROOT / gen.CONTRACT_REL).read_text(encoding="utf-8"))
    mod = _module((ROOT / gen.PYTHON_RELS[0]).read_text(encoding="utf-8"), tmp_path, "kinds_list_read")
    assert mod.KEYS == tuple(k["key"] for k in doc["kinds"])
    assert mod.keys() == mod.KEYS
    assert mod.RULES_ORDER == tuple(doc["rules_order"])
    assert mod.SAID == {k["key"]: tuple(k["said"]) for k in doc["kinds"]}
    assert mod.PRODUCED_BY == {k["key"]: tuple(k["produced_by"]) for k in doc["kinds"]}
    assert mod.RULES_READ_BY == {p: tuple(xs) for p, xs in doc["rules_read_by"].items()}


def test_every_rules_reader_the_yaml_names_exists() -> None:
    doc = yaml.safe_load((ROOT / gen.CONTRACT_REL).read_text(encoding="utf-8"))
    for producer, paths in doc["rules_read_by"].items():
        for rel in paths:
            assert (ROOT / "operator" / rel).is_file(), f"{producer}: {rel}"


def test_an_unlisted_kind_is_a_value_said_as_its_name(tmp_path: Path) -> None:
    mod = _module((ROOT / gen.PYTHON_RELS[0]).read_text(encoding="utf-8"), tmp_path, "kinds_list_unlisted")
    assert mod.UNLISTED == "unlisted"
    assert mod.is_listed(mod.KEYS[0])
    assert not mod.is_listed("site_survey_report")
    assert not mod.is_listed(None)
    assert mod.said("site_survey_report") == ("site survey report", "site survey report")
    assert mod.said(mod.UNLISTED) == ("unlisted", "unlisted")
    assert mod.said(None) == ("unlisted", "unlisted")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda d: d["kinds"][0].pop("said"), "said must be"),
        (lambda d: d["kinds"][0].__setitem__("said", ["one"]), "said must be"),
        (lambda d: d["rules_order"].pop(), "rules_order"),
        (lambda d: d["rules_order"].append(d["rules_order"][0]), "rules_order"),
        (lambda d: d["kinds"].append(dict(d["kinds"][0])), "repeated"),
        (lambda d: d["rules_read_by"].pop("workspace_lead"), "workspace_lead"),
    ],
)
def test_a_malformed_registry_is_refused(change, why: str) -> None:
    doc = yaml.safe_load((ROOT / gen.CONTRACT_REL).read_text(encoding="utf-8"))
    change(doc)
    with pytest.raises(gen.ContractError, match=why):
        gen.parse(doc)
