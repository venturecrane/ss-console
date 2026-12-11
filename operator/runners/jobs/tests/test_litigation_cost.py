"""What the litigation lane's reads cost, and that every check stays (2026-12-11).

Measured before this change: $126 for one status-list run, $417 for five, single
runs $42 to $191. Three causes: the three passes over a matter shared no cached
prefix (each began with its own instructions and today's date), the breakdown's
verify and audit re-sent every chunk in full and one new paper re-read every
chunk of its case, and the audit ran with no limits of its own. A held
negotiation document was also read again on each of its three retries.

Every name, number and date here is invented. No model is called: the clients
are scripted fakes.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_job, matter_docs
from jobs_testkit import make_pdf
from jobs.litigation import papers
from jobs.litigation.run import LitigationRun

TODAY = dt.date(2026, 10, 7)


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def _lit(tmp_path: Path, client: Any, job: str = "job", **firm: Any) -> LitigationRun:
    seat = LitSeat({M1: matter_docs()})
    return LitigationRun(
        make_job(tmp_path / job),
        inputs_dir=str(make_inputs(tmp_path / "inputs", **firm)),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )


def _firsts(client: ScriptedLit) -> dict[str, dict[str, Any]]:
    """Each pass's first call, by the pass its instructions name."""
    out: dict[str, dict[str, Any]] = {}
    for c in client.calls:
        text = json.dumps(c.get("system"))
        role = "read" if "YOUR PASS: determine" in text else "audit" if "last check before" in text else "verify"
        out.setdefault(role, c)
    return out


def _papers_block(call: dict[str, Any]) -> dict[str, Any]:
    system = call["system"]
    assert isinstance(system, list) and len(system) == 2, "the papers block and the pass's instructions"
    return system[0]


# ---- a: the papers first, identical in every pass ----------------------------------------------
def test_the_papers_block_is_identical_in_all_three_passes_and_comes_before_anything_per_pass(tmp_path):
    client = ScriptedLit()
    assert _lit(tmp_path, client).run().verdict == "delivered"
    firsts = _firsts(client)
    assert set(firsts) == {"read", "verify", "audit"}
    blocks = {role: _papers_block(c) for role, c in firsts.items()}
    texts = {b["text"] for b in blocks.values()}
    assert len(texts) == 1, "byte-identical in read, verify and audit"
    [text] = texts
    assert text.startswith(papers.INTRO) and "ANSWER OF DEFENDANT" in text and "DOCUMENT TEXTS (" in text
    for role, c in firsts.items():
        assert "cache_control" in blocks[role], role
        # nothing a pass owns comes before the papers: not its instructions, not its result to check
        assert "YOUR PASS" not in text and "THE RESULT TO CHECK" not in text and "MATTER:" not in text
        # the tool list (cached before the system prompt) is the same in every pass
        assert [t["name"] for t in c["tools"]] == [t["name"] for t in firsts["read"]["tools"]]
    # the matter's file list and the per-pass request ride in the user turn, without the texts
    assert "DOCUMENT TEXTS" not in json.dumps(firsts["read"]["messages"])


def test_todays_date_is_outside_the_cached_block_and_on_the_last_line(tmp_path):
    client = ScriptedLit()
    assert _lit(tmp_path, client).run().verdict == "delivered"
    for role, c in _firsts(client).items():
        head, instructions = c["system"]
        assert TODAY.isoformat() not in head["text"], role
        assert instructions["text"].rstrip().endswith(f"Today is {TODAY.isoformat()}."), role


def test_the_read_holds_the_papers_for_an_hour_when_verify_shares_its_model(tmp_path):
    client = ScriptedLit()
    assert _lit(tmp_path, client).run().verdict == "delivered"
    firsts = _firsts(client)
    assert firsts["read"]["model"] == firsts["verify"]["model"]
    assert _papers_block(firsts["read"])["cache_control"] == papers.ONE_HOUR
    assert _papers_block(firsts["audit"])["cache_control"] == papers.FIVE_MINUTES


# ---- d: the audit's own limits -----------------------------------------------------------------
def test_the_audit_sends_its_effort_and_a_lower_max_tokens(tmp_path):
    client = ScriptedLit()
    assert _lit(tmp_path, client).run().verdict == "delivered"
    firsts = _firsts(client)
    audit = firsts["audit"]
    assert audit["output_config"] == {"effort": papers.AUDIT_EFFORT}
    assert audit["max_tokens"] == papers.AUDIT_MAX_TOKENS < firsts["read"]["max_tokens"]
    assert "output_config" not in firsts["read"]  # the read keeps the model's default, as before


# ---- the variation the fix was not built from ----------------------------------------------------
def test_on_separate_models_the_read_marks_five_minutes_and_observe_mode_shares_its_own_tools(tmp_path):
    """Built on one model for read and verify with events enforced; here the
    verify runs on another model (nothing to share, so no hour's premium) and
    the seat observes (the observe-shape result tool). The papers block is
    still first and identical, and the date still last."""
    models = {"read": "claude-sonnet-5", "verify": "claude-opus-5", "audit": "claude-opus-5"}
    client = ScriptedLit()
    r = _lit(tmp_path, client, models=models)
    r.events_enforced = False
    assert r.run().verdict == "delivered"
    firsts = _firsts(client)
    assert len({_papers_block(c)["text"] for c in firsts.values()}) == 1
    assert _papers_block(firsts["read"])["cache_control"] == papers.FIVE_MINUTES
    names = [t["name"] for t in firsts["read"]["tools"]]
    assert names[-2:] == ["record_result", "record_verdicts"] and all(
        [t["name"] for t in c["tools"]] == names for c in firsts.values()
    )


def test_a_matter_with_no_text_shown_sends_its_instructions_alone(tmp_path):
    assert papers.split("FILES ONLY") == ("FILES ONLY", "")
    assert papers.system("", "instructions", dict(papers.FIVE_MINUTES)) == "instructions"


# ---- an unchanged matter costs nothing ---------------------------------------------------------
def test_an_unchanged_matter_makes_no_call(tmp_path):
    assert _lit(tmp_path, ScriptedLit()).run().verdict == "delivered"
    again = ScriptedLit()
    v = _lit(tmp_path, again, job="job2").run()
    assert v.verdict == "delivered", v.reason
    assert [c for c in again.calls if "Transcribe every word" not in json.dumps(c["messages"])] == []
    assert v.cents == 0


# ---- the ledger prices an hour's cache write at its own rate -------------------------------------
def test_an_hours_cache_write_is_priced_at_its_premium_and_a_card_without_it_refuses(pricing_path):
    from types import SimpleNamespace

    from jobs.budget import BudgetError, Pricing
    from jobs.ledger import usage_dict

    usage = SimpleNamespace(
        input_tokens=0,
        output_tokens=0,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=1_000_000,
        cache_creation=SimpleNamespace(ephemeral_1h_input_tokens=1_000_000, ephemeral_5m_input_tokens=0),
    )
    row = {"model": "claude-sonnet-5", **usage_dict(usage)}
    assert row["cache_write_1h"] == 1_000_000
    p = Pricing.load(pricing_path)
    assert p.price_row(row) == pytest.approx(2.00 * 2.0)  # $2 a million input, at the 1-hour 2x
    five = {k: v for k, v in row.items() if k != "cache_write_1h"}
    assert p.price_row(five) == pytest.approx(2.00 * 1.25)
    assert "cache_write_1h" not in usage_dict(SimpleNamespace(cache_creation_input_tokens=5))
    card = json.loads(pricing_path.read_text())
    del card["_meta"]["multipliers"]["cache_write_1h"]
    pricing_path.write_text(json.dumps(card))
    with pytest.raises(BudgetError):
        Pricing.load(pricing_path).price_row(row)


# ---- b and c: the breakdown ---------------------------------------------------------------------
#: One long uncited paper's page: six pages make a paper several times an opening.
RFP_LINE = "Request for Production, Set {n}, served on defendant Delta by mail. "
#: Big enough that each long paper is its own part and the short ones share one.
PART_CHARS = 20_000


def _d12_docs(extra: int = 0, long_papers: int = 1) -> list[tuple[str, str, bytes, str]]:
    """Discovery papers: the two the scripted read cites, ``long_papers`` long
    uncited ones (older), and ``extra`` newer short ones."""
    from test_litigation_discovery12 import disc_docs

    out = list(disc_docs())
    for i in range(long_papers):
        pages = ["\n".join([RFP_LINE.format(n=i + 1)] * 40)] * 6
        out.append(
            (f"f-rp{i}", f"Request for Production Set {i + 1}.pdf", make_pdf(pages), f"2026-02-0{i + 1}T10:00:00")
        )
    for i in range(extra):
        body = f"Special Interrogatories, Set {i + 2}, served October {10 + i}, 2026 on defendant Delta."
        out.append(
            (f"f-n{i}", f"Special Interrogatories Set {i + 2}.pdf", make_pdf([body]), f"2026-10-{10 + i}T10:00:00")
        )
    return out


def _d12(root: Path, name: str, docs: list, client: Any, **kw: Any) -> Any:
    from test_litigation_discovery12 import _kw

    from jobs.litigation.discovery12.run import Discovery12Run

    root.mkdir(parents=True, exist_ok=True)
    if not (root / "pricing.json").is_file():
        from jobs_testkit import PRICING

        (root / "pricing.json").write_text(json.dumps(PRICING))
    args = {**_kw(root, LitSeat({M1: docs}), client), **kw}
    return Discovery12Run(make_job(root / name, report="discovery12"), **args)


def _requests(client: Any) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {"read": [], "verify": [], "audit": []}
    for batch_ in client.submitted:
        for q in batch_:
            system = json.dumps(q["params"].get("system"))
            read = "YOUR PASS: determine all twelve" in system
            out["read" if read else "audit" if "last check before" in system else "verify"].append(q)
    return out


def _user(q: dict[str, Any]) -> str:
    c = q["params"]["messages"][0]["content"]
    return c if isinstance(c, str) else "".join(b.get("text", "") for b in c)


@pytest.fixture
def _parts(monkeypatch: Any) -> None:
    from jobs.litigation.discovery12 import batch, sections

    monkeypatch.setattr(batch, "CHUNK_CHARS", PART_CHARS)
    # a part without the cited papers prints its dates as unconfirmed; the share
    # rule is not what these tests measure
    monkeypatch.setattr(sections, "MAX_UNCONFIRMED_SHARE", 1.0)


def test_verify_and_audit_get_the_cited_papers_whole_and_the_rest_by_their_openings(tmp_path):
    from test_litigation_discovery12 import Scripted12

    from jobs.litigation.discovery12 import reuse

    client = Scripted12()
    assert _d12(tmp_path, "job", _d12_docs(), client).run().verdict == "delivered"
    asked = _requests(client)
    [read] = asked["read"]
    assert "===== page 6 =====" in _user(read)  # the read gets every paper whole
    for role in ("verify", "audit"):
        [q] = asked[role]
        text = _user(q)
        assert "Form Interrogatories, Set One, served by mail" in text  # cited: whole
        assert "Responses to Form Interrogatories, Set One." in text  # cited: whole
        assert "Request for Production Set 1.pdf" in text and reuse.MORE in text  # uncited: its opening
        assert "===== page 3 =====" not in text and len(text) < len(_user(read)) // 2, role
    assert asked["audit"][0]["params"]["output_config"] == {"effort": "medium"}
    assert "output_config" not in asked["read"][0]["params"]


def test_one_new_paper_reads_only_the_part_it_lands_in(tmp_path, monkeypatch, _parts):
    from test_litigation_discovery12 import Scripted12

    from jobs.litigation.discovery12 import reuse

    first = Scripted12()
    assert _d12(tmp_path, "job1", _d12_docs(long_papers=3), first).run().verdict == "delivered"
    parts = len(_requests(first)["read"])
    assert parts == 3  # one part per long paper; the short ones ride with the newest
    second = Scripted12()
    v = _d12(tmp_path, "job2", _d12_docs(extra=1, long_papers=3), second).run()
    assert v.verdict == "delivered", v.reason
    asked = _requests(second)
    assert [len(asked[p]) for p in ("read", "verify", "audit")] == [1, 1, 1]
    assert "Special Interrogatories, Set 2" in _user(asked["read"][0])
    # the instrument can fail: with the parts' reuse taken away, every part is read again
    monkeypatch.setattr(reuse, "place", lambda *a, **k: [])
    third = Scripted12()
    assert _d12(tmp_path, "job3", _d12_docs(extra=2, long_papers=3), third).run().verdict == "delivered"
    assert len(_requests(third)["read"]) == parts


def test_a_kept_part_holding_a_not_yet_due_answer_is_read_again_once_its_day_passes():
    from jobs.litigation.discovery12 import carry

    row = {"item": "x", "response": {"value": "not yet due"}, "due": {"date": "2026-10-01"}}
    res = {"sections": {"frogs": [row]}}
    assert carry._stale(res, dt.date(2026, 10, 2)) and not carry._stale(res, dt.date(2026, 9, 30))


def _chars(asked: dict[str, list[dict[str, Any]]]) -> int:
    return sum(len(_user(q)) + len(json.dumps(q["params"].get("system"))) for qs in asked.values() for q in qs)


def test_a_sample_case_sends_fewer_calls_and_characters_than_before(tmp_path, monkeypatch, _parts):
    """One sample case before and after: a large case (three parts) on a list,
    then the same case on the next list with one new paper. Before is this code
    with the two changes taken away (every part read again; every check sent
    every paper whole). Measured: the first list 9 calls either way and about 177,000 -> 98,000
    characters; the next list 9 -> 3 calls and about 177,000 -> 34,000 characters."""
    from test_litigation_discovery12 import Scripted12

    from jobs.litigation.discovery12 import reuse

    def measure(tag: str) -> tuple[int, int, int, int]:
        c1 = Scripted12()
        assert _d12(tmp_path / tag, "job1", _d12_docs(long_papers=3), c1).run().verdict == "delivered"
        c2 = Scripted12()
        assert _d12(tmp_path / tag, "job2", _d12_docs(extra=1, long_papers=3), c2).run().verdict == "delivered"
        a1, a2 = _requests(c1), _requests(c2)
        return sum(map(len, a1.values())), _chars(a1), sum(map(len, a2.values())), _chars(a2)

    after = measure("after")
    with monkeypatch.context() as m:
        m.setattr(reuse, "place", lambda *a, **k: [])
        m.setattr(reuse, "excerpted", lambda ctx, docs, result: docs)
        before = measure("before")
    print(f"sample case, first list: calls {before[0]} -> {after[0]}, characters {before[1]} -> {after[1]}")
    print(f"sample case, one new paper: calls {before[2]} -> {after[2]}, characters {before[3]} -> {after[3]}")
    assert after[0] == before[0] and after[1] <= before[1] * 0.6  # the checks get openings, not whole papers
    assert after[2] <= before[2] // 3 and after[3] <= before[3] // 5  # one part of four, and its checks cut


# ---- f: a held negotiation document --------------------------------------------------------------
def test_an_unchanged_held_negotiation_document_is_read_once(tmp_path, monkeypatch):
    """A row held by the pre-write review keeps its letter new for two more
    tries. The letter is read on the first try only; the retries plan from that
    read (and the review still checks every row). Its kept read goes when the
    last try ends."""
    from jobs.negotiation import state as state_mod

    calls: list[str] = []
    got = _held_runs(tmp_path, monkeypatch, calls, text_changes=False)
    assert calls == ["read"], "read on the first try only; the two retries reuse it"
    assert [len(v["notices"]) for v in got] == [1, 0, 0]
    assert json.loads((tmp_path / "state" / state_mod.READ_KEPT).read_text()) == {}


def test_a_held_negotiation_document_whose_text_changed_is_read_again(tmp_path, monkeypatch):
    calls: list[str] = []
    _held_runs(tmp_path, monkeypatch, calls, text_changes=True)
    assert calls == ["read", "read", "read"]


def _held_runs(root: Path, monkeypatch: Any, calls: list[str], text_changes: bool) -> list[dict[str, Any]]:
    from test_negotiation import FILES, M1 as NM1, _offer
    from test_negotiation_proof import _run
    from test_negotiation_retry import RETRY_DEMAND, RETRY_HOLD, RETRY_TEXT, Tab

    from jobs import arrivals
    from jobs.negotiation import run as run_mod

    layout = Tab()
    out = []
    for attempt in (1, 2, 3):
        d = root / f"r{attempt}"
        d.mkdir()
        text = RETRY_TEXT + (f" Copy {attempt}." if text_changes else "")
        r, _, _ = _run(d, monkeypatch, [], text=text, answer=RETRY_HOLD, layout=layout)
        monkeypatch.setattr(
            run_mod.read_mod, "read_document", lambda *a, **k: calls.append("read") or [RETRY_DEMAND, _offer()]
        )
        r.state = root / "state"
        if attempt == 1:
            arrivals.commit("negotiation", NM1, FILES, data=r.state)
        out.append(r.run())
    return out
