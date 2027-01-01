"""Rename the Operator's code words: job to task, lane to kind of work (docs/plans/product-definition/code-names.md).

A name changes only when code alone holds it. A name also written as text anywhere (a key, a column, a flag, a
patched path, SQL, a setting, a shell script), or that a folder left for another piece may reach, is reported and
kept: a stored row or a program on another version may still say it. A word of a sentence is not such text: messages
and comments are read and changed by hand. ``own_names.py`` then takes the names this one keeps (slice F1), and finds a
program that asks a store for something by the name it had before. Deleted in slice F2.

    python3 scripts/rename/code_words.py            # what would change, and why the rest is kept
    python3 scripts/rename/code_words.py --apply
    python3 scripts/rename/code_words.py --check    # exit 1 when a name is left to change, or used and defined nowhere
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

WORDS = {
    "job": "task",
    "jobs": "tasks",
    "lane": "work_kind",
    "lanes": "work_kinds",
    "handover": "handed",
    "handovers": "handed",
}
#: Names whose words alone would say it twice.
SETTLED = {
    "LANE_KINDS": "TASK_KINDS",
    "_LANE_KINDS": "_TASK_KINDS",
    "lane_kinds": "task_kinds",
    "lane_mod": "kind_mod",
    # Kept: a limit on what one task spends. The merge check of the Captain's own calls (captain-approval-proof.mjs)
    # reads a limit by its name, so a new one reads as this one removed. It changes with a clean-up he has approved.
    "JOB_CAP_MICROS": "JOB_CAP_MICROS",
}
#: Names a test patches or a shell script also happens to use for a variable of its own. Read one by one: a string
#: that is one of these is the code's name, and changes with it.
SYMBOLS = {
    "_lane",
    "_lanes",
    "_medchron_job_status",
    "_medchron_job_submit",
    "CREATE_JOBS_SQL",
    "DEFAULT_LANE_RUN_DIR",
    "LANE_ENVS",
    "LANE_HEARTBEATS",
    "lane_mod",
    "medchron_lane",
    "real_lane_gate",
}
#: Made from the source, or a measure of it: nothing looks a name up in one.
MADE = ("operator/contracts/seat-config-callers.json", "scripts/sprawl/", "docs/")
#: Folders another piece renames, or that another session is rewriting. A name one of them uses is kept.
LATER = (
    "operator/document_deliverables/",
    "operator/eight/",
    "operator/workrunner/",
    "operator/workrunner_adapters/",
    "operator/ops-machine/",
    "operator/packs/general/",
)
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+|_+")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HIT = re.compile(r"job|lane|handover", re.I)
#: A command's flag: `--force-mid-job` is the attribute `force_mid_job` in code.
FLAG = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+")
GENERATED = re.compile(r"^# .*GENERATED", re.M)


BUILT_IN = set(dir(builtins)) | set(keyword.kwlist)


def renamed(name: str) -> str:
    """The name with each whole word changed, in the case it was written in."""
    if name in SETTLED:
        return SETTLED[name]
    if name.startswith("test_"):  # a sentence, where "handover" is a noun
        name = re.sub(r"handover(s?)(?=_|$)", r"handed_request\1", name)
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


def other_meanings() -> dict[str, tuple[set[str], set[str]]]:
    """Where a word means something else: a scheduler's entry, a GitHub job, a send path. Decided by reading each
    file on 2026-12-28, and written down in ``other_meanings.tsv`` (file, word, all or mixed, names, meaning)."""
    found: dict[str, tuple[set[str], set[str]]] = {}
    for line in (Path(__file__).parent / "other_meanings.tsv").read_text().splitlines():
        path, word, extent, names = (line.split("\t") + [""] * 4)[:4]
        words, listed = found.setdefault(path, (set(), set()))
        if extent == "all":
            words.add(word)
        else:
            listed.update(name.strip() for name in names.split(",") if name.strip())
    return found


def means_other(name: str, meaning: tuple[set[str], set[str]]) -> bool:
    words, listed = meaning
    return name in listed or any(part.lower().rstrip("s") in words for part in PART.findall(name))


def frozen(root: Path) -> frozenset[str]:
    """The goldens' own files, pinned whole by hash: they run on the old code and the new."""
    sys.path.insert(0, str(root / "operator"))
    from bin.goldens import golden_manifest as pinned

    return frozenset(
        [f"operator/{pinned.READER}/{name}" for name in pinned.READER_FROZEN]
        + [f"operator/{pinned.DECISIONS}/{name}" for name in pinned.FROZEN]
    )


def later(path: str) -> bool:
    return path.startswith(LATER)


def written(text: str) -> set[str]:
    """Every name some text spells, a flag's included."""
    words = set(WORD.findall(text)) | {flag.replace("-", "_") for flag in FLAG.findall(text)}
    return {word for word in words if HIT.search(word)}


def sentence(text: str) -> bool:
    """A message for a person: several words, and nothing a program would run, match or look up."""
    bare = text.strip("rbfuRBFU\"'")
    return len(re.findall(r"[a-z]{2,}[ ,.:;]", bare)) > 3 and not re.search(
        r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|WHERE|import|def|class|python)\b|-m |\$|\\[bwsAZ]|[\w\]]\(\)?[\w ]*=",
        bare,
    )


def defined_for_all(text: str) -> set[str]:
    """The names a file's own top level, or a class of it, defines: another file may take one."""
    tree = ast.parse(text)
    found: set[str] = set()
    for home in [tree, *(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef))]:
        for node in home.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.add(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                found.update(part.id for target in targets for part in ast.walk(target) if isinstance(part, ast.Name))
    return found


def reached(text: str) -> set[str]:
    """The names a file takes from another: imported, read off an object, or passed by name."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.keyword) and node.arg:
            found.add(node.arg)
    return found


def tokens(text: str) -> list[tokenize.TokenInfo]:
    return list(tokenize.generate_tokens(io.StringIO(text).readline))


def docstring_lines(text: str) -> set[int]:
    """Lines a docstring starts on: prose, which holds no name a program looks up."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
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
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch(r"[\w.]+", node.value):
            found.add((node.lineno, node.col_offset))

    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if called in ("setattr", "delattr", "getattr", "hasattr", "object") and len(node.args) > 1:
                add(node.args[1])
            if (
                called in ("setattr", "delattr", "patch")
                and node.args
                and "." in str(getattr(node.args[0], "value", ""))
            ):
                add(node.args[0])
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__all__" for t in node.targets):
            for item in getattr(node.value, "elts", ()):
                add(item)
    return found


def outside_and_defined(text: str, modules: set[str]) -> tuple[set[str], set[str]]:
    """Names this file takes from software we do not own, and names it defines itself."""
    outside: set[str] = set()
    defined: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] not in modules:
            outside.update(alias.name for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Store):
            defined.add(node.id if isinstance(node, ast.Name) else node.attr)
        elif isinstance(node, ast.alias) and node.asname:
            defined.add(node.asname)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
    return outside, defined


def answered(files: dict[str, str]) -> set[str]:
    """The names a module's own ``__getattr__`` answers: the text keys of each dictionary it looks the asked name up in,
    written in that module or in the one it is imported from. The keys of any other dictionary define nothing."""
    trees = {path: ast.parse(text) for path, text in files.items() if "def __getattr__(" in text}
    names: set[str] = set()
    for path, tree in trees.items():
        for door in (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "__getattr__"):
            asked = door.args.args[0].arg
            looked = {
                right.id
                for n in ast.walk(door)
                if isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and n.left.id == asked
                for op, right in zip(n.ops, n.comparators, strict=True)
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, ast.Name)
            }
            homes = [(tree, name) for name in looked]
            for n in tree.body:
                if isinstance(n, ast.ImportFrom) and n.module and not n.level:
                    ends = tuple(f"/{n.module.replace('.', '/')}{end}" for end in (".py", "/__init__.py"))
                    wanted = [a.name for a in n.names if (a.asname or a.name) in looked]
                    homes += [(ast.parse(files[p]), w) for w in wanted for p in files if f"/{p}".endswith(ends)]
            names |= {key for home, name in homes for key in _keys(home, name)}
    return names


def _keys(tree: ast.Module, name: str) -> set[str]:
    """The text keys of the dictionary the module writes out under ``name``."""
    found: set[str] = set()
    for n in tree.body:
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == name for t in targets) and isinstance(n.value, ast.Dict):
            found |= {k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    return found


def gone(files: dict[str, str], modules: set[str], meanings: dict[str, tuple[set[str], set[str]]]) -> list[str]:
    """Every use of an old name that nothing defines any more while its new name is defined: the definition was
    changed here and a use of it came in from a branch that had not heard. It fails only when that line runs, so
    ``--check`` says it. A name on an object of other software's (a scheduler's job) is not one."""
    parsed = {path: outside_and_defined(text, modules) for path, text in files.items()}
    defined = {name for _outside, own in parsed.values() for name in own} | answered(files)
    found = []
    for path, text in files.items():
        outside, meaning = parsed[path][0], meanings.get(path, (set(), set()))
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.ImportFrom):
                names = [alias.name for alias in node.names]
            elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                names = [node.id if isinstance(node, ast.Name) else node.attr]
            elif isinstance(node, ast.keyword) and node.arg:
                names = [node.arg]
            else:
                continue
            for name in names:
                if not HIT.search(name) or name in defined | outside | modules or means_other(name, meaning):
                    continue
                if renamed(name) != name and renamed(name) in defined:
                    found.append(f"{path}:{node.lineno}: {name} is defined nowhere now; {renamed(name)} is")
    return found


def python_files(root: Path) -> tuple[dict[str, str], set[str]]:
    """Every tracked Python file but these tools, with the names of its files and folders."""
    listed = subprocess.run(["git", "ls-files", "-z", "*.py"], cwd=root, capture_output=True, text=True, check=True)
    paths = [p for p in listed.stdout.split("\0") if p and not p.startswith(("docs/", "scripts/rename/"))]
    modules = {part for p in paths for part in Path(p).with_suffix("").parts}
    return {p: (root / p).read_text() for p in paths if (root / p).is_file()}, modules


def settled_elsewhere() -> set[str]:
    """Names seat-names.tsv gives verdict b or c."""
    table = Path(__file__).resolve().parents[2] / "docs/plans/product-definition/seat-names.tsv"
    rows = [line.split("\t") for line in table.read_text().splitlines()[1:]] if table.exists() else []
    return {row[0].replace("-", "_") for row in rows if row[2] in "bc" and row[1] != "code"}


def survey(
    root: Path,
) -> tuple[dict[str, str], dict[str, collections.Counter], dict[str, set[str]]]:
    """Every file's text, how often each uses a name, and why a name must be kept."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    paths = [p for p in listed.split("\0") if p and not p.startswith(("docs/", "scripts/rename/"))]
    texts: dict[str, str] = {}
    uses: dict[str, collections.Counter] = {}
    kept: dict[str, set[str]] = collections.defaultdict(set)
    held, meanings = frozen(root), other_meanings()
    everywhere: set[str] = set(BUILT_IN)
    spelled: dict[str, set[str]] = {}
    here: set[str] = set()
    theirs: set[str] = set()
    ours: set[str] = set()
    modules = {part for p in paths if p.endswith(".py") for part in Path(p).with_suffix("").parts}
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
            if not path.endswith(".md") and not path.startswith(MADE):
                mark = r"^\s*(//|\*|/\*|#).*$"
                for word in written(re.sub(mark, "", text, flags=re.M)):
                    if word not in SYMBOLS:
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
                    token.start[0] in prose or token.start in refers or sentence(token.string)
                ):
                    continue
                for word in written(token.string):
                    if word not in SYMBOLS or "-" in token.string:
                        kept[word].add("written as text")
        if GENERATED.search(text[:600]):
            for name in names:
                kept[name].add("generated: its source changes it")
        if path in meanings:
            for name in names:
                if means_other(name, meanings[path]):
                    kept[name].add("means something else")
        if path in held:
            for name in names:
                kept[name].add("used by a file the goldens freeze")
        if later(path) or not path.startswith("operator/"):
            for name in reached(text):
                if HIT.search(name):
                    kept[name].add("used by a later piece")
            theirs |= defined_for_all(text)
        else:
            texts[path], uses[path] = text, names
            here |= defined_for_all(text)
            spelled[path] = {token.string for token in tokens(text) if token.type == tokenize.NAME}
    for name in theirs - here:
        if HIT.search(name):
            kept[name].add("defined by a later piece")
    for name in settled_elsewhere():
        kept[name].add("the census says it is heard or left, not changed")
    for name in {n for counts in uses.values() for n in counts}:
        if name not in ours:
            kept[name].add("not defined here")
        if name in modules:
            kept[name].add("a file or folder name")
        new = renamed(name)
        if new == name:
            kept[name].add("not one of the words")
        elif new in BUILT_IN:
            kept[name].add("the new name is already used")
        elif new in everywhere and any(name in said and new in said for said in spelled.values()):
            kept[name].add("the new name is already used")
    return texts, uses, kept


def own_variables(text: str, meaning: tuple[set[str], set[str]] = (set(), set())) -> str:
    """A function's own variables, whatever else is spelled the same: nothing outside the function can see them."""
    tree = ast.parse(text)
    shared = {n.id for body in (tree.body,) for top in body for n in _outside_functions(top) if isinstance(n, ast.Name)}
    shared |= {
        (a.asname or a.name).split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in n.names
    }
    shared |= {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    spots: list[tuple[int, int, str]] = []
    for function in _outermost_functions(tree):
        inside = list(ast.walk(function))
        if any(isinstance(n, ast.Name) and n.id in ("locals", "vars", "eval", "exec") for n in inside):
            continue
        fixed = {n.arg for n in inside if isinstance(n, ast.arg)} | {
            n.name
            for n in inside
            if isinstance(
                n,
                (
                    ast.FunctionDef,
                    ast.AsyncFunctionDef,
                    ast.ClassDef,
                    ast.ExceptHandler,
                ),
            )
            and n.name
        }
        fixed |= {name for n in inside if isinstance(n, (ast.Global, ast.Nonlocal)) for name in n.names}
        fixed |= {
            n.id
            for c in inside
            if isinstance(c, ast.ClassDef)
            for b in c.body
            for n in ast.walk(b)
            if isinstance(n, ast.Name)
        }
        used = {n.id for n in inside if isinstance(n, ast.Name)}
        stored = {n.id for n in inside if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for name in stored - fixed - shared:
            new = renamed(name)
            if HIT.search(name) and new != name and not means_other(name, meaning) and new not in used | fixed | shared:
                spots += [(n.lineno, n.col_offset, name) for n in inside if isinstance(n, ast.Name) and n.id == name]
    lines = text.split("\n")
    for row, start, name in sorted(set(spots), reverse=True):
        line = lines[row - 1].encode()
        assert line[start : start + len(name)] == name.encode(), (row, name)
        lines[row - 1] = (line[:start] + renamed(name).encode() + line[start + len(name) :]).decode()
    changed = "\n".join(lines)
    ast.parse(changed)
    return changed


def _outermost_functions(node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    found = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(child)
        else:
            found += _outermost_functions(child)
    return found


def _outside_functions(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    return [node] + [n for child in ast.iter_child_nodes(node) for n in _outside_functions(child)]


def rewrite(text: str, names: dict[str, str]) -> str:
    # Only a newline ends a line for the tokenizer; splitlines() also breaks on characters inside a string.
    lines = text.split("\n")
    refers = references(text)
    for token in reversed(tokens(text)):
        if token.type == tokenize.NAME and token.string in names:
            said = names[token.string]
        elif token.type == tokenize.STRING and token.start in refers:
            said = WORD.sub(lambda word: names.get(word[0], word[0]), token.string)
        elif token.type == tokenize.STRING and re.fullmatch(r"[\"'][\w.]+[\"']", token.string):
            said = WORD.sub(
                lambda word: names.get(word[0], word[0]) if word[0] in SYMBOLS else word[0],
                token.string,
            )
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
    parser.add_argument("--check", action="store_true", help="exit 1 when any name would change")
    parser.add_argument("--kept", action="store_true", help="list each kept name and why")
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
    held, meanings = frozen(root), other_meanings()
    wanted = {}
    for path, text in texts.items():
        now = rewrite(text, change) if any(name in text for name in change) else text
        ours = (
            path.startswith("operator/") and not later(path) and path not in held and not GENERATED.search(text[:600])
        )
        wanted[path] = own_variables(now, meanings.get(path, (set(), set()))) if ours and HIT.search(now) else now
    files = [path for path, text in wanted.items() if text != texts[path]]
    print(f"{len(change)} names change, {sum(total[n] for n in change)} uses, {len(files)} files")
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
    import own_names  # noqa: PLC0415 - it reads this file

    own = own_names.run(root, args.apply)  # the program's own names, and the stored ones it asks for
    print(f"{len(own)} of the program's own to change")
    left = [f"{path}: would change" for path in files] + own + gone(*python_files(root), meanings) if args.check else []
    print("\n".join(left), end="\n" if left else "")
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
