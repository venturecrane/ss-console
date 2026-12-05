"""A draft never carries another client's names out of the firm's example it
was written from (``drafting/example_names.py``).

The example is another matter's finished paper. A name it prints that THIS
matter's own texts never carry, found in the draft, stops the unit before
filing (``gate_refused``, failed, the firm told nothing). A name this matter
also carries passes; a case the example cites passes; a unit shown no example
is untouched. Every name here is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from drafting_testkit import ScriptedClient, make_job, seat_with, standard_docs
from jobs.drafting import compose, example_names as EN
from jobs.drafting.outcome import REASON
from jobs.drafting.run import DraftingRun
from test_drafting_exemplars_by_set_type import PROPOUNDED, _inputs, pricing  # noqa: F401 - pytest fixture used by name
from test_drafting_run import CHECKER, DISCOVERY_DRAFT

EXAMPLE = (
    "ALDER v. BROOK CO.\n"
    "Plaintiff Jane Alder propounds these interrogatories on Defendant Brook Co.\n"
    "On the day of the fall at the Quillmont store, Alder fractured her left wrist.\n"
    "See Hollis v. Pemberton (2001) 25 Cal.4th 1, 9.\n"
    "Dated: March 3, 2025\n"
)
OURS = ["Plaintiff Gamma Example sues Delta Example for the collision. The request: draft interrogatories."]
CLEAN = "Plaintiff Gamma Example propounds these interrogatories on Delta Example about the collision."


# ---- the words ----------------------------------------------------------------------------------
def test_an_example_party_name_in_the_draft_stops():
    assert EN.carried([EXAMPLE], CLEAN + " Describe Alder's injuries.", OURS) == ["alder"]


def test_every_example_only_name_is_found_whatever_its_case():
    draft = CLEAN + " State what BROOK told Jane at the Quillmont store."
    assert EN.carried([EXAMPLE], draft, OURS) == ["brook", "jane", "quillmont"]


def test_the_same_draft_with_this_matters_own_names_passes():
    assert EN.carried([EXAMPLE], CLEAN, OURS) == []


def test_a_name_in_both_the_example_and_this_matter_passes():
    ours = [*OURS, "The collision report names Officer Alder."]
    assert EN.carried([EXAMPLE], CLEAN + " Identify Alder.", ours) == []


def test_a_case_the_example_cites_passes():
    draft = CLEAN + " See Hollis v. Pemberton (2001) 25 Cal.4th 1; Hollis, supra, at p. 9."
    assert EN.carried([EXAMPLE], draft, OURS) == []


def test_ordinary_words_months_and_the_shared_list_pass():
    # "Dated: March", "Plaintiff", "Defendant", "Interrogatories": no matter owns them.
    draft = CLEAN + " Dated: March 4, 2026. Plaintiff and Defendant. The fall."
    assert EN.carried([EXAMPLE], draft, OURS) == []


def test_no_example_finds_nothing():
    assert EN.carried([], CLEAN + " Alder", OURS) == []


def test_the_label_tells_the_model_to_copy_no_fact():
    for words in ("another matter", "FORMAT and VOICE only", "copy no party name, date, injury, answer"):
        assert words in compose.EXEMPLAR_LABEL


# ---- a whole job --------------------------------------------------------------------------------
def _job(tmp_path: Path, pricing: Path, monkeypatch, example: str | None, draft: str) -> tuple[DraftingRun, Any]:
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    inputs = _inputs(tmp_path / "inputs", {PROPOUNDED: [("p-srog", "special_interrogatories")] if example else []})
    if example is not None:
        p = inputs / "exemplars" / "p-srog.md"
        p.write_text(example, encoding="utf-8")
        y = inputs / "drafting-firm.yaml"
        data = yaml.safe_load(y.read_text(encoding="utf-8"))
        data["inputs"]["exemplars/p-srog.md"] = hashlib.sha256(p.read_bytes()).hexdigest()
        y.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    jd = make_job(tmp_path / "job", cls=PROPOUNDED)
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": "Please draft special interrogatories, set one."}))
    r = DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(pricing),
        seat_factory=lambda: seat_with(standard_docs()),
        client=ScriptedClient(draft=draft),
        log=lambda _m: None,
        readback_pause=0.0,
    )
    return r, r.run()


CARRIED = DISCOVERY_DRAFT.replace("witnessed the INCIDENT.", "witnessed the INCIDENT, including Alder.")


def test_a_job_whose_draft_carries_the_examples_name_stops_before_filing(tmp_path, pricing, monkeypatch):
    assert CARRIED != DISCOVERY_DRAFT
    r, v = _job(tmp_path, pricing, monkeypatch, EXAMPLE, CARRIED)
    assert v.outcome == "failed", (v.stage, v.reason)
    assert v.reason.startswith("gate_refused: ") and REASON.match(v.reason)
    assert "alder" not in v.reason.lower()  # another client's name never travels in the reason
    found = [json.loads(p.read_text()) for p in r.data.rglob(EN.FOUND)]
    assert [f["names"] for f in found] == [["alder"]]
    assert not list(r.data.rglob("upload_manifest.json"))  # nothing filed


def test_a_job_with_the_example_and_a_clean_draft_delivers(tmp_path, pricing, monkeypatch):
    r, v = _job(tmp_path, pricing, monkeypatch, EXAMPLE, DISCOVERY_DRAFT)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not list(r.data.rglob(EN.FOUND))


def test_a_job_shown_no_example_is_untouched(tmp_path, pricing, monkeypatch):
    r, v = _job(tmp_path, pricing, monkeypatch, None, CARRIED)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not list(r.data.rglob(EN.FOUND))
