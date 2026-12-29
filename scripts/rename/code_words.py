"""Rename the Operator's code words: job to task, lane to kind of work (docs/plans/product-definition/code-names.md).

A name changes only when code alone holds it. A name also written as text anywhere (a key, a column, a flag, a
patched path, SQL, a setting, a shell script), or used by a folder left for another piece, is reported and kept:
a stored row or a program on another version may still say it. Deleted in piece 5.

    python3 scripts/rename/code_words.py            # what would change, and why the rest is kept
    python3 scripts/rename/code_words.py --apply
"""

from __future__ import annotations

import argparse
import ast
import builtins
import collections
import io
import keyword
import re
import subprocess
import sys
import tokenize
from pathlib import Path

WORDS = {"job": "task", "jobs": "tasks", "lane": "work_kind", "lanes": "work_kinds"}
#: Folders another piece renames, or that another session is rewriting. A name one of them uses is kept.
LATER = (
    "operator/eight/",
    "operator/workrunner/",
    "operator/workrunner_adapters/",
    "operator/ops-machine/",
    "operator/runners/jobs/jobs/negotiation/",
    "operator/packs/law_ca/negotiation/",
)
LATER_TESTS = re.compile(r"operator/runners/jobs/tests/test_negotiation_")
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+|_+")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HIT = re.compile(r"job|lane", re.I)
#: A command's flag: `--force-mid-job` is the attribute `force_mid_job` in code.
FLAG = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+")
GENERATED = re.compile(r"^# .*GENERATED", re.M)


def renamed(name: str) -> str:
    """The name with each whole word changed, in the case it was written in."""
    out = []
    for part in PART.findall(name):
        new = WORDS.get(part.lower())
        if new is None:
            out.append(part)
        elif part.isupper():
            out.append(new.upper())
        elif part[0].isupper():
            out.append("".join(w.capitalize() for w in new.split("_")))
        else:
            out.append(new)
    return "".join(out)


def frozen(root: Path) -> frozenset[str]:
    """The goldens' own files, pinned whole by hash: they run on the old code and the new."""
    sys.path.insert(0, str(root / "operator"))
    from bin.goldens import golden_manifest as pinned

    return frozenset(
        [f"operator/{pinned.READER}/{name}" for name in pinned.READER_FROZEN]
        + [f"operator/{pinned.DECISIONS}/{name}" for name in pinned.FROZEN]
    )


def later(path: str) -> bool:
    return path.startswith(LATER) or bool(LATER_TESTS.match(path))


def written(text: str) -> set[str]:
    """Every name some text spells, a flag's included."""
    words = set(WORD.findall(text)) | {
        flag.replace("-", "_") for flag in FLAG.findall(text)
    }
    return {word for word in words if HIT.search(word)}


def tokens(text: str) -> list[tokenize.TokenInfo]:
    return list(tokenize.generate_tokens(io.StringIO(text).readline))


def docstring_lines(text: str) -> set[int]:
    """Lines a docstring starts on: prose, which holds no name a program looks up."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            )
            and node.body
        ):
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(first.lineno)
    return found


def references(text: str) -> set[tuple[int, int]]:
    """Where a string is the name of something in code: setattr(x, "name"), patch("a.b.name"), __all__."""
    found = set()

    def add(node: ast.expr) -> None:
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"[\w.]+", node.value)
        ):
            found.add((node.lineno, node.col_offset))

    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            called = (
                node.func.attr
                if isinstance(node.func, ast.Attribute)
                else getattr(node.func, "id", "")
            )
            if (
                called in ("setattr", "delattr", "getattr", "hasattr", "object")
                and len(node.args) > 1
            ):
                add(node.args[1])
            if (
                called in ("setattr", "delattr", "patch")
                and node.args
                and "." in str(getattr(node.args[0], "value", ""))
            ):
                add(node.args[0])
        elif isinstance(node, ast.Assign) and any(
            getattr(t, "id", "") == "__all__" for t in node.targets
        ):
            for item in getattr(node.value, "elts", ()):
                add(item)
    return found


def outside_and_defined(text: str, modules: set[str]) -> tuple[set[str], set[str]]:
    """Names this file takes from software we do not own, and names it defines itself."""
    outside: set[str] = set()
    defined: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.ImportFrom)
            and not node.level
            and (node.module or "").split(".")[0] not in modules
        ):
            outside.update(alias.name for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(
            node.ctx, ast.Store
        ):
            defined.add(node.id if isinstance(node, ast.Name) else node.attr)
        elif isinstance(node, ast.alias) and node.asname:
            defined.add(node.asname)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
    return outside, defined


def survey(
    root: Path,
) -> tuple[dict[str, str], dict[str, collections.Counter], dict[str, set[str]]]:
    """Every file's text, how often each uses a name, and why a name must be kept."""
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True
    ).stdout
    paths = [
        p
        for p in listed.split("\0")
        if p and not p.startswith(("docs/", "scripts/rename/"))
    ]
    texts: dict[str, str] = {}
    uses: dict[str, collections.Counter] = {}
    kept: dict[str, set[str]] = collections.defaultdict(set)
    held = frozen(root)
    everywhere: set[str] = set(dir(builtins)) | set(keyword.kwlist)
    ours: set[str] = set()
    modules = {
        part
        for p in paths
        if p.endswith(".py")
        for part in Path(p).with_suffix("").parts
    }
    for path in paths:
        file = root / path
        if file.is_symlink() or not file.is_file():
            continue
        try:
            text = file.read_text()
        except UnicodeDecodeError:
            continue
        python = path.endswith(".py")
        if not python:
            if not path.endswith(".md"):
                for word in written(text):
                    kept[word].add("written outside Python")
            continue
        prose = docstring_lines(text)
        outside, defined = outside_and_defined(text, modules)
        ours |= defined
        for name in outside:
            kept[name].add("taken from software we do not own")
        refers = references(text)
        names: collections.Counter = collections.Counter()
        for token in tokens(text):
            if token.type == tokenize.NAME:
                everywhere.add(token.string)
                if HIT.search(token.string):
                    names[token.string] += 1
            elif token.type in (
                tokenize.STRING,
                getattr(tokenize, "FSTRING_MIDDLE", -1),
            ):
                if token.type == tokenize.STRING and (
                    token.start[0] in prose or token.start in refers
                ):
                    continue
                for word in written(token.string):
                    kept[word].add("written as text")
        if GENERATED.search(text[:600]):
            for name in names:
                kept[name].add("generated: its source changes it")
        if path in held:
            for name in names:
                kept[name].add("used by a file the goldens freeze")
        for name in names:
            if later(path) or not path.startswith("operator/"):
                kept[name].add("used by a later piece")
        texts[path], uses[path] = text, names
    for name in {n for counts in uses.values() for n in counts}:
        if name not in ours:
            kept[name].add("not defined here")
        if name in modules:
            kept[name].add("a file or folder name")
        new = renamed(name)
        if new == name:
            kept[name].add("not one of the words")
        elif new in everywhere:
            kept[name].add("the new name is already used")
    return texts, uses, kept


def rewrite(text: str, names: dict[str, str]) -> str:
    # Only a newline ends a line for the tokenizer; splitlines() also breaks on characters inside a string.
    lines = text.split("\n")
    refers = references(text)
    for token in reversed(tokens(text)):
        if token.type == tokenize.NAME and token.string in names:
            said = names[token.string]
        elif token.type == tokenize.STRING and token.start in refers:
            said = WORD.sub(lambda word: names.get(word[0], word[0]), token.string)
        else:
            continue
        row, start = token.start[0] - 1, token.start[1]
        lines[row] = lines[row][:start] + said + lines[row][token.end[1] :]
    changed = "\n".join(lines)
    ast.parse(changed)
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--kept", action="store_true", help="list each kept name and why"
    )
    args = parser.parse_args()
    root = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    texts, uses, kept = survey(root)
    total: collections.Counter = collections.Counter()
    for counts in uses.values():
        total.update(counts)
    change = {name: renamed(name) for name in total if name not in kept}
    clash = {new for new, n in collections.Counter(change.values()).items() if n > 1}
    change = {old: new for old, new in change.items() if new not in clash}
    wanted = {
        path: rewrite(text, change)
        for path, text in texts.items()
        if any(name in text for name in change)
    }
    files = [path for path, text in wanted.items() if text != texts[path]]
    print(
        f"{len(change)} names change, {sum(total[n] for n in change)} uses, {len(files)} files"
    )
    why = collections.Counter(reason for name in total for reason in kept.get(name, ()))
    for reason, count in why.most_common():
        print(f"  kept, {reason}: {count}")
    if args.kept:
        for name in sorted(total, key=lambda n: -total[n]):
            if name in kept:
                print(f"{total[name]:6} {name}: {', '.join(sorted(kept[name]))}")
    if args.apply:
        for path in files:
            (root / path).write_text(wanted[path])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
