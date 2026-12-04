"""The quality checker holds a first draft to the habits the firm's file names
(``paper_profiles.<type>.hold``; ``paper/conform.refusals``, called from
``finish._render_unit``), and a served set's departure holds that set alone
(``unit_holds.py``).

WHY (2026-12-03). The firm's own finished papers were learned into a profile,
but a draft departing from them only got an attorney note. A held habit now
refuses the draft. Which habits are held is chosen from
``learn --leave-one-out``. Every name, term and profile value is invented; no
model is called.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from docx import Document

from drafting_testkit import ScriptedClient
from jobs.drafting import paper_profiles, unit_holds
from jobs.drafting.paper import conform, learn
from jobs.drafting.paper.profile import FIELDS, StyleProfile
from test_drafting_paper_conform import (
    PAPER,
    R_SROG,
    RESPONSE_WITH_DEFS,
    SROG,
    _notes,
    _profile,
)
from test_drafting_paper_conform import _checker  # noqa: F401 - pytest fixture (autouse), the gate's checker
from test_drafting_paper_conform import pricing  # noqa: F401 - pytest fixture, the job's pricing file
from test_drafting_paper_profile import Firm, _corpus, firm_set
from test_drafting_run import DISCOVERY_DRAFT
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served
from test_drafting_revise_propounded_run import world  # noqa: F401 - the seat fixture the revision test shares
from jobs_testkit import make_pdf

SI = "Responses to Special Interrogatories, Set One"
RFP = "Responses to Requests for Production, Set One"


def _learned(tmp_path: Path, firms: list[Firm]) -> StyleProfile:
    return learn.learn(SROG, _corpus(tmp_path / "corpus", firms))


def _three(tmp_path: Path) -> StyleProfile:
    return _learned(tmp_path, [Firm(n=10), Firm(n=11), Firm(n=12)])


# ---- the check, on the firm's own kind of paper ------------------------------------------------


def test_a_paper_in_every_habit_the_firm_keeps_is_refused_on_nothing(tmp_path):
    prof = _three(tmp_path)
    assert conform.refusals(firm_set(tmp_path / "ok.docx", Firm(n=10)), prof, FIELDS) == []


@pytest.mark.parametrize(
    ("flip", "field"),
    [
        (Firm(n=10, numbered_defs=True), "definitions.numbered"),
        (Firm(n=10, quote="straight"), "term_quote.mark"),
        (Firm(n=10, definitions=False), "definitions.present"),
        (Firm(n=10, counts=3), "declaration.count_mentions"),
        (Firm(n=10, signature="lines"), "signature.form"),
    ],
)
def test_each_held_habit_departed_from_is_a_refusal_naming_it(tmp_path, flip, field):
    prof = _three(tmp_path)
    path = firm_set(tmp_path / "flip.docx", flip)
    got = conform.refusals(path, prof, (field,))
    assert len(got) == 1 and got[0].startswith(f"{conform.PREFIX} (template t1): {field} expected "), got
    assert conform.refusals(path, prof, tuple(f for f in FIELDS if f != field)) == []  # not held: no refusal
    assert conform.refusals(path, prof, ()) == []


def test_a_habit_the_firms_papers_disagree_on_never_refuses(tmp_path):
    prof = _learned(tmp_path, [Firm(n=10), Firm(n=11, counts=3), Firm(n=12)])
    assert prof.templates[0].variants("declaration.count_mentions") == [4, 3]
    path = firm_set(tmp_path / "two.docx", Firm(n=10, counts=2))
    assert conform.refusals(path, prof, FIELDS) == []


def test_a_template_one_paper_shows_never_refuses(tmp_path):
    prof = _learned(tmp_path, [Firm(n=10), Firm(n=11), Firm(n=12), Firm(n=10, numbered_defs=True)])
    assert [t.documents for t in prof.templates] == [3, 1]
    path = firm_set(tmp_path / "one.docx", Firm(n=11, numbered_defs=True, counts=3))
    assert conform.refusals(path, prof, FIELDS) == []  # it fits the one-paper template; that template holds nothing
    (tmp_path / "b").mkdir()
    two = _learned(tmp_path / "b", [Firm(n=10), Firm(n=11), Firm(n=12), *[Firm(n=10, numbered_defs=True)] * 2])
    assert any("declaration.count_mentions" in r for r in conform.refusals(path, two, FIELDS))


def test_a_rendered_file_the_reader_cannot_read_is_a_refusal_when_a_habit_is_held(tmp_path):
    prof = _three(tmp_path)
    blank = tmp_path / "blank.docx"
    Document().save(str(blank))
    got = conform.refusals(blank, prof, ("definitions.numbered",))
    assert len(got) == 1 and got[0].startswith(f"{conform.PREFIX}: the rendered draft"), got
    gone = conform.refusals(tmp_path / "missing.docx", prof, ("definitions.numbered",))
    assert len(gone) == 1 and gone[0].startswith(f"{conform.PREFIX}: the rendered draft could not be checked")
    assert conform.refusals(blank, prof, ()) == []  # nothing held: as before
    unread = conform.refusals(blank, None, ("definitions.numbered",))
    assert len(unread) == 1 and "profile does not read" in unread[0]


def test_no_hold_or_no_profile_is_as_before(tmp_path):
    prof = _three(tmp_path)
    path = firm_set(tmp_path / "flip.docx", Firm(n=10, quote="straight"))
    assert conform.refusals(path, prof, ()) == [] and conform.refusals(path, None, ()) == []
    assert conform.rendered(path, prof) == conform.rendered(path, prof, ())
    assert conform.rendered(path, None, FIELDS) == []


def test_a_held_refused_habit_is_not_also_a_note(tmp_path):
    prof = _three(tmp_path)
    path = firm_set(tmp_path / "flip.docx", Firm(n=10, quote="straight"))
    said = "Firm style, quote marks around a defined term"
    assert any(n.startswith(said) for n in conform.rendered(path, prof))
    assert not any(n.startswith(said) for n in conform.rendered(path, prof, ("term_quote.mark",)))


def test_the_exempt_fields_are_never_refused(tmp_path):
    prof = _three(tmp_path)
    path = firm_set(tmp_path / "flip.docx", Firm(n=10, numbered_defs=True, quote="straight"))
    assert conform.refusals(path, prof, FIELDS, conform.DEFINITION_FIELDS) == []
    assert len(conform.refusals(path, prof, FIELDS)) == 2


def test_a_response_restates_the_served_definitions_by_their_quoted_terms():
    md = '# T\n\n## DEFINITIONS\n\n1. "VEHICLE" means the invented truck.\n\n## RESPONSES\n\nAnswer.\n'
    assert conform.restates_served(md, None)  # no paper in hand: not sure
    assert conform.restates_served(md, 'DEFINITIONS\n"VEHICLE" means a truck.')
    assert not conform.restates_served(md, "REQUEST NO. 1: Example request.")
    assert not conform.restates_served("# T\n\nNo definitions.\n", "x")


# ---- the firm's file ---------------------------------------------------------------------------


def test_a_hold_names_profile_fields_only():
    ok = {SROG: {"path": "p.json", "hold": ["definitions.numbered", "term_quote.mark"]}}
    assert paper_profiles.validate(ok) == []
    data = {paper_profiles.KEY: ok}
    assert paper_profiles.held(data, SROG) == ("definitions.numbered", "term_quote.mark")
    assert paper_profiles.held(data, R_SROG) == () and paper_profiles.held({}, SROG) == ()
    assert paper_profiles.held({paper_profiles.KEY: {SROG: {"path": "p.json"}}}, SROG) == ()
    assert paper_profiles.validate({SROG: {"path": "p.json", "hold": ["numbered"]}})
    assert paper_profiles.validate({SROG: {"path": "p.json", "hold": "definitions.numbered"}})
    assert paper_profiles.validate({SROG: {"path": "p.json", "hold": ["type", "type"]}})
    assert paper_profiles.validate({SROG: {"path": "p.json", "other": 1}})
    assert paper_profiles.for_sets(data, [SROG])  # unchanged


# ---- learn --leave-one-out ---------------------------------------------------------------------


def test_leave_one_out_counts_the_finals_each_field_would_refuse(tmp_path):
    paths = _corpus(tmp_path / "c", [Firm(n=10), Firm(n=11), Firm(n=12), Firm(n=10, counts=3)])
    total, counts = learn.leave_one_out(SROG, learn._read_all(paths))
    assert total == 4 and set(counts) == set(FIELDS)
    # Left out, the three-count final departs from three agreeing finals; each other
    # final left out leaves the rest disagreeing (4 and 3), so it refuses on nothing.
    assert counts["declaration.count_mentions"] == 1
    assert {k: v for k, v in counts.items() if v} == {"declaration.count_mentions": 1}


def test_leave_one_out_prints_counts_only(tmp_path, capsys):
    folder = tmp_path / "c"
    _corpus(folder, [Firm(n=10), Firm(n=11), Firm(n=12)])
    assert learn.main([str(folder), "--type", SROG, "--leave-one-out"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "leave-one-out: 3 finals" and "  definitions.numbered: 0 of 3 refused" in out
    assert not any("RIVER" in line or "invented" in line for line in out)
    assert learn.main([str(tmp_path / "none"), "--type", SROG, "--leave-one-out"]) == 1


# ---- the job ----------------------------------------------------------------------------------


def _held_job(monkeypatch, holds: dict[str, list[str]], *args):
    """``_job`` with the firm's file naming ``holds`` per paper type."""
    import test_drafting_paper_conform as tc

    real = tc._inputs

    def pinned(root: Path, profiles: dict) -> Path:
        out = real(root, profiles)
        y = out / "drafting-firm.yaml"
        data = yaml.safe_load(y.read_text(encoding="utf-8"))
        for kind, hold in holds.items():
            data[paper_profiles.KEY][kind]["hold"] = hold
        y.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return out

    monkeypatch.setattr(tc, "_inputs", pinned)
    return tc._job(*args)


def test_a_set_sent_out_departing_from_a_held_habit_is_refused(tmp_path, pricing, monkeypatch):
    request = "Please draft special interrogatories, set one."
    r, _log = _held_job(monkeypatch, {SROG: ["definitions.marker"]}, tmp_path, pricing, ScriptedClient(draft=DISCOVERY_DRAFT),
                        "discovery_set", request, {SROG: _profile(SROG, definitions__marker=["caps"])})  # fmt: skip
    v = r.run()
    assert v.outcome == "failed", (v.stage, v.reason)
    assert v.reason.startswith(unit_holds.FIRM_PAPER), v.reason
    assert "firm paper (template A): definitions.marker expected caps got bold" in v.reason


def test_a_set_sent_out_in_its_held_habits_is_delivered_with_its_notes(tmp_path, pricing, monkeypatch):
    request = "Please draft special interrogatories, set one."
    r, _log = _held_job(monkeypatch, {SROG: ["definitions.numbered", "term_quote.mark"]}, tmp_path, pricing, ScriptedClient(draft=DISCOVERY_DRAFT),
                        "discovery_set", request, {SROG: _profile(SROG, definitions__marker=["caps"])})  # fmt: skip
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert [n for n in _notes(r) if n.startswith("Firm style")] == [
        "Firm style, the Definitions title: this draft has bold; the firm's finished papers have capitals."
    ]


def _two_sets(tmp_path, pricing, monkeypatch, prof: StyleProfile, hold: list[str], defs: str):
    client = ResponsesClient(
        by_label={SI: RESPONSE_WITH_DEFS, RFP: _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2)}
    )
    paper = PAPER.format(defs=defs)
    extra = [("d9", "Special Interrogatories.pdf", make_pdf(paper.split("\n\n")), "f-plead")]
    r, _log = _held_job(monkeypatch, {R_SROG: hold}, tmp_path, pricing, client, "discovery_response",
                        "Please draft responses to the discovery on matter 100001.", {R_SROG: prof}, extra)  # fmt: skip
    (r.data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"], "matter_number": "100001"}))
    _write_served(
        r.job.job_dir, [{**_set(SROG, 2, "operator"), "source": "d9"}, _set("requests_for_production", 2, "operator")]
    )
    return r, r.run()


def test_a_served_set_departing_from_a_held_habit_is_held_alone_and_the_other_delivers(tmp_path, pricing, monkeypatch):
    prof = _profile(R_SROG, definitions__marker=["caps"])
    r, v = _two_sets(
        tmp_path, pricing, monkeypatch, prof, ["definitions.marker"], '"INCIDENT" means the invented collision.'
    )
    assert v.outcome == "delivered", (v.stage, v.reason)
    held = unit_holds.load(r.data)
    assert list(held) == ["set-1"] and held["set-1"]["label"] == SI
    assert held["set-1"]["reason"].startswith(unit_holds.FIRM_PAPER), held["set-1"]["reason"]
    assert [f["name"] for f in v.files if f["role"] == "draft"] and all(SI not in f["name"] for f in v.files)
    paged = json.loads((r.data / "repair-exhausted.json").read_text())
    assert [x["set"] for x in paged] == [SI] and conform.PREFIX in paged[0]["kinds"]


@pytest.mark.parametrize("exempt", [True, False])
def test_a_response_restating_the_served_definitions_is_exempt_on_them(tmp_path, pricing, monkeypatch, exempt):
    """The served paper defines VEHICLE: the response's numbered definitions
    stay as drafted, and are not held to the firm's unnumbered ones.
    FALSIFIER (``exempt`` False): no exemption, and the same set is held."""
    if not exempt:
        monkeypatch.setattr(conform, "DEFINITION_FIELDS", ())
    defs = '"VEHICLE" or "VEHICLES" means the invented truck.'
    r, v = _two_sets(tmp_path, pricing, monkeypatch, _profile(R_SROG), ["definitions.numbered"], defs)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert list(unit_holds.load(r.data)) == ([] if exempt else ["set-1"])


@pytest.mark.parametrize(
    ("second", "code"),
    [(unit_holds.FIRM_PAPER + " (template t1): signature.form expected table got lines", "format_check"),
     ("audit_unrepaired: 1 audit finding(s) (DRIFTS at No. 2)", "audit_unrepaired")],
)  # fmt: skip
def test_every_set_held_ends_with_the_sets_own_reason_code(tmp_path, second, code):
    first = unit_holds.FIRM_PAPER + " (template t1): definitions.numbered expected false got true"
    (tmp_path / unit_holds.HOLDS).write_text(
        json.dumps({"set-1": {"label": SI, "reason": first}, "set-2": {"label": RFP, "reason": second}})
    )
    units = [SimpleNamespace(key="set-1"), SimpleNamespace(key="set-2")]
    with pytest.raises(unit_holds.DraftingFailed) as got:
        unit_holds.after(SimpleNamespace(data=tmp_path, _units=units))
    assert str(got.value).startswith(f"{code}: every served set was held for SMD: {SI}: ")
    assert "definitions.numbered expected false got true" in str(got.value)


# ---- revisions are untouched --------------------------------------------------------------------


def test_a_form_set_revision_unit_is_held_to_nothing():
    """The one revision that renders through ``finish._render_unit`` (a form
    set, ``forms/revise_hook.py``) has no variant, so no profile type."""
    every = {paper_profiles.KEY: {SROG: {"path": "p.json", "hold": list(FIELDS)}}}
    run = SimpleNamespace(firm=SimpleNamespace(data=every), cls="discovery_set")
    assert conform.held_for(run, SimpleNamespace(variant=None)) == ()
    assert conform.held_for(run, SimpleNamespace(variant=SROG)) == FIELDS


def test_a_revision_of_a_filed_set_never_runs_the_check(world, monkeypatch):
    """A firm holding every field revises a filed set as before. FALSIFIER:
    call the check from a revision, and the patched check fails the job."""
    import drafting_testkit
    import paper_testkit as kit
    from jobs.drafting.revise import propounded_paper as ppr
    from test_drafting_revise_propounded_paper import _add_client, _kit_seat
    from test_drafting_revise_propounded_run import _run

    prof = learn.learn(SROG, [kit.set_docx(world / "learn.docx", kit.SetSpec(n=4, declaration=False))])
    made = drafting_testkit.make_inputs

    def with_profile(root: Path, **over):
        out = made(root, **over)
        (out / "profiles").mkdir(exist_ok=True)
        prof.save(out / "profiles" / "srog.json")
        data = yaml.safe_load((out / "drafting-firm.yaml").read_text())
        data[paper_profiles.KEY] = {SROG: {"path": "profiles/srog.json", "hold": list(FIELDS)}}
        data["inputs"]["profiles/srog.json"] = hashlib.sha256((out / "profiles" / "srog.json").read_bytes()).hexdigest()
        (out / "drafting-firm.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        return out

    def never(*_a, **_k):
        raise AssertionError("a revision ran the first-draft check")

    monkeypatch.setattr(drafting_testkit, "make_inputs", with_profile)
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.OBSERVE)
    monkeypatch.setattr(conform, "refusals", never)
    monkeypatch.setattr(conform, "refused_fields", never)
    v, _run_ = _run(world, _kit_seat(world), _add_client(), "Please add two more.")
    assert v.outcome == "delivered", (v.stage, v.reason)
