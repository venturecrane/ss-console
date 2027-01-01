"""Move the Document Deliverables System into one folder (docs/plans/product-definition/code-names.md, slice D):

    operator/eight                 -> operator/document_deliverables
    operator/workrunner            -> operator/document_deliverables/runs
    operator/workrunner_adapters   -> operator/document_deliverables/support
    operator/ops-machine/finisher  -> .../pickup (its program), .../support (its two briefs), ops-machine/tests
    docs/plans/job-runner          -> docs/plans/document-deliverables

It moves every tracked file still at an old place, then rewrites every import, `python -m`, path and dotted name that
says one. Run it again after main is merged in: what is already moved is left, what main brought to an old place is
moved, and what main wrote with an old name is rewritten. Deleted in slice F.

    python3 scripts/rename/move_document_deliverables.py            # what would change
    python3 scripts/rename/move_document_deliverables.py --apply    # then `git add -A` and `ruff format`
    python3 scripts/rename/move_document_deliverables.py --check    # exit 1 when something is left for a person, a line each
    ... --apply --instructions   # CLAUDE.md, operator/CLAUDE.md and .claude/rules too (a person's to run)

--check says: an old name left; a path that leads nowhere; a climb out of its folder that is new since the move and that
no folder after it proves right (main wrote it for the old depth: count it again); a new file beside the image's own in
ops-machine/finisher, which no rule here has a place for; a file with conflict marks in it.

What stays, and why: ``KEPT_PATHS`` and ``SPARED`` below.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NEW = "operator/document_deliverables"
EIGHT, RUNS, SUPPORT = "operator/eight/", "operator/workrunner/", "operator/workrunner_adapters/"
FINISHER = "operator/ops-machine/finisher/"
#: Old place, new place, in the order they are tried.
MOVES = (
    (FINISHER + "candidates.py", f"{NEW}/pickup/candidates.py"),
    (FINISHER + "prepare-summary-brief.md", f"{NEW}/support/prepare-summary-brief.md"),
    (FINISHER + "stock-brief.md", f"{NEW}/support/stock-brief.md"),
    (FINISHER + "tests/", "operator/ops-machine/tests/"),
    (SUPPORT, f"{NEW}/support/"),
    (RUNS, f"{NEW}/runs/"),
    (EIGHT, f"{NEW}/"),
    ("docs/plans/job-runner/", "docs/plans/document-deliverables/"),
)
#: Never moved: the stand-ins at the old names, and what the workspace's image copies by its path (the Dockerfile).
KEPT_PATHS = (
    EIGHT + "__init__.py",
    EIGHT + "README.md",
    RUNS + "__init__.py",
    SUPPORT + "__init__.py",
    FINISHER + "offline",
    FINISHER + "settings.json",
    FINISHER + "sudoers",
)
#: Texts left as they are: history and dated records, clients' settings, the rename tools, and what holds an old name
#: on purpose (the stand-ins, and the tests and rules that say both).
SPARED = (
    ".stitch/", "docs/adr/", "docs/archive/", "docs/design/", "docs/research/", "docs/reviews/", "docs/plans/",
    "docs/handbook/adr-index.md", "docs/doctrine/", "docs/runbooks/operator/incidents/", "migrations/", "operator/customers/",
    "scripts/rename/", *KEPT_PATHS, f"{NEW}/settings.json", f"{NEW}/tests/plumbing/test_old_names.py", f"{NEW}/support/old_names.py",
    "tests/ops-workspace-automode.test.ts", "operator/bin/tests/test_rename_move.py",
    ".github/operator-artifact-paths.txt", ".github/operator-substrate-paths.txt", ".github/operator-bundle-paths.txt",
    "operator/bin/lib/workspace_python.py", "operator/bin/tests/test_workspace_python.py",
    "operator/ops-machine/run", "tests/ops-run.test.ts", "tests/ops-image-checkout.test.ts", "scripts/lib/touch-map.mjs",
    "operator/.gitignore", "operator/pyproject.toml", f"{NEW}/tests/plumbing/test_tool.py",
    "operator/ops-machine/tests/test_workrunner_venv_copies_faults.py", "operator/bin/tests/test_work_health_workspace_eight.py",
    "operator/ops-machine/tests/test_ops_monitor.py", "operator/runners/tasks/tests/test_workspace_cross_version.py",
)  # fmt: skip
#: In a spared place, and live all the same.
LIVE = ("docs/plans/document-deliverables/map.md",)
#: Instructions agents run under: rewritten only when asked.
INSTRUCTIONS = ("CLAUDE.md", "operator/CLAUDE.md", ".claude/")

#: What may stand after ``eight.`` or ``eight/`` for it to be the package: the word is a number too, and a setting.
E = "plumbing|tests|pages|tool|record|agents|asks|attach|changes|coordinator|finish|reply|save|strip|supervisor"
R = "core|api|agent|ports|reference|standins|tests"
B = r"(?<![\w.$~])"  # the start of a dotted name
P = r"(?<![\w.~])(?<!monitor/)(?<!ops/)(?<!HOME/)(?<!\}/)(?<!\w/)"  # the start of a path from the operator folder
RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(old), new)
    for old, new in (
        (r"docs/plans/job-runner\b", "docs/plans/document-deliverables"),
        (r'"plans" / "job-runner"', '"plans" / "document-deliverables"'),
        # the Coordinator's pickup, and the briefs
        (r"ops-machine/finisher/candidates\.py", "document_deliverables/pickup/candidates.py"),
        (r'"ops-machine" / "finisher" / "candidates\.py"', '"document_deliverables" / "pickup" / "candidates.py"'),
        (r'\bmachine / "finisher" / "candidates\.py"', 'OPERATOR / "document_deliverables" / "pickup" / "candidates.py"'),
        (r'(?<!"monitor") / "eight"', ' / "document_deliverables"'),
        (r"(?:ops-machine/)?finisher/(prepare-summary|stock)-brief\.md", r"document_deliverables/support/\1-brief.md"),
        (r"ops-machine/finisher/tests\b", "ops-machine/tests"),
        # paths written whole
        (r"operator/workrunner_adapters\b", f"{NEW}/support"),
        (rf"operator/workrunner(?=/(?:{R})\b|/\*\*|/`|/\)|/$)", f"{NEW}/runs"),
        (r"operator/workrunner(?![\w./-])", f"{NEW}/runs"),
        (rf"operator/eight(?=/(?:{E})\b|/README|/settings|/\*\*|/`|/\)|/$|`)", NEW),
        (r'(\bREPO|\brepo|root) / "operator" / "workrunner_adapters"', r'\1 / "operator" / "document_deliverables" / "support"'),
        (r'/ "workrunner_adapters"', '/ "document_deliverables" / "support"'),
        (rf'/ "workrunner"(?= / "(?:{R})")', '/ "document_deliverables" / "runs"'),
        # imports, `-m`, and dotted names
        (r"\bfrom workrunner_adapters\b", "from document_deliverables.support"),
        (r"\bfrom workrunner(?=\.| import\b)", "from document_deliverables.runs"),
        (rf"\bfrom eight(?=\.(?:{E})\b| import\b)", "from document_deliverables"),
        (r"\bimport workrunner_adapters\b", "import document_deliverables.support"),
        (r"\bimport workrunner(?=\.)", "import document_deliverables.runs"),
        (rf"\bimport eight(?=\.(?:{E})\b)", "import document_deliverables"),
        (rf"{B}workrunner_adapters\.", "document_deliverables.support."),
        (rf"{B}workrunner\.(?={R})\b", "document_deliverables.runs."),
        (rf"{B}eight\.(?=(?:{E})\b)", "document_deliverables."),
        # paths from the operator folder
        (rf"{P}workrunner_adapters(?=/)", "document_deliverables/support"),
        (rf"{P}workrunner(?=/(?:{R})\b)", "document_deliverables/runs"),
        (rf"{P}eight(?=/(?:(?:{E})\b|README|settings\.json))", "document_deliverables"),
        (r"""(?<!["'\w./~])workrunner_adapters(?!["'\w])""", "document_deliverables.support"),
        # the programs' python, and the task package beside it
        (r"runners/jobs/\.venv", "runners/tasks/.venv"),
        (r'"runners" / "jobs" / "\.venv', '"runners" / "tasks" / ".venv'),
        (r"(\{at\}:\{at / 'runners' / )'jobs'", r"\1'tasks'"),
        (r"(\$PWD:\$PWD|=\.:)/?runners/jobs\b", lambda m: m.group(0).replace("jobs", "tasks")),
    )
)
#: An old name in any spelling the rules know: what --check looks for once they have run.
LEFT = re.compile(
    rf"\bworkrunner_adapters\b|{B}workrunner\.(?:{R})\b|{B}eight\.(?:{E})\b|\b(?:from|import) (?:eight|workrunner)(?=\.| import\b|$)"
    rf"|operator/(?:eight|workrunner)\b(?!\.)|{P}(?:eight/(?:{E})\b|workrunner/(?:{R})\b)|ops-machine/finisher/(?:tests|candidates|\w+-brief)"
    r"|docs/plans/job-runner|runners/jobs/\.venv"
)
#: `parents[n]` or a chain of `.parent` on a file's own path, or on a path a moved module gave.
UP = re.compile(r"(?P<of>Path\((?:str\()?(?P<file>[\w.]*__file__)\)?\)(?:\.resolve\(\))?)(?P<up>\.parents\[(?P<n>\d+)\]|(?:\.parent)+)")


#: Climbs through a variable of the file's own, by the file they are in: old text, new text. Each must be there.
OWN_CLIMBS = {
    SUPPORT + "stock_reader_bounds.py": (
        ('_HERE.parent / "ops-machine" / "finisher" / "stock-brief.md"', '_HERE / "stock-brief.md"'),
        ('_HERE.parent / "packs"', '_HERE.parents[1] / "packs"'),
    ),
    SUPPORT + "stock_reader.py": (('.parents[1] / "ops-machine" / "finisher" / "stock-brief.md"', '.parent / "stock-brief.md"'),),
    SUPPORT + "prepare_reads.py": (
        ('.parents[1] / "ops-machine" / "finisher" / "prepare-summary-brief.md"', '.parent / "prepare-summary-brief.md"'),
    ),
    SUPPORT + "tests/test_handed.py": (("OPERATOR = HERE.parent\n", "OPERATOR = HERE.parents[1]\n"),),
    RUNS + "tests/test_c_names_nothing.py": (("OPERATOR = PKG.parent\n", "OPERATOR = PKG.parents[1]\n"),),
}  # fmt: skip
#: The tests of the image's own scripts, whose folder held the pickup too.
HERE = "Path(__file__).resolve()"
PICKUP_CLIMBS = (
    (f'{HERE}.parents[1] / "offline"', f'{HERE}.parents[\0] / "finisher" / "offline"'),
    ("FINISHER.parent /", f"{HERE}.parents[\0] /"),
    (f"{HERE}.parents[1]", f'{HERE}.parents[\1] / "document_deliverables" / "pickup"'),
    (f"{HERE}.parents[2]", f"{HERE}.parents[\0]"),
    (f"{HERE}.parents[3]", f"{HERE}.parents[\1]"),
    (f"{HERE}.parents[4]", f"{HERE}.parents[3]"),
    ("\0", "1"),
    ("\1", "2"),
    ("OPS_FINISHER", "\2"),
    ("FINISHER", "PICKUP"),
    ("\2", "OPS_FINISHER"),
)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def tracked() -> list[str]:
    return list(dict.fromkeys(p for p in git("ls-files", "-z").split("\0") if p))  # one in conflict is listed three times


def place(path: str) -> str:
    """Where a tracked file belongs: the path itself when it does not move."""
    if path in KEPT_PATHS:
        return path
    for old, new in MOVES:
        if path == old or (old.endswith("/") and path.startswith(old)):
            return new + path[len(old) :]
    return path


def depth_change(path: str) -> tuple[int, int]:
    """For a file that moves: how many folders are between it and what moved with it, and how much deeper that is now."""
    for old, new in MOVES:
        if path.startswith(old) and old.endswith("/"):
            inside = path[len(old) :].count("/")
            return inside, new.count("/") - old.count("/")
    return 0, 0


def climb(text: str, path: str) -> str:
    """Each climb out of the moved folder, made as long as the new depth asks. One that stays inside is left.
    ``other.__file__`` is taken to be in the same package, which the paths --check resolves confirm."""
    for old, new in OWN_CLIMBS.get(path, ()):
        assert old in text, (path, old)
        text = text.replace(old, new)
    if path.startswith(FINISHER + "tests/"):
        for old, new in PICKUP_CLIMBS:
            text = text.replace(old, new)
        return text
    inside, deeper = depth_change(path)
    if not deeper:
        return text

    def one(m: re.Match[str]) -> str:
        n = int(m["n"]) if m["n"] else m["up"].count(".parent") - 1
        floor = inside if m["file"] == "__file__" else 0
        return m.group(0) if n <= floor else f"{m['of']}.parents[{n + deeper}]"

    return UP.sub(one, text)


def rewritten(text: str) -> str:
    for old, new in RULES:
        text = old.sub(new, text)
    return text


def enforcers(path: str, text: str) -> str:
    """An ADR is history, but the files its frontmatter says enforce it are looked up: each follows its file."""
    if not path.startswith("docs/adr/") or not text.startswith("---\n"):
        return text
    head, end, rest = text[4:].partition("\n---\n")
    return "---\n" + re.sub(r"(?m)^(  - )(\S+)$", lambda m: m[1] + place(m[2]), head) + end + rest


def spared(path: str, instructions: bool) -> bool:
    if path.startswith(INSTRUCTIONS):
        return not instructions
    return path.startswith(SPARED) and path not in LIVE


def read(path: str) -> str | None:
    at = ROOT / path
    if at.is_symlink() or not at.is_file():
        return None
    try:
        return at.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def says_both(text: str) -> list[str]:
    """Each quoted text whose new form the file already says: rewriting it leaves a test of both names reading one name
    twice, as the test of what the agents may reach did on 2026-12-30. Such a file is a person's to read."""
    quoted = set(re.findall(r'"[^"\n]+"', text))
    return sorted(q for q in quoted if (new := rewritten(q)) != q and new in quoted)


def run(apply: bool, instructions: bool) -> tuple[list[tuple[str, str]], list[str]]:
    moved, changed = [(p, place(p)) for p in tracked() if place(p) != p], []
    for old, new in moved:
        if not apply:
            continue
        (ROOT / new).parent.mkdir(parents=True, exist_ok=True)
        text = read(old)
        git("mv", old, new)
        if text is not None and old.endswith(".py"):
            (ROOT / new).write_text(climb(text, old), encoding="utf-8")
    for path in tracked():
        # the plans' own name is said in history too: a link there must still lead somewhere
        if path.startswith(("scripts/rename/", "operator/customers/", *KEPT_PATHS)) or path in INSTRUCTIONS[:2]:
            if spared(path, instructions):
                continue
        if (text := read(path)) is None:
            continue
        made = RULES[0][0].sub(RULES[0][1], text) if spared(path, instructions) and not path.startswith(".claude/") else text
        if not spared(path, instructions):
            if both := says_both(text):
                print(f"NOT rewritten, it says both names; read it: {path}: {', '.join(both[:3])}")
                continue
            made = rewritten(text)
        made = enforcers(path, made)
        if made != text:
            changed.append(path)
            if apply:
                (ROOT / path).write_text(made, encoding="utf-8")
    return moved, changed


def move_commit() -> str | None:
    """The commit that moved the folders: what a climb is new since. None while the move is not committed."""
    if not git("rev-list", "-n1", "--all"):
        return None
    made = git("log", "--diff-filter=A", "--format=%H", "HEAD", "--", f"{NEW}/__init__.py").split()
    return made[-1] if made else None


def lines_at(commit: str | None, path: str) -> set[str]:
    """The file's lines as that commit left it; none when it had no such file."""
    shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:{path}"], capture_output=True, text=True, check=False)
    return {x.strip() for x in shown.stdout.splitlines()} if commit and shown.returncode == 0 else set()


def moved_with(path: str) -> Path:
    """The folder that moved as one and holds this file: a climb inside it is as long as it was."""
    return ROOT / max((new for _old, new in MOVES if new.endswith("/") and path.startswith(new)), key=len, default=path)


def climbs(path: str, text: str, since: str | None) -> list[str]:
    """What is wrong with the paths a file builds from where it is itself (`parents[2] / "bin"`, or by way of a name it
    gave one: `HERE = ...`, then `HERE.parent / "bin"`): the next folder is not there, so the climb is one short or one
    long; or none is said, so that nothing here can tell, and the line is not in the file as the move left it."""
    named: dict[str, Path] = {}

    def at(node: ast.expr) -> Path | None:
        if isinstance(node, ast.Name):
            return named.get(node.id)
        if isinstance(node, ast.Call):
            if ast.unparse(node) in ("Path(__file__)", "Path(str(__file__))"):
                return ROOT / path
            resolves = isinstance(node.func, ast.Attribute) and node.func.attr == "resolve"
            return at(node.func.value) if resolves and isinstance(node.func, ast.Attribute) else None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return got.parent if (got := at(node.value)) else None
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
            up = node.slice.value if isinstance(node.slice, ast.Constant) else None
            return got.parents[up] if isinstance(up, int) and (got := at(node.value.value)) else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and (got := at(node.left)):
            said = node.right.value if isinstance(node.right, ast.Constant) else None
            return got / said if isinstance(said, str) else None
        return None

    tree = ast.parse(text)
    for line in tree.body:
        if isinstance(line, ast.Assign) and len(line.targets) == 1 and isinstance(line.targets[0], ast.Name):
            if got := at(line.value):
                named[line.targets[0].id] = got
        elif isinstance(line, ast.Assign) and isinstance(line.targets[0], ast.Tuple) and isinstance(line.value, ast.Tuple):
            pairs = zip(line.targets[0].elts, line.value.elts, strict=False)
            named |= {n.id: got for n, v in pairs if isinstance(n, ast.Name) and (got := at(v))}
    out, told = [], set[str]()  # told: each climb a next folder was said for, and each name of one
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and (to := at(node)):
            told.add(ast.unparse(node.left))
            top = to
            while not top.parent.exists():
                top = top.parent
            if at(node.left) == top.parent and top.name != ".venv" and not top.exists() and "/" not in str(top.relative_to(top.parent)):
                out.append(f"{path}:{node.lineno}: {ast.unparse(node)} is not there")
    told |= {ast.unparse(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) in told}
    unsaid: dict[int, str] = {}  # by line, the whole climb: `x.parent` is part of `x.parent.parent`
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Attribute, ast.Subscript)):
            continue
        said, to = ast.unparse(node), at(node)
        beside = UP.fullmatch(said)  # another file's own place, `other.__file__`, which cannot be followed from here
        out_of = beside and beside["file"] != "__file__" and int(beside["n"] or beside["up"].count(".parent") - 1) > 0
        leaves = out_of or (to and not to.is_relative_to(moved_with(path)))
        if leaves and not any(t.startswith(said) for t in told) and len(said) > len(unsaid.get(node.lineno, "")):
            unsaid[node.lineno] = said
    lines, old = text.splitlines(), lines_at(since, path) if unsaid else set()
    return out + [
        f"{path}:{n}: {said} climbs out of its folder and is new since the move: count it again"
        for n, said in unsaid.items()
        if lines[n - 1].strip() not in old
    ]


def problems() -> list[str]:
    found = [f"{p}: still at its old place" for p in tracked() if place(p) != p]
    beside = [p for p in tracked() if p.startswith(FINISHER) and place(p) == p and p not in KEPT_PATHS]
    found += [f"{p}: new beside the image's own files, and nothing here says where it goes" for p in beside]
    since = move_commit()
    for path in tracked():
        if (text := read(path)) is None:
            continue
        if marks := [n for n, line in enumerate(text.splitlines(), 1) if line.startswith(("<<<<<<< ", ">>>>>>> "))]:
            found.append(f"{path}:{marks[0]}: conflict marks remain")
            continue
        if path.endswith(".py") and path.startswith((NEW + "/", "operator/ops-machine/tests/")):
            try:
                found += climbs(path, text, since)
            except SyntaxError as exc:
                found.append(f"{path}:{exc.lineno}: not read as Python: {exc.msg}")
        if not spared(path, False):
            found += [f"{path}:{i}: {m[0]}" for i, line in enumerate(text.splitlines(), 1) if (m := LEFT.search(line))]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--instructions", action="store_true")
    args = parser.parse_args()
    if args.check:
        found = problems()
        print("\n".join(found) or "no old name is left, and every path leads somewhere")
        return 1 if found else 0
    moved, changed = run(args.apply, args.instructions)
    print(f"{len(moved)} files {'moved' if args.apply else 'to move'}, {len(changed)} rewritten")
    if not args.apply:
        print("\n".join(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
