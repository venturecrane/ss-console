"""The names that are written as text and change at every end at once (the table's ``a`` rows, seat-names.tsv).

Each is one name used for one thing, so it is replaced as a word wherever it stands: what the image and the bundle
say to each other (together, at bundle layout 4), the files they carry, the self-test's check names, the broker's
verbs no other program sends, and the seat's Linux account. A bare "job" or "lane" is not here: it is also a stored
key, so those were changed by hand. Run after code_words.py; safe to run again; deleted with the rename tools.

    python3 scripts/rename/settled_text.py [--root DIR]            # what would change
    python3 scripts/rename/settled_text.py [--root DIR] --apply

A line that names an older spelling on purpose says "old name", and is left.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

import verdicts

KINDS = [kind for kind in verdicts.KINDS if kind not in ("note", "records")]
#: What one release says to itself in the environment.
ENVIRONMENT = """
JOBS_DAEMON_JOB_ID JOBS_DATA_DIR JOBS_DEMAND_INPUTS JOBS_DRAFTING_INPUTS JOBS_DRAFTING_RULE_PINS JOBS_DRY_OUT JOBS_LIMITS
JOBS_LIMITS_FILE JOBS_LITIGATION_INPUTS JOBS_LITIGATION_STATE_DIR JOBS_MODEL_CLIENT JOBS_NEGOTIATION_STATE_DIR
JOBS_PRICING_JSON JOBS_PROOF_RUN JOBS_RUN_DIR JOBS_RUNTIME_OPT JOBS_SEAT JOBS_SEAT_PROBE JOBS_SPEC_DIR JOBS_TEST
JOBS_TEXTCACHE_DIR JOBS_GOLDENS_OUT JOBS_WRITE_KIT_GOLDENS JOBS_WRITE_FILING_FROZEN JOBS_WRITE_HOST_GOLDENS
JOBS_WRITE_LANE_GOLDENS JOBS_WRITE_LEDGER_GOLDENS JOBS_WRITE_WIRE JOBS_CROSS_VERSION_OLD
JOBS_CROSS_VERSION_AS_RELEASED JOBS_CROSS_VERSION_LANES JOBS_VOLUME_EPOCH
SMD_AUTHORED_LANES SMD_JOB_STOP_GRACE_SECONDS SMD_JOBS_GATE_URL SMD_JOBS_HELD_WIPE_HOURS SMD_JOBS_LOG_LEVEL
SMD_JOBS_LOOP_PID SMD_JOBS_POLL_SECONDS SMD_JOBS_RUN_DIR SMD_JOBS_VOLUME_ROOT SMD_JOBS_WIPE_HOURS
SMD_LANE_FINGERPRINTS SMD_LANE_INPUTS_STATE_DIR SMD_LANE_PROOFS_DIR FLEET_FORCE_MID_JOB
""".split()
#: The self-test's checks, and the words of its messages.
CHECKS = [
    *(f"{kind}-lane-{word}" for kind in KINDS for word in ("idle", "ticking")),
    *(f"{kind}-jobs-dir-root-owned-child-traversable" for kind in KINDS),
    *"""
jobs-bundle-built-for-image jobs-bundle-state-matches-mounts jobs-daemon-idle jobs-daemon-ticking
jobs-firm-inputs-current jobs-gid-owns-jobs-dir jobs-memory-cap-present jobs-queue-root-owned jobs-token-shared
jobs-uid-cannot-write-config jobs-uid-exists jobs-uid-reads-controls-cannot-write jobs-volume-move-counts-equal
jobs-volume-old-tree-holds-no-files jobs-volume-run-dirs-bound jobs-volume-tree-present
lane-memory-caps-leave-gateway-reserve lane-skill-enabled
""".split(),
]
#: The broker's verbs and the agent's tools: the seat says the new name, and the broker still answers the old one
#: (workspace_broker/verbs.py OLDER) until the workspace's programs change (slice D).
VERBS = [
    *(
        f"{kind}_job_{word}"
        for kind in (*KINDS, "records", "note", "casefile", "unknown")
        for word in ("submit", "status")
    ),
    "drafting_job_add_to_request",
    "job_note_send",
    *(f"{kind}_job_record" for kind in KINDS if kind not in ("drafting", "medchron")),
    *(f"{kind}_job_resume" for kind in KINDS if kind != "medchron"),
    *"""
demand_job_rerun drafting_job_rerun litigation_job_close litigation_job_queued negotiation_job_queued medchron_job_list help_job_signals
handover_sweep job_measures_record drafting_job_record medchron_job_record medchron_job_resume
""".split(),
]
WORDS = """
accept-lane-inputs force-mid-job mid-job jobs-dir no-job open-job paused-job jobs-daemon jobs-bundle lane-validate
jobs-bundle-commit-probe jobs-bundle-paths jobs-runtime lane-fingerprints handover-readback
ended_job_hours page_store_cold_jobs skill_to_lanes include_recent_jobs recent_jobs jobs_run queued_job_id
underway_job_id job_intake_handing job_ledger JobReplies job_wake lane_gate lane_skill job_class
_candidates_for_lane_takers DEFAULT_JOBS_RUNTIME handover_record
""".split()
WORDS += [name for kind in KINDS for name in (f"{kind}-lane", f"{kind.capitalize()}Lane")]
OWN_WORDS = {  # not the word map's
    "JOBS_WRITE_LANE_GOLDENS": "TASKS_WRITE_ENDING_GOLDENS",
    "JOBS_CROSS_VERSION_LANES": "TASKS_CROSS_VERSION_KINDS",
    "SMD_AUTHORED_LANES": "SMD_AUTHORED_" + "KINDS",
    "hermes-smd-lanes": "hermes-smd-tasks",
    "WORKRUNNER": "DOCUMENT_DELIVERABLES",
    "WORKRUNNER_BY": "DOCUMENT_DELIVERABLES_BY",
    "WORKRUNNER_EVENT": "DOCUMENT_DELIVERABLES_EVENT",
    "WORKRUNNER_PREFIX": "DOCUMENT_DELIVERABLES_PREFIX",
    "FINISHER_PARTIAL": "HAND_FINISH_PARTIAL",
    "lane-proofs-publish": "kind-proofs-publish",
    "lane_proofs_publish": "kind_proofs_publish",
    "lane_proofs_key": "kind_proofs_key",
}
SAID = {**{old: verdicts.renamed(old) for old in (*ENVIRONMENT, *CHECKS, *VERBS, *WORDS)}, **OWN_WORDS}
WORD = re.compile(
    rf"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_]-)({'|'.join(sorted(map(re.escape, SAID), key=len, reverse=True))})"
    r"(?![A-Za-z0-9_])(?!-[A-Za-z0-9_])"
)
#: Names with another owner elsewhere, so they change only in these places.
SEAT = ("operator/runners/tasks/", "operator/workspace_broker/", "operator/hermes-smd-overlay/", "operator/bin/")
SCOPED = {
    "LANE": SEAT,
    "LANES": SEAT,
    "JOBS": SEAT,
    "no_job": ("operator/hermes-smd-overlay/",),
    "no_job_created": ("operator/bin/",),
    "jobs_dir": (*SEAT, "operator/contracts/work-kinds.yaml"),
    "job-id": (
        "operator/runners/tasks/tasks/litigation/finalload.py",
        "operator/runners/tasks/tests/test_litigation_finalload.py",
    ),
    "job_dir": ("operator/runners/tasks/", "operator/workspace_broker/"),
    "lane_key": (
        "operator/runners/tasks/",
        "operator/bin/lib/work",
        "operator/contracts/",
        "operator/hermes-smd-overlay/",
    ),
    "LANE_KINDS": ("operator/runners/tasks/", "operator/hermes-smd-overlay/"),
}
SCOPED_SAID = {
    "job_dir": "task_dir", "lane_key": "work_kind_key", "LANE_KINDS": "TASK_KINDS",
    "LANE": "WORK_KIND", "LANES": "WORK_KINDS", "JOBS": "TASKS", "no_job": "no_task", "no_job_created": "no_task_created",
    "jobs_dir": "tasks_dir", "job-id": "task-id",
}  # fmt: skip
#: Where a LANE is the send fence's (whoever may be written to), or a word said loudly.
FENCE = re.compile(
    r"/(send_anchor|participant_fence|thread_recent|mailbox_keeper_mail|mailbox_keeper_verbs|uploader)\.py$"
    r"|/hermes-smd-calendar/|/test_(rehearsal_fence|champion_role|transport_render_parity)\.py$"
)
#: The verbs on a request handed to the workspace, where one is said as a verb: modules and stored codes look alike.
HANDED = re.compile(r"""(?<=["'`])handover(?=_(?:answered|correct|deliver|end|mail|matter|row|stage|stop_open)["'`])""")
#: Where a verb is still said as the workspace's own programs say it, until slice D: the tests that run those programs
#: against a stand-in seat, and what the seat tells them it supports.
SAYS_OLD = (
    "operator/runners/tasks/tests/test_workspace_cross_version.py",
    "operator/workspace_broker/handover_settle.py",
    "operator/workspace_broker/tests/test_handover_settle.py",
    "operator/hermes-smd-overlay/tests/test_request_same_thread.py",
    "operator/hermes-smd-overlay/tests/test_request_to_finish.py",
)
#: A verb made from the kind's name.
MADE = re.compile(r"(?<=[}>*])_job_(record|resume|rerun|close|queued|submit|status)(?![A-Za-z0-9_])")
#: The Linux account the tasks run as (its numbers stay), where a command, an owner or a constant names it.
ACCOUNT = re.compile(
    r"(root:|\bjobs:|--re[ug]id=| -[gu] |\s-o |nologin |groupadd -g 995 |-G smokeball-token |\bthe (?=jobs uid)"
    r"|EXEMPT_USER = \"|CHILD_UID_NAME = \"|self\._own\(stage, \"|\"_user\", lambda: \"|lambda g: \{\"|getgid\(\)\), ')"
    r"jobs\b(?!\.)"
)
#: Whole folders and files that take a new name.
MOVED = {
    "operator/hermes-smd-overlay/plugins/hermes-smd-lanes": "operator/hermes-smd-overlay/plugins/hermes-smd-tasks",
    "operator/templates/jobs-runtime.sh": "operator/templates/tasks-runtime.sh",
    "operator/templates/jobs-bundle-commit-probe.py": "operator/templates/tasks-bundle-commit-probe.py",
    "operator/templates/jobs-bundle-paths.txt": "operator/templates/tasks-bundle-paths.txt",
    "operator/workspace_broker/handover_record.py": "operator/workspace_broker/handed_record.py",
    "scripts/lib/lane-proofs-publish.sh": "scripts/lib/kind-proofs-publish.sh",
}
#: The workspace's own programs (slice D) follow only what the seat's code they run reads.
LATER = ("operator/document_deliverables/", "operator/eight/", "operator/workrunner/", "operator/workrunner_adapters/", "operator/ops-machine/")
#: What a seat once said, kept as it was said, and the files that speak to two releases.
RECORDED = (
    "docs/", "migrations/", "scripts/rename/", "scripts/sprawl/", ".claude/", ".stitch/", ".design/",
    "operator/customers/", "operator/packs/", "operator/runners/jobs/", "operator/assessment-eval/",
    "operator/bin/tests/fixtures/boot-harness/", "operator/bin/tests/fixtures/ss2367-held-reply.json",
    "operator/bin/goldens/allowed-seat-config-callers.json", "scripts/kinds.ts",
    "operator/runners/tasks/tests/goldens/wire.allowed-changes.json",
    "operator/bin/goldens/allowed-instrument-changes.json",
    "operator/runners/tasks/tests/goldens/host_matrix/allowed-changes.json",
    "operator/runners/tasks/tests/goldens/reader/allowed-changes.json",
    "operator/runners/tasks/tests/goldens/filing/cells.json",
    "operator/hermes-smd-overlay/tests/decisions/goldens/allowed-changes.json",
    "operator/workspace_broker/tests/goldens/ledgers/allowed-changes.json",
    "operator/bin/tests/test_old_package_name.py",
    "operator/contracts/seat-config-callers.json", "tests/kinds.test.ts", "tests/operator-request-card.test.ts",
    "src/lib/operator/request-card.ts", "tests/fixtures/touch-map/", "tests/fixtures/eos-ready/",
    "operator/runners/tasks/tests/workspace_cross_version_seat.py",
)  # fmt: skip


def follow(text: str, name: str) -> str:
    only = {*ENVIRONMENT} if name.startswith(LATER) else None
    scoped = [old for old, places in SCOPED.items() if name.startswith(places) and not FENCE.search(name)]
    own = re.compile(rf"\b({'|'.join(scoped)})\b") if scoped else None

    def line(ln: str) -> str:
        if "old name" in ln:
            return ln
        ln = WORD.sub(lambda m: m[1] if only is not None and m[1] not in only else SAID[m[1]], ln)
        if only is None:
            if name not in SAYS_OLD:
                ln = HANDED.sub("handed", ln)
            ln = ACCOUNT.sub(lambda m: m[1].replace("jobs", "tasks") + "tasks", MADE.sub(r"_task_\1", ln))
        return own.sub(lambda m: SCOPED_SAID[m[1]], ln) if own else ln

    return "".join(map(line, text.splitlines(keepends=True)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.apply:
        for old, new in MOVED.items():
            if (root / old).exists() and not (root / new).exists():
                (root / old).rename(root / new)
                print(f"{old} -> {new}")
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    changed = 0
    for name in sorted(set(filter(None, listed.split("\0")))):
        path = root / name
        if name.startswith(RECORDED) or path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        done = follow(text, name)
        if done == text:
            continue
        changed += 1
        if args.apply:
            path.write_text(done, encoding="utf-8")
        else:
            print(name)
    print(f"{len(SAID)} names, {changed} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
