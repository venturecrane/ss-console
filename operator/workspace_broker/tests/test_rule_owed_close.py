"""A recorded rule observed installed closes what SMD owed for it (2026-12-02).

The faults seen on a client seat on 2026-12-01/02, each a test: rules in the
store still listed as owed (A), install failures for rules the store carried
(B), the 51st rule of a property that would stop every rule applying (C), and
a rule that may not stand alone (D). Every value is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as rr
from workspace_broker import own_rule_verbs, preference_marker, rule_record, rule_store_read, smd_owed
from workspace_broker.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

RULES = (
    "Number every request in bold before its response begins.",
    "Quote the full request text above each response we give.",
    "State each general objection once, at the start, never again.",
)
POINTING = "This firm never uses the word aforementioned in a response."
STATED = f"rule stated; record it by hand; from {rr.ATTORNEY}"
REPLY = f"reply about a rule; record it by hand; from {rr.ATTORNEY}"
KEY = "work_product.voice"


# -- fixtures --------------------------------------------------------------------


@pytest.fixture()
def specs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "specs"
    root.mkdir()
    monkeypatch.setattr(rule_store_read, "spec_dir", lambda: root)
    return root


def _store(root: Path, body_ids: list[str], wording_ids: list[str] = (), *, bad_body: bool = False) -> None:
    """A store the applier would write: the voice body's adjustment lines and
    wording.json, each named in the manifest with its digest."""
    lines = ["Write plainly.", "", "## Adjustments", ""]
    lines += [f"- [rule {i}] (instructed by {rr.ATTORNEY}, 2026-12-01): words" for i in body_ids]
    body = ("\n".join(lines) + "\n").encode()
    rel = "classes/work_product/voice.md"
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(body)
    digest = "0" * 64 if bad_body else hashlib.sha256(body).hexdigest()
    manifest = {"specs": {rel: {"class": "work_product", "property": "voice", "sha256": digest}}, "wordings": {}}
    if wording_ids:
        blob = json.dumps({"rules": [{"rule_id": i} for i in wording_ids]}).encode()
        (root / rule_store_read.WORDING_REL).write_bytes(blob)
        manifest["wordings"] = {rule_store_read.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}}
    (root / "manifest.json").write_text(json.dumps(manifest))


def _seat(tmp_path: Path, *rules: str):
    unique = "<html><body><p>Hi,</p>" + "".join(f"<p>{r} {rr.STOCK}</p>" for r in rules) + "</body></html>"
    return rr._seat(tmp_path, unique=unique)


def _owe(broker, detail: str = STATED) -> None:
    assert smd_owed.record(broker.audit_db_path, broker.ledger.append, smd_owed.KIND_RULE, rb.IMID, detail)


def _owed(broker) -> list[dict]:
    conn = smd_owed._connect(broker.audit_db_path)
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def _open(broker, kind: str = smd_owed.KIND_RULE) -> list[dict]:
    return [r for r in _owed(broker) if r["kind"] == kind and r["closed_at"] is None]


def _watch(broker) -> list[tuple]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        return list(conn.execute("SELECT run_id, done_at FROM own_rule_install_watch"))
    finally:
        conn.close()


def _check(broker, monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.setattr(own_rule_verbs, "INSTALL_CHECK_AFTER_S", -1)
    return own_rule_verbs.install_check(broker, {})


def _lost(broker, out: dict) -> None:
    """The run's one-shot result was read by someone else, so it is gone."""
    shutil.rmtree(broker.establishment.runs_dir / out["run_id"])


# -- A: an installed rule closes the one item of its email -----------------------


def test_a_single_rule_installed_closes_its_item(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker)
    out = rr._record(broker)
    assert len(_open(broker)) == 1
    probe = rr._installed(broker, out)
    assert probe["installed_at"] is not None and len(probe["owed_closed"]) == 1
    [row] = _owed(broker)
    assert row["closed_why"] == f"rule {out['proposal_id']} installed"
    # Seeing the same install again closes nothing more.
    _owe(broker)
    again = rr._root(broker, action="rule_record_probe", proposal_id=out["proposal_id"])
    assert again["owed_closed"] == [row["id"]] and len(_open(broker)) == 1


def test_a_malformed_replaces_value_still_closes_the_owed_item(tmp_path: Path, specs: Path) -> None:
    """Release review 2026-12-02: a ``replaces`` value json cannot read must not
    stop the install from closing what SMD owed for it."""
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker)
    out = rr._record(broker)
    conn = broker.establishment.pending._connect()
    with conn:
        conn.execute("UPDATE pending_rules SET replaces='[not json' WHERE proposal_id=?", (out["proposal_id"],))
    conn.close()
    probe = rr._installed(broker, out)
    assert probe["installed_at"] is not None and len(probe["owed_closed"]) == 1 and _open(broker) == []


def test_three_rules_from_one_email_close_one_item_each_and_a_failure_stays_open(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, *RULES)
    for _ in RULES:
        _owe(broker)
    outs = [rr._record(broker, text=r) for r in RULES]
    for out in outs[:2]:
        rr._installed(broker, out)
    assert len(_open(broker)) == 1
    (broker.establishment.results_dir / f"{outs[2]['run_id']}.json").write_text(json.dumps({"status": "rejected"}))
    failed = _check(broker, monkeypatch)["failed"]
    assert [f["proposal_id"] for f in failed] == [outs[2]["proposal_id"]]
    assert len(_open(broker)) == 1
    [install] = _open(broker, smd_owed.KIND_INSTALL)
    assert install["detail"].startswith(f"rule {outs[2]['proposal_id']} ") and install["request_ref"] == rb.IMID


def test_the_install_check_closes_the_item_too(tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker)
    out = rr._record(broker)
    (broker.establishment.results_dir / f"{out['run_id']}.json").write_text(json.dumps({"status": "installed"}))
    assert _check(broker, monkeypatch)["failed"] == []
    assert _open(broker) == [] and _watch(broker)[0][1] is not None


def test_a_reply_about_a_rule_is_never_closed_by_an_install(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker, REPLY)
    rr._installed(broker, rr._record(broker))
    [row] = _open(broker)
    assert row["detail"] == REPLY


# -- B: the store decides before an install is owed as failed ---------------------


def test_a_rule_the_store_carries_is_installed_not_failed(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, [out["proposal_id"]], [out["proposal_id"]])
    assert _check(broker, monkeypatch)["failed"] == []
    assert _open(broker, smd_owed.KIND_INSTALL) == [] and _open(broker) == []
    assert broker.establishment.pending.get(out["proposal_id"])["installed_at"] is not None
    # Restating it is now a duplicate of an installed rule, not a refusal.
    assert rr._record(broker)["already_recorded"] is True


def test_a_store_mid_rewrite_is_read_again_not_failed(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, [out["proposal_id"]], bad_body=True)
    assert _check(broker, monkeypatch)["failed"] == []
    assert _open(broker, smd_owed.KIND_INSTALL) == [] and _watch(broker)[0][1] is None
    assert broker.establishment.pending.get(out["proposal_id"])["installed_at"] is None
    _store(specs, [out["proposal_id"]])
    assert _check(broker, monkeypatch)["failed"] == []
    assert broker.establishment.pending.get(out["proposal_id"])["installed_at"] is not None


def test_a_rule_with_no_document_kinds_is_not_failed_for_missing_wording(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``wording.json`` holds only rules with kinds: absence there is no evidence."""
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker, subject={"output_class": "work_product", "property": "voice"})
    _lost(broker, out)
    _store(specs, [out["proposal_id"]], ["0badc0de"])
    assert _check(broker, monkeypatch)["failed"] == []
    assert _open(broker, smd_owed.KIND_INSTALL) == []


def test_a_rule_absent_from_a_usable_store_is_still_owed(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, ["0badc0de"], ["0badc0de"])
    assert [f["proposal_id"] for f in _check(broker, monkeypatch)["failed"]] == [out["proposal_id"]]
    assert len(_open(broker, smd_owed.KIND_INSTALL)) == 1 and _watch(broker)[0][1] is not None


def test_a_failure_row_for_a_rule_later_found_in_the_store_closes_on_probe(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _check(broker, monkeypatch)
    assert len(_open(broker, smd_owed.KIND_INSTALL)) == 1
    _store(specs, [out["proposal_id"]])
    probe = rr._root(broker, action="rule_record_probe", proposal_id=out["proposal_id"])
    assert probe["installed_at"] is not None and _open(broker, smd_owed.KIND_INSTALL) == []


# -- C: the ceiling is counted before anything is written --------------------------


def _filler(n: int) -> list[str]:
    return [f"{i:08x}" for i in range(n)]


def test_one_under_the_ceiling_records(tmp_path: Path, specs: Path) -> None:
    cap = rule_store_read.adjustment_cap()
    _store(specs, _filler(cap - 1))
    broker, _ = _seat(tmp_path, rr.RULE)
    dry = rr._dry(broker)
    assert dry["adjustments"]["after"] == cap and dry["adjustments"]["installed"] == {KEY: cap - 1}
    assert rr._root(broker, **rr._request(confirm=dry["digest"]))["accepted"] is True


def test_at_the_ceiling_nothing_is_written(tmp_path: Path, specs: Path) -> None:
    cap = rule_store_read.adjustment_cap()
    _store(specs, _filler(cap))
    broker, _ = _seat(tmp_path, rr.RULE)
    dry = rr._dry(broker)
    assert dry["accepted"] is False and KEY in dry["reason"] and f"{cap + 1}" in dry["reason"]
    live = rr._root(broker, **rr._request(confirm=rr._dry_digest(broker)))
    assert live["accepted"] is False and str(cap) in live["reason"]
    rr._nothing_written(broker)


def test_a_duplicate_that_folds_does_not_count(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    first = rr._record(broker)
    rr._installed(broker, first)
    cap = rule_store_read.adjustment_cap()
    _store(specs, [*_filler(cap - 1), first["proposal_id"]])
    dry = rr._dry(broker)
    assert dry["accepted"] is True and dry["already_recorded"] is True and dry["adjustments"]["after"] == cap
    assert rr._root(broker, **rr._request(confirm=dry["digest"]))["already_recorded"] is True


def test_the_ceiling_is_the_appliers_own_and_its_lines_are_read() -> None:
    applier = pytest.importorskip("spec_applier.applier")
    assert rule_store_read.adjustment_cap() == applier.MAX_ADJUSTMENTS
    body = applier.render_spec("Body.", [{"id": "1a2b3c4d", "instructed_by": "a@x.example", "at": "t", "text": "w"}])
    assert rule_store_read._RULE_LINE.findall(body) == ["1a2b3c4d"]


# -- D: a rule that may not stand alone ------------------------------------------


def _cli(broker, monkeypatch: pytest.MonkeyPatch, *extra: str) -> int:
    monkeypatch.setattr(rule_record, "_call", lambda req, _sock: rr._root(broker, **req))
    args = ["--sender", rr.ATTORNEY, "--message-id", rb.GRAPH_ID, "--text", POINTING]
    args += ["--doc-kinds", "discovery_response", "--by", rr.SMD, "--reason", rr.REASON, *extra]
    return rule_record.main(args)


def test_a_pointing_rule_warns_on_the_dry_run(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = _seat(tmp_path, POINTING)
    assert _cli(broker, monkeypatch, "--dry-run") == 0
    err = capsys.readouterr().err
    assert "WARNING" in err and "--stands-alone" in err and f"{KEY} after this record: 1 of" in err
    assert rule_record.may_not_stand_alone("It should always be double spaced.")
    assert not rule_record.may_not_stand_alone("Thistle is not a pointing word.")


def test_a_pointing_rule_needs_stands_alone_to_confirm(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = _seat(tmp_path, POINTING)
    _cli(broker, monkeypatch, "--dry-run")
    digest = json.loads(capsys.readouterr().out)["digest"]
    assert _cli(broker, monkeypatch, "--confirm", digest) == 2
    assert "--stands-alone" in capsys.readouterr().err
    assert rb._rows(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE) == []
    why = "It names the firm itself; nothing before it is needed."
    assert _cli(broker, monkeypatch, "--confirm", digest, "--stands-alone", why) == 0
    [audit] = rb._rows(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE)
    assert audit["stands_alone_reason"] == why and POINTING not in json.dumps(audit)


# -- review 2026-12-02: five findings, each pinned --------------------------------

IMID2 = "<CB9z8y7x@mail.firm.example>"


def _owe_ref(broker, ref: str) -> None:
    assert smd_owed.record(broker.audit_db_path, broker.ledger.append, smd_owed.KIND_RULE, ref, STATED)


def _open_of(broker, ref: str) -> list[dict]:
    return [r for r in _open(broker) if r["request_ref"] == ref]


def _second_body(root: Path, *, bad: bool) -> None:
    """Another property's body beside the voice body, its digest true or not."""
    rel = "classes/work_product/format.md"
    body = b"Format.\n"
    (root / rel).write_bytes(body)
    manifest = json.loads((root / "manifest.json").read_text())
    digest = "0" * 64 if bad else hashlib.sha256(body).hexdigest()
    manifest["specs"][rel] = {"class": "work_product", "property": "format", "sha256": digest}
    (root / "manifest.json").write_text(json.dumps(manifest))


def test_1_a_rule_and_an_unfulfilled_ask_in_one_email_are_owed_apart(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    _owe(broker)
    assert smd_owed.owe_not_fulfilled(broker.audit_db_path, broker.ledger.append, rb.IMID, "other")
    assert len(_open(broker)) == 1 and len(_open(broker, smd_owed.KIND_NOT_FULFILLED)) == 1
    rr._installed(broker, rr._record(broker))
    assert _open(broker) == [] and len(_open(broker, smd_owed.KIND_NOT_FULFILLED)) == 1


def test_2_a_rule_stated_again_in_a_later_email_closes_that_emails_item(tmp_path: Path, specs: Path) -> None:
    broker, box = _seat(tmp_path, rr.RULE)
    _owe(broker)
    out = rr._record(broker)
    rr._installed(broker, out)
    _owe_ref(broker, IMID2)
    box.message["internetMessageId"] = IMID2
    again = rr._record(broker)
    assert again["already_recorded"] is True and len(again["owed_closed"]) == 1
    assert _open(broker) == []
    [row] = [r for r in _owed(broker) if r["request_ref"] == IMID2]
    assert row["closed_why"] == f"rule {out['proposal_id']} installed; stated again in a later email"
    _owe_ref(broker, IMID2)
    assert rr._record(broker)["owed_closed"] == [] and len(_open_of(broker, IMID2)) == 1


def test_2_a_rule_left_open_and_recorded_from_a_later_email_closes_that_emails_item(
    tmp_path: Path, specs: Path
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    rr._left_open(broker)  # proposed from an older email, "msg-1"
    _owe(broker)
    out = rr._record(broker)
    rr._installed(broker, out)
    assert _open(broker) == [], "the rule left open is this rule: its own task closes with the later email's item"


def _task_rules(broker) -> list[str]:
    """The rule each open task of a rule left waiting names."""
    return [json.loads(r["envelope_json"])["proposal_id"] for r in _open(broker) if r["envelope_json"]]


@pytest.mark.parametrize("first", [0, 1])
@pytest.mark.parametrize("unnamed", [0, 1])
def test_two_rules_left_waiting_in_one_email_each_close_their_own_task(
    tmp_path: Path, specs: Path, first: int, unnamed: int
) -> None:
    """Whichever SMD records first, and with another statement of the same email owed beside them. FALSIFIER: close
    the email's oldest item, and the other rule's only words are swept away with it."""
    broker, _ = _seat(tmp_path, *RULES)
    left = [
        broker.establishment.propose(
            {"subject": rr.SUBJECT, "text": text, "instructed_by": rr.ATTORNEY, "source_ref": rb.IMID}
        )["proposal_id"]
        for text in RULES[:2]
    ]
    broker.establishment.sweep()
    for _ in range(unnamed):
        _owe(broker)
    assert _task_rules(broker) == left
    for n, still in ((first, [left[1 - first]]), (1 - first, [])):
        rr._installed(broker, rr._record(broker, text=RULES[n]))
        assert _task_rules(broker) == still
        assert len(_open(broker)) == len(still) + unnamed, "the other statement is still SMD's"


@pytest.mark.parametrize("seats_own", [False, True])
@pytest.mark.parametrize("told", [False, True])
def test_a_rule_whose_commit_raised_and_is_stated_again_is_owed_nothing_once_installed(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch, seats_own: bool, told: bool
) -> None:
    """The try left its row, its task and (``told``) the seat's word that it failed; another rule of that email
    still waits on SMD. ``seats_own``: the seat recorded it from a revision request."""
    broker, _ = _seat(tmp_path, rr.RULE)
    with monkeypatch.context() as once:
        once.setattr(broker.establishment, "commit_rule", lambda *_a, **_k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            rr._record(broker)
    if told:
        _owe(broker, f"rule stated; not recorded as stated: refused; from {rr.ATTORNEY}")
    _owe(broker)
    out = rr._record(broker)
    assert len(_task_rules(broker)) == 1
    if seats_own:
        marked = {
            "actor": preference_marker.MARK,
            "actor_role": "agent",
            "action_type": RULE_RECORDED_BY_SMD_ACTION_TYPE,
        }
        broker.ledger.append({**marked, "metadata": json.dumps({"proposal_id": out["proposal_id"]})})
    rr._installed(broker, out)
    assert [r["detail"] for r in _open(broker)] == [STATED]


def test_3_an_unrelated_body_mid_rewrite_does_not_hold_the_answer_back(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, ["0badc0de"])
    _second_body(specs, bad=True)
    assert [f["proposal_id"] for f in _check(broker, monkeypatch)["failed"]] == [out["proposal_id"]]
    assert len(_open(broker, smd_owed.KIND_INSTALL)) == 1


def test_3_a_store_that_never_vouches_is_owed_after_the_deadline(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    from workspace_broker import rule_owed_close

    assert rule_owed_close.RETRY_GIVE_UP_S == 2 * own_rule_verbs.INSTALL_GIVE_UP_S
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, [out["proposal_id"]], bad_body=True)
    assert _check(broker, monkeypatch)["failed"] == [] and _watch(broker)[0][1] is None
    assert "cannot vouch for work_product.voice" in caplog.text
    monkeypatch.setattr(rule_owed_close, "RETRY_GIVE_UP_S", 0)
    [failed] = _check(broker, monkeypatch)["failed"]
    assert failed["why"].startswith("the spec store could not be read")
    [install] = _open(broker, smd_owed.KIND_INSTALL)
    assert "the spec store could not be read" in install["detail"] and _watch(broker)[0][1] is not None


@pytest.mark.parametrize("text", ['"This applies to us."', "“This one, always.”", "(It must be bold.)"])
def test_4_a_pointing_word_behind_a_quote_or_bracket_is_seen(text: str) -> None:
    assert rule_record.may_not_stand_alone(text)


def test_4_the_broker_verb_refuses_a_pointing_rule_with_no_reason(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, POINTING)
    req = rr._request(text=POINTING)
    digest = rr._root(broker, **{**req, "dry_run": True})["digest"]
    live = rr._root(broker, **{**req, "confirm": digest})
    assert live["accepted"] is False and "stands_alone" in live["reason"]
    rr._nothing_written(broker)
    ok = rr._root(broker, **{**req, "confirm": digest, "stands_alone": "It names the firm; it reads alone."})
    assert ok["accepted"] is True


def test_5_a_stamp_from_the_store_leaves_its_evidence_row(
    tmp_path: Path, specs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, _ = _seat(tmp_path, rr.RULE)
    out = rr._record(broker)
    _lost(broker, out)
    _store(specs, [out["proposal_id"]])
    _check(broker, monkeypatch)
    [row] = [m for m in rb._rows(broker, "ESTABLISHMENT_RESULT") if m["run_id"] == out["run_id"]]
    assert row["verdict"] == "installed" and row["phase"] == "observed_in_spec_store"
    assert row["output_class"] == "work_product" and row["property"] == "voice"
    _check(broker, monkeypatch)  # read again: stamped once, one row
    assert len([m for m in rb._rows(broker, "ESTABLISHMENT_RESULT") if m["run_id"] == out["run_id"]]) == 1
