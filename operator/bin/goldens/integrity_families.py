"""Every golden set the integrity job (``golden-integrity.py``) regenerates from
the merge-base tree, and the instrument it lays over that tree.

A golden set not listed here is a golden a PR can rewrite unchecked, so
``bin/tests/test_golden_integrity_families.py`` fails when an
``allowed-changes`` file exists that no family names.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The PR's instrument, laid over the base tree: the golden test dirs (their
#: kits, testkits, conftest and inputs), the shared golden modules and the
#: seat-config caller capture.
OVERLAY = (
    "runners/tasks/tests",
    "workspace_broker/tests",
    "bin/lib/golden_diff.py",
    "bin/lib/golden_broker.py",
    "bin/lib/seat_callers",
    "bin/capture-seat-config-callers.py",
    # The decision corpus's recorder, census, cases and replay (wave 4): the
    # measure is this PR's, the decisions measured are the base's.
    "hermes-smd-overlay/tests/decisions",
)
#: Where a dropped case, a newly not-applicable cell or a changed normaliser
#: (``golden_manifest.py``) is named, as ``<cases>`` / ``<normaliser>`` entries.
INSTRUMENT_ALLOWED = "bin/goldens/allowed-instrument-changes.json"


@dataclass(frozen=True)
class Family:
    name: str
    #: The committed goldens, under ``operator/``.
    root: str
    #: Which files under ``root`` are this set's goldens.
    pattern: str
    #: Its allowed list, under ``operator/``.
    allowed: str
    #: ``out``: the harness writes to ``$TASKS_GOLDENS_OUT/<out>``; ``inplace``:
    #: it rewrites the files under ``root`` (cleared first).
    regen: str
    out: str = ""
    #: File names that are fixtures the harness reads, never regenerated (held
    #: to the base's copy by the "nothing pinned is lost" check only).
    inputs: tuple[str, ...] = ()
    #: File names an in-place set keeps before regenerating: they hold the
    #: stored inputs the harness replays, and it rewrites their answers.
    keep: tuple[str, ...] = ()
    #: The runner test files that write an in-place set, run in this order (the
    #: model facts read the paid-call goldens, so they run after them).
    tests: tuple[str, ...] = ()
    #: The set's own tests, under ``operator/``. A set the merge-base does not
    #: have is introduced by the PR: nothing is regenerated against the base, and
    #: these must pass on the PR's tree instead.
    checks: tuple[str, ...] = ()
    #: Which interpreter runs ``checks``: ``runner`` (the tasks venv, the runner's
    #: pytest config), ``broker`` (the tasks venv, the operator's config),
    #: ``capture`` (the caller capture's venv) or ``overlay`` (the seat runtime's
    #: own venv, run from ``hermes-smd-overlay/``).
    check_with: str = "runner"
    #: Which interpreter writes an in-place set: ``runner`` (the tasks venv, the
    #: runner's pytest config) or ``overlay`` (Python 3.14 with the overlay's
    #: dependencies and dev extras, as the ``overlay`` CI job installs them;
    #: ``tests`` are then under ``hermes-smd-overlay/`` and run from there with
    #: ``SMD_DECISIONS_WRITE=1`` and ``-k corpus_writes``).
    writes_with: str = "runner"
    #: The key of the set's maps of rows named by function, whose moves are
    #: compared as pairs (``golden_moves``); empty when it has none.
    rows: str = ""


_RT = "runners/tasks/tests"
_RG = f"{_RT}/goldens"
FAMILIES: tuple[Family, ...] = (
    Family(
        "host_matrix",
        f"{_RG}/host_matrix",
        "*",
        f"{_RG}/host_matrix/allowed-changes.json",
        "out",
        "host_matrix",
        checks=(f"{_RT}/test_host_matrix_goldens.py",),
    ),
    Family(
        "wire", _RG, "wire.json", f"{_RG}/wire.allowed-changes.json", "out", checks=(f"{_RT}/test_wire_snapshot.py",)
    ),
    Family(
        "ledgers",
        "workspace_broker/tests/goldens/ledgers",
        "*/*",
        "workspace_broker/tests/goldens/ledgers/allowed-changes.json",
        "out",
        "ledgers",
        inputs=("aged.json",),
        checks=("workspace_broker/tests/test_ledger_goldens.py",),
        check_with="broker",
    ),
    Family(
        "lane_endings",
        f"{_RG}/lane_endings",
        "*",
        f"{_RG}/lane_endings/allowed-changes.json",
        "inplace",
        tests=("test_work_kind_goldens.py",),
        checks=(f"{_RT}/test_work_kind_goldens.py",),
    ),
    Family(
        "paid_calls",
        f"{_RG}/paid_calls",
        "*",
        f"{_RG}/paid_calls/allowed-changes.json",
        "inplace",
        tests=("test_paid_call_goldens.py", "test_model_fact_goldens.py"),
        checks=(f"{_RT}/test_paid_call_goldens.py", f"{_RT}/test_model_fact_goldens.py"),
    ),
    Family(
        "firm_config",
        f"{_RG}/firm_config",
        "*/*",
        f"{_RG}/firm_config/allowed-changes.json",
        "inplace",
        tests=("test_firm_config_goldens.py",),
        checks=(f"{_RT}/test_firm_config_goldens.py",),
    ),
    Family(
        "text_rules",
        f"{_RG}/text_rules",
        "*",
        f"{_RG}/text_rules/allowed-changes.json",
        "inplace",
        keep=("tasks.*.json",),
        tests=("test_text_rule_goldens.py",),
        checks=(f"{_RT}/test_text_rule_goldens.py",),
    ),
    Family(
        "filing",
        f"{_RG}/filing",
        "**/*",
        f"{_RG}/filing/allowed-changes.json",
        "inplace",
        # The matrix and the frozen send records are what the harness reads.
        inputs=(
            "cells.json",
            "frozen-dated-confirmed.json",
            "frozen-dated-pending.json",
            "frozen-dated-pre-flag.json",
            "frozen-dated-proven.json",
            "frozen-dated-sent.json",
            "frozen-standing-confirmed.json",
            "frozen-standing-pending.json",
            "frozen-standing-sent.json",
            "frozen-update-proven.json",
            "frozen-update-retired.json",
            "frozen-versions-sent.json",
            "frozen-new-dated-confirmed.json",
            "frozen-new-dated-pending.json",
            "frozen-new-dated-proven.json",
            "frozen-new-dated-raised-sent.json",
            "frozen-new-dated-sent.json",
            "frozen-new-standing-confirmed.json",
            "frozen-new-standing-pending.json",
            "frozen-new-standing-sent.json",
            "frozen-new-update-proven.json",
            "frozen-new-update-raised-proven.json",
            "frozen-new-update-retired.json",
            "frozen-new-versions-sent.json",
        ),
        tests=("test_filing_goldens.py",),
        checks=(f"{_RT}/test_filing_goldens.py",),
    ),
    Family(
        "reader",
        f"{_RG}/reader",
        "**/*",
        f"{_RG}/reader/allowed-changes.json",
        "inplace",
        # How every kind of work reads a firm's file (each kind's reader over the
        # fixtures, with the pages sent to paid reading and the store left),
        # each download site through each scenario, the connector's reader, and
        # every join of a file's name and extension (wave 5).
        tests=("test_reader_goldens.py",),
        checks=(f"{_RT}/test_reader_goldens.py", f"{_RT}/test_reader_census.py"),
    ),
    Family(
        "task_puts",
        f"{_RG}/task_puts",
        "*",
        f"{_RG}/task_puts/allowed-changes.json",
        "inplace",
        tests=("test_litigation_reassign.py",),
        checks=(f"{_RT}/test_litigation_reassign.py",),
    ),
    Family(
        "decisions",
        "hermes-smd-overlay/tests/decisions/goldens",
        "**/*",
        "hermes-smd-overlay/tests/decisions/goldens/allowed-changes.json",
        "inplace",
        # What the reply relay (_relay_draft) and the trust wall
        # (_evaluate_tool_call) decide, call by call: the synthetic guard,
        # condition, pair and raise cases, and every existing overlay test that
        # reaches either function, replayed under the recorder.
        tests=("tests/decisions/test_decision_corpus.py",),
        checks=("hermes-smd-overlay/tests/decisions/test_decision_corpus.py",),
        check_with="overlay",
        writes_with="overlay",
    ),
    Family(
        "seat_callers",
        "contracts",
        "seat-config-callers.json",
        "bin/goldens/allowed-seat-config-callers.json",
        "out",
        "contracts",
        checks=("bin/tests/test_seat_config_callers.py",),
        check_with="capture",
        rows="rows",
    ),
)

__all__ = ["FAMILIES", "INSTRUMENT_ALLOWED", "OVERLAY", "Family"]
