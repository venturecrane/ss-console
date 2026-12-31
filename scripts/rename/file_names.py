"""The file names that say job or lane take their new words, and everything that names them follows. Runs after
move_package.py and is safe to run again; deleted in piece 5 of docs/plans/product-definition/code-names.md.

    python3 scripts/rename/file_names.py [--root DIR]

The bundle's own files (jobs-runtime.sh, jobs-bundle-*, requirements/jobs.txt) change with the bundle in piece 3, and
lane-proofs.yaml is a stored file. A command the workspace sends the Operator keeps the old name, which the stand-in
at operator/runners/jobs answers to.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

#: Python modules, by the old name. Each is a module's name and nothing else, everywhere it is written ...
MODULES = {
    "job_lanes": "work_kinds",
    "job_lanes_gen": "work_kinds_gen",
    "lane_takers": "work_kind_takers",
    "lane_takers_gen": "work_kind_takers_gen",
    "lane_proof": "work_kind_proof",
    "lane_proof_cli": "work_kind_proof_cli",
    "lane_fingerprint": "work_kind_fingerprint",
    "lane_memory": "work_kind_memory",
    "lane_ledger": "work_kind_ledger",
    "lane_validate": "work_kind_validate",
    "job_lock": "task_lock",
    "job_measures": "task_measures",
    "job_notes": "task_notes",
    "job_reply": "task_reply",
    "job_intake": "task_intake",
    "jobs_client": "tasks_client",
    "review_job": "review_task",
    "demand_lane": "demand_work_kind",
    "drafting_lane": "drafting_work_kind",
    "litigation_lane": "litigation_work_kind",
    "negotiation_lane": "negotiation_work_kind",
    "library_setup_lane": "library_setup_work_kind",
    "drafting_lane_held": "drafting_work_kind_held",
    "workspace_job": "workspace_task",
}
#: ... but these are also a stored key or a method, so they change only where they are plainly the module.
MODULES_ALSO_A_KEY = {
    "lane_proofs": "work_kind_proofs",
    "lane_fingerprints": "work_kind_fingerprints",
    "lane_take": "work_kind_take",
}
#: Files said by path or file name.
FILES = {
    "job-lanes.yaml": "work-kinds.yaml",
    "gen-job-lanes.py": "gen-work-kinds.py",
    "_job-lanes.generated.sh": "_work-kinds.generated.sh",
    "job-lanes.generated": "work-kinds.generated",
    "lane-takers.generated": "work-kind-takers.generated",
    "entrypoint-lanes.sh": "entrypoint-work-kinds.sh",
    "entrypoint-lane-proofs.sh": "entrypoint-work-kind-proofs.sh",
    "lane-proof.sh": "work-kind-proof.sh",
    "stage-lane-proofs-inputs.sh": "stage-work-kind-proofs-inputs.sh",
    "lane-proofs-cases.json": "work-kind-proofs-cases.json",
    "drain-lanes.yaml": "drain-work-kinds.yaml",
    "lane-inputs-accepted.yaml": "work-kind-inputs-accepted.yaml",
    "lane-memory-caps-probe.py": "work-kind-memory-caps-probe.py",
    "lane-map.yaml": "work-kind-map.yaml",
    "drafting-lane-rehearsal.md": "drafting-rehearsal.md",
    "docs/runbooks/operator/lane-proof.md": "docs/runbooks/operator/work-kind-proof.md",
}
#: Released apart from the seat, or history. In the first, only a module of the seat's other packages follows.
APART = (
    "operator/document_deliverables/",
    "operator/eight/",
    "operator/workrunner/",
    "operator/workrunner_adapters/",
    "operator/ops-machine/",
)
LEAVE = (
    "docs/adr/", "docs/handbook/adr-index.md", "docs/archive/", "docs/design/", "docs/plans/", "docs/research/",
    "docs/reviews/", ".stitch/", "migrations/", "operator/customers/", "scripts/rename/", "operator/runners/jobs/",
    "operator/bin/tests/test_old_package_name.py", "node_modules/",
)  # fmt: skip
LIVE = ("docs/adr/single-owner-registry.yaml",)
START, END = r"(?<![A-Za-z0-9_])", r"(?![A-Za-z0-9_])"


def names(table: dict[str, str]) -> str:
    return "|".join(sorted(map(re.escape, table), key=len, reverse=True))


EVERY = {**MODULES, **MODULES_ALSO_A_KEY}
PLAIN = re.compile(rf"{START}({names(MODULES)}){END}")
FILE = re.compile(rf"(?<![A-Za-z0-9_\-])({names(FILES)})(?![A-Za-z0-9_])")
#: The module, plainly: its file, its place in a package, an import, or something read from it.
AS_MODULE = [
    re.compile(rf"{START}({names(MODULES_ALSO_A_KEY)})(?=\.py\b)"),
    re.compile(rf"(?<=config_applier\.)({names(MODULES_ALSO_A_KEY)}){END}"),
    re.compile(rf"(?<=shared\.)({names(MODULES_ALSO_A_KEY)}){END}"),
    re.compile(rf"(?<=workspace_broker\.)({names(MODULES_ALSO_A_KEY)}){END}"),
    re.compile(rf"(?<=lib\.)({names(MODULES_ALSO_A_KEY)}){END}"),
]
#: A kind's module, built from the kind's name.
COMPOSED = [
    (re.compile(r"(?<=[ ,])lane-proofs(?=(?:[ ,]image-manifest|; do))"), "work-kind-proofs"),
    (re.compile(r"(?<=\(\?:\\/\|)_lane(?=\\\.py)"), "_work_kind"),
    (re.compile(r'(?<=\.endswith\(")_lane(?="\))'), "_work_kind"),
    (re.compile(r"(?<=[}*>])_lane(?=\.py\b)"), "_work_kind"),
    (re.compile(r'(?<=tasks\.\{lane\})_lane(?=")'), "_work_kind"),
    (re.compile(r'(?<=removesuffix\(")_lane(?="\))'), "_work_kind"),
]
IMPORT = re.compile(
    r"^[ \t]*(?:from[ \t]+[\w.]+[ \t]+import[ \t]+(?:\([^)]*\)|[^\n(]*)|import[ \t]+[^\n]*)",
    re.M,
)
KEYED = re.compile(rf"{START}({names(MODULES_ALSO_A_KEY)}){END}")
#: What the workspace says of the runner's package, which the stand-in answers.
RUNNER = re.compile(
    rf"\bjobs((?:\.\w+)*)\.({names(EVERY)}){END}|workspace_job (?:take|deliver)(?=\" in log)"
)
SEAT_IMPORT = re.compile(
    r"\b(workspace_broker|shared|adapter|config_applier|bin\.lib|lib)\b"
)


def follow(text: str) -> str:
    def new(m: re.Match[str]) -> str:
        return EVERY[m[1]]

    held: list[str] = []

    def hold(m: re.Match[str]) -> str:
        held.append(m[0])
        return f"\0{len(held) - 1}\0"

    text = RUNNER.sub(hold, text)
    text = FILE.sub(lambda m: FILES[m[1]], text)
    text = PLAIN.sub(new, text)
    for was, now in COMPOSED:
        text = was.sub(now, text)
    bound = False
    for m in list(IMPORT.finditer(text))[::-1]:
        done = KEYED.sub(new, m[0])
        bound = bound or bool(
            re.search(rf"{START}({'|'.join(MODULES_ALSO_A_KEY.values())}){END}", done)
        )
        text = text[: m.start()] + done + text[m.end() :]
    for pattern in AS_MODULE:
        text = pattern.sub(new, text)
    if bound:  # the file imports the module, so a bare name read from is that module
        text = re.sub(
            rf"(?<![A-Za-z0-9_.\"'])({names(MODULES_ALSO_A_KEY)})(?=\.[a-zA-Z_]|, \"|\)$)",
            new,
            text,
            flags=re.M,
        )
    return re.sub(r"\0(\d+)\0", lambda m: held[int(m[1])], text)


def follow_apart(text: str) -> str:
    """The workspace's own code: lines that import from the seat's packages, and files said by name."""
    text = FILE.sub(lambda m: FILES[m[1]], text)
    bound = set()
    for m in list(IMPORT.finditer(text))[::-1]:
        if SEAT_IMPORT.search(m[0]) and not re.search(r"\bjobs\b", m[0]):
            for old, new in EVERY.items():
                done = re.sub(rf"{START}{old}{END}", new, m[0])
                if done != m[0]:
                    if re.search(rf"import\b.*{START}{old}{END}(?! as)", m[0], re.S):
                        bound.add(old)
                    text = text.replace(m[0], done)
                    break
    for old in bound:
        text = re.sub(rf"(?<![A-Za-z0-9_.\"']){old}(?=[.,)])", EVERY[old], text)
    return text


def moved(name: str) -> str:
    folder, _, leaf = name.rpartition("/")
    if name in FILES:
        return FILES[name]
    stem, dot, ending = leaf.partition(".")
    test = "test_" if stem.startswith("test_") else ""
    if ending == "py" and stem in EVERY and not test:
        return f"{folder}/{EVERY[stem]}.py"
    new = FILES.get(leaf) or FILE.sub(lambda m: FILES[m[1]], leaf)
    return f"{folder}/{new}" if folder else new


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    root = parser.parse_args().root.resolve()
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"], capture_output=True, text=True, check=True
    ).stdout  # fmt: skip
    changed = went = 0
    for name in filter(None, listed.split("\0")):
        path = root / name
        if (
            (name.startswith(LEAVE) and name not in LIVE)
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        apart = name.startswith(APART)
        to = name if apart else moved(name)
        if to != name:
            if (root / to).exists():
                raise SystemExit(f"{to} is already there")
            path.rename(root / to)
            path, went = root / to, went + 1
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        done = follow_apart(text) if apart else follow(text)
        if done != text:
            path.write_text(done, encoding="utf-8")
            changed += 1
    print(f"{went} files moved, {changed} files changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
