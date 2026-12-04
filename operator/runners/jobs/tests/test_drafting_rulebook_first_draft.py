"""The firm-rules stage on first drafts (``rulebook.hook.at_gate``): responses
made by code as on a revision, the notes joining the attorney notes; a
propounded set checked only, its findings kept for the set lane. Invented values.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from drafting_testkit import ScriptedClient, make_inputs, make_job
from jobs_testkit import PRICING
from jobs import firm_wording, spend
from jobs.drafting import render
from jobs.drafting.outcome import DraftingFailed
from jobs.drafting.rulebook import grid, hook, left_notes, reading, sets_check, stage
from jobs.drafting.rulebook.types import StageDoc, StageJob
from jobs.drafting.run import DraftingRun

from test_drafting_rulebook import BOOK_ROWS, MD
from test_drafting_rulebook_stage import GRID, PRIV, READ, RULES, Model


def _firm(stages=("first_draft",)) -> SimpleNamespace:
    return SimpleNamespace(
        data={"phrase_book": {"path": "phrase-book.json", "stages": list(stages)}},
        read=lambda path: json.dumps(BOOK_ROWS),
        model=lambda role: f"invented-{role}",
    )


def _run(tmp_path, model, rules=RULES, stages=("first_draft",)) -> SimpleNamespace:
    (tmp_path / firm_wording.FILE).write_text(json.dumps({"rules": rules}), encoding="utf-8")
    return SimpleNamespace(
        firm=_firm(stages), log=print, cls="discovery_response", data=tmp_path,
        job=SimpleNamespace(request_text="invented"), _ask=lambda model_name: model,
    )  # fmt: skip


def _unit(tmp_path, key="set-1", variant="requests_for_production") -> SimpleNamespace:
    return SimpleNamespace(key=key, variant=variant, data=tmp_path / "unit")


DRAFTED = MD + "\n" + render.NOTES_MARK + "\n\n- Invented note from the draft.\n"


def test_a_first_draft_gets_the_firms_words_and_the_notes_join_the_attorney_notes(tmp_path):
    model = Model()
    out = hook.at_gate(_run(tmp_path, model), _unit(tmp_path), DRAFTED)
    body, notes = render.split_notes(out)
    assert PRIV in body and "The responding party will not respond further." in body
    assert notes.splitlines() == [
        "- Invented note from the draft.",
        "- Response 1: the firm's objection added, by rule r1.",
        "- Response 2: the firm's wording used, by rule r2.",
    ]
    assert model.stages() == [reading.STAGE, grid.STAGE]
    assert json.loads((tmp_path / stage.DIR / "set-1.json").read_text())["applied"]


def test_off_for_first_drafts_the_gate_hook_changes_nothing(tmp_path):
    model = Model()
    assert hook.at_gate(_run(tmp_path, model, stages=("revise",)), _unit(tmp_path), DRAFTED) == DRAFTED
    assert model.calls == []


def test_a_first_draft_with_nothing_to_change_comes_back_byte_for_byte(tmp_path):
    g = {"items": [{"item": "1", "marks": "NN"}, {"item": "2", "marks": "NN"}]}
    assert hook.at_gate(_run(tmp_path, Model(**{grid.STAGE: g})), _unit(tmp_path), DRAFTED) == DRAFTED


# ---- propounded sets: findings only ----------------------------------------------------
SET_MD = (
    "\n\n".join(
        ["PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE"]
        + [f"SPECIAL INTERROGATORY NO. {n}:\n\nInvented question {n}." for n in range(1, 4)]
        + ["SPECIAL INTERROGATORY NO. 4:\n\nState your invented social media handles."]
    )
    + "\n"
)
SET_RULES = [
    {"rule_id": "s1", "doc_kinds": ["discovery_set"], "text": "Special interrogatories should generally be 50-75."},
    {"rule_id": "s2", "doc_kinds": ["discovery_set"], "text": "Never ask the defendant about social media."},
]  # fmt: skip
SET_READ = {"rules": [
    {"rule": "s1", "clauses": [{"quote": "should generally be 50-75", "standing": True, "act": "count",
                                "doc_types": ["srog_set"]}]},
    {"rule": "s2", "clauses": [{"quote": "never ask the defendant about social media", "standing": True,
                                "act": "forbid_topic", "doc_types": ["srog_set"]}]},
]}  # fmt: skip


def _set_job(tmp_path, model) -> StageJob:
    (tmp_path / firm_wording.FILE).write_text(json.dumps({"rules": SET_RULES}), encoding="utf-8")
    return StageJob(data=tmp_path, firm=_firm(), ask=model, log=print, request_text="invented", mode="first_draft")


def test_a_propounded_set_is_checked_never_written(tmp_path):
    model = Model(**{reading.STAGE: SET_READ, sets_check.STAGE: {"clauses": [{"clause": 1, "numbers": ["4"]}]}})
    doc = StageDoc(key="srog-1", md=SET_MD, doc_type="special_interrogatories", hint="special_interrogatories")
    res = stage.run(_set_job(tmp_path, model), doc)
    assert res.md == SET_MD and not res.applied
    assert [(f.source, f.code, f.item) for f in res.findings] == [
        ("rule:s1", "count_short", ""),
        ("rule:s2", "forbid_topic", "4"),
    ]
    assert res.findings[0].detail == "4 requests; the rule asks at least 50"
    kept = json.loads((tmp_path / stage.DIR / "srog-1.json").read_text())
    assert [f["code"] for f in kept["findings"]] == ["count_short", "forbid_topic"]


@pytest.mark.parametrize(
    "numbers",
    [["No. 4"], [4], ["#4", "4"]],
)
def test_a_topic_answer_naming_a_request_in_another_shape_is_kept(tmp_path, numbers):
    """2026-12-03 (rule_unchecked): "No. 4" and 4 are request 4, never a refusal."""
    model = Model(**{reading.STAGE: SET_READ, sets_check.STAGE: {"clauses": [{"clause": "1", "numbers": numbers}]}})
    doc = StageDoc(key="srog-1", md=SET_MD, doc_type="special_interrogatories", hint="special_interrogatories")
    res = stage.run(_set_job(tmp_path, model), doc)
    assert [(f.code, f.item) for f in res.findings if f.code == "forbid_topic"] == [("forbid_topic", "4")]


@pytest.mark.parametrize(
    "answer",
    [{}, {"clauses": [{"clause": 1, "numbers": ["99"]}]}, {"clauses": []}, {"clauses": [{"clause": 7, "numbers": []}]}],
)
def test_a_refused_topic_answer_holds_unchecked(tmp_path, answer):
    model = Model(**{reading.STAGE: SET_READ, sets_check.STAGE: answer})
    doc = StageDoc(key="srog-1", md=SET_MD, doc_type="special_interrogatories")
    with pytest.raises(DraftingFailed, match="^rule_unchecked: the set's topic rules were refused"):
        stage.run(_set_job(tmp_path, model), doc)
    assert model.stages().count(sets_check.STAGE) == sets_check.ROUNDS


@pytest.mark.parametrize(
    "quote, want",
    [
        ("generally 50-75", (50, 75)),
        ("between 35 to 50", (35, 50)),
        ("up to 50", (None, 50)),
        ("at least 35", (35, None)),
        ("keep it reasonable", None),
    ],
)
def test_a_counts_figures_come_from_the_rules_own_words(quote, want):
    assert sets_check.figures(quote) == want


def test_a_set_over_the_count_and_a_count_with_no_figure():
    from jobs.drafting.rulebook.types import Clause

    over = Clause("s1", 1, "up to 3", True, ("srog_set",), "count")
    vague = Clause("s3", 1, "keep it reasonable", True, ("srog_set",), "count")
    res = sets_check.run(__import__("pathlib").Path("/nonexistent"), SET_MD, [over, vague], None)
    assert [(f.code, f.detail) for f in res.findings] == [("count_over", "4 requests; the rule allows at most 3")]
    assert res.notes == ("Rule s3: its count names no figure code can read; the set was not checked against it.",)


def test_two_units_through_the_gate_at_once_read_the_rules_once_and_keep_both(tmp_path):
    model = Model()

    def slow(stage_name, system, user, max_tokens):
        time.sleep(0.05)  # the first unit's read is still in flight when the second arrives
        return model(stage_name, system, user, max_tokens)

    run = _run(tmp_path, model)
    run._ask = lambda model_name: slow
    out: dict[str, str] = {}

    def one(key: str) -> None:
        out[key] = hook.at_gate(run, _unit(tmp_path, key=key), DRAFTED)

    threads = [threading.Thread(target=one, args=(k,)) for k in ("set-1", "set-2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert model.stages().count(reading.STAGE) == 1
    assert len(out) == 2 and all(PRIV in md for md in out.values())
    assert json.loads((tmp_path / reading.FILE).read_text())  # whole, never torn
    for key in ("set-1", "set-2"):
        assert json.loads((tmp_path / stage.DIR / f"{key}.json").read_text())["applied"]
    assert not list(tmp_path.rglob("*.tmp"))


# ---- a real first-draft run: the model call is the run's own doorway (D6, 2026-11-26) ----
class _RuleClient(ScriptedClient):
    """The drafting script, plus the rules stage's two reads, told apart by their system prompt."""

    def _answer(self, params):
        system = json.dumps(params.get("system"))
        for prompt, answer in ((reading.SYSTEM, READ), (grid.SYSTEM, GRID)):
            if json.dumps(prompt)[1:80] in system:
                return json.dumps(answer)
        return super()._answer(params)


def _first_draft(tmp_path: Path, client: ScriptedClient, cls: str = "discovery_response") -> DraftingRun:
    pricing = tmp_path / "pricing.json"
    pricing.write_text(json.dumps(PRICING), encoding="utf-8")
    inputs = make_inputs(tmp_path / "inputs", phrase_book={"path": "phrase-book.json", "stages": ["first_draft"]})
    (inputs / "phrase-book.json").write_text(json.dumps(BOOK_ROWS), encoding="utf-8")
    cfg = yaml.safe_load((inputs / "drafting-firm.yaml").read_text(encoding="utf-8"))
    cfg["inputs"]["phrase-book.json"] = hashlib.sha256((inputs / "phrase-book.json").read_bytes()).hexdigest()
    (inputs / "drafting-firm.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    jd = make_job(tmp_path / "job", cls=cls)
    run = DraftingRun(
        jd, inputs_dir=str(inputs), pricing=str(pricing), seat_factory=lambda: None, client=client, log=lambda _m: None
    )
    (run.data / firm_wording.FILE).write_text(json.dumps({"rules": RULES}), encoding="utf-8")  # frozen, none read
    return run


def test_a_first_draft_reads_its_unread_rules_through_its_own_doorway(tmp_path):
    """On origin/main e50de3a32 a first draft had no ``_ask``: every unread frozen
    rule failed the job ``rule_unchecked`` at the gate, with nothing delivered."""
    run = _first_draft(tmp_path, _RuleClient())
    assert not (run.data / reading.FILE).exists()  # nothing read yet: the read must be a model call
    out = hook.at_gate(run, _unit(tmp_path), DRAFTED)
    assert PRIV in render.split_notes(out)[0]
    rows = [json.loads(line) for line in (run.data / spend.LEDGER_NAME).read_text().splitlines() if line.strip()]
    assert [r["stage"] for r in rows] == [reading.STAGE, grid.STAGE]  # each priced and recorded by the doorway
    assert json.loads((run.data / reading.FILE).read_text())


class _SetClient(ScriptedClient):
    def _answer(self, params):
        system = json.dumps(params.get("system"))
        for prompt, answer in (
            (reading.SYSTEM, SET_READ),
            (sets_check.SYSTEM, {"clauses": [{"clause": 1, "numbers": ["4"]}]}),
        ):
            if json.dumps(prompt)[1:80] in system:
                return json.dumps(answer)
        return super()._answer(params)


def test_a_propounded_first_draft_reads_its_unread_rules_through_its_own_doorway(tmp_path):
    """12-02 (rule_unchecked): a propounded set's first draft refused "rule <id>
    is unread and no model call is available" with no call in the ledger. A
    real first-draft run of a set asks through its doorway."""
    run = _first_draft(tmp_path, _SetClient(), cls="discovery_set")
    (run.data / firm_wording.FILE).write_text(json.dumps({"rules": SET_RULES}), encoding="utf-8")
    out = hook.at_gate(run, _unit(tmp_path, key="srog-1", variant="special_interrogatories"), SET_MD)
    assert out == SET_MD
    rows = [json.loads(line) for line in (run.data / spend.LEDGER_NAME).read_text().splitlines() if line.strip()]
    assert [r["stage"] for r in rows] == [reading.STAGE, sets_check.STAGE]
    assert json.loads((run.data / stage.DIR / "srog-1.json").read_text())["findings"]


# ---- a first draft gated by a release before the firm's-words check (r22 round 8) ----
#: A rule asking an objection the invented book has no sentence for.
CUMULATIVE = [{"rule_id": "r9", "text": "On every production response object that it is cumulative."}]
CUMULATIVE_READ = {"rules": [{"rule": "r9", "clauses": [{"quote": "object that it is cumulative", "standing": True,
                                                        "act": "add_objection", "doc_types": ["rfp_response"],
                                                        "grounds": ["cumulative"], "when": "always"}]}]}  # fmt: skip


class _CumulativeClient(ScriptedClient):
    def _answer(self, params):
        if json.dumps(reading.SYSTEM)[1:80] in json.dumps(params.get("system")):
            return json.dumps(CUMULATIVE_READ)
        return super()._answer(params)


def _gated_on_main(tmp_path: Path, monkeypatch, gate_json: dict):
    """A first draft whose gate a release before the check marked done, with
    the gated text holding an objection that release's model wrote."""
    from jobs.drafting import finish

    run = _first_draft(tmp_path, _CumulativeClient())
    (run.data / firm_wording.FILE).write_text(json.dumps({"rules": CUMULATIVE}), encoding="utf-8")
    u = finish.Unit("set-1", "Responses", "requests_for_production", None, run.data / "units" / "set-1")
    u.data.mkdir(parents=True)
    written = "Responding Party objects to this request on the ground that it is cumulative of invented visits."
    final = DRAFTED.replace(
        "RESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\n", f"RESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\n{written} ", 1
    )
    assert written in final
    (u.data / finish.FINAL).write_text(final, encoding="utf-8")
    (u.data / "gate.json").write_text(json.dumps(gate_json), encoding="utf-8")
    run._done(u.stage("gate"))
    monkeypatch.setattr(finish.gate, "run", lambda *a, **k: {"passed": True, "refusals": [], "disposition": "pass"})
    return run, u, final


def test_a_first_draft_gated_before_the_check_is_gated_again_and_named(tmp_path, monkeypatch):
    """Stopped after its gate on a release without the check, resumed on this
    one: the gate runs again. The objection a firm RULE asks that the book has
    no words for once held the job; now it is delivered without the model's
    as drafted, and the notes name the rule as not confirmed (rule keeper R1).
    FALSIFIER: keep every done gate and the model's objection files."""
    run, u, final = _gated_on_main(tmp_path, monkeypatch, {"passed": True, "refusals": [], "repairs": []})
    got = run._gate(u, "the draft, never read on a resume")
    assert got != final and (run.data / reading.FILE).exists()  # gated again, never kept
    assert (
        "Responses 1, 2: the firm's rule \"On every production response object that it is cumulative.\" was not confirmed; the firm's standard wording has no sentence for the objection it asks."
        in got
    )
    assert [r[1:] for r in left_notes.kept(run.data)] == [("1", "phrase_missing", "rule:r9"),
                                                          ("2", "phrase_missing", "rule:r9")]  # fmt: skip


def test_a_first_draft_gated_under_the_check_is_kept_as_gated(tmp_path, monkeypatch):
    marked = {"passed": True, "refusals": [], "repairs": [], "firm_check": hook.FIRM_CHECK}
    run, u, final = _gated_on_main(tmp_path, monkeypatch, marked)
    assert run._gate(u, "the draft, never read on a resume") == final
    assert not (run.data / reading.FILE).exists()  # no stage, no read, no spend


def test_a_first_draft_whose_manifest_is_written_is_never_gated_again(tmp_path, monkeypatch):
    """Review F8: a first draft stopped after its manifest was written, gated
    before the check, was gated again on the resume; its document was made
    anew against the old manifest (a readback mismatch, notes off the reason).
    After the manifest, the gated text is kept and nothing is read or spent.
    FALSIFIER: the same unit without the manifest done is gated again (above)."""
    run, u, final = _gated_on_main(tmp_path, monkeypatch, {"passed": True, "refusals": [], "repairs": []})
    run._done("manifest")
    assert run._gate(u, "the draft, never read on a resume") == final
    assert not (run.data / reading.FILE).exists()  # no stage, no read, no spend
    assert left_notes.kept(run.data) == []
