"""Move the package ``jobs`` to ``tasks`` (operator/runners/jobs to operator/runners/tasks), and leave a stand-in at
the old place for the callers released on their own: the firm's workspace and our tools. Run once; deleted in piece 5
of docs/plans/product-definition/code-names.md.

    python3 scripts/rename/move_package.py [--root DIR]
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD, NEW = "operator/runners/jobs", "operator/runners/tasks"
#: Released apart from the seat: they say the old names until their own piece, and the stand-in answers.
APART = (
    "operator/document_deliverables/",
    "operator/eight/",
    "operator/workrunner/",
    "operator/workrunner_adapters/",
    "operator/ops-machine/",
)
#: History, dated records, and each client's settings, which are published by themselves.
LEAVE = (
    "docs/adr/", "docs/handbook/adr-index.md", "docs/archive/", "docs/design/", "docs/plans/", "docs/research/", "docs/reviews/", ".stitch/",
    "migrations/", "operator/customers/", "scripts/rename/", "operator/bin/tests/test_old_package_name.py", "operator/bin/tests/test_decommission_volume_stores.py", "operator/bin/tests/test_work_health_owed.py", "operator/runners/tasks/tests/test_negotiation_cross_version.py", OLD + "/", "node_modules/",
)  # fmt: skip
#: Read by a test, though it sits with the history.
LIVE = ("docs/adr/single-owner-registry.yaml",)
#: The package's name as a bare word, in its own code and tests: a logger, a command, a folder.
BARE = re.compile(
    r"""(getLogger\(|prog=|startswith\(|glob\(|parents\[1\] / |JOBS / |RUNNER / |\(root / |"pkg" / |"site-packages" / |"_yaml", |keep=\()"jobs(?=["\.])"""
)
#: What the workspace itself sends, in the tests that check it, and what our own tool sends an Operator of any release:
#: the last pieces turn these round.
SENT = (
    '"-m", "jobs", "litigate"]\n',
    '"jobs.litigation.workspace_job textcache',
    "-m jobs.negotiation.plan_by_workspace``",
    '"-m", "jobs.negotiation.plan_by_workspace"]',
    '"${SMD_LAYOUT_JOBS_PYTHON}" -m jobs.stop',
    'b"jobs.daemon"',
)
SENT_IN = (
    "test_litigation_dry_sitting.py",
    "test_litigation_workspace_route.py",
    "test_negotiation_workspace.py",
    "bin/lane-proof.sh",
    "bin/work-kind-proof.sh",
    "tasks/hand_delivery.py",
    "tests/test_drafting_deliver_by_smd.py",
)
#: Where a person is told what to type on an Operator, which may still run an older release: the old name works on every
#: release, so these keep it until the last piece.
TYPED_IN = (
    "docs/runbooks/",
    "docs/handbook/",
    ".claude/rules/removal-layers.md",
    "operator/bin/lib/decommission_inventory.py",
    "operator/bin/lib/work_health",
)
TYPED = re.compile(r"(?:-m |record it with |\bwith )jobs\.[a-z][\w.]*")
INSIDE = "jobs|tests|tools|import-roots|pyproject"


def rules(submodules: set[str]) -> list[tuple[re.Pattern[str], str]]:
    sub = "|".join(sorted(submodules, key=len, reverse=True))
    return [
        (re.compile(rf"(?<![\w.\-/`'\"]/)(?<![\w.\-/])jobs\.({sub})\b"), r"tasks.\1"),
        (re.compile(rf"(\\0)jobs\.({sub})\b"), r"\1tasks.\2"),
        (re.compile(r"(?<![\w.\-/])jobs\.(?=__\w+__)"), "tasks."),
        (
            re.compile(r"(?<![\w.\-/])jobs\.(?=<lane>|\{self\.name\}|\$1\.firm)"),
            "tasks.",
        ),  # a kind's module, composed
        (re.compile(r'(?<=_TASKS_RUNNER / )"jobs"'), '"tasks"'),
        (re.compile(r"\bjobs/(?=\{HOME\}/)"), "tasks/"),
        (
            re.compile(r"(?<!from cron )\b(from|import) jobs\b(?!\.)"),
            r"\1 tasks",
        ),  # cron.jobs is Hermes's
        (re.compile(r"(-m\"?,? \"?)jobs\b(?![./\-])"), r"\1tasks"),
        (re.compile(rf"(?<![\w.\-/])jobs/({sub})(?=[/.])"), r"tasks/\1"),
    ]


def paths(text: str, apart: bool, again: bool) -> str:
    # A command the workspace runs in its own checkout, which pulls on its own time: the stand-in answers either way.
    text = text.replace("$r/runners/jobs", "$r/runners/\0")
    return _paths(text, apart, again).replace("$r/runners/\0", "$r/runners/jobs")


def _paths(text: str, apart: bool, again: bool) -> str:
    text = re.sub(r"runners/jobs/jobs\b", "runners/tasks/tasks", text)
    text = re.sub(r'"runners" / "jobs" / "jobs"', '"runners" / "tasks" / "tasks"', text)
    text = re.sub(
        r"runners/jobs(?=/(?:tests|tools|import-roots)\b)", "runners/tasks", text
    )
    text = text.replace("text_rules/jobs.", "text_rules/tasks.")
    text = re.sub(
        r'"runners" / "jobs" / "(tests|tools)"', r'"runners" / "tasks" / "\1"', text
    )
    if apart:
        return text
    text = re.sub(rf"runners/jobs(?=/(?:{INSIDE})\b)", "runners/tasks", text)
    if again:  # the stand-in is named where it is wanted, so a second run leaves the bare path alone
        return text
    text = re.sub(r"runners/jobs(?!/\.venv)\b", "runners/tasks", text)
    return re.sub(r'"runners" / "jobs"', '"runners" / "tasks"', text)


def move(root: Path, old: Path, new: Path) -> None:
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", OLD], capture_output=True, text=True, check=True
    ).stdout  # fmt: skip
    for name in filter(None, listed.split("\0")):
        to = root / name.replace(OLD + "/jobs/", NEW + "/tasks/").replace(
            OLD, NEW
        ).replace("/text_rules/jobs.", "/text_rules/tasks.")
        to.parent.mkdir(parents=True, exist_ok=True)
        (root / name).rename(to)
    shutil.rmtree(old / "jobs", ignore_errors=True)
    shutil.copytree(
        HERE.parents[1] / OLD,
        old,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".venv", "__pycache__"),
    )

    project = new / "pyproject.toml"
    said = project.read_text(encoding="utf-8")
    for was, now in (
        ('name = "jobs"', 'name = "tasks"'),
        ('jobs = "jobs.__main__:main"', 'tasks = "tasks.__main__:main"'),
        ('packages = ["jobs"]', 'packages = ["tasks"]'),
    ):
        assert said.count(was) == 1, was
        said = said.replace(was, now)
    project.write_text(said, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE.parents[1])
    root = parser.parse_args().root.resolve()
    old, new = root / OLD, root / NEW
    moved = new.exists()
    submodules = {
        p.stem
        for p in (new / "tasks" if moved else old / "jobs").iterdir()
        if p.suffix == ".py" or (p / "__init__.py").exists()
    }
    submodules -= {"__init__"}
    if not moved:
        move(root, old, new)
    everything = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, text=True, check=True
    ).stdout  # fmt: skip
    changed = 0
    ruled = rules(submodules)
    for name in filter(None, everything.split("\0")):
        path = root / name
        if (
            (name.startswith(LEAVE) and name not in LIVE)
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "jobs" not in text:
            continue
        apart = name.startswith(APART)
        kept = SENT if name.endswith(SENT_IN) else ()
        for i, said in enumerate(kept):
            text = text.replace(said, f"\1{i}\1")
        typed = TYPED.findall(text) if name.startswith(TYPED_IN) else []
        if typed:
            text = TYPED.sub("\2", text)
        done = paths(text, apart, moved)
        if not apart:
            for pattern, to in ruled:
                done = pattern.sub(to, done)
        if name.startswith((NEW + "/", "operator/bin/goldens/")):
            done = BARE.sub(r'\1"tasks', done)
            done = re.sub(
                r"(?:\b|(?<=\\n))jobs(?= validate-config\b)", "tasks", done
            )  # the command says its own name in its help
        for i, said in enumerate(kept):
            text, done = (t.replace(f"\1{i}\1", said) for t in (text, done))
        if typed:
            text, done = (re.sub("\2", lambda _, said=iter(typed): next(said), t) for t in (text, done))
        if done != text:
            path.write_text(done, encoding="utf-8")
            changed += 1
    print(f"{NEW}: {'already there' if moved else 'moved'}; {changed} files changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
