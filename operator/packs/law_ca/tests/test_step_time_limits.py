"""Each document kind's step time limits cover the most agent runs the step's code can make (review 2, R2-8).

A step stopped by its time limit loses what its runs spent. The runs a step may make are named once, beside
the code that makes them (documents/job.py DRAFT_RUNS and CHECK_RUNS, documents/revise/flow.py
REVISE_DRAFT_RUNS and REVISE_CHECK_RUNS); these tests hold kind.toml to them and hold the code to its own lists,
so the two cannot drift.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from packs.law_ca.documents import job
from packs.law_ca.documents.revise import flow, located
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_flow import DOC, SHORT, SPEC, Ctx, _change

KINDS = Path(__file__).resolve().parents[1] / "kinds"
DOCUMENT_KINDS = (
    "discovery_responses",
    "discovery_set",
    "mediation_brief",
    "legal_memo",
    "depo_outline",
    "pleadings_chart",
    "osc_response",
)
WORST = {
    "draft": max(len(job.DRAFT_RUNS), len(flow.REVISE_DRAFT_RUNS)),
    "check": max(len(job.CHECK_RUNS), len(flow.REVISE_CHECK_RUNS)),
}


@pytest.mark.parametrize("kind", DOCUMENT_KINDS)
def test_each_steps_limit_covers_its_most_runs_and_codes_own_work(kind: str) -> None:
    steps = {s["id"]: s for s in tomllib.loads((KINDS / kind / "kind.toml").read_text())["step"]}
    for step, runs in WORST.items():
        assert job.RUN_TIMEOUT_S == flow.RUN_TIMEOUT_S
        # A revision request in plain words is located first, by a run of its own limit (revise/located.py).
        least = runs * job.RUN_TIMEOUT_S + located.TIMEOUT_S + job.STEP_MARGIN_S
        assert steps[step]["timeout_s"] >= least, (kind, step)


def _keys(path: Path) -> set[str]:
    """Every call key the module's code passes to a run, as written."""
    text = path.read_text(encoding="utf-8")
    found = set(re.findall(r'(?:ctx\.work|_draft|_verdict|_failures)\(\s*(?:ctx,\s*)?"([a-z_-]+)"', text))
    found |= set(re.findall(r'call_key: str = "([a-z_-]+)"', text))
    if 'f"{call_key}-exhibits"' in text:  # a draft's exhibits run, after whichever draft run made it
        found |= {f"{k}-exhibits" for k in found if k in ("draft", "redraft")}
    return found


def test_every_run_the_code_makes_is_one_its_step_lists() -> None:
    documents = Path(job.__file__).parent
    assert _keys(documents / "job.py") <= {*job.DRAFT_RUNS, *job.CHECK_RUNS}
    assert _keys(documents / "revise" / "flow.py") <= {*flow.REVISE_DRAFT_RUNS, *flow.REVISE_CHECK_RUNS}


def test_a_revisions_check_step_at_its_worst_makes_exactly_the_runs_it_lists(tmp_path: Path) -> None:
    """Its draft step ran on an earlier version, its first reply is one the run must correct (a new exhibit
    without the request's words for it), its first check gives no usable verdict, and a change fails: the
    step makes the revision, asks it once more, checks twice, asks the change again and checks it again."""
    quote = "shorten the objections to 2"
    longer = "Responding Party objects to this interrogatory as vague and overbroad and burdensome."
    unpaired = {"quote": quote, "file": DOC, "kind": "exhibit_add", "source": {"file": "x.pdf", "pages": [1]}}
    runs = {
        "propose": {"changes": [unpaired]},
        "propose_again": {"changes": [_change(quote, "item:2", "objections", "replace", longer)]},
        "check": {"changes": []},
        "check_again": {"changes": [{"id": 1, "verdict": "not_met", "say": "not shorter"}]},
        "repropose": {"changes": [_change(quote, "item:2", "objections", "shorten", SHORT)]},
        "recheck": {"changes": [{"id": 1, "verdict": "met"}]},
    }
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses()})
    ctx.results["draft"] = {"result": {"documents": [{"file": DOC}]}, "documents": [], "usage_micros": 0}
    checked = job.Job(SPEC, KINDS / "discovery_responses").run_step("check", ctx)
    assert isinstance(checked, job.Done), checked
    assert tuple(ctx.calls) == flow.REVISE_CHECK_RUNS


@pytest.mark.parametrize("kind", DOCUMENT_KINDS)
def test_every_stop_the_revision_path_can_give_is_declared_by_each_kind(kind: str) -> None:
    """A step's NeedHelp code must be one of the kind's ``[stops]``; the revision path's are flow.STOPS."""
    declared = set(tomllib.loads((KINDS / kind / "kind.toml").read_text())["stops"])
    assert set(flow.STOPS) <= declared, sorted(set(flow.STOPS) - declared)
