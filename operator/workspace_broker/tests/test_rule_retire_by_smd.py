"""rule_retire_by_smd: SMD retires an installed rule stored twice (2026-12-02).

End to end on the real parts: rules installed through the real root intake and
the real spec applier into a store on disk, the broker's verb checking that
store, the intake removing the duplicate, the applier re-rendering, and the
broker's read-back (the sweeper's ``establish_install_check`` pass) writing the
audit row and stamping the row once. Every rule text and address is invented.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as rr

from workspace_broker import rule_retire, rule_retire_match, rule_retire_verbs, rule_store_read
from workspace_broker.rule_retire_verbs import RULE_RETIRED_BY_SMD_ACTION_TYPE

SMD = "captain@smd.example"
REASON = "It only points back at the rule it repeats."
SURVIVOR, DUPLICATE, OTHER, SAME = "a1a1a1a1", "b2b2b2b2", "c3c3c3c3", "d4d4d4d4"
KEEP_TEXT = "Answer each request in one plain paragraph."
WORDS = {
    SURVIVOR: KEEP_TEXT,
    DUPLICATE: "Answer each request in ONE plain  paragraph.",
    OTHER: "Use the client's full name the first time.",
    SAME: "  answer each REQUEST in one plain   paragraph.",
}
RESPONSES = ["discovery_response"]


class _Vault:
    """The vault the intake writes, with the seat's applier installing each put."""

    def __init__(self, spec_dir: Path) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.spec_dir = spec_dir

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            err = Exception(Key)
            err.response = {"Error": {"Code": "NoSuchKey"}}  # type: ignore[attr-defined]
            raise err
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_kw: Any) -> None:
        from spec_applier.applier import apply, spec_object_key

        self.puts.append(Key)
        self.objects[Key] = bytes(Body)
        if Key == spec_object_key("firm"):
            apply(s3_client=self, bucket=Bucket, slug="firm", spec_dir=self.spec_dir)


class _Config:
    output_classes = ["work_product"]


def _drafting_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Root's command and the root intake both read the firm file here."""
    from shared import seat_layout as overlay_layout

    from workspace_broker import seat_layout

    for layout in (seat_layout, overlay_layout):
        monkeypatch.setattr(layout, "DRAFTING_INPUTS", str(tmp_path / "drafting"))


@pytest.fixture()
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from establish_intake import gates
    from establish_intake.intake import EstablishIntake

    specs = tmp_path / "specs"
    monkeypatch.setattr(rule_store_read, "spec_dir", lambda: specs)
    monkeypatch.setattr(gates, "missing_compilers", lambda *a, **k: [])
    _drafting_dir(monkeypatch, tmp_path)  # no firm file unless a test writes one
    broker, _ = rr._seat(tmp_path)
    vault = _Vault(specs)
    intake = EstablishIntake(
        spool_dir=broker.establishment.root,
        s3_client=vault,
        bucket="b",
        slug="firm",
        spec_dir=specs,
        broker_uid=None,
        broker_gid=None,
        sleep_fn=lambda _s: None,
        converge_timeout=0.0,
        customer_config_fn=_Config,
    )
    return broker, intake, vault


def _install(intake, rule_id: str, *, text: str | None = None, prop: str = "voice", **reach: Any) -> None:
    """One rule installed the way every rule installs: the intake, then the applier."""
    text = text or WORDS[rule_id]
    adjustment = {
        "id": rule_id,
        "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "instructed_by": rb.ADMIN,
        "applied_by": SMD,
        "at": "2026-12-01T17:00:00Z",
        "doc_kinds": list(reach.pop("doc_kinds", RESPONSES)),
        **reach,
    }
    sub = {"phase": "install", "scope": "firm_adjust", "output_class": "work_product", "property": prop}
    out = intake._install_firm_adjust(f"seed{rule_id}", {**sub, "adjustment": adjustment})
    assert out["status"] == "installed", out


def _retire(broker, **over) -> dict:
    req = {
        "action": "rule_retire_by_smd",
        "proposal_id": DUPLICATE,
        "duplicate_of": SURVIVOR,
        "retired_by": SMD,
        "reason": REASON,
        "uncoded": None,
        **over,
    }
    return rr._root(broker, **req)


def _confirm(broker, **over) -> dict:
    """The dry run, then the live retire naming the fingerprint it printed."""
    dry = _retire(broker, **over)
    assert dry["accepted"] is True, dry
    return _retire(broker, confirm=True, expect=dry["fingerprint"], **over)


def _sweep(broker) -> None:
    """The sweeper's pass, as the seat runs it (the agent's uid)."""
    assert rr._agent(broker, action="establish_install_check")["ok"] is True


def _wording_ids() -> list[str]:
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    assert rules is not None, why
    return [r["rule_id"] for r in rules]


def _body_ids() -> frozenset[str]:
    return rule_store_read.read_store().props["work_product.voice"] or frozenset()


def _rows(broker) -> list[dict]:
    return rb._rows(broker, RULE_RETIRED_BY_SMD_ACTION_TYPE)


def _nothing_spooled(broker) -> None:
    assert list(broker.establishment.runs_dir.iterdir()) == []
    assert _rows(broker) == []


def _firm_file(tmp_path: Path, listed: list[dict]) -> list[dict]:
    import yaml

    (tmp_path / "drafting").mkdir(exist_ok=True)
    (tmp_path / "drafting" / "drafting-firm.yaml").write_text(yaml.safe_dump({"rules_without_code": listed}))
    return listed


# -- the path that works ---------------------------------------------------------


def test_a_duplicate_is_retired_from_both_stores_and_the_row_is_written_at_read_back(seat) -> None:
    broker, intake, _ = seat
    for rule_id in (SURVIVOR, DUPLICATE, OTHER):
        _install(intake, rule_id)
    survivor_before = [
        r for r in rule_store_read.wording_rules(rule_store_read.spec_dir())[0] if r["rule_id"] == SURVIVOR
    ]

    dry = _retire(broker)
    assert dry["accepted"] is True and dry["dry_run"] is True and dry["match"] == "same_words", dry
    assert dry["fingerprint"] == rule_retire_match.fingerprint(WORDS[DUPLICATE])
    _nothing_spooled(broker)

    out = _retire(broker, confirm=True, expect=dry["fingerprint"])
    assert out["accepted"] is True and out["dry_run"] is False, out
    assert _rows(broker) == []  # spooled is not retired: no row yet
    _sweep(broker)
    assert _rows(broker) == []  # the intake has not run: still none

    result = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert result["status"] == "installed", result
    assert _wording_ids() == [SURVIVOR, OTHER]
    assert _body_ids() == {SURVIVOR, OTHER}
    survivor_after = [
        r for r in rule_store_read.wording_rules(rule_store_read.spec_dir())[0] if r["rule_id"] == SURVIVOR
    ]
    assert survivor_after == survivor_before

    _sweep(broker)
    _sweep(broker)
    assert _rows(broker) == [
        {
            "proposal_id": DUPLICATE,
            "duplicate_of": SURVIVOR,
            "match": "same_words",
            "output_class": "work_product",
            "property": "voice",
            "run_id": out["run_id"],
            "retired_by": SMD,
            "reason": REASON,
        }
    ]
    probe = rr._root(broker, action="rule_retire_probe", proposal_id=DUPLICATE, duplicate_of=SURVIVOR)
    assert probe["retired"] is True and probe["in_store"] == rule_store_read.ABSENT, probe
    assert len(_rows(broker)) == 1
    # Gone means gone: asked again, the broker no longer knows it.
    again = _retire(broker)
    assert again["accepted"] is False and "not an installed rule" in again["reason"], again


def test_the_same_words_folded_are_a_duplicate(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, SAME)
    assert _retire(broker, proposal_id=SAME)["match"] == "same_words"


def test_a_recorded_duplicate_is_stamped_at_read_back_so_no_duplicate_check_finds_it(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, text=rr.RULE.upper())
    recorded = rr._record(broker)
    assert intake.process_run(broker.establishment.runs_dir / recorded["run_id"])["status"] == "installed"
    pending = broker.establishment.pending
    out = _confirm(broker, proposal_id=recorded["proposal_id"])
    assert out["accepted"] is True, out
    intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert pending.get(recorded["proposal_id"]).get("replaced_by") is None
    _sweep(broker)  # the read-back, no probe
    assert pending.get(recorded["proposal_id"])["replaced_by"] == SURVIVOR
    assert pending.find_committed_duplicate(instructed_by=rr.ATTORNEY, scope="firm_adjust", text=rr.RULE) is None


def test_a_wider_survivor_takes_a_set_scoped_duplicate(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, doc_kinds=["discovery_response", "memo"])
    _install(intake, DUPLICATE, set_types=["form_interrogatories"])
    assert _retire(broker)["accepted"] is True


def test_a_survivor_listed_for_the_same_stops_may_take_the_retire(seat, tmp_path: Path) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    listed = _firm_file(
        tmp_path,
        [
            {"rule_id": DUPLICATE, "set_types": ["requests_for_production"]},
            {"rule_id": SURVIVOR, "set_types": ["requests_for_production", "special_interrogatories"]},
        ],
    )
    out = _confirm(broker, uncoded=listed)
    assert out["accepted"] is True, out
    assert intake.process_run(broker.establishment.runs_dir / out["run_id"])["status"] == "installed"


# -- each refusal writes nothing ----------------------------------------------------


@pytest.mark.parametrize(
    ("survivor_reach", "duplicate_reach", "why"),
    [
        ({"doc_kinds": ["memo"]}, {}, "document kinds"),
        ({"set_types": ["form_interrogatories"]}, {}, "kinds of set"),
        ({"set_types": ["form_interrogatories"]}, {"set_types": ["requests_for_production"]}, "kinds of set"),
        ({"attorney": "Dana Whitlock"}, {}, "attorney"),
        (
            {"doc_kinds": ["as_said"], "scope": "claims"},
            {"doc_kinds": ["as_said"], "scope": "letters"},
            "the documents it was said for",
        ),
    ],
)
def test_a_narrower_survivor_is_refused(seat, survivor_reach, duplicate_reach, why) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, **survivor_reach)
    _install(intake, DUPLICATE, **duplicate_reach)
    out = _retire(broker, confirm=True, expect="x")
    assert out["accepted"] is False and why in out["reason"], out
    _nothing_spooled(broker)


@pytest.mark.parametrize(
    ("kept", "gone"),
    [
        # r28's case: the same reach, different instructions.
        ("Sign every document as the firm.", "Never write the word Plaintiff."),
        # A rule that seems to point back at the survivor is never retired:
        # each of these was let through by a word list (r28's re-read).
        (KEEP_TEXT, f"{KEEP_TEXT} Please send us each draft."),
        (KEEP_TEXT, f"{KEEP_TEXT} Serve these on us now."),
        (KEEP_TEXT, f"{KEEP_TEXT} This applies to every response we serve."),
        # The survivor's words inside the other rule, not opening it.
        (KEEP_TEXT, f"Also: {KEEP_TEXT}"),
    ],
)
def test_two_rules_that_say_different_things_are_refused(seat, kept: str, gone: str) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, text=kept)
    _install(intake, DUPLICATE, text=gone)
    out = _retire(broker)
    assert out["accepted"] is False and "does not say what" in out["reason"], out
    _nothing_spooled(broker)


@pytest.mark.parametrize("expect", [None, "000000000000", "not-a-print"])
def test_a_confirm_without_the_dry_runs_fingerprint_is_refused(seat, expect) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _retire(broker, confirm=True, **({"expect": expect} if expect else {}))
    assert out["accepted"] is False and "fingerprint" in out["reason"], out
    _nothing_spooled(broker)


@pytest.mark.parametrize(
    ("listed", "replaces"),
    [
        ([{"rule_id": DUPLICATE, "set_types": ["requests_for_production"]}], None),
        (
            [
                {"rule_id": DUPLICATE, "set_types": ["requests_for_production", "special_interrogatories"]},
                {"rule_id": SURVIVOR, "set_types": ["requests_for_production"]},
            ],
            None,
        ),
        # A stop listed under an id the retired rule replaces.
        ([{"rule_id": "e5e5e5e5", "set_types": ["requests_for_production"]}], ["e5e5e5e5"]),
    ],
)
def test_a_task_stop_the_survivor_would_not_keep_is_refused(seat, tmp_path: Path, listed, replaces) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE, **({"replaces": replaces} if replaces else {}))
    out = _retire(broker, uncoded=_firm_file(tmp_path, listed))
    assert out["accepted"] is False and "stops jobs" in out["reason"], out
    _nothing_spooled(broker)


def test_root_refuses_a_lost_stop_the_broker_was_not_told_of(seat, tmp_path: Path) -> None:
    """The intake reads the firm file itself: a stale or empty list sent to the broker deletes nothing."""
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _confirm(broker)  # told: no firm file
    _firm_file(tmp_path, [{"rule_id": DUPLICATE, "set_types": ["requests_for_production"]}])
    result = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert result["status"] == "rejected" and "stops jobs" in result["reasons"][0], result
    assert _wording_ids() == [SURVIVOR, DUPLICATE]
    _sweep(broker)
    assert _rows(broker) == []


def test_an_unknown_rule_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    out = _retire(broker)
    assert out["accepted"] is False and f"rule {DUPLICATE} is not an installed rule" in out["reason"], out
    _nothing_spooled(broker)


def test_a_missing_survivor_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, DUPLICATE)
    out = _retire(broker)
    assert out["accepted"] is False and f"rule {SURVIVOR} is not an installed rule" in out["reason"], out
    _nothing_spooled(broker)


def test_a_survivor_of_another_property_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, prop="format")
    _install(intake, DUPLICATE)
    out = _retire(broker)
    assert out["accepted"] is False and "work_product.voice" in out["reason"], out
    _nothing_spooled(broker)


def test_a_rule_is_not_its_own_duplicate(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    out = _retire(broker, proposal_id=SURVIVOR)
    assert out["accepted"] is False and "duplicate of itself" in out["reason"], out
    _nothing_spooled(broker)


def test_the_agent_uid_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    with pytest.raises(PermissionError):
        rr._agent(broker, action="rule_retire_by_smd", proposal_id=DUPLICATE, duplicate_of=SURVIVOR, confirm=True)
    _nothing_spooled(broker)


def test_two_retires_naming_each_other_leave_one_row(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, SAME)
    first = _confirm(broker, proposal_id=SAME)
    back = _retire(broker, proposal_id=SURVIVOR, duplicate_of=SAME)
    assert back["accepted"] is False and "still waiting" in back["reason"], back
    intake.process_run(broker.establishment.runs_dir / first["run_id"])
    _sweep(broker)
    assert [r["proposal_id"] for r in _rows(broker)] == [SAME]
    # Settled, the way back is refused by the store itself: SAME is gone.
    back = _retire(broker, proposal_id=SURVIVOR, duplicate_of=SAME)
    assert back["accepted"] is False and f"rule {SAME} is not an installed rule" in back["reason"], back
    assert len(_rows(broker)) == 1


def test_a_retire_the_intake_refuses_settles_with_no_row(seat) -> None:
    """The broker's word alone deletes nothing: the vault is re-checked at the write."""
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _confirm(broker)
    sub_path = broker.establishment.runs_dir / out["run_id"] / "submission.json"
    sub = json.loads(sub_path.read_text())
    sub["retire"]["duplicate_of"] = OTHER  # a survivor the vault does not hold
    sub_path.write_text(json.dumps(sub))
    result = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert result["status"] == "rejected" and f"rule {OTHER}" in result["reasons"][0], result
    assert _wording_ids() == [SURVIVOR, DUPLICATE]
    _sweep(broker)
    assert _rows(broker) == []
    # Settled: the same retire may be asked again.
    assert _retire(broker)["accepted"] is True


def test_a_second_retire_of_the_same_rule_is_refused_while_the_first_waits(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    first = _confirm(broker)
    again = _retire(broker, confirm=True, expect=first["fingerprint"])
    assert again["accepted"] is False and "still waiting" in again["reason"], again
    assert [p.name for p in broker.establishment.runs_dir.iterdir()] == [first["run_id"]]


def test_the_live_retire_checks_again_under_the_lock(seat, monkeypatch: pytest.MonkeyPatch) -> None:
    """What changed between the dry check and the lock is seen: a retire of the
    same rule spooled in that gap refuses this one, and nothing is spooled."""
    from contextlib import contextmanager

    from workspace_broker import rule_retire_verbs

    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    print_ = _retire(broker)["fingerprint"]
    entered: list[bool] = []

    @contextmanager
    def _lock():
        conn = rule_retire_verbs._connect(broker.establishment.pending)
        with conn:
            conn.execute(
                "INSERT INTO rule_retire_watch (run_id, proposal_id, duplicate_of, row, spooled_at) VALUES (?,?,?,?,?)",
                ("peer", DUPLICATE, SURVIVOR, "{}", 0.0),
            )
        conn.close()
        entered.append(True)
        yield

    monkeypatch.setattr(broker, "_establish_lock", _lock())
    out = _retire(broker, confirm=True, expect=print_)
    assert entered == [True]
    assert out["accepted"] is False and "still waiting" in out["reason"], out
    _nothing_spooled(broker)


# -- the firm's latest word (r28 item 5) -------------------------------------------------

T0, T1, T2 = "2026-11-01T17:00:00Z", "2026-11-10T17:00:00Z", "2026-11-20T17:00:00Z"


def _said(rule_id: str) -> dict:
    """The rule as the store carries it (its date included)."""
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    assert rules is not None, why
    return next(r for r in rules if r["rule_id"] == rule_id)


def test_retiring_the_newer_copy_keeps_the_firms_latest_word_on_top(seat) -> None:
    """r28's S/T/R: S said first, T (another rule of the property) between, R
    (S again) last. R goes; S takes R's date and place, so T never outranks it."""
    broker, intake, _ = seat
    _install(intake, SURVIVOR, at=T0)  # S
    _install(intake, OTHER, at=T1)  # T
    _install(intake, DUPLICATE, at=T2)  # R
    words_before = {k: v for k, v in _said(SURVIVOR).items() if k not in ("at", "stated_on")}
    dry = _retire(broker)
    assert dry["survivor_takes_date"] is True, dry
    out = _retire(broker, confirm=True, expect=dry["fingerprint"])
    assert intake.process_run(broker.establishment.runs_dir / out["run_id"])["status"] == "installed"
    assert _wording_ids() == [OTHER, SURVIVOR]
    assert _said(SURVIVOR)["at"] == T2 and _said(OTHER)["at"] == T1
    assert {k: v for k, v in _said(SURVIVOR).items() if k not in ("at", "stated_on")} == words_before
    _sweep(broker)
    assert len(_rows(broker)) == 1


def test_retiring_the_older_copy_leaves_the_survivor_as_it_was(seat) -> None:
    broker, intake, _ = seat
    _install(intake, DUPLICATE, at=T0)
    _install(intake, OTHER, at=T1)
    _install(intake, SURVIVOR, at=T2)
    before = _said(SURVIVOR)
    dry = _retire(broker)
    assert dry["survivor_takes_date"] is False, dry
    out = _retire(broker, confirm=True, expect=dry["fingerprint"])
    intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert _wording_ids() == [OTHER, SURVIVOR] and _said(SURVIVOR) == before


def test_a_retry_of_a_retire_already_done_writes_nothing(seat) -> None:
    """The vault's recovery copy keeps the spec from before the retire."""
    from establish_intake import retire
    from establish_intake.intake import previous_object_key

    broker, intake, vault = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _confirm(broker)
    sub = json.loads((broker.establishment.runs_dir / out["run_id"] / "submission.json").read_text())
    assert intake.process_run(broker.establishment.runs_dir / out["run_id"])["status"] == "installed"
    recovery, puts = vault.objects[previous_object_key("firm")], len(vault.puts)
    again = retire.install(intake, "retry", sub)
    assert again["status"] == "installed" and "already gone" in again["warnings"][0], again
    assert len(vault.puts) == puts and vault.objects[previous_object_key("firm")] == recovery


# -- the command --------------------------------------------------------------------


def test_the_command_sends_the_firm_files_list_and_needs_the_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(rule_retire.ops_close, "call_broker", lambda req, _s: sent.append(req) or {"ok": True})
    _drafting_dir(monkeypatch, tmp_path)
    base = [DUPLICATE, "--duplicate-of", SURVIVOR, "--by", SMD, "--reason", REASON]
    assert rule_retire.main(base) == 0
    assert sent[-1]["confirm"] is False and sent[-1]["uncoded"] is None  # no firm file
    with pytest.raises(SystemExit):
        rule_retire.main([*base, "--confirm"])  # no --expect
    listed = _firm_file(tmp_path, [{"rule_id": DUPLICATE, "set_types": ["requests_for_production"]}])
    assert rule_retire.main([*base, "--confirm", "--expect", "abc123abc123"]) == 0
    assert sent[-1]["confirm"] is True and sent[-1]["expect"] == "abc123abc123" and sent[-1]["uncoded"] == listed
    (tmp_path / "drafting" / "drafting-firm.yaml").write_text("rules_without_code: [unclosed")
    assert rule_retire.main(base) == 2  # unreadable: refused, nothing sent
    assert len(sent) == 2
    assert rule_retire.main([DUPLICATE, "--duplicate-of", SURVIVOR, "--probe", "--run", "r1"]) == 0
    assert sent[-1] == {
        "action": "rule_retire_probe",
        "proposal_id": DUPLICATE,
        "duplicate_of": SURVIVOR,
        "run_id": "r1",
    }


# -- a watch the intake has not settled ------------------------------------------------


def _intake_answers(broker, run_id: str, status: str) -> None:
    (broker.establishment.results_dir / f"{run_id}.json").write_text(json.dumps({"status": status}))


@pytest.mark.parametrize("status", ["accepted_pending_install", "error"])
def test_a_pending_or_failed_answer_keeps_the_watch_open_until_the_store_shows_it(seat, status: str) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _confirm(broker)
    _intake_answers(broker, out["run_id"], status)
    _sweep(broker)
    assert _rows(broker) == []
    again = _retire(broker)
    assert again["accepted"] is False and "still waiting" in again["reason"], again  # still open
    assert intake.process_run(broker.establishment.runs_dir / out["run_id"])["status"] == "installed"
    _sweep(broker)
    assert [r["run_id"] for r in _rows(broker)] == [out["run_id"]]


def test_a_watch_past_its_age_limit_settles_with_no_row_and_logs_an_error(
    seat, caplog: pytest.LogCaptureFixture
) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _confirm(broker)
    _sweep(broker)
    assert _retire(broker)["accepted"] is False  # in flight
    conn = rule_retire_verbs._connect(broker.establishment.pending)
    with conn:
        conn.execute(
            "UPDATE rule_retire_watch SET spooled_at = spooled_at - ? WHERE run_id = ?",
            (rule_retire_verbs.WATCH_MAX_AGE_S + 1, out["run_id"]),
        )
    conn.close()
    with caplog.at_level("ERROR", logger=rule_retire_verbs.__name__):
        _sweep(broker)
    assert _rows(broker) == []
    assert [r.levelname for r in caplog.records if out["run_id"] in r.getMessage()] == ["ERROR"]
    assert _retire(broker)["accepted"] is True  # the rules are free to retire again
