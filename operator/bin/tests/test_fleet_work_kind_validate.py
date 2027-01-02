"""The kind-input preflight asks the release's own validator about the seat's staged inputs.

2026-11-04 and 2026-11-05: a package rename, then one import line, moved every kind's schema-module
digest; the preflight refused every seat on the bytes alone and a person declared each change
harmless. Each test names its falsifier.
"""

from __future__ import annotations

import os
import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

from bin.lib.fleet.work_kind_validate import WORK_KIND_VALIDATORS, WorkKindValidator
from bin.lib.fleet.build import WORK_KIND_SCHEMA_MODULES
from bin.lib.fleet.preflight import WORK_KIND_VAULT_MARKERS, PreflightChecker, check_work_kinds, refused_work_kinds
from bin.lib.fleet.runner import CommandRunner, Result
from bin.tests.fleet_fakes import FakeFly, FakeR2, release

REPO = Path(__file__).resolve().parents[3]


def _statuses() -> list[str]:
    path = REPO / "operator/runners/tasks/tasks/litigation/vocab.py"
    spec = importlib.util.spec_from_file_location("litigation_vocab_under_test", path)
    assert spec and spec.loader
    vocab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vocab)
    return [*vocab.CASE_STATUSES, *vocab.DEFENDANT_STATUSES]


_FIRM = {
    "firm": {"slug": "example", "display_name": "Example & Example, LLP"},
    "models": {"read": "m", "verify": "m", "audit": "m"},
    "per_job_cap_usd": 5,
    "monthly_budget_usd": 50,
    "court_paper_patterns": ["complaint"],
    "process_server_names": ["Example Legal Process"],
    "settlement_terms": ["has settled"],
    "form_hints": {"FORM-110": "case management statement"},
    "email_recent_n": 2,
    "case_statuses": _statuses(),
}
GOOD = yaml.safe_dump(_FIRM).encode()
BAD = yaml.safe_dump({**_FIRM, "per_job_cap_usd": -1, "surprise": 1}).encode()


def _head() -> str:
    out = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)  # noqa: S603 - fixed git argv in a test
    return out.stdout.strip()


def _validator(marker: bytes | None) -> tuple[WorkKindValidator, FakeR2]:
    r2 = FakeR2()
    if marker is not None:
        r2.objects["vaults/ap-staging/litigation/litigation-firm.yaml"] = marker
    return WorkKindValidator(CommandRunner(), REPO, r2), r2


def test_every_work_kind_the_gate_digests_has_a_validator_and_a_marker() -> None:
    """FALSIFIER: add a kind to fleet build's digests without naming its validator here, and that
    kind's change would always fall back to the bytes-only refusal without anyone noticing."""
    assert set(WORK_KIND_VALIDATORS) == set(WORK_KIND_SCHEMA_MODULES) == set(WORK_KIND_VAULT_MARKERS)
    for work_kind, (marker, module) in WORK_KIND_VALIDATORS.items():
        assert (REPO / "operator/runners/tasks" / (module.replace(".", "/") + ".py")).is_file(), work_kind
        assert marker.startswith(WORK_KIND_VAULT_MARKERS[work_kind]), work_kind


def test_the_release_s_own_validator_judges_the_staged_marker() -> None:
    """Runs for real: git archive of this commit's runner package, the litigation validator in a child
    interpreter. FALSIFIER: return True without running the child and the bad marker passes."""
    sha = _head()
    good, _ = _validator(GOOD)
    assert good.validates("ap-staging", "litigation", sha) is True
    bad, _ = _validator(BAD)
    assert bad.validates("ap-staging", "litigation", sha) is False


def test_a_question_that_cannot_be_asked_is_none_never_a_pass() -> None:
    """FALSIFIER: treat any of these as True and a seat is passed by a broken instrument."""
    sha = _head()
    absent, _ = _validator(None)
    assert absent.validates("ap-staging", "litigation", sha) is None  # no marker in the vault
    good, r2 = _validator(GOOD)
    assert good.validates("ap-staging", "litigation", "0" * 40) is None  # a commit this clone never saw
    assert good.validates("ap-staging", "litigation", None) is None
    assert good.validates("ap-staging", "nosuchlane", sha) is None
    assert good.validates("ap-staging", "demand", sha) is None  # this seat stages no demand marker
    r2.fail_reads = True
    assert good.validates("ap-staging", "litigation", sha) is None  # the vault is unreachable
    broken = WorkKindValidator(CommandRunner(), REPO, _validator(GOOD)[1], python="/nonexistent/python")
    assert broken.validates("ap-staging", "litigation", sha) is None  # the child could not start


def test_the_validators_words_never_reach_the_caller() -> None:
    """A validator's message can quote a firm's own values; only a count crosses.
    FALSIFIER: print the problems in the child and this output carries the key name."""

    class Spy(CommandRunner):
        def __init__(self) -> None:
            self.results: list[Result] = []

        def run(self, argv, **kw):  # type: ignore[no-untyped-def]
            res = super().run(argv, **kw)
            self.results.append(res)
            return res

    spy = Spy()
    r2 = FakeR2()
    r2.objects["vaults/ap-staging/litigation/litigation-firm.yaml"] = BAD
    assert WorkKindValidator(spy, REPO, r2).validates("ap-staging", "litigation", _head()) is False
    child = spy.results[-1]
    assert child.stdout.strip() == "problems=2" and "surprise" not in child.text and "per_job_cap_usd" not in child.text


def test_check_work_kinds_takes_the_validator_s_answer_only_where_the_digest_differs() -> None:
    asked: list[str] = []

    def answer(value: bool | None):
        def validated(work_kind: str) -> bool | None:
            asked.append(work_kind)
            return value

        return validated

    # The digest matches: nothing is asked.
    assert check_work_kinds(
        "s", {"litigation": "a"}, {"litigation": "a"}, ["litigation"], False, [], answer(False)
    ) == (
        [],
        [],
    )
    assert asked == []
    # It differs and the staged marker passes: a note, no problem, nobody declares anything.
    problems, notes = check_work_kinds(
        "s", {"litigation": "new"}, {"litigation": "old"}, ["litigation"], False, [], answer(True)
    )
    assert problems == [] and "passes this release's own validator" in notes[0]
    # It differs and the validator finds problems: refused, in words the retry reads as a kind refusal.
    problems, notes = check_work_kinds(
        "s", {"litigation": "new"}, {"litigation": "old"}, ["litigation"], False, [], answer(False)
    )
    assert (
        notes == []
        and "do not pass this release's validator; re-stage with operator/bin/reprovision.sh s" in problems[0]
    )
    assert refused_work_kinds("preflight refused: " + problems[0]) == {"litigation"}
    # FALSIFIER: it could not be asked, and the refusal is the one the gate always gave.
    problems, _ = check_work_kinds(
        "s", {"litigation": "new"}, {"litigation": "old"}, ["litigation"], False, [], answer(None)
    )
    assert "the lane's firm-input schema changed" in problems[0]
    problems, _ = check_work_kinds("s", {"litigation": "new"}, None, ["litigation"], False, [], answer(None))
    assert "recorded no lane-input digests" in problems[0]
    # An image from before fleet build recorded digests is judged the same way.
    problems, notes = check_work_kinds("s", {"litigation": "new"}, None, ["litigation"], False, [], answer(True))
    assert problems == [] and notes
    # A declaration is a person's call and is read first; --accept-kind-inputs never asks.
    asked.clear()
    decl = [{"since": "1" * 40, "lanes": ["litigation"], "by": "x", "date": "d", "why": "w"}]
    problems, notes = check_work_kinds(
        "s", {"litigation": "new"}, {"litigation": "old"}, ["litigation"], False, decl, answer(False)
    )
    assert problems == [] and "declared unchanged" in notes[0] and asked == []
    problems, notes = check_work_kinds(
        "s", {"litigation": "new"}, {"litigation": "old"}, ["litigation"], True, [], answer(False)
    )
    assert problems == [] and "accepted by --accept-kind-inputs" in notes[0] and asked == []


class _Stub:
    def __init__(self, answers: dict[str, bool | None]) -> None:
        self.answers = answers

    def validates(self, seat: str, work_kind: str, target_sha: str | None) -> bool | None:
        return self.answers.get(work_kind)


def test_a_halted_refusal_is_retried_once_the_staged_inputs_pass() -> None:
    """A firm's yaml is corrected and republished, or the validator could not be asked the first time:
    the tick's retry question now passes without a declaration or a laptop.
    FALSIFIER: require a declaration for every kind of work and this stays halted."""
    rel = {**release(), "ss_console_sha": "2" * 40}
    refused = (
        "preflight refused: lane litigation: the seat's staged inputs do not pass this release's validator; "
        "re-stage with operator/bin/reprovision.sh s; lane demand: the lane's firm-input schema changed; "
        "re-stage with operator/bin/reprovision.sh s"
    )

    def checker(answers: dict[str, bool | None]) -> PreflightChecker:
        return PreflightChecker(FakeFly(), FakeR2(), None, _Stub(answers))  # type: ignore[arg-type]

    assert checker({"litigation": True, "demand": True}).refusal_now_declared("s", rel, refused, "1" * 40) is True
    assert checker({"litigation": True, "demand": False}).refusal_now_declared("s", rel, refused, "1" * 40) is False
    assert checker({"litigation": True, "demand": None}).refusal_now_declared("s", rel, refused, "1" * 40) is False
    assert checker({}).refusal_now_declared("s", rel, "preflight refused: required env missing: X", "1" * 40) is False


@pytest.mark.parametrize("work_kind", sorted(WORK_KIND_VALIDATORS))
def test_each_work_kind_s_validator_imports_in_a_bare_interpreter(work_kind: str) -> None:
    """The child has this interpreter and pyyaml and nothing else of the runner's requirements.
    FALSIFIER: a kind's schema module starts importing a package the fleet CLI's venv lacks, and its
    answer silently becomes None (the bytes-only refusal) on every release."""
    r2 = FakeR2()
    marker, _ = WORK_KIND_VALIDATORS[work_kind]
    r2.objects[f"vaults/ap-staging/{marker}"] = b"{}\n"
    # An empty map is not valid for any kind; the point is that the validator RAN and counted.
    assert WorkKindValidator(CommandRunner(), REPO, r2).validates("ap-staging", work_kind, _head()) is False


def test_the_child_imports_from_every_root_the_seats_tasks_venv_installs() -> None:
    """2026-12-10: #4508 made the records kind import records_contract (operator/connectors/_contract);
    the child put only the runner root on its path, so off a dev venv every records marker could not
    be asked and the release tick halted at ap-staging. FALSIFIER: archive and path the runner root
    alone and the child's path names no _contract or _sdk."""

    class Spy(CommandRunner):
        def __init__(self) -> None:
            self.argvs: list[list[str]] = []

        def run(self, argv, **kwargs):  # type: ignore[no-untyped-def,override]
            self.argvs.append(list(argv))
            return super().run(argv, **kwargs)

    spy = Spy()
    r2 = FakeR2()
    r2.objects["vaults/ap-staging/litigation/litigation-firm.yaml"] = GOOD
    WorkKindValidator(spy, REPO, r2).validates("ap-staging", "litigation", _head())
    child = next(a for a in spy.argvs if "-c" in a)
    path = [Path(p).as_posix().partition("/src/")[2] for p in child[child.index("-c") + 2].split(os.pathsep)]
    archive = next(a for a in spy.argvs if "archive" in a)
    for root in ("operator/runners/tasks", "operator/connectors/_sdk", "operator/connectors/_contract"):
        assert root in archive, root
        assert path.count(root) == 1, root
    assert len(path) == len(set(path)), path
    print("the child's path:", path)
