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

from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with, standard_docs
from jobs.drafting import compose, exemplars, firm as drafting_firm, set_items
from jobs.drafting.set_types import SET_TYPES
from jobs.drafting.run import DraftingRun
from test_drafting_run import CHECKER, DISCOVERY_DRAFT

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


def _drafter(tmp_path: Path, firm: Any, cls: str, set_type: str | None) -> compose.Drafter:
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    return compose.Drafter(data, None, firm, cls, "the request", [], 1, print, skeleton="SKEL", set_type=set_type)


def _exemplars_before(d: compose.Drafter) -> str:
    """``compose.Drafter.exemplars`` at the parent commit: the first path, whatever the set type
    (its heading's label as it reads since 2026-12-04, ``compose.EXEMPLAR_LABEL``)."""
    parts = []
    for p in [d.firm.root / x for x in d.firm.data["classes"][d.cls]["exemplars"]][: compose.EXEMPLARS_USED]:
        t = compose.exemplar_text(p)[: compose.EXEMPLAR_CHARS]
        parts.append(
            f"=== EXEMPLAR: {p.name} (the firm's own document, written for another matter: take its FORMAT and "
            f"VOICE only; copy no party name, date, injury, answer or other fact from it) ===\n{t}"
        )
    return "\n\n".join(parts)


# ---- selection --------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", list(SET_TYPES))
def test_a_response_unit_reads_the_firms_response_of_its_own_set_type(tmp_path, kind):
    # Every type tagged, in an order where the unit's own is never first.
    others = [t for t in SET_TYPES if t != kind]
    firm = _firm(tmp_path, {RESPONSE: [*((f"r-{t}", t) for t in others), (f"r-{kind}", kind), "r-plain"]})
    ex = _drafter(tmp_path, firm, RESPONSE, kind).exemplars()
    assert _text(f"r-{kind}") in ex
    assert not any(_text(f"r-{t}") in ex for t in others)
    assert _text("r-plain") not in ex  # EXEMPLARS_USED is one: the tagged one wins


@pytest.mark.parametrize("kind", list(set_items.WORDS))
def test_a_propounded_unit_reads_the_firms_set_of_its_own_type(tmp_path, kind):
    others = [t for t in set_items.WORDS if t != kind]
    firm = _firm(tmp_path, {PROPOUNDED: ["p-plain", *((f"p-{t}", t) for t in others), (f"p-{kind}", kind)]})
    ex = _drafter(tmp_path, firm, PROPOUNDED, kind).exemplars()
    assert _text(f"p-{kind}") in ex and _text("p-plain") not in ex


def test_with_none_of_its_type_tagged_a_unit_falls_back_to_the_untagged(tmp_path):
    firm = _firm(tmp_path, {RESPONSE: [("r-srog", "special_interrogatories"), "r-plain"]})
    ex = _drafter(tmp_path, firm, RESPONSE, RFA).exemplars()
    assert _text("r-plain") in ex and _text("r-srog") not in ex
    assert firm.exemplar_note(RESPONSE, RFA) == []


def test_an_all_tagged_list_with_no_match_gives_no_exemplar_and_one_notes_line(tmp_path):
    firm = _firm(tmp_path, {RESPONSE: [("r-srog", "special_interrogatories"), ("r-rfp", "requests_for_production")]})
    d = _drafter(tmp_path, firm, RESPONSE, RFA)
    assert d.exemplars() == ""
    assert "## EXEMPLARS" not in d.compose_system()
    assert firm.exemplar_note(RESPONSE, RFA) == [
        "The firm's own files had no finished responses to requests for admission to model this draft on, "
        "so it follows the house style alone."
    ]
    assert firm.exemplar_note(RESPONSE, "special_interrogatories") == []


def test_a_class_without_set_types_reads_its_untagged_list(tmp_path):
    firm = _firm(tmp_path, {"memo": ["m-one", "m-two"]})
    for kind in (None, RFA):  # a stray variant on a memo changes nothing
        d = _drafter(tmp_path, firm, "memo", kind)
        assert d.exemplars() == _exemplars_before(d) and _text("m-one") in d.exemplars()


@pytest.mark.parametrize("cls", ["mediation_brief", PROPOUNDED, RESPONSE, "memo", "depo_outline"])
@pytest.mark.parametrize("kind", [None, *SET_TYPES])
def test_an_untagged_list_is_byte_identical_to_before(tmp_path, cls, kind):
    firm = _firm(tmp_path, {cls: ["u-one", "u-two"]})
    d = _drafter(tmp_path, firm, cls, kind)
    assert d.exemplars() == _exemplars_before(d)
    assert firm.exemplar_note(cls, kind) == []


def test_the_exemplar_bytes_are_pinned(tmp_path):
    firm = _firm(tmp_path, {RESPONSE: ["r-plain", (f"r-{RFA}", RFA), ("r-srog", "special_interrogatories")]})
    got = [_drafter(tmp_path, firm, RESPONSE, RFA).exemplars() for _ in range(2)]
    assert (
        got[0]
        == got[1]
        == (
            "=== EXEMPLAR: r-requests_for_admission.md (the firm's own document, written for another matter: "
            "take its FORMAT and VOICE only; copy no party name, date, injury, answer or other fact from it) ===\n"
            "EXEMPLAR TEXT R-REQUESTS_FOR_ADMISSION\nThe invented firm's words for r-requests_for_admission.\n"
        )
    )
    assert hashlib.sha256(got[0].encode()).hexdigest() == hashlib.sha256(got[1].encode()).hexdigest()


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


# ---- the job ---------------------------------------------------------------------------------
@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _set_job(tmp_path: Path, pricing: Path, entries: list[Any], monkeypatch) -> tuple[DraftingRun, Any, Any]:
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    inputs = _inputs(tmp_path / "inputs", {PROPOUNDED: entries})
    jd = make_job(tmp_path / "job", cls=PROPOUNDED)
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": "Please draft special interrogatories, set one."}))
    client = ScriptedClient(draft=DISCOVERY_DRAFT)
    r = DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(pricing),
        seat_factory=lambda: seat_with(standard_docs()),
        client=client,
        log=lambda _m: None,
        readback_pause=0.0,
    )
    return r, r.run(), client


def _notes(r: DraftingRun) -> list[str]:
    return [n for p in sorted(r.data.rglob("rendered.json")) for n in json.loads(p.read_text())["notes"]]


def _composes(client: Any) -> list[str]:
    return [json.dumps(c.get("system")) for c in client.calls if "COMPOSE-PROMPT" in json.dumps(c.get("system"))]


def test_a_set_job_composes_from_its_own_type_and_says_nothing(tmp_path, pricing, monkeypatch):
    r, v, client = _set_job(tmp_path, pricing, [(f"p-{RFA}", RFA), ("p-srog", "special_interrogatories")], monkeypatch)
    assert v.outcome == "delivered", (v.stage, v.reason)
    composes = _composes(client)
    assert composes and all("EXEMPLAR TEXT P-SROG" in s and "P-REQUESTS_FOR_ADMISSION" not in s for s in composes)
    assert not any("to model this draft on" in n for n in _notes(r))


def test_a_set_job_with_no_paper_of_its_type_composes_without_one_and_tells_the_attorney(
    tmp_path, pricing, monkeypatch
):
    r, v, client = _set_job(tmp_path, pricing, [(f"p-{RFA}", RFA)], monkeypatch)
    assert v.outcome == "delivered", (v.stage, v.reason)
    composes = _composes(client)
    assert composes and not any("EXEMPLAR TEXT" in s or "## EXEMPLARS" in s for s in composes)
    line = (
        "The firm's own files had no finished special interrogatories to model this draft on, "
        "so it follows the house style alone."
    )
    assert [n for n in _notes(r) if "to model this draft on" in n] == [line]
