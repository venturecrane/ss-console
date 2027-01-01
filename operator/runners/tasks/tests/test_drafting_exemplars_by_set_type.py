"""A first draft learns its format and voice from the firm's own finished
document of the same kind (``drafting/exemplars.py``).

One discovery class covers several kinds of set, so an exemplar may name the
set type it is: a unit drafting set type T reads the exemplars tagged T, then
the untagged ones, and never another type's. An untagged list is read exactly
as before. Every name and every exemplar's text here is invented; no model is
called except the scripted one.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from drafting_testkit import make_inputs
from tasks.drafting import exemplars, firm as drafting_firm

RESPONSE, PROPOUNDED = "discovery_response", "discovery_set"
RFA = "requests_for_admission"


def _text(name: str) -> str:
    return f"EXEMPLAR TEXT {name.upper()}\nThe invented firm's words for {name}.\n"


def _inputs(root: Path, cls_entries: dict[str, list[Any]]) -> Path:
    """The firm's inputs with each exemplar written and pinned. An entry is a
    file name (untagged) or ``(name, set_type)``."""
    make_inputs(root)
    y = root / "drafting-firm.yaml"
    data = yaml.safe_load(y.read_text(encoding="utf-8"))
    for cls, entries in cls_entries.items():
        out: list[Any] = []
        for e in entries:
            name, kind = (e, None) if isinstance(e, str) else e
            rel = f"exemplars/{name}.md"
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(_text(name), encoding="utf-8")
            data["inputs"][rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            out.append(rel if kind is None else {"path": rel, "set_type": kind})
        data["classes"][cls]["exemplars"] = out
    y.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _firm(tmp_path: Path, cls_entries: dict[str, list[Any]]) -> drafting_firm.DraftingFirm:
    return drafting_firm.load(_inputs(tmp_path / "inputs", cls_entries))


# ---- selection --------------------------------------------------------------------------------


# ---- the schema -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("cls", "entries", "problem"),
    [
        (RESPONSE, [{"path": "a.md", "set_type": "requests_for_inspection"}],
         "classes.discovery_response.exemplars[0].set_type: expected one of"),
        (PROPOUNDED, [{"path": "a.md", "set_type": "form_interrogatories"}],
         "classes.discovery_set.exemplars[0].set_type: expected one of"),
        (RESPONSE, ["a.md", {"path": "a.md", "set_type": RFA}], "classes.discovery_response.exemplars[1]: a.md is listed twice"),
        (RESPONSE, [{"path": "a.md"}], "classes.discovery_response.exemplars[0]: expected a path or exactly {path, set_type}"),
        (RESPONSE, [{"path": "a.md", "set_type": RFA, "x": 1}],
         "classes.discovery_response.exemplars[0]: expected a path or exactly {path, set_type}"),
        (RESPONSE, [{"path": "", "set_type": RFA}], "classes.discovery_response.exemplars[0]: expected a path"),
        ("memo", [{"path": "a.md", "set_type": RFA}], "classes.memo.exemplars[0].set_type: only"),
        (RESPONSE, "a.md", "classes.discovery_response.exemplars: expected a list of paths"),
    ],
)  # fmt: skip
def test_the_schema_refuses_a_bad_exemplar_entry(cls, entries, problem):
    assert any(p.startswith(problem) for p in exemplars.validate(cls, entries)), exemplars.validate(cls, entries)


def test_a_mixed_list_loads_and_a_tagged_path_must_be_pinned(tmp_path):
    root = _inputs(tmp_path / "inputs", {RESPONSE: ["r-plain", (f"r-{RFA}", RFA)]})
    assert drafting_firm.load(root).exemplar_paths(RESPONSE, RFA)[0].name == f"r-{RFA}.md"
    y = root / "drafting-firm.yaml"
    data = yaml.safe_load(y.read_text(encoding="utf-8"))
    data["inputs"].pop(f"exemplars/r-{RFA}.md")
    problems = drafting_firm.validate(data)
    assert f"classes.{RESPONSE}.exemplars[1]: exemplars/r-{RFA}.md is not pinned in inputs" in problems


# ---- the task ---------------------------------------------------------------------------------
@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _composes(client: Any) -> list[str]:
    return [json.dumps(c.get("system")) for c in client.calls if "COMPOSE-PROMPT" in json.dumps(c.get("system"))]
