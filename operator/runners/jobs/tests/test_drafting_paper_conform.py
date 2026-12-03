"""A first draft put into the firm's habits from its pinned style profile
(``paper/conform.py``, called from ``finish._render_unit``).

Both kinds a firm sends: a set sent out (keyed by its set type) and a
response (``responses_to_<type>``). With no profile pinned the job never
calls it and the delivered file is what it was. A departure the code does not
rewrite goes in the attorney notes and never holds the job. Every name, term
and profile value is invented; no model is called.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from drafting_testkit import ScriptedClient, make_inputs, make_job, seat_with, standard_docs
from jobs.drafting import paper_profiles
from jobs.drafting.paper import conform
from jobs.drafting.paper.profile import StyleProfile, Template
from jobs.drafting.run import DraftingRun
from test_drafting_run import CHECKER, DISCOVERY_DRAFT
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served

SROG = "special_interrogatories"
R_SROG = f"responses_to_{SROG}"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _profile(kind: str, **values) -> StyleProfile:
    base = {
        "definitions.present": [True],
        "definitions.numbered": [False],
        "term_quote.mark": ["curly"],
        "term_quote.punct": ["inside"],
    }
    base.update({k.replace("__", "."): v for k, v in values.items()})
    return StyleProfile(type=kind, firm="Example Firm", documents=4, templates=[Template("A", 4, base)])


def _inputs(root: Path, profiles: dict[str, StyleProfile | str]) -> Path:
    """The firm's inputs with each profile written, pinned and named in ``paper_profiles``."""
    make_inputs(root)
    y = root / "drafting-firm.yaml"
    data = yaml.safe_load(y.read_text(encoding="utf-8"))
    for kind, prof in profiles.items():
        rel = f"profiles/{kind}.json"
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(prof, StyleProfile):
            prof.save(p)
        else:
            p.write_text(prof, encoding="utf-8")
        data["inputs"][rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        data.setdefault(paper_profiles.KEY, {})[kind] = {"path": rel}
    y.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _job(tmp_path: Path, pricing: Path, client, cls: str, request: str, profiles: dict) -> tuple[DraftingRun, list]:
    inputs = _inputs(tmp_path / "inputs", profiles)
    jd = make_job(tmp_path / "job", cls=cls)
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": request}))
    log: list[str] = []
    r = DraftingRun(
        jd,
        inputs_dir=str(inputs),
        pricing=str(pricing),
        seat_factory=lambda: seat_with(standard_docs()),
        client=client,
        log=log.append,
        readback_pause=0.0,
    )
    return r, log


def _paras(r: DraftingRun, v) -> list[str]:
    import docx

    from jobs.demand import deliver

    draft = next(f for f in v.files if f.get("role", "draft") == "draft")
    path = deliver.out_dir(r.data) / draft["name"]
    return [p.text for p in docx.Document(str(path)).paragraphs if p.text.strip()]


def _notes(r: DraftingRun) -> list[str]:
    return [n for p in sorted(r.data.rglob("rendered.json")) for n in json.loads(p.read_text())["notes"]]


def _set_job(tmp_path, pricing, profiles):
    request = "Please draft special interrogatories, set one."
    client = ScriptedClient(draft=DISCOVERY_DRAFT)
    r, log = _job(tmp_path, pricing, client, "discovery_set", request, profiles)
    return r, r.run(), log


RESPONSE_WITH_DEFS = _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 2).replace(
    "# RESPONSES\n\n",
    '# DEFINITIONS\n\n1. "RESPONDING PARTY" means Gamma Example.\n\n'
    '2. "VEHICLE" or "VEHICLES", means the invented truck.\n\n# RESPONSES\n\n',
)


def _response_job(tmp_path, pricing, profiles):
    client = ResponsesClient(by_label={"Responses to Special Interrogatories, Set One": RESPONSE_WITH_DEFS})
    r, log = _job(
        tmp_path, pricing, client, "discovery_response", "Please draft responses to the discovery on matter 100001.",
        profiles,
    )  # fmt: skip
    (r.data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"], "matter_number": "100001"}))
    _write_served(r.job.job_dir, [_set(SROG, 2, "operator")])
    return r, r.run(), log


# ---- the rewrite itself ----------------------------------------------------------------------

DRAFT = """# TITLE

## DEFINITIONS

The following definitions apply.

1. "YOU" means the responding party.

2. "VEHICLE" or "VEHICLES", means the invented truck of {{FILL: date}}.

## SPECIAL INTERROGATORIES

SPECIAL INTERROGATORY NO. 1:

State all facts "YOU" contend show "VEHICLE" means nothing.
"""


def test_the_openings_take_the_firms_habits_and_nothing_else_moves():
    prof = _profile(SROG, plural_join=["and"])
    out, said = conform.draft(DRAFT, prof)
    assert "“YOU,” means the responding party." in out
    assert "“VEHICLE” and “VEHICLES”, mean the invented truck of {{FILL: date}}." in out
    assert "1. " not in out.split("## SPECIAL")[0]  # unnumbered, as the firm's papers are
    # Every line that is not a definition's opening is as drafted, the requests included.
    keep = [ln for ln in DRAFT.splitlines() if not ln[:3].strip(". ").isdigit()]
    assert keep == [ln for ln in out.splitlines() if not ln.startswith("“")]
    assert said and "template A" in said[0]


def test_numbering_is_added_where_the_firm_numbers_and_only_when_the_draft_is_one_way():
    unnumbered, _ = conform.draft(DRAFT, _profile(SROG))
    again, _ = conform.draft(unnumbered, _profile(SROG, definitions__numbered=[True]))
    assert "1. “YOU,” means" in again and "2. “VEHICLE” or “VEHICLES”, means" in again
    mixed = DRAFT.replace('2. "VEHICLE"', '"VEHICLE"')
    out, _ = conform.draft(mixed, _profile(SROG, definitions__numbered=[True], term_quote__mark=["straight"]))
    assert '1. "YOU," means' in out and '\n"VEHICLE" or "VEHICLES", means' in out  # numbers left as drafted


def test_a_field_the_firms_papers_disagree_on_is_left_as_drafted():
    prof = _profile(SROG, term_quote__mark=["curly", "straight"], term_quote__punct=["inside", "outside"])
    out, _ = conform.draft(DRAFT, prof)
    assert '"YOU" means' in out and '"VEHICLES", means' in out


def test_no_definitions_or_no_template_changes_nothing():
    plain = "# TITLE\n\nSPECIAL INTERROGATORY NO. 1:\n\nState facts.\n"
    assert conform.draft(plain, _profile(SROG)) == (plain, [])
    assert conform.draft(DRAFT, StyleProfile(type=SROG)) == (DRAFT, [])


def test_the_profile_type_of_each_kind():
    assert conform.profile_type("discovery_set", SROG) == SROG
    assert conform.profile_type("discovery_response", SROG) == R_SROG
    assert conform.profile_type("mediation_brief", SROG) is None
    assert conform.profile_type("discovery_set", None) is None


def test_responses_profiles_are_pinned_like_sets():
    assert paper_profiles.validate({R_SROG: {"path": "x"}, "responses_to_form_interrogatories": {"path": "y"}}) == []
    assert paper_profiles.validate({"responses_to_bogus": {"path": "x"}})


def test_with_no_profile_pinned_the_firm_is_never_read():
    class NoRoot:
        data = {"paper_profiles": {SROG: {"path": "p.json"}}}

        @property
        def root(self):
            raise AssertionError("read the firm's files with no profile for this type")

    assert conform.for_unit(NoRoot(), "discovery_response", SROG, print) is None
    assert conform.for_unit(object(), "discovery_set", SROG, print) is None


# ---- the job: a set sent out -----------------------------------------------------------------


def test_a_set_sent_out_is_drafted_in_the_firms_habits(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {SROG: _profile(SROG)})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = _paras(r, v)
    assert "“INCIDENT,” means the collision on January 15, 2026 (ER record 1-15-26, p. 1)." in text
    assert "“PERSON,” means a natural person." in text
    assert any("firm style (template A)" in line for line in log)


def test_a_set_with_no_profile_pinned_is_delivered_as_drafted(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = " ".join(_paras(r, v))
    assert '"INCIDENT" means' in text and "“" not in text
    assert not any("firm style" in line for line in log)
    assert not any(n.startswith("Firm style") for n in _notes(r))


def test_a_habit_left_unchanged_goes_in_the_attorney_notes_and_the_set_is_delivered(tmp_path, pricing):
    # The firm sets its Definitions title in capitals; code never rewrites a title.
    r, v, _log = _set_job(tmp_path, pricing, {SROG: _profile(SROG, definitions__marker=["caps"])})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert [n for n in _notes(r) if n.startswith("Firm style")] == [
        "Firm style, the Definitions title: this draft has bold; the firm's finished papers have capitals."
    ]


def test_a_set_in_every_habit_the_firm_keeps_has_no_style_note(tmp_path, pricing):
    r, v, _log = _set_job(tmp_path, pricing, {SROG: _profile(SROG, definitions__marker=["bold"])})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not [n for n in _notes(r) if n.startswith("Firm style")]


def test_a_profile_that_does_not_read_delivers_the_set_as_drafted(tmp_path, pricing):
    r, v, log = _set_job(tmp_path, pricing, {SROG: "not json"})
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert '"INCIDENT" means' in " ".join(_paras(r, v))
    assert any("profile does not read" in line for line in log)


# ---- the job: a response ---------------------------------------------------------------------


def test_a_response_is_drafted_in_the_firms_habits(tmp_path, pricing):
    r, v, _log = _response_job(tmp_path, pricing, {R_SROG: _profile(R_SROG, plural_join=["and"])})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = _paras(r, v)
    assert "“RESPONDING PARTY,” means Gamma Example." in text
    assert "“VEHICLE” and “VEHICLES”, mean the invented truck." in text  # a plural's comma as drafted
    assert not [n for n in _notes(r) if n.startswith("Firm style")]


def test_a_response_with_only_a_set_profile_pinned_is_delivered_as_drafted(tmp_path, pricing):
    r, v, _log = _response_job(tmp_path, pricing, {SROG: _profile(SROG)})
    assert v.outcome == "delivered", (v.stage, v.reason)
    text = " ".join(_paras(r, v))
    assert '"RESPONDING PARTY" means' in text and "“" not in text
