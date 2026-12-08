"""The records seat send's faults the review found (2026-12-07), each pinned by a test that failed
before its fix: the reply the seat would send now differs from the dry run's; a file gone or a read
that failed for now; an internal paper named as a candidate; a killed run's scratch; a held reply's
page after a crash; the workspace check's holds; the true reason a request carries nothing.
Every name and word here is invented."""

from __future__ import annotations

import json
import os
import signal
import time
from typing import Any

import httpx
import pytest

from jobs.records import send_by_workspace as S, send_check as C
from jobs.records.lane_writes import SEND_SCRATCH, SEND_SCRATCH_SECONDS
from records_contract import replies
from records_testkit import JOB, pdf
from test_records_lane import _rows, seat  # noqa: F401 - pytest fixture used by name
from test_records_send_by_workspace import _f, _record, _run, setup, waiting  # noqa: F401 - pytest fixtures used by name


def _dry(lane: Any, sb: Any, rec: dict[str, Any], capsys: Any) -> dict[str, Any]:
    code, out = _run(lane, sb, rec, capsys, dry_run=True)
    assert code == S.DONE, out
    return out


# ---- (4) the plan digest: what the seat would send now is what the dry run showed -----------------
def test_a_file_renamed_after_the_dry_run_is_changed_and_nothing_is_sent(setup, seat, capsys) -> None:
    """FALSIFIER: confirm on the record's digest alone and the renamed file goes out under a name the
    hold-and-check never showed."""
    lane, client, sb, files = setup
    rec = _record(sb, files)
    dry = _dry(lane, sb, rec, capsys)
    for row in sb.rows:
        if row["id"] == files["police"]:
            row["name"] = "Police Report - Supplemental.pdf"
    code, out = _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])
    assert code == S.CHANGED and out["changed"]
    assert client.spool == {} and _rows(seat) == []
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"])[0] == S.REFUSED  # the plan is required


# ---- (5) and (6): gone is changed; a blip is retried, never a new paid selection -----------------
def _api_error(status: int) -> Exception:
    from smokeball_connector.client import SmokeballApiError

    return SmokeballApiError("GET", "/x", status, "")


@pytest.mark.parametrize(
    "where,exc,code",
    [
        ("meta", _api_error(404), S.CHANGED),
        ("meta", _api_error(503), S.PARTWAY),
        ("meta", _api_error(403), S.REFUSED),
        ("meta", httpx.ConnectError("dropped"), S.PARTWAY),
        ("download", _api_error(404), S.CHANGED),
        ("download", _api_error(502), S.PARTWAY),
        ("download", _api_error(429), S.PARTWAY),
        ("download", httpx.ReadTimeout("slow"), S.PARTWAY),
        ("download_status", 503, S.PARTWAY),
        ("download_status", 404, S.CHANGED),
        ("download_status", 403, S.REFUSED),
    ],
)
def test_a_failed_read_is_classified_by_what_failed(setup, seat, capsys, where: str, exc: Any, code: int) -> None:
    """FALSIFIER: turn every refused download into ``changed`` and a transient 503 starts a new paid
    selection, three of them ending the job; a 404 held for SMD instead of selected again."""
    lane, client, sb, files = setup
    fid = files["police"]
    item = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, fid)]}
    real_get, real_request = sb.get, sb.request

    def get(path: str, **params: Any) -> Any:
        if where == "meta" and path.endswith(f"/files/{fid}"):
            raise exc
        return real_get(path, **params)

    def request(method: str, path: str, **kw: Any) -> Any:
        if where == "download":
            raise exc
        return real_request(method, path, **kw)

    sb.get, sb.request = get, request  # type: ignore[method-assign]
    if where == "download_status":
        sb._http.status = exc  # type: ignore[attr-defined]

        class _Bad:
            status_code = exc

            def iter_bytes(self):
                yield b""

        from contextlib import contextmanager

        @contextmanager
        def stream(_m: str, _u: str):
            yield _Bad()

        sb._http.stream = stream  # type: ignore[method-assign]
    got, out = _run(lane, sb, _record(sb, files, item), capsys, dry_run=True)
    assert got == code, out
    assert client.spool == {} and _rows(seat) == []


# ---- (8, seat half): an internal paper is never named, even as a candidate ------------------------
def test_an_internal_candidate_is_never_named(setup, capsys) -> None:
    lane, _client, sb, files = setup
    notes2 = sb.add(40, "Attorney notes MRI.pdf", pdf(1))
    three = {"n": 1, "asked": "the MRI report", "reason": "ambiguous",
             "candidates": [files["mri1"], files["notes"], files["mri2"]]}  # fmt: skip
    out = _dry(lane, sb, _record(sb, files, three), capsys)
    assert out["items"][0]["outcome"] == "ambiguous" and "Attorney" not in out["reply_text"]
    assert out["items"][0]["listed"] == ["MRI report lumbar.pdf", "MRI report cervical.pdf"]
    only_internal = {**three, "candidates": [files["notes"], notes2]}
    out = _dry(lane, sb, _record(sb, files, only_internal), capsys)
    assert out["items"][0]["outcome"] == "internal" and out["reply_text"] == replies.internal_line("the MRI report")
    one_left = {**three, "candidates": [files["notes"], files["mri1"]]}
    assert _run(lane, sb, _record(sb, files, one_left), capsys, dry_run=True)[0] == S.REFUSED


# ---- (8): a killed run's scratch never stays ------------------------------------------------------
#: A process that opens a send scratch folder, as ``send_by_workspace.run`` does, and is sent
#: SIGTERM inside it; with the handler installed only when told to (this script's own switch).
_KILLED = r"""
import os, signal, sys, tempfile, time
from jobs.records import send_by_workspace as S
from jobs.records.lane_writes import SEND_SCRATCH
if sys.argv[2] == "handler":
    S._exit_on_signals()
with tempfile.TemporaryDirectory(prefix=SEND_SCRATCH + "job-", dir=sys.argv[1]) as tmp:
    open(os.path.join(tmp, "cut.pdf"), "wb").write(b"%PDF-")
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)
"""


@pytest.mark.parametrize("handler", [True, False])
def test_a_sigterm_leaves_no_scratch_only_with_the_handler(tmp_path, handler: bool) -> None:
    """The falsifier run in a process of its own: without ``_exit_on_signals`` a SIGTERM ends the
    process where it stands and the matter's bytes stay in the scratch folder; with it, they go."""
    import subprocess
    import sys

    script = tmp_path / "killed.py"
    script.write_text(_KILLED)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    arg = "handler" if handler else "none"
    done = subprocess.run([sys.executable, str(script), str(run_dir), arg], capture_output=True, timeout=60)  # noqa: S603 - this interpreter, a fixed script
    left = [p for p in run_dir.iterdir() if p.name.startswith(SEND_SCRATCH)]
    if handler:
        assert done.returncode == 128 + signal.SIGTERM and left == [], done.stderr
    else:
        assert done.returncode == -signal.SIGTERM and len(left) == 1  # the bytes the handler exists to remove


def test_sigterm_mid_dry_run_removes_its_scratch(waiting, capsys, monkeypatch) -> None:
    """FALSIFIER: without the handler a SIGTERM ends the process with the matter's bytes left in the
    run dir's scratch folder."""
    lane, _client, sb, files = waiting
    before = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        S._exit_on_signals()

        def killed(*_a: Any, **_k: Any) -> Any:
            assert [p for p in lane.run_dir.iterdir() if p.name.startswith(SEND_SCRATCH)]
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(1)

        monkeypatch.setattr(S, "plan", killed)
        with pytest.raises(SystemExit):
            S.run(lane, JOB, _record(sb, files), dry_run=True, confirm=None, by=S.WORKRUNNER, client=sb)
        assert not [p for p in lane.run_dir.iterdir() if p.name.startswith(SEND_SCRATCH)]
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)


def test_a_killed_runs_scratch_is_swept_by_the_next_send_and_by_the_lanes_tick(waiting, capsys) -> None:
    lane, _client, sb, files = waiting
    old, new = lane.run_dir / f"{SEND_SCRATCH}{JOB}-old", lane.run_dir / f"{SEND_SCRATCH}{JOB}-new"
    for d in (old, new):
        (d / "files").mkdir(parents=True)
        (d / "files" / "x.pdf").write_bytes(b"%PDF-")
    stale = lane.clock() - SEND_SCRATCH_SECONDS - 60
    os.utime(old, (stale, stale))
    os.utime(new, (lane.clock(), lane.clock()))
    _dry(lane, sb, _record(sb, files), capsys)
    assert not old.exists() and new.exists()
    os.utime(new, (stale, stale))
    lane.wipe_expired()
    assert not new.exists()


# ---- (9): a held reply pages SMD once, even across a crash before its page -------------------------
def test_a_held_reply_cut_short_before_its_page_pages_on_the_repeat_and_only_once(
    setup, seat, capsys, monkeypatch
) -> None:
    """FALSIFIER: page after the final state write with no record of it and the repeat answers
    `already` with SMD never paged."""
    from jobs.records import lane_writes

    lane, client, sb, files = setup
    item = {"n": 1, "asked": "the police report", "reason": "found", "files": [_f(sb, files["police"])],
            "for_another_person": True}  # fmt: skip
    rec = _record(sb, files, item)
    dry = _dry(lane, sb, rec, capsys)
    real = lane_writes.held_alert
    calls = {"n": 0}

    def crash_once(*a: Any, **k: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the Machine stopped")
        real(*a, **k)

    monkeypatch.setattr(lane_writes, "held_alert", crash_once)
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])[0] == S.PARTWAY
    assert client.alerts == [] and lane._daemon_state(JOB)["state"] == "review"
    code, out = _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])
    assert code == S.DONE and out["already"] and client.alerts == ["gate_held"]
    _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])
    assert client.alerts == ["gate_held"] and len(_rows(seat)) == 1


# ---- (a): the workspace check's holds reach the seat -------------------------------------------------
def test_a_check_hold_holds_the_whole_reply_for_smd(setup, seat, capsys) -> None:
    lane, client, sb, files = setup
    rec = {**_record(sb, files), "held": [{"n": 2, "code": "wrong_file"}]}
    dry = _dry(lane, sb, rec, capsys)
    assert dry["verdict"] == "held" and dry["digest"] != _dry(lane, sb, _record(sb, files), capsys)["digest"]
    downloads = list(sb.downloads)
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])[0] == S.DONE
    (row,) = _rows(seat)
    assert row["reason"] == "match_unsettled: the check held item 2 (wrong_file)" and row["batches"] == []
    assert not seat["decisions"].exists() or not list(seat["decisions"].iterdir())
    assert client.alerts == ["gate_held"] and sb.downloads == downloads  # nothing fetched for a held reply


@pytest.mark.parametrize(
    "held",
    [
        [{"n": 1, "code": "looks_odd"}],
        [{"n": 9, "code": "wrong_file"}],
        [{"n": 1}],
        {"n": 1, "code": "wrong_file"},
        [{"n": None, "code": "wrong_file"}],  # only check_missing is about the whole request
    ],
)
def test_a_check_hold_outside_the_closed_set_is_refused(setup, capsys, held: Any) -> None:
    lane, _client, sb, files = setup
    assert _run(lane, sb, {**_record(sb, files), "held": held}, capsys, dry_run=True)[0] == S.REFUSED


def test_a_check_missing_hold_names_no_item_and_holds_the_request(setup, seat, capsys) -> None:
    lane, _client, sb, files = setup
    rec = {**_record(sb, files), "held": [{"n": None, "code": "check_missing"}]}
    dry = _dry(lane, sb, rec, capsys)
    assert dry["verdict"] == "held"
    assert _run(lane, sb, rec, capsys, confirm=dry["digest"], plan_seen=dry["plan"])[0] == S.DONE
    (row,) = _rows(seat)
    assert row["reason"] == "match_unsettled: the check held the request (check_missing)" and row["batches"] == []


def test_about_another_person_holds_as_the_old_route_does(setup, capsys) -> None:
    lane, _client, sb, files = setup
    rec = {**_record(sb, files), "held": [{"n": 1, "code": "about_another_person"}]}
    assert _dry(lane, sb, rec, capsys)["reply_text"] == "SMD is finishing this request."


# ---- (b): the true reason a request carries nothing, each file's own refusal kept ----------------------
@pytest.mark.parametrize("limit", ["count", "size", "replies"])
def test_the_over_limit_sentence_says_the_true_reason(setup, capsys, monkeypatch, limit: str) -> None:
    from records_contract import batches, limits

    lane, _client, sb, files = setup
    if limit == "count":
        extra = [sb.add(50 + i, f"Bill {i}.pdf", pdf(1)) for i in range(10)]
        items = [{"n": 1, "asked": "the ER records", "reason": "found", "files": [_f(sb, f) for f in extra[:5]]},
                 {"n": 2, "asked": "the police report", "reason": "found", "files": [_f(sb, f) for f in extra[5:]]}]  # fmt: skip
    else:
        if limit == "size":
            monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 10)
        else:
            monkeypatch.setattr(batches, "MAX_REPLIES", 0)
        items = [{"n": 1, "asked": "the ER records", "reason": "found", "files": [_f(sb, files["er"])]}]
    out = _dry(lane, sb, _record(sb, files, *items), capsys)
    assert {i["outcome"] for i in out["items"]} == {"over_limit"}
    names = [f"Bill {i}.pdf" for i in range(10)] if limit == "count" else ["ER Records - Mercy.pdf"]
    named = [{"name": n, "folder": ""} for n in names]
    assert out["reply_text"].split("\n\n")[0] == replies.over_limit_line(named, limit)


def test_an_over_limit_item_keeps_each_files_own_refusal(setup, capsys, monkeypatch) -> None:
    from records_contract import limits

    lane, _client, sb, files = setup
    monkeypatch.setattr(limits, "MAX_TOTAL_BYTES", 10)
    big = sb.add(60, "Chart.pdf", pdf(1))
    sb.meta[big]["sizeBytes"] = limits.MAX_SOURCE_BYTES + 1
    item = {"n": 1, "asked": "the ER records", "reason": "found", "files": [_f(sb, files["er"]), {"file_id": big}]}
    out = _dry(lane, sb, _record(sb, files, item), capsys)
    assert out["items"][0]["outcome"] == "over_limit"
    lines = out["reply_text"].split("\n\n")
    assert "ER Records - Mercy.pdf" in lines[0] and "Chart.pdf" not in lines[0]
    assert lines[1] == replies.too_large_source_line({"name": "Chart.pdf", "folder": ""})
    assert json.dumps(out)  # printable
    assert C.OVER == ("count", "size", "replies")


# ---- a combined file the workspace could not read for the pages asked; several cuts of one file -----
def test_one_item_attaches_some_files_and_names_those_left_unsearched(setup, capsys) -> None:
    """A found item whose files are partly sent and partly not searched for (either kind): one
    record says it, the seat fetches only what is sent, and an internal paper is never named."""
    lane, _client, sb, files = setup
    item = {
        "n": 1,
        "asked": "the ER records",
        "reason": "found",
        "files": [
            _f(sb, files["er"]),
            {"file_id": files["disc"], "unsearched": "cannot_cut"},
            {"file_id": files["mri1"], "unsearched": "too_long_to_search"},
            {"file_id": files["notes"], "unsearched": "cannot_cut"},
        ],
    }
    out = _dry(lane, sb, _record(sb, files, item), capsys)
    assert out["items"][0]["outcome"] == "attached" and len(out["items"][0]["attached"]) == 1
    assert out["reply_text"].split("\n\n") == [
        replies.attached_line([{"name": "ER Records - Mercy.pdf", "pages": "", "page_count": 4}]),
        replies.cannot_cut_line({"name": "Discovery Responses.pdf", "folder": ""}),
        replies.too_long_to_search_line({"name": "MRI report lumbar.pdf", "folder": ""}),
    ]
    assert sb.downloads == [files["er"]]
    for bad in (
        {"file_id": files["disc"], "unsearched": "lost"},
        {"file_id": files["disc"], "unsearched": "cannot_cut", "pages": "1-2"},
    ):
        bad_item = {**item, "files": [_f(sb, files["er"]), bad]}
        assert _run(lane, sb, _record(sb, files, bad_item), capsys, dry_run=True)[0] == S.REFUSED


@pytest.mark.parametrize(
    "kinds,sent",
    [
        (["too_long_to_search"], True),
        (["cannot_cut"], True),
        (["cannot_cut", "too_long_to_search"], False),
    ],
)
def test_attached_files_beside_unsearched_ones_or_both_kinds_alone(setup, capsys, kinds: list, sent: bool) -> None:
    lane, _client, sb, files = setup
    marks = [{"file_id": f, "unsearched": k} for f, k in zip((files["disc"], files["mri1"]), kinds)]
    item = {"n": 1, "asked": "the ER records", "reason": "found",
            "files": ([_f(sb, files["er"])] if sent else []) + marks}  # fmt: skip
    out = _dry(lane, sb, _record(sb, files, item), capsys)
    line = {"cannot_cut": replies.cannot_cut_line, "too_long_to_search": replies.too_long_to_search_line}
    names = ["Discovery Responses.pdf", "MRI report lumbar.pdf"]
    want = [line[k]({"name": n, "folder": ""}) for k, n in zip(kinds, names)]
    if sent:
        want = [replies.attached_line([{"name": "ER Records - Mercy.pdf", "pages": "", "page_count": 4}]), *want]
    assert out["reply_text"].split("\n\n") == want
    assert out["items"][0]["outcome"] == ("attached" if sent else "not_attached")
    assert sb.downloads == ([files["er"]] if sent else [])


def test_one_item_may_carry_several_cuts_of_one_file_fetched_once(setup, capsys) -> None:
    lane, _client, sb, files = setup
    item = {"n": 1, "asked": "pages 2-3 of the discovery responses", "reason": "found",
            "files": [_f(sb, files["disc"], "2-3"), _f(sb, files["disc"], "7-9")]}  # fmt: skip
    out = _dry(lane, sb, _record(sb, files, item), capsys)
    attached = out["items"][0]["attached"]
    assert [(a["pages"], a["page_count"]) for a in attached] == [("2-3", 2), ("7-9", 3)]
    assert len({a["name"] for a in attached}) == 2 and sb.downloads.count(files["disc"]) == 1
