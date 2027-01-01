"""The miss collector's second pass (2026-12-02, after the $0 history run over
75 real requests): an unknown signature is a NEW CAUSE of its own, the
classifier that may only pick a registered sub or say ``new``, the sub-codes
a saved ledger already tells, and a hand finish nobody recorded.

Every value is invented. No test reads a seat, a workspace or a model: the
classifier runs on recordings or a fake caller that counts its calls."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from bin.lib import miss_channel as ch
from bin.lib import miss_classify as mc
from bin.lib import miss_derive as md
from bin.lib import miss_fixes as mf
from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

OPERATOR = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
J1, J2, J3 = "01KTJ0BX0000000000000000A1", "01KTJ0BX0000000000000000B2", "01KTJ0BX0000000000000000C3"
SECRET = "the Ornery Holdings set was wrong so I took it over"  # invented stand-in for a person's stop sentence
WS_ENV = {"FLY_APP_NAME": "ops-ashton-price"}
MODEL = "claude-sonnet-5-5"  # priced in operator/hermes-smd-overlay/shared/anthropic_pricing.json


def _spec():
    spec = importlib.util.spec_from_file_location("miss_collect", OPERATOR / "bin" / "miss-collect.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iso(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _row(action: str, minutes: float, **meta) -> dict:
    return {"id": f"{action}-{minutes}", "ts": _iso(minutes), "action_type": action, "metadata": json.dumps(meta)}


def _task(task: str, reason: str, *, t: float = 0, stage: str = "set-1:compose", req: str = "", matter: str = "M1",
         **sub) -> list:  # fmt: skip
    return [
        _row("DRAFTING_TASK_SUBMITTED", t, task_id=task, document_class="discovery_response", mode="draft",
             request_ref=req or f"<{task}@x>", matter_number=matter),
        _row("DRAFTING_TASK_PROGRESS", t + 1, task_id=task, stage=stage),
        _row("DRAFTING_TASK_FAILED", t + 2, task_id=task, document_class="discovery_response", reason=reason, **sub),
    ]  # fmt: skip


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _registry_without(tmp: Path, code: str) -> Path:
    """The real registry with one code removed from wherever it is listed."""
    doc = yaml.safe_load(ms.REGISTRY.read_text(encoding="utf-8"))
    doc["sub_codes"].pop(code, None)
    doc["codes"] = {work_kind: [c for c in codes if c != code] for work_kind, codes in doc["codes"].items()}
    out = tmp / "registry.yaml"
    out.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return out


# -- the registry knows every code the drafting kind and its broker can end with -------------


def test_every_drafting_ending_and_our_side_refusal_is_a_known_code(reg):
    sys.path.insert(0, str(OPERATOR / "runners" / "tasks"))
    sys.path.insert(0, str(OPERATOR))
    from tasks.drafting import endings
    from workspace_broker import drafting_verbs

    every = set(endings.ENDINGS) | set(drafting_verbs.REFUSAL_OUR_CODES) | {drafting_verbs.ADDITION_LEFT}
    assert sorted(c for c in every if not reg.known("drafting", c)) == []
    assert not reg.known("drafting", "planted_code") and not reg.known("drafting", "served_none", ms.NEW_SUB)


# -- 1. an unknown signature is a NEW CAUSE, in history and hourly: the deletion falsifier ------


def _history(tmp: Path, capsys, rows: list, census: list, key: list, *extra: str) -> tuple[int, str]:
    (tmp / "ledger.json").write_text(json.dumps(rows))
    (tmp / "rows.jsonl").write_text("".join(json.dumps(r) + "\n" for r in census))
    (tmp / "key.jsonl").write_text("".join(json.dumps({"row": r, "causes": c}) + "\n" for r, c in key))
    rc = _spec().main(["--history", "--ledger", str(tmp / "ledger.json"), "--census", str(tmp / "rows.jsonl"),
                       "--key", str(tmp / "key.jsonl"), *extra])  # fmt: skip
    return rc, capsys.readouterr().out


def test_deleting_a_code_from_the_registry_makes_its_misses_new_in_history(tmp_path, capsys):
    rows = [*_task(J1, "served_scan: only scans", stage="find"), *_task(J2, "rule_unmet: x", t=10)]
    census = [{"row_id": "r-1", "job_ids": [J1]}, {"row_id": "r-2", "job_ids": [J2]}]
    key = [("r-1", ["c20"]), ("r-2", ["c09"])]
    slug = "drafting--discovery_response--stop--find--served_scan--x"
    rc, out = _history(tmp_path, capsys, rows, census, key)
    assert "NEW causes=0 requests=0" in out and f"NEW {slug}" not in out
    rc, out = _history(tmp_path, capsys, rows, census, key, "--registry", str(_registry_without(tmp_path,
                                                                                                "served_scan")))  # fmt: skip
    assert f"NEW {slug} requests=1" in out and "NEW causes=1 requests=1" in out
    assert "NEW drafting--discovery_response--stop--compose--rule_unmet" not in out  # the rest stay known


def test_deleting_a_code_from_the_registry_makes_its_report_new_cause_hourly(tmp_path, reg):
    seat = ch.Seat(md.misses_from_rows(_task(J1, "served_scan: only scans", stage="find"), reg), [], "unknown")

    def hour(registry: ms.Registry, fixes: Path) -> tuple[dict, dict]:
        out = ch.run_once({"seat-a": seat}, registry, ms.Git(OPERATOR.parent), fixes, ch.State(), [], [], T0)
        return out, mf.read_all(fixes)[0]

    out, reps = hour(reg, tmp_path / "known")
    assert out == {"opened": 1} and [r.headline().split(" ")[1] for r in reps.values()] == ["OPEN"]
    out, reps = hour(ms.load(_registry_without(tmp_path, "served_scan")), tmp_path / "unknown")
    assert out == {"opened": 1, "new_cause": 1}
    (rep,) = reps.values()
    assert rep.headline().startswith("- NEW CAUSE drafting--discovery_response--stop--find--served_scan--x")
    # a second hour keeps it NEW CAUSE: never quietly folded into OPEN while the registry does not know it
    state = ch.State()
    unknown = ms.load(_registry_without(tmp_path, "served_scan"))
    ch.run_once({"seat-a": seat}, unknown, ms.Git(OPERATOR.parent), tmp_path / "unknown", state, [], [], T0)
    assert [r.status for r in mf.read_all(tmp_path / "unknown")[0].values()] == ["new"]


# -- 2. the classifier --------------------------------------------------------------------------


def _stop(**kw) -> ms.Miss:
    return ms.Miss(**{"work_kind": "drafting", "kind": "discovery_response", "event": "stop", "stage": "compose",
                      "code": "stopped_by_smd", "task": J1, **kw})  # fmt: skip


class Fake:
    def __init__(self, answer: str, tokens_in: int = 300, tokens_out: int = 2) -> None:
        self.answer, self.tin, self.tout, self.calls = answer, tokens_in, tokens_out, 0

    def __call__(self, text: str, model: str) -> tuple[str, int, int]:
        self.calls += 1
        return self.answer, self.tin, self.tout


def test_the_classifier_is_off_unless_asked_and_never_reads_the_sentence(reg):
    m = _stop()
    fake = Fake("hand_finish")
    got = mc.classify(reg, [(m, SECRET)], mc.Settings(), call=fake, env=WS_ENV)
    assert got.eligible == 1 and fake.calls == 0 and m.sub == "" and got.line().startswith("CLASSIFIER mode=off")


def test_on_runs_only_in_a_client_workspace(reg):
    fake = Fake("hand_finish")
    got = mc.classify(reg, [(_stop(), SECRET)], mc.Settings("on", MODEL), call=fake, env={"FLY_APP_NAME": "smd-ops"})
    assert got.refused == "not_a_client_workspace" and fake.calls == 0
    got = mc.classify(reg, [(_stop(), SECRET)], mc.Settings("on"), call=fake, env=WS_ENV)
    assert got.refused == "no_model" and fake.calls == 0  # whoever turns it on names the model
    with pytest.raises(ValueError):
        mc.classify(reg, [(_stop(), SECRET)], mc.Settings("on", "unpriced-model"), call=fake, env=WS_ENV)
    assert fake.calls == 0


def test_on_is_priced_before_any_call_and_refused_whole_over_the_cap(reg):
    items = [(_stop(task=f"J{i}"), SECRET) for i in range(5)]
    fake = Fake("hand_finish")
    got = mc.classify(reg, items, mc.Settings("on", MODEL, cap_usd=0.000001), call=fake, env=WS_ENV)
    assert got.refused == "estimate_over_cap" and fake.calls == 0 and got.estimate_usd > 0.000001
    assert all(m.sub == "" for m, _ in items)


def test_on_stops_calling_at_the_hard_cap_from_what_it_spent(reg):
    items = [(_stop(task=f"J{i}"), SECRET) for i in range(4)]
    est = sum(mc.estimate_usd(MODEL, mc.prompt(reg, m, w)) for m, w in items)
    fake = Fake("hand_finish", tokens_in=20_000)  # each real call bills far more than priced
    got = mc.classify(reg, items, mc.Settings("on", MODEL, cap_usd=est), call=fake, env=WS_ENV)
    assert fake.calls < 4 and got.unanswered == 4 - fake.calls and got.spent_usd <= est + mc.price_usd(
        MODEL, 20_000, 2)  # fmt: skip


def test_only_an_answer_from_the_list_is_kept_and_new_is_a_new_cause(reg, tmp_path):
    a, b, c = _stop(task="A"), _stop(task="B"), _stop(task="C")
    items = [(a, SECRET), (b, SECRET + " again"), (c, SECRET + " once more")]
    book = {mc.prompt_key(mc.prompt(reg, a, SECRET)): " Duplicate.",
            mc.prompt_key(mc.prompt(reg, b, SECRET + " again")): "the bar number was wrong",
            mc.prompt_key(mc.prompt(reg, c, SECRET + " once more")): "new"}  # fmt: skip
    (tmp_path / "answers.json").write_text(json.dumps(book))
    got = mc.classify(reg, items, mc.Settings("recorded", answers=tmp_path / "answers.json"))
    assert (a.sub, b.sub, c.sub) == ("duplicate", "", ms.NEW_SUB)
    assert (got.picked, got.invalid, got.new, got.asked) == (1, 1, 1, 3)
    assert reg.known(c.work_kind, c.code, c.sub) is False and c.slug.endswith("--stopped_by_smd--new")
    assert reg.split(b.code, b.sub)  # an answer outside the list leaves it split


def test_on_records_each_checked_answer_so_a_rerun_is_free(reg, tmp_path):
    answers = tmp_path / "answers.json"
    mc.classify(
        reg, [(_stop(), SECRET)], mc.Settings("on", MODEL, answers=answers), call=Fake("rule_missing"), env=WS_ENV
    )
    text = answers.read_text()
    assert SECRET not in text and list(json.loads(text).values()) == ["rule_missing"]
    m = _stop()
    fake = Fake("other")
    mc.classify(reg, [(m, SECRET)], mc.Settings("recorded", answers=answers), call=fake)
    assert m.sub == "rule_missing" and fake.calls == 0


def test_history_feeds_the_stop_sentence_to_the_classifier_and_prints_counts_only(tmp_path, capsys, reg):
    rows = [*_task(J1, f"stopped_by_smd: by captain: {SECRET}"), *_task(J2, f"stopped_by_smd: by captain: {SECRET}!",
                                                                    t=10)]  # fmt: skip
    census = [{"row_id": "r-1", "job_ids": [J1]}, {"row_id": "r-2", "job_ids": [J2]}]
    key = [("r-1", ["c04"]), ("r-2", ["c07"])]
    m1, m2 = _stop(), _stop(task=J2)
    book = {mc.prompt_key(mc.prompt(reg, m1, SECRET)): "hand_finish",
            mc.prompt_key(mc.prompt(reg, m2, SECRET + "!")): "add_to_request"}  # fmt: skip
    (tmp_path / "answers.json").write_text(json.dumps(book))
    rc, off = _history(tmp_path, capsys, rows, census, key)
    assert "SPLIT drafting--discovery_response--stop--compose--stopped_by_smd--x causes=c04,c07" in off
    rc, on = _history(tmp_path, capsys, rows, census, key, "--classify", "recorded", "--answers",
                      str(tmp_path / "answers.json"))  # fmt: skip
    assert "CAUSE c04 hand=1 own=1 SEPARATED" in on and "CAUSE c07 hand=1 own=1 SEPARATED" in on
    assert "SPLIT" not in on.replace("SELFCHECK", "") and "picked=2" in on
    assert SECRET not in off + on and "captain" not in off + on


# -- 3. sub-codes the saved ledger already tells ----------------------------------------------------


@pytest.mark.parametrize(("reason", "sub"), [
    ("audit_unrepaired: 2 audit finding(s) (INVENTED at Nos. 4) in the RFP set on a full read after 3 repair(s), "
     "1 of them the last full read also found; see audit-v4.md", "persisting"),
    ("audit_unrepaired: 1 audit finding(s) (DRIFTS at No. 2) in the SROG set that a repair could not place; x",
     "unplaced"),
    ("audit_unrepaired: 3 audit finding(s) (x) in the set after two repairs that did not reduce them; x", "stalled"),
    ("audit_unrepaired: 1 audit finding(s) (x) in the set after 4 repairs; x", "budget"),
    ("audit_unrepaired: 1 audit finding(s) (x) in the set after 2 repair(s), with the job's $3.00 repair cap spent",
     "budget"),
    ("audit_unrepaired: 1 audit finding(s) (x) in the set after a repair was refused for adding a fact the file "
     "does not hold; x", "guard_any"),
    ("audit_unrepaired: every served set was held for SMD: RFP: 1 finding that a repair could not place", ""),
    ("audit_unrepaired: findings left", ""),
])  # fmt: skip
def test_audit_unrepaired_takes_the_sub_its_fixed_words_name(reg, reason, sub):
    (m,) = md.misses_from_rows(_task(J1, reason, stage="set-1:audit"), reg)
    assert m.sub == sub


def test_a_sub_the_site_emitted_wins_over_one_derived(reg):
    (m,) = md.misses_from_rows(_task(J1, "audit_unrepaired: x that a repair could not place", sub_code="budget"), reg)
    assert m.sub == "budget"


def test_stopped_by_smd_tells_a_duplicate_and_an_added_ask_from_the_ledger_and_nothing_else(reg):
    rows = [
        *_task(J1, "audit_unrepaired: x", req="<one@x>")[:2],
        *_task(J2, f"stopped_by_smd: by captain: {SECRET}", req="<one@x>", t=5),  # the later task of one request
        *_task(J1, "audit_unrepaired: x", req="<one@x>", t=6)[2:],  # J1 was still running when J2 was submitted
        _row("DRAFTING_TASK_SUBMITTED", 20, task_id=J3, document_class="discovery_response", request_ref="<two@x>"),
        _row("DRAFTING_TASK_REQUEST_ADDED", 21, task_id=J3, result="joined"),
        _row("DRAFTING_TASK_FAILED", 22, task_id=J3, reason=f"stopped_by_smd: by captain: {SECRET}"),
        *_task("01KTJ0BX0000000000000000D4", f"stopped_by_smd: by captain: {SECRET}", req="<three@x>", t=30),
    ]  # fmt: skip
    d = md.Deriver(reg).feed(rows)
    got = {m.task: m.sub for m in d.misses() if m.code == "stopped_by_smd"}
    assert got == {J2: "duplicate", J3: "add_to_request", "01KTJ0BX0000000000000000D4": ""}
    assert d.why[(J2, "stopped_by_smd")] == SECRET  # kept in memory for the classifier only
    assert SECRET not in repr(d.misses())


def test_a_stop_before_the_task_ever_ran_is_queued_and_only_when_nothing_else_names_it(reg):
    """FALSIFIER: drop the queued rule in _settle_stops and Q1 reads ""; read a
    RUNNING or PROGRESS row AFTER the stop as "ran" and Q3 loses it."""
    stop = f"stopped_by_smd: by captain: {SECRET}"
    q1, q2, q3, q4 = (f"01KTJ0BX0000000000000000Q{n}" for n in range(1, 5))

    def sub(j: str, t: float) -> dict:
        return _row(
            "DRAFTING_TASK_SUBMITTED", t, task_id=j, document_class="discovery_response", request_ref=f"<{j}@x>"
        )

    rows = [
        sub(q1, 0), _row("DRAFTING_TASK_FAILED", 2, task_id=q1, reason=stop),  # never ran
        sub(q2, 10), _row("DRAFTING_TASK_RUNNING", 11, task_id=q2),
        _row("DRAFTING_TASK_FAILED", 12, task_id=q2, reason=stop),  # ran: no queued
        sub(q3, 20), _row("DRAFTING_TASK_FAILED", 21, task_id=q3, reason=stop),
        _row("DRAFTING_TASK_PROGRESS", 22, task_id=q3, stage="set-1:compose"),  # a late row is not a start
        sub(q4, 30), _row("DRAFTING_TASK_FAILED", 31, task_id=q4, reason="stopped_by_smd: by captain: a duplicate"),
    ]  # fmt: skip
    got = {m.task: m.sub for m in md.Deriver(reg).feed(rows).misses() if m.code == "stopped_by_smd"}
    assert got == {q1: "queued", q2: "", q3: "queued", q4: "duplicate"}  # the words win over queued


def test_two_smd_stops_on_one_task_keep_their_own_sub(reg):
    """r38 P2. FALSIFIER: key a task's stop sentence by code alone and the second
    sentence overwrites the first, so both stops read wrong_input."""
    rows = [
        _row("DRAFTING_TASK_SUBMITTED", 0, task_id=J1, document_class="memo", request_ref="<a@x>"),
        _row("DRAFTING_TASK_RUNNING", 1, task_id=J1),
        _row("DRAFTING_TASK_FAILED", 2, task_id=J1, reason="stopped_by_smd: by captain: finishing by hand"),
        _row("DRAFTING_TASK_RUNNING", 4, task_id=J1),
        _row("DRAFTING_TASK_FAILED", 5, task_id=J1, reason="stopped_by_smd: by captain: wrong matter"),
    ]  # fmt: skip
    got = sorted(m.sub for m in md.Deriver(reg).feed(rows).misses() if m.code == "stopped_by_smd")
    assert got == ["hand_finish", "wrong_input"]


def test_two_smd_stops_with_unnamed_words_keep_the_second_ones_added_ask(reg):
    """r38 P3. FALSIFIER: dedupe an SMD stop on its first-guess sub (both empty)
    before the ledger's structure settles it, and the second stop, which
    followed an added ask, is folded into the first and add_to_request is lost."""
    rows = [
        _row("DRAFTING_TASK_SUBMITTED", 0, task_id=J1, document_class="memo", request_ref="<e@x>"),
        _row("DRAFTING_TASK_RUNNING", 1, task_id=J1),
        _row("DRAFTING_TASK_FAILED", 2, task_id=J1, reason="stopped_by_smd: by captain: checking"),
        _row("DRAFTING_TASK_RUNNING", 4, task_id=J1),
        _row("DRAFTING_TASK_REQUEST_ADDED", 5, task_id=J1, result="accepted"),
        _row("DRAFTING_TASK_FAILED", 6, task_id=J1, reason="stopped_by_smd: by captain: checking again"),
    ]  # fmt: skip
    got = sorted(m.sub for m in md.Deriver(reg).feed(rows).misses() if m.code == "stopped_by_smd")
    assert got == ["", "add_to_request"]


def test_a_recorded_hand_delivery_carries_its_stops_code_and_sub_never_uncoded(reg):
    """r38 P2. FALSIFIER: sign the hand delivery from its own run block (which
    names no code) and it reads uncoded, a NEW CAUSE."""
    rows = [
        _row("DRAFTING_TASK_SUBMITTED", 0, task_id=J2, document_class="memo", request_ref="<b@x>"),
        _row("DRAFTING_TASK_RUNNING", 1, task_id=J2),
        _row("DRAFTING_TASK_FAILED", 2, task_id=J2, reason="audit_unrepaired: the draft did not reduce"),
        _row("DRAFTING_TASK_DELIVERED", 4, task_id=J2, run={"event": "hand_delivery", "by": "smd",
                                                          "release": "img:abcdef1"}),
    ]  # fmt: skip
    ms_ = md.Deriver(reg).feed(rows).misses()
    stop = next(m for m in ms_ if m.event == "stop")
    (helped,) = [m for m in ms_ if m.event == "helped"]
    assert (
        (helped.code, helped.sub, helped.by) == (stop.code, stop.sub, "smd") == ("audit_unrepaired", "stalled", "smd")
    )
    assert reg.known(helped.work_kind, helped.code, helped.sub)


class _FixedIn:
    """A fix that is in release img:bbbbbbb and no other."""

    def fix_commit(self, slug: str):
        return "aaaaaaa" if "audit_unrepaired--stalled" in slug else None

    def is_ancestor(self, fix: str, rel: str):
        return rel.startswith("bbbbbbb")

    def changed(self, sha: str):
        return []


def test_a_resumed_task_failing_the_same_way_on_the_fixed_release_marks_recurred(reg, tmp_path):
    """r38 P1. FALSIFIER: keep only a task's first miss per (event, code, sub), or
    count a miss once per task whatever its release, and the report stays FIX
    PENDING after the fix failed on the seat."""
    reason = "audit_unrepaired: two repairs did not reduce"
    hour1 = [
        _row("DRAFTING_TASK_SUBMITTED", 0, task_id=J1, document_class="memo", request_ref="<a@x>"),
        _row("DRAFTING_TASK_RUNNING", 1, task_id=J1, run={"release": "img:ccccccc"}),
        _row("DRAFTING_TASK_FAILED", 2, task_id=J1, reason=reason, run={"release": "img:ccccccc"}),
    ]  # fmt: skip
    hour2 = hour1 + [
        _row("DRAFTING_TASK_RUNNING", 120, task_id=J1, run={"release": "img:bbbbbbb"}),
        _row("DRAFTING_TASK_FAILED", 125, task_id=J1, reason=reason, run={"release": "img:bbbbbbb"}),
    ]  # fmt: skip
    fixes, state = tmp_path / "fixes", ch.State()
    outs = []
    for rows, hours in ((hour1, 1), (hour2, 3), (hour2, 4)):
        d = md.Deriver(reg).feed(rows)
        seat = ch.Seat(d.misses(), d.passes(), d.latest)
        outs.append(ch.run_once({"seat-a": seat}, reg, _FixedIn(), fixes, state, [], [], T0 + timedelta(hours=hours)))
    assert outs[1].get("recurred") == 1 and outs[2] == {}  # a third read counts nothing again
    (report,) = fixes.iterdir()
    assert "RECURRED" in report.read_text(encoding="utf-8").splitlines()[1]


def test_a_live_reason_reading_none_is_a_new_cause_not_the_census_code(reg, tmp_path):
    """r38 P3. FALSIFIER: list the census's first_stop codes in the live registry
    and a stray "None" reason opens as a known OPEN report."""
    rows = [
        _row("DRAFTING_TASK_SUBMITTED", 0, task_id=J3, document_class="memo", request_ref="<c@x>"),
        _row("DRAFTING_TASK_RUNNING", 1, task_id=J3),
        _row("DRAFTING_TASK_FAILED", 2, task_id=J3, reason="None"),
    ]  # fmt: skip
    d = md.Deriver(reg).feed(rows)
    out = ch.run_once({"s": ch.Seat(d.misses(), d.passes(), d.latest)}, reg, _FixedIn(), tmp_path, ch.State(), [], [],
                      T0 + timedelta(hours=1))  # fmt: skip
    (report,) = tmp_path.iterdir()
    assert out.get("new_cause") == 1 and "NEW CAUSE" in report.read_text(encoding="utf-8").splitlines()[1]


def test_queued_is_a_registered_stop_sub_derived_from_the_ledger(reg):
    assert reg.sub("stopped_by_smd", "queued") == "queued"


def test_a_refusal_takes_its_code_from_inside_the_detail_never_the_document_class(reg):
    rows = [_row("DELIVERY_PROOF_FAILED", 1, work_kind="drafting", code="smd_owed", kind="drafting_refused",
                 detail="discovery_set for matter 77 refused on our side: lane_not_enabled", request_ref="<a@x>"),
            _row("DELIVERY_PROOF_FAILED", 2, work_kind="drafting", code="smd_owed", kind="drafting_addition",
                 detail=f"addition to the discovery_response for matter 77; job {J1} had ended failed",
                 request_ref="<b@x>")]  # fmt: skip
    assert [(m.kind, m.code) for m in md.misses_from_rows(rows, reg)] == [
        ("discovery_set", "lane_not_enabled"),
        ("discovery_response", "addition_job_ended"),
    ]


def test_history_takes_a_waiting_tasks_kind_from_its_own_submitted_row(tmp_path, capsys):
    rows = [_row("DRAFTING_TASK_SUBMITTED", 0, task_id=J1, document_class="discovery_response", mode="revise"),
            _row("DRAFTING_TASK_SUBMITTED", 1, task_id=J2, document_class="discovery_set", mode="revise")]  # fmt: skip
    census = [{"row_id": "r-1", "job_ids": [J1], "kind": "revise_filed", "first_stop": "submit/lane_unproven"},
              {"row_id": "r-2", "job_ids": [J2], "kind": "revise_filed", "first_stop": "submit/lane_unproven"}]  # fmt: skip
    rc, out = _history(tmp_path, capsys, rows, census, [("r-1", ["c01"]), ("r-2", ["c11"])])
    assert "CAUSE c01 hand=1 own=1 SEPARATED" in out and "CAUSE c11 hand=1 own=1 SEPARATED" in out
    assert "SIG drafting--discovery_set.revise--stop--submit--lane_unproven--x requests=1" in out


# -- 4. a hand finish nobody recorded ---------------------------------------------------------------


def _files(tmp: Path, *events: tuple[str, float, bool]) -> Path:
    p = tmp / "files.jsonl"
    p.write_text("".join(json.dumps({"matter": m, "at": _iso(t), "ours": o}) + "\n" for m, t, o in events))
    return p


def test_a_stopped_task_then_a_file_on_its_matter_not_ours_is_a_hand_finish(tmp_path, reg):
    rows = [*_task(J1, "audit_unrepaired: x that a repair could not place", stage="set-1:audit"),
            *_task(J2, "served_none: none", t=10, matter="M2"),
            _row("DRAFTING_TASK_SUBMITTED", 40, task_id=J3, document_class="discovery_response", matter_number="M3"),
            _row("DRAFTING_TASK_DELIVERED", 41, task_id=J3),
            *_task("01KTJ0BX0000000000000000D4", "served_none: none", t=30, matter="M3")]  # fmt: skip
    d = md.Deriver(reg).feed(rows)
    files = mx.read_files(_files(tmp_path, ("M1", 60, False),   # after J1's stop, not ours: a hand finish
                                 ("M2", 5, False),              # before J2's stop: nothing
                                 ("M2", 90, True),              # ours by the feed: nothing
                                 ("M3", 50, False)))  # fmt: skip
    got = mx.hand_finishes(d.misses(), d.facts(), files)
    assert [(m.task, m.event, m.code, m.sub, m.by) for m in got] == [
        (J1, "helped", "audit_unrepaired", "unplaced", "inferred")
    ]
    # within the window after our own delivery on that matter, a file is ours whatever the feed says
    late = mx.read_files(_files(tmp_path, ("M3", 41 + 31, False)))
    assert [m.task for m in mx.hand_finishes(d.misses(), d.facts(), late)] == ["01KTJ0BX0000000000000000D4"]


def test_a_task_our_own_tool_already_recorded_as_helped_gets_no_second_one(tmp_path, reg):
    rows = [*_task(J1, "served_none: none"),
            _row("DRAFTING_TASK_DELIVERED", 9, task_id=J1, run={"event": "hand_delivery", "by": "smd"})]  # fmt: skip
    d = md.Deriver(reg).feed(rows)
    assert mx.hand_finishes(d.misses(), d.facts(), mx.read_files(_files(tmp_path, ("M1", 60, False)))) == []


def test_history_counts_hand_finishes_from_the_files_and_the_census(tmp_path, capsys):
    rows = [*_task(J1, "served_none: none"), *_task(J2, "served_none: none", t=10, matter="M2")]
    census = [{"row_id": "r-1", "job_ids": [J1]}, {"row_id": "r-2", "job_ids": [J2], "person_action": ["hand_filed"]}]
    rc, out = _history(tmp_path, capsys, rows, census, [("r-1", ["c20"]), ("r-2", ["c20"])],
                       "--files", str(_files(tmp_path, ("M1", 60, False))), "--hand-action", "hand_filed")  # fmt: skip
    assert "HANDFINISH from_files=1 from_census=1" in out
    assert "SIG drafting--discovery_response--helped--compose--served_none--x requests=2" in out
    assert "M1" not in out and "M2" not in out
