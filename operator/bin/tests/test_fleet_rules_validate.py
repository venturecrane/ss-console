"""The preflight asks the release's own reader about the seat's rules document (2026-12-23).

The seat's spec applier refuses the whole vault document on a fault it does not accept, and every rule the firm
states then stops reaching its documents. A release whose reader would do that to the document a seat holds now
(a rollback to a release older than a rule a newer one stored) is refused before it reaches the seat. These run the
real reader: ``git archive`` of a commit's overlay, ``parse_and_verify`` in a child interpreter. Each names its
falsifier. ``site_survey_report`` is an invented kind; every value is made up.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bin.lib.fleet.preflight import PreflightChecker
from bin.lib.fleet.r2 import image_key
from bin.lib.fleet.r2 import R2
from bin.lib.fleet.rules_validate import CHILD_PYTHON, RulesValidator, check_rules, rules_key
from bin.lib.fleet.runner import CommandRunner, Result, ToolingError
from bin.tests.fleet_fakes import FakeFly, FakeR2, release

REPO = Path(__file__).resolve().parents[3]
#: main before a stored rule for a kind the release does not know was tolerated (#4867): its reader refuses one.
BEFORE_TOLERANCE = "d492c0ed784c74ddb9fe23622405634e5eb568a0"
SEAT = "ap-staging"


def _head() -> str:
    out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)  # noqa: S603 - fixed git argv in a test
    return out.stdout.strip()


def _adj(rid: str, kinds: list[Any]) -> dict[str, Any]:
    return {"id": rid, "text": "Number every paragraph.", "instructed_by": "a@firm.example",
            "at": "2026-12-01T00:00:00Z", "doc_kinds": kinds}  # fmt: skip


def _doc(*adjustments: dict[str, Any]) -> bytes:
    classes = {"work_product": {"voice": {"adjustments": list(adjustments)}}}
    return json.dumps({"schema_version": 1, "classes": classes}).encode()


def _validator(doc: bytes | None) -> tuple[RulesValidator, FakeR2]:
    r2 = FakeR2()
    if doc is not None:
        r2.objects[rules_key(SEAT)] = doc
    return RulesValidator(CommandRunner(), REPO, r2), r2


KNOWN = _doc(_adj("0000000a", ["memo"]))
UNKNOWN = _doc(_adj("0000000a", ["memo"]), _adj("0000000b", ["site_survey_report"]))
BROKEN = b'{"schema_version": 99, "classes": {}}'


def test_the_key_is_the_seats_vault_document() -> None:
    assert rules_key(SEAT) == f"vaults/{SEAT}/output-classes.json"


def test_a_seat_with_no_rules_document_passes() -> None:
    assert _validator(None)[0].readable(SEAT, _head()) is True


def test_this_release_reads_a_known_document_and_one_with_an_unknown_kind() -> None:
    """FALSIFIER: return False for any document and every release is refused."""
    assert _validator(KNOWN)[0].readable(SEAT, _head()) is True
    assert _validator(UNKNOWN)[0].readable(SEAT, _head()) is True


def test_a_release_older_than_the_tolerance_is_refused_for_a_seat_holding_an_unknown_kind() -> None:
    """The rollback this check exists for. FALSIFIER: pass without running the release's reader and it passes."""
    assert _validator(KNOWN)[0].readable(SEAT, BEFORE_TOLERANCE) is True
    assert _validator(UNKNOWN)[0].readable(SEAT, BEFORE_TOLERANCE) is False


def test_a_document_no_release_reads_is_refused() -> None:
    assert _validator(BROKEN)[0].readable(SEAT, _head()) is False


def test_a_question_that_cannot_be_asked_is_none_never_a_pass() -> None:
    good, r2 = _validator(KNOWN)
    assert good.readable(SEAT, "0" * 40) is None  # a commit this clone never saw
    assert good.readable(SEAT, None) is None
    r2.fail_reads = True
    assert good.readable(SEAT, _head()) is None  # the vault is unreachable
    broken = RulesValidator(CommandRunner(), REPO, _validator(KNOWN)[1], python=("/nonexistent/python",))
    assert broken.readable(SEAT, _head()) is None  # the child could not start


def test_the_child_runs_under_an_interpreter_that_has_pyyaml() -> None:
    """The applier imports yaml. FALSIFIER: run the child under an interpreter without it and every answer is None,
    so every release to a seat holding rules is refused."""
    assert CHILD_PYTHON[:2] == ("uv", "run") and any(a.startswith("pyyaml") for a in CHILD_PYTHON)
    seen: list[list[str]] = []

    class Spy(CommandRunner):
        def run(self, argv, **kw):  # type: ignore[no-untyped-def, override]
            seen.append(list(argv))
            return super().run(argv, **kw)

    assert RulesValidator(Spy(), REPO, _validator(KNOWN)[1]).readable(SEAT, _head()) is True
    assert [a for a in seen if a[: len(CHILD_PYTHON)] == list(CHILD_PYTHON)]


def test_the_rule_refuses_only_what_the_seats_current_release_reads() -> None:
    assert check_rules(SEAT, True, None) == check_rules(SEAT, True, True) == check_rules(SEAT, True, False)
    assert check_rules(SEAT, True, None).problems == check_rules(SEAT, True, None).unasked == []
    (line,) = check_rules(SEAT, False, True).problems  # the one real refusal
    assert line.startswith("rules: ") and "firm states" in line
    for new, current in ((None, None), (False, None)):  # a reader could not be asked: ours, stalled, never refused
        got = check_rules(SEAT, new, current)
        assert got.problems == [] and got.unasked and "next tick" in got.unasked[0]
    both = check_rules(SEAT, False, False)  # refused today already: reported, not blocking
    assert both.problems == [] == both.unasked and both.notes and both.notes[0].startswith("rules: ")


def test_a_document_the_current_release_refuses_too_does_not_block_the_release() -> None:
    """FALSIFIER: refuse whenever the new reader refuses and one damaged document holds every fix to the seat."""
    got = _validator(BROKEN)[0].verdict(SEAT, _head(), BEFORE_TOLERANCE)
    assert got.problems == [] and got.notes


def test_a_rollback_below_the_tolerance_is_refused_when_the_seat_reads_the_document_today() -> None:
    got = _validator(UNKNOWN)[0].verdict(SEAT, BEFORE_TOLERANCE, _head())
    assert got.problems and not got.notes and not got.unasked
    assert _validator(UNKNOWN)[0].verdict(SEAT, _head(), BEFORE_TOLERANCE).problems == []
    assert _validator(None)[0].verdict(SEAT, BEFORE_TOLERANCE, _head()).problems == []


class _Aws:
    def __init__(self, stderr: str) -> None:
        self.stderr = stderr

    def run(self, argv, **_kw):  # type: ignore[no-untyped-def]
        return Result(1, "", self.stderr)


def _r2(stderr: str) -> R2:
    r2 = R2(_Aws(stderr), env={"R2_ENDPOINT_URL": "https://r2.example", "R2_ACCESS_KEY_ID": "k",
                                "R2_SECRET_ACCESS_KEY": "s", "R2_BUCKET_CONFIG": "b"})  # fmt: skip
    return r2


def test_only_the_clients_own_not_found_code_is_no_document() -> None:
    """FALSIFIER: the loose match read any error that mentions "not found" as no document, and passed the seat."""
    missing = 'fatal error: An error occurred (404) when calling the HeadObject operation: Key "k" does not exist'
    assert _r2(missing).get_bytes("vaults/x/output-classes.json", strict=True) is None
    for other in ("Could not connect to the endpoint URL: not found", "The config profile (x) could not be found"):
        try:
            _r2(other).get_bytes("vaults/x/output-classes.json", strict=True)
        except ToolingError:
            continue
        raise AssertionError(other)


class _Stub:
    def __init__(self, new: bool | None, current: bool | None = True) -> None:
        self.new, self.current = new, current
        self.asked = 0

    def verdict(self, seat: str, target_sha: str | None, current_sha: str | None) -> Any:
        self.asked += 1
        return check_rules(seat, self.new, self.current)


def test_the_checker_refuses_only_the_real_refusal_and_raises_the_rest_as_tooling() -> None:
    """FALSIFIER: leave the question out of ``run`` and a refusing release passes preflight; turn "could not be
    asked" into a refusal and one R2 or uv blip halts the release until a person acts."""
    r2 = FakeR2()
    rel = release()
    r2.objects[image_key(str(rel["image_digest"]), "required-env.json")] = b'{"required": []}'
    for stub, ok in ((_Stub(True), True), (_Stub(False, True), False), (_Stub(False, False), True)):
        got = PreflightChecker(FakeFly(), r2, None, None, stub).run(SEAT, rel, "", None, False)  # type: ignore[arg-type]
        assert got.ok is ok, got
        assert any(p.startswith("rules: ") for p in got.problems) is (not ok)
    for stub in (_Stub(None), _Stub(False, None)):
        with pytest.raises(ToolingError, match="next tick asks again"):
            PreflightChecker(FakeFly(), r2, None, None, stub).run(SEAT, rel, "", None, False)  # type: ignore[arg-type]


def _ticks(tmp_path: Path, stub: _Stub) -> tuple[Any, list[int]]:
    from bin.tests.test_fleet_tick import _tick, _tick_world

    w = _tick_world(tmp_path)
    w.roll.preflight.rules_validator = stub
    return w, [_tick(w, 0), _tick(w, 20)]


def test_a_reader_that_could_not_be_asked_stalls_the_seat_and_the_next_tick_asks_again(tmp_path: Path) -> None:
    """A fetch, uv or git failure: ``tooling_error``, nothing deployed, and the next tick asks again."""
    from bin.lib.fleet.tick import TICK_PROGRESS

    stub = _Stub(None)
    w, codes = _ticks(tmp_path, stub)
    assert codes == [TICK_PROGRESS, TICK_PROGRESS]
    assert w.store.states()["ap-staging"] == "tooling_error"
    assert stub.asked == 2 and w.fly.deploys == []


def test_the_real_refusal_still_halts(tmp_path: Path) -> None:
    from bin.lib.fleet.tick import TICK_HALT, TICK_HALTED_STANDING

    stub = _Stub(False, True)
    w, codes = _ticks(tmp_path, stub)
    assert codes == [TICK_HALT, TICK_HALTED_STANDING]
    assert w.store.states()["ap-staging"] == "failed" and stub.asked == 1 and w.fly.deploys == []


def test_an_archive_member_outside_the_overlay_is_never_unpacked() -> None:
    """FALSIFIER: accept any listing and a member climbing out of the temp dir is unpacked."""
    from bin.lib.fleet.rules_validate import _contained

    assert _contained("operator/\noperator/hermes-smd-overlay/\noperator/hermes-smd-overlay/a.py\n")
    assert not _contained("operator/hermes-smd-overlay/../../etc/x\n")
    assert not _contained("/etc/x\n")
    assert not _contained("operator/other/a.py\n")
    assert not _contained("")
