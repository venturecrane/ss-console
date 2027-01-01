"""Every old name that is also written as text, by the seam it crosses (docs/plans/product-definition/code-names.md).

A name only code holds is changed by ``code_words.py``. A name written as text may be read by something the rename
cannot see: a stored row, a program on another release, a shell script, a rule that matches words. This lists each such
name once per seam, with every line that writes it and every line that reads it, and the verdict ``verdicts.py`` gives.

    python3 scripts/rename/census.py               # what is where, and any seam with no verdict
    python3 scripts/rename/census.py --write       # docs/plans/product-definition/seat-names.tsv
    python3 scripts/rename/census.py --check       # exit 1 when the table is not what the tree says
    python3 scripts/rename/census.py --show NAME   # each line that says NAME

Tests and their saved outputs are counted by file, not listed. Deleted with the rename tool.
"""

from __future__ import annotations

import argparse
import ast
import collections
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import code_words
import verdicts

TABLE = "docs/plans/product-definition/seat-names.tsv"
OLD = {"job", "jobs", "lane", "lanes", "handover", "handovers", "finisher", "finishers", "workrunner", "jobrunner"}
#: Never read: history, pinned pages, the rename itself, and seats that no longer run.
LEFT = ("docs/", ".stitch/", ".design/", "migrations/", "operator/migrations/", "scripts/rename/", "package-lock.json")
#: The word as part of a longer one, or beside its other half: ``work_runner``, ``hand-over``.
PAIRS = {("work", "runner"), ("hand", "over"), ("job", "runner")}
ATOM = re.compile(r"[A-Za-z0-9_]+(?:-+[A-Za-z0-9_]+)*")
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+")
SQL = re.compile(
    r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|FROM|WHERE|ORDER BY|JOIN|VALUES|PRIMARY KEY|NOT NULL)\b"
)
TABLES = re.compile(
    rf"({verdicts.KIND}|casefile)_jobs|medchron_job_(units|work)"
    r"|handover_\w+|outbox_jobs|jobs"
)
ACTION = re.compile(rf"(({verdicts.KIND.upper()})_)?_?(JOB_[A-Z_]*|LANE_HELD)")
#: The seat's Linux account and group, where a command or a mode is spelled.
ACCOUNT = re.compile(
    r"(\b(root|jobs|hermes|workspace-broker):|-[ogU] ?|--re[ug]id[= ]|--[ug]id[= ]|getent \w+ |(user|group)add .*"
    r"|\bid -[ug] |chown (-R )?|%U:%G[^=]*= )[\"']?$"
)
#: Names that are whole phrases, or whose words are not old by themselves.
PHRASES = {
    "seat.product": (
        "setting",
        re.compile(
            r"\bseat\.product\b|^\s+product: (hosted-agent|operator)$|\bseat\.get\(.product.\)|raw\['product'\]"
        ),
    ),
    "hosted-agent": ("setting", re.compile(r"hosted-agent")),
    "by <firm> Operator Agent": (
        "stamp on a filed paper",
        re.compile(r"by \S+ Operator Agent|by A&P Operator|OUR_STAMP|_STAMP = "),
    ),
}
TESTS = re.compile(r"(^|/)(tests|tests_e2e|fixtures|rehearsal|goldens)/|\.test\.ts$|testkit")
COMMENT = {
    "py": "#",
    "sh": "#",
    "yaml": "#",
    "yml": "#",
    "toml": "#",
    "ts": "//",
    "tsx": "//",
    "astro": "//",
    "mjs": "//",
}


class Use(NamedTuple):
    name: str
    seam: str
    way: str  # writes, reads, or names (neither can be told from the line)
    path: str
    line: int


def is_old(atom: str) -> bool:
    parts = [p.lower() for p in PART.findall(atom)]
    return any(p in OLD for p in parts) or any(pair in PAIRS for pair in zip(parts, parts[1:]))


def language(path: str, text: str) -> str:
    suffix = Path(path).suffix.lstrip(".")
    first = text[:80].split("\n")[0]
    if suffix == "py" or (not suffix and "python" in first):
        return "py"
    if suffix in ("sh", "bash") or (not suffix and re.search(r"\b(ba)?sh\b", first)):
        return "sh"
    return suffix or Path(path).name


def seam_of(atom: str, before: str, after: str, whole: str, lang: str, role: str) -> str | None:
    """What the word is where it stands; None for a word of a sentence, which the reading of comments and messages
    settles."""
    if re.search(r"--$", before) or (role == "flag"):
        return "flag"
    if atom.endswith("jobs") and (ACCOUNT.search(before) or (atom == "jobs" and re.match(r":(jobs|\d{3,4})\b", after))):
        return "Linux account"
    if ACTION.fullmatch(atom) and lang != "sh":
        return "record action"
    if atom in OLD | {"workrunner_adapters"} and re.match(r"\.[a-z_]{3,}\b(?!\.(md|yaml))", after) and role != "code":
        if not re.match(r"\.(py|sh|ya?ml|json|txt|md|ts|pid|lock|db|csv|tsv|log)\b", after):
            return "module"
    if role.startswith("env") or (atom.isupper() and lang in ("sh", "yaml", "yml", "toml", "Dockerfile", "template")):
        return "environment or shell variable"
    if lang != "sh" and SQL.search(whole):
        if TABLES.fullmatch(atom) and re.search(r"(FROM|INTO|UPDATE|TABLE|EXISTS|JOIN|ON)\s+\"?$", before, re.I):
            return "table"
        return "sql"
    if re.search(
        r"-m\s+[\w.]*$|\b(tasks|jobs|shared|document_deliverables|eight|workspace_broker|workrunner|workrunner_adapters)\.(\w+\.)*$", before
    ):
        return "module"
    if (
        before.endswith("/")
        or after.startswith("/")
        or re.match(r"\.(py|sh|ya?ml|json|txt|md|ts|pid|lock|db|csv|tsv|log)\b", after)
    ):
        return "path"
    if role in ("key", "get", "store", "member"):
        return "key"
    if role == "whole":
        return "value"
    if role == "code":
        return "code"
    if atom.lower() in OLD or not re.search(r"[_-]", atom):
        return None
    return "word in a message or pattern"


def python_uses(path: str, text: str) -> list[Use]:
    tree = ast.parse(text)
    roles: dict[int, str] = {}
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
        elif isinstance(node, ast.Dict):
            roles.update({id(k): "store" for k in node.keys if k is not None})
        elif isinstance(node, ast.Subscript):
            env = ast.unparse(node.value).endswith("environ")
            stored = isinstance(node.ctx, (ast.Store, ast.Del))
            roles[id(node.slice)] = ("env store" if stored else "env get") if env else ("store" if stored else "get")
        elif isinstance(node, ast.Call):
            said = ast.unparse(node.func)
            for n, arg in enumerate(node.args):
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                    continue
                if said.endswith((".setenv",)) and n == 0:
                    roles[id(arg)] = "env store"
                elif re.search(r"environ|getenv|delenv", said) and n == 0:
                    roles[id(arg)] = "env get"
                elif said.endswith((".get", ".pop", ".setdefault")) and n == 0:
                    roles[id(arg)] = "get"
                elif said.endswith("add_argument") and arg.value.startswith("-"):
                    roles[id(arg)] = "flag"
                elif said in ("setattr", "getattr", "hasattr", "delattr") or said.endswith(
                    (".setattr", ".patch", ".object")
                ):
                    roles[id(arg)] = "code"
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or id(node) in skip:
            continue
        whole = node.value
        for m in ATOM.finditer(whole):
            if not is_old(m[0]):
                continue
            role = roles.get(id(node), "")
            if role in ("store", "get", "env store", "env get", "code") and m[0] != whole and role != "code":
                role = ""
            if not role and m[0] == whole:
                role = "whole"
                if m[0].isupper() and re.match(r"(SMD|JOBS|OPS|FLEET|WORKRUNNER)_", m[0]):
                    role = "env"
            seam = seam_of(m[0], whole[: m.start()], whole[m.end() :], whole, "py", role)
            if seam is None:
                continue
            way = {"store": "writes", "env store": "writes", "get": "reads", "env get": "reads", "flag": "writes"}.get(
                role, "names"
            )
            if seam in ("sql", "table"):
                last = re.findall(
                    r"\b(INSERT|UPDATE|CREATE|ALTER|DROP|DELETE|SELECT|WHERE|FROM|JOIN|SET)\b", whole[: m.start()], re.I
                )
                way = (
                    "writes"
                    if last and last[-1].upper() in ("INSERT", "UPDATE", "CREATE", "ALTER", "DROP", "SET")
                    else "reads"
                )
            line = node.lineno + (whole.count("\n", 0, m.start()) if (node.end_lineno or 0) > node.lineno else 0)
            found.append(Use(m[0], seam, way, path, min(line, node.end_lineno or line)))
    return found


def other_uses(path: str, text: str, lang: str) -> list[Use]:
    found = []
    mark = COMMENT.get(lang, "#")
    script = lang in ("ts", "tsx", "mjs", "js", "astro")
    for number, line in enumerate(text.split("\n"), 1):
        bare = line.strip()
        if bare.startswith((mark, "*", "/*", "<!--")):
            continue
        cut = re.sub(rf"\s{re.escape(mark)}\s.*$", "", line)
        for m in ATOM.finditer(cut):
            if not is_old(m[0]):
                continue
            before, after = cut[: m.start()], cut[m.end() :]
            role, way = "", "names"
            if lang == "sh" or lang in ("Dockerfile", "template"):
                if re.match(r"\+?=", after):
                    role, way = "env" if m[0].isupper() else "code", "writes"
                elif before.endswith(("$", "${", "${#", "${!")):
                    role, way = "env" if m[0].isupper() else "code", "reads"
                elif re.match(r"\s*\(\)", after):
                    role, way = "code", "writes"
            elif (
                lang in ("yaml", "yml", "json", "toml")
                and re.match(r"['\"]?\s*[:=]", after)
                and re.fullmatch(r"[\s\-{\"']*|.*[{,]\s*[\"']?", before)
            ):
                role, way = "key", "writes"
            elif script:
                quoted = before[-1:] in "'\"`" and after[:1] == before[-1:]
                if quoted:
                    role = "whole"
                elif before.endswith((".", "?.")):
                    role, way = "member", "reads"
                elif re.match(r"\??:\s", after):
                    role, way = "key", "writes"
                elif not re.search(r"['\"`][^'\"`]*$", before):
                    role = "code"
            if (
                role != "whole"
                and before[-1:] in "\"' "
                and re.match(r"[\"',\]]|\s*$", after)
                and lang in ("yaml", "yml", "json")
            ):
                role = role or "whole"
            seam = seam_of(m[0], before, after, cut, lang, role)
            if seam is None:
                continue
            if seam in ("sql", "table"):
                way = "writes" if re.search(r"\b(INSERT|UPDATE|CREATE|SET)\b[^()]*$", before, re.I) else "reads"
            found.append(Use(m[0], seam, way, path, number))
    return found


def uses(root: Path) -> list[Use]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    meanings = code_words.other_meanings()
    found: list[Use] = []
    for path in filter(None, listed.split("\0")):
        file = root / path
        if path.startswith(LEFT) or ".decommissioned." in path or path.endswith(".md") or file.is_symlink():
            continue
        if not file.is_file():
            continue
        try:
            text = file.read_text()
        except UnicodeDecodeError:
            continue
        lang = language(path, text)
        said = python_uses(path, text) if lang == "py" else other_uses(path, text, lang)
        for name, (seam, spelled) in PHRASES.items():
            found += [
                Use(name, seam, "names", path, n) for n, line in enumerate(text.split("\n"), 1) if spelled.search(line)
            ]
        other = meanings.get(path)
        found += [use for use in said if not (other and code_words.means_other(use.name.replace("-", "_"), other))]
    return found


def spans(found: list[Use], way: str) -> str:
    at: dict[str, list[int]] = collections.defaultdict(list)
    for use in found:
        if use.way == way and not TESTS.search(use.path):
            at[use.path].append(use.line)
    return " ".join(f"{path}:{','.join(map(str, sorted(set(lines))))}" for path, lines in sorted(at.items()))


def seat(path: str) -> bool:
    """Slice B's own ground: the seat's image and bundle, and what is generated or released with them."""
    return path.startswith("operator/") and not path.startswith(verdicts.WORKSPACE)


def still_says(said: list[Use]) -> str:
    """Who writes the old name today: the seat until slice D or E lets it stop, the workspace, or nobody."""
    writes = [use for use in said if use.way == "writes" and not TESTS.search(use.path)]
    if any(seat(use.path) and not use.path.startswith("operator/runners/jobs/") for use in writes):
        return "the seat"
    if any(use.path.startswith(verdicts.WORKSPACE) and not TESTS.search(use.path) for use in said):
        return "the workspace"
    if any(use.way == "names" and seat(use.path) and not TESTS.search(use.path) for use in said):
        return "the seat holds it: said or heard, by the line"
    return "nobody: only heard"


def table(found: list[Use]) -> tuple[list[str], list[str]]:
    rows: dict[tuple[str, str], list[Use]] = collections.defaultdict(list)
    for use in found:
        rows[use.name, use.seam].append(use)
    lines = [
        "\t".join(
            ("name", "seam", "verdict", "new name", "reason", "still says it", "writes", "reads", "names", "test files")
        )
    ]
    unsettled = []
    for (name, seam), said in sorted(rows.items(), key=lambda row: (row[0][1], row[0][0].lower(), row[0][0])):
        if not any(seat(use.path) and not TESTS.search(use.path) for use in said):
            continue  # another slice's own name, or one only a test says
        verdict, new, reason = verdicts.of(name, seam, sorted({use.path for use in said if not TESTS.search(use.path)}))
        if verdict == "?":
            unsettled.append(f"{name}\t{seam}")
        tests = len({use.path for use in said if TESTS.search(use.path)})
        lines.append(
            "\t".join(
                (
                    name,
                    seam,
                    verdict,
                    new,
                    reason,
                    still_says(said) if verdict == "b" else "",
                    *(spans(said, way) for way in ("writes", "reads", "names")),
                    str(tests),
                )
            )
        )
    return lines, unsettled


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--show", metavar="NAME")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    found = uses(root)
    if args.show:
        for use in found:
            if use.name == args.show:
                said = (root / use.path).read_text().split("\n")[use.line - 1].strip()
                print(f"{use.seam:32} {use.way:7} {use.path}:{use.line}: {said[:150]}")
        return 0
    lines, unsettled = table(found)
    text = "\n".join(lines) + "\n"
    if args.write:
        (root / TABLE).write_text(text)
    count = collections.Counter(tuple(line.split("\t")[1:3]) for line in lines[1:])
    for (seam, verdict), n in sorted(count.items()):
        print(f"{seam:34} {verdict} {n}")
    print(f"{len(lines) - 1} rows, {len(unsettled)} with no verdict")
    if args.check:
        return 1 if unsettled or (root / TABLE).read_text() != text else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
