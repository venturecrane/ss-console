"""The constants the kinds-of-work generator makes, in Python, shell and TypeScript, and the seat's own shell names.

Each is one word used for one thing, spelled the same everywhere, so it is replaced as a word wherever it stands: the
generator, its outputs' readers, and the tests that read a script. Run gen-work-kinds.py after it. Safe to run again;
deleted with the rename tool.

    python3 scripts/rename/constants.py            # what would change
    python3 scripts/rename/constants.py --apply
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import code_words

#: As the generator names them. In shell each is also ``SMD_<name>``, ``SMD_<name>_KEYS`` and ``smd_<name>``.
GENERATED = {
    "JOB_LANES": "WORK_KINDS",
    "LANE_SKILL": "KIND_SKILL",
    "LANE_JOB_KIND": "KIND_TASK_KIND",
    "QUEUED_LANES": "QUEUED_KINDS",
    "LANE_QUEUE_DIR": "KIND_QUEUE_DIR",
    "LANE_JOBS_DIR": "KIND_TASKS_DIR",
    "LANE_CHILD_PID": "KIND_CHILD_PID",
    "WAKE_WORD_JOB_KIND": "WAKE_WORD_TASK_KIND",
    "LANE_WAITS_FOR": "KIND_WAITS_FOR",
    "LANE_REVISE_MAX_UNITS": "KIND_REVISE_MAX_UNITS",
    "SILENT_STOP_JOB_KINDS": "SILENT_STOP_TASK_KINDS",
    "REPLY_TO_ASKER_ONLY_LANES": "REPLY_TO_ASKER_ONLY_KINDS",
    "SCHEDULED_JOB_KINDS": "SCHEDULED_TASK_KINDS",
    "REQUEST_CARD_LANES": "REQUEST_CARD_KINDS",
    "LANE_EMAIL_LABEL": "KIND_EMAIL_LABEL",
    "AUDIT_PREFIX_LANE": "AUDIT_PREFIX_KIND",
    "FIRM_INPUT_LANES": "FIRM_INPUT_KINDS",
    "FIRM_INPUT_FILE_LANES": "FIRM_INPUT_FILE_KINDS",
    "FIRM_INPUT_DIR_LANES": "FIRM_INPUT_DIR_KINDS",
    "LANE_FIRM_MODULE": "KIND_FIRM_MODULE",
    "BROKER_FIRM_COPY_LANES": "BROKER_FIRM_COPY_KINDS",
}
#: Functions and variables of the seat's shell scripts and of the scripts that check a seat.
SHELL = {
    "_adopt_lane_inputs": "_adopt_kind_inputs",
    "_fetch_lane_inputs": "_fetch_kind_inputs",
    "_lane_inputs_begin": "_kind_inputs_begin",
    "_lane_inputs_label": "_kind_inputs_label",
    "_lane_inputs_legacy": "_kind_inputs_legacy",
    "_lane_version_path": "_kind_version_path",
    "_own_lane_inputs": "_own_kind_inputs",
    "_prune_lane_versions": "_prune_kind_versions",
    "_ps_lane": "_ps_kind",
    "_record_lane_inputs_state": "_record_kind_inputs_state",
    "_swap_lane_link": "_swap_kind_link",
    "_validate_lane_inputs": "_validate_kind_inputs",
    "_smd_bundle_jobs": "_smd_bundle_tasks",
    "_smd_bundle_mount_jobs": "_smd_bundle_mount_tasks",
    "_smd_jobs_run_dirs": "_smd_tasks_run_dirs",
    "any_lane_runs": "any_kind_runs",
    "assert_lane_not_on_main": "assert_kind_not_on_main",
    "lane_authored": "kind_authored",
    "lane_idle_cmd": "kind_idle_cmd",
    "lane_inputs_absent": "kind_inputs_absent",
    "lane_on": "kind_on",
    "lane_runs": "kind_runs",
    "lane_skill_enabled": "kind_skill_enabled",
    "read_running_lanes": "read_running_kinds",
    "running_lanes": "running_kinds",
    "_ALL_LANES": "_ALL_KINDS",
    "_LANE_LABEL": "_KIND_LABEL",
    "KEY_LANES": "KEY_KINDS",
    "LANE_IDLE_STALE_RC": "KIND_IDLE_STALE_RC",
    "RUNNING_LANES": "RUNNING_KINDS",
    # Said in a comment or a script of a file and a constant the code tools renamed.
    "lane_python": "tasks_python",
    "lane_take": "work_kind_take",
    "LANE_HELD_AUDIT_TYPE": "WORK_KIND_HELD_AUDIT_TYPE",
}


def every() -> dict[str, str]:
    said = {**GENERATED, **SHELL}
    for old, new in GENERATED.items():
        said |= {
            f"SMD_{old}": f"SMD_{new}",
            f"SMD_{old}_KEYS": f"SMD_{new}_KEYS",
            f"smd_{old.lower()}": f"smd_{new.lower()}",
        }
    return said


def main() -> int:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout
    root = Path(top.strip())
    said = every()
    word = re.compile(rf"(?<![A-Za-z0-9_])({'|'.join(sorted(said, key=len, reverse=True))})(?![A-Za-z0-9_])")
    both = (  # these say the older name on purpose
        "operator/bin/goldens/allowed-seat-config-callers.json",
        "operator/runners/tasks/tests/workspace_cross_version_seat.py",
    )
    left = ("docs/", "migrations/", "scripts/rename/", *both)
    held = code_words.frozen(root)
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    changed = 0
    for path in filter(None, listed.split("\0")):
        file = root / path
        if path.startswith(left) or file.is_symlink() or not file.is_file():
            continue
        try:
            text = file.read_text()
        except UnicodeDecodeError:
            continue
        now = word.sub(lambda m: said[m[1]], text)
        if now == text:
            continue
        if path in held:
            print(f"a golden freezes {path}: {sorted(set(word.findall(text)))}")
            return 1
        changed += 1
        if "--apply" in sys.argv:
            file.write_text(now)
        else:
            print(path, len(word.findall(text)))
    print(f"{len(said)} names, {changed} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
