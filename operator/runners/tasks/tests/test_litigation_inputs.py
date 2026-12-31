"""The envelope, the firm config and the manifest diff."""

from __future__ import annotations

from pathlib import Path

import pytest

from litigation_testkit import LIBRARY, STAFF_A, STAFF_B, envelope, firm_data, make_inputs
from tasks import arrivals
from types import SimpleNamespace

from tasks.litigation import firm as firm_mod, task as task_mod, manifest, people, vocab


def _task(**over):
    return task_mod.parse({**envelope(**over), "slug": "example", "month_cents_used": 0}, Path("/tmp/j"))


def test_a_good_envelope_parses_both_scopes():
    j = _task()
    assert j.scope_all and j.file_to_id == LIBRARY and j.folder_name == "Litigation Status"
    j2 = _task(scope={"attorney_staff_ids": [STAFF_A.upper()]})
    assert j2.attorney_staff_ids == (STAFF_A,) and not j2.scope_all
    s = _task(trigger="scheduled", message_ref="scheduled:2026-10-08", request_text="")
    assert s.trigger == "scheduled"
    assert j.paralegal_staff_ids == () and j2.paralegal_staff_ids == ()


def test_a_paralegal_scope_parses_alone_and_with_attorneys():
    p = _task(scope={"paralegal_staff_ids": [STAFF_B.upper()]})
    assert p.paralegal_staff_ids == (STAFF_B,) and p.attorney_staff_ids == () and not p.scope_all
    both = _task(scope={"attorney_staff_ids": [STAFF_A], "paralegal_staff_ids": [STAFF_B]})
    assert both.attorney_staff_ids == (STAFF_A,) and both.paralegal_staff_ids == (STAFF_B,)


def _row(staff, *assist_ids, single=None):
    return {
        "staff_id": staff,
        "assisting_ids": arrivals.assisting_ids(
            {"personAssistingStaffId": single, "personAssistingStaffs": [{"id": a} for a in assist_ids]}
        ),
    }


def test_the_scope_filter_ands_attorney_and_paralegal():
    a, b, p, q = STAFF_A, STAFF_B, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
    rows = {
        "a-p": _row(a, p),
        "a-q": _row(a, q),
        "b-p-single": _row(b, single=p.upper()),
        "b-none": _row(b),
    }

    def kept(staff=(), assist=(), everything=False):
        task = SimpleNamespace(scope_all=everything, attorney_staff_ids=staff, paralegal_staff_ids=assist, people=None)
        return sorted(k for k, m in rows.items() if people.in_scope(m, task))

    assert kept(everything=True) == sorted(rows)
    assert kept(staff=(a,)) == ["a-p", "a-q"]
    assert kept(assist=(p,)) == ["a-p", "b-p-single"]
    assert kept(staff=(a, b), assist=(p,)) == ["a-p", "b-p-single"]
    assert kept(staff=(a,), assist=(p,)) == ["a-p"]
    assert kept() == []


def test_assisting_ids_reads_every_shape_once():
    row = {
        "personAssistingStaffId": STAFF_A.upper(),
        "personAssistingStaffs": [{"id": STAFF_A}, {"id": STAFF_B}, {"href": "x"}],
        "personAssistingStaffIds": [STAFF_B, ""],
    }
    assert arrivals.assisting_ids(row) == [STAFF_B, STAFF_A]
    assert arrivals.assisting_ids({"personAssistingStaffId": None, "personAssistingStaffs": []}) == []


@pytest.mark.parametrize(
    "over,needle",
    [
        ({"kind": "drafting"}, "kind"),
        ({"task_id": "not-a-ulid"}, "ULID"),
        ({"trigger": "cron"}, "trigger"),
        ({"requester": "nobody"}, "email"),
        ({"scope": {"attorney_staff_ids": []}}, "scope"),
        ({"scope": {"all": False}}, "scope"),
        ({"scope": {"attorney_staff_ids": ["Carl"]}}, "scope"),
        ({"scope": {"paralegal_staff_ids": []}}, "scope"),
        ({"scope": {"paralegal_staff_ids": ["Irma"]}}, "scope"),
        ({"scope": {"all": True, "paralegal_staff_ids": [STAFF_A]}}, "scope"),
        ({"scope": {"paralegals": ["Irma"]}}, "scope"),
        ({"trigger": "scheduled", "message_ref": "<x@y>"}, "scheduled"),
        ({"request_text": ""}, "request_text"),
        ({"file_to_matter_id": "nope"}, "filing matter"),
        ({"folder_name": "a/b"}, "folder_name"),
    ],
)
def test_a_bad_envelope_is_refused(over, needle):
    with pytest.raises(task_mod.LitigationTaskError, match=needle):
        _task(**over)


def test_an_unstamped_task_is_refused():
    with pytest.raises(task_mod.LitigationTaskError, match="month_cents_used"):
        task_mod.parse({**envelope(), "slug": "example"}, Path("/tmp/j"))


def test_the_firm_config_loads_and_the_validator_cli_answers(tmp_path, capsys):
    root = make_inputs(tmp_path / "in", attorneys={"Alpha Example": STAFF_A})
    f = firm_mod.load(root)
    assert f.model("audit") == "claude-sonnet-5" and f.get("email_months") == 12
    assert firm_mod.main([str(root)]) == 0 and "OK" in capsys.readouterr().out


@pytest.mark.parametrize(
    "over,needle",
    [
        ({"case_statuses": list(vocab.CASE_STATUSES)}, "missing"),
        ({"case_statuses": [*vocab.CASE_STATUSES, *vocab.DEFENDANT_STATUSES, "Open"]}, "not a product status"),
        ({"court_paper_patterns": ["(unclosed"]}, "invalid regex"),
        ({"surprise": 1}, "unknown key"),
        ({"monthly_budget_usd": 10.0}, "monthly_budget_usd"),
        ({"attorneys": {"Alpha": "not-a-uuid"}}, "attorneys.Alpha"),
        ({"paralegals": {"Beta": "not-a-uuid"}}, "paralegals.Beta"),
        ({"models": {"read": "m"}}, "models"),
        ({"timezone": "Mars/Base"}, "timezone"),
    ],
)
def test_the_firm_config_refuses(tmp_path, over, needle):
    assert any(needle in p for p in firm_mod.validate(firm_data(**over)))


def test_a_missing_config_raises_and_the_cli_says_so(tmp_path, capsys):
    with pytest.raises(firm_mod.LitigationConfigError):
        firm_mod.load(tmp_path)
    assert firm_mod.main([str(tmp_path)]) == 1


def test_diff_and_the_seed_sentinel():
    now = {"a": "2026-01-01T00", "b": "2026-02-01T00", "c": "2026-03-01T00"}
    assert manifest.diff(now, {"a": "2026-01-01T00", "b": "2025-12-01T00", "d": "x"}) == {
        "new": ["c"],
        "changed": ["b"],
        "removed": ["d"],
    }
    assert manifest.diff(now, {"a": "", "b": "", "c": ""})["changed"] == []  # a seed row never reads as changed


def test_state_dir_resolution(monkeypatch, tmp_path):
    monkeypatch.delenv(manifest.STATE_ENV, raising=False)
    monkeypatch.setenv(manifest.DATA_ENV, str(tmp_path))
    assert manifest.state_dir() == tmp_path / "litigation" / "state"
    monkeypatch.setenv(manifest.STATE_ENV, str(tmp_path / "s"))
    assert manifest.state_dir() == tmp_path / "s"


FILES = [
    {"id": "4de824d4-0000-4000-8000-000000000001", "name": "POS Delta.pdf"},
    {"id": "0a0a0a0a-0000-4000-8000-000000000002", "name": "Complaint Gamma.pdf"},
    {"id": "0b0b0b0b-0000-4000-8000-000000000003", "name": "Answer Delta.pdf"},
]
