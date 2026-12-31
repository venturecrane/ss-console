"""Where a seat program uses a stored name in the spelling before, found by following what it read, not by its text.

A program holds a field by its known name (``job_id``) on purpose, so the word alone says nothing. What says it is
where the value came from. This follows, through assignments, loops and calls between the seat's own programs:

* what the seat stored: a row a query gave, a file's text, and the JSON or YAML inside either;
* what a program made itself with a known name as a key, on its way to a query or a file.

Anything that has been through ``records_contract/both_names.py`` is followed no further. A request or an answer on a
socket, a setting and an argument were never stored, so they are not followed at all: a name said only in a call is
free. The names are ``both_names``'s and ``task_tables``'s own; there is no list here.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

from records_contract import both_names

#: Where an import of a seat program starts, below ``operator/``.
IMPORT_ROOTS = ("runners/tasks", "runners/supervisor", "hermes-smd-overlay", "connectors/_contract", "connectors/_sdk",
                "connectors/smokeball", "")  # fmt: skip
FIELDS = frozenset(both_names.FIELDS.values())
FILE_FIELDS = FIELDS | set(both_names.FILE_FIELDS.values()) | set(both_names.SWITCHES.values())
WORDS = frozenset(both_names.WORDS.values())
#: A field asked for inside a stored JSON text, and a stored word, as SQL says each.
_PATH = re.compile(r"\$\.(?:\w+\.)*(" + "|".join(sorted(FIELDS, key=len, reverse=True)) + r")\b")
_WORD = re.compile(r"'(" + "|".join(sorted(WORDS)) + r")[:%']")

ROW, TEXT, SAID, MADE, WRITTEN, WORD = "row", "file text", "stored JSON", "made here", "made here, as text", "a word"
_QUERY = {"execute", "executemany", "executescript"}
#: What gives back a whole object under its known names, which must be said anew before it is stored again.
_HEARS = {"fields", "file_fields", "row", "read_json", "read_text"}
_WRITE = {"write_text", "write_bytes", "write"}
_LOADS = {"loads", "load", "safe_load", "full_load"}
#: A result that is no longer what was stored, whatever it was made from.
_PLAIN = {
    "hexdigest",
    "len",
    "bool",
    "int",
    "float",
    "sum",
    "any",
    "all",
    "isinstance",
    "range",
    "print",
    "hash",
    "id",
    "type",
}


class Origin(NamedTuple):
    kind: str
    path: str
    line: int
    file: bool = False  # from a file, whose keys are more
    sql: str = ""
    key: str = ""  # the last field asked for: only some fields say a word that was renamed


class Use(NamedTuple):
    path: str
    line: int
    name: str
    how: str
    into: str = ""  # what it is stored in: a file's name, a table, or the program that stores it


_MADE_STORED = "what is made here is stored with its known name as a key"
Taint = frozenset[Origin]
NONE: Taint = frozenset()


def text_of(node: ast.AST | None) -> str | None:
    """A string as it is written; an f-string's holes read as one word."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else "X" for v in node.values)
    return None


def module_of(path: str) -> str:
    """``runners/tasks/tasks/demand/state.py`` is imported as ``tasks.demand.state``."""
    at = path.removesuffix(".py").removesuffix("/__init__")
    root = next(r for r in IMPORT_ROOTS if not r or at.startswith(r + "/"))
    return at.removeprefix(root).strip("/").replace("/", ".")


def _returns(where: ast.AST) -> list[ast.expr]:
    return [n.value for n in ast.walk(where) if isinstance(n, ast.Return) and n.value is not None]


def _is_both_names(meaning: str | None) -> bool:
    return "both_names" in (meaning or "").split(".")[:-1]


class Program:
    """One file: its functions, the strings it names, and what each imported name is."""

    def __init__(self, path: str, source: str) -> None:
        self.path, self.module, self.tree = path, module_of(path), ast.parse(source)
        self.package = self.module if path.endswith("__init__.py") else self.module.rpartition(".")[0]
        self.functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self.values: dict[str, ast.expr] = {}
        self.imports: dict[str, str] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions.setdefault(node.name, node)
            elif isinstance(node, ast.Import):
                self.imports.update({a.asname or a.name: a.name for a in node.names})
            elif isinstance(node, ast.ImportFrom):
                base = self._base(node)
                self.imports.update({a.asname or a.name: f"{base}.{a.name}".strip(".") for a in node.names})
        for node in self.tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    self.values.update(_paired(target, node.value))

    def _base(self, node: ast.ImportFrom) -> str:
        if not node.level:
            return node.module or ""
        up = self.package.split(".")
        return ".".join([*up[: len(up) - node.level + 1], *([node.module] if node.module else [])])


def _paired(target: ast.expr, value: ast.expr) -> Iterator[tuple[str, ast.expr]]:
    if isinstance(target, ast.Name):
        yield target.id, value
    elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
        for one, said in zip(target.elts, value.elts):
            yield from _paired(one, said)


class Seat:
    """Every program, followed together until nothing more is learned."""

    def __init__(self, sources: dict[str, str]) -> None:
        self.programs = {p.module: p for p in (Program(path, text) for path, text in sorted(sources.items()))}
        self.given: dict[tuple[str, str, str], Taint] = {}  # module, function, parameter
        self.gives: dict[tuple[str, str], Taint] = {}
        self.found: set[Use] = set()
        self.asks: dict[tuple[str, ...], set[tuple[str, str]]] = {}  # who must be followed again when a key is learned
        self.again = {(p.module, name) for p in self.programs.values() for name in ("", *p.functions)}
        while self.again:
            module, name = self.again.pop()
            program = self.programs[module]
            Follow(self, program, program.functions.get(name)).run()

    def learn(self, into: dict, key: tuple[str, ...], new: Taint) -> None:
        if new - into.get(key, NONE):
            into[key] = into.get(key, NONE) | new
            self.again |= self.asks.get(key, set())

    def known(self, into: dict, key: tuple[str, ...], asker: tuple[str, str]) -> Taint:
        self.asks.setdefault(key, set()).add(asker)
        return into.get(key, NONE)

    def meaning(self, program: Program, node: ast.expr) -> str | None:
        """The dotted name something said here has everywhere: ``smd_owed.KIND`` is ``workspace_broker.smd_owed.KIND``."""
        if isinstance(node, ast.Name):
            return program.imports.get(node.id, f"{program.module}.{node.id}")
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
                return f"{program.module}.{node.attr}"
            base = self.meaning(program, node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    def constant(self, program: Program, node: ast.expr, depth: int = 0) -> tuple[Program, ast.expr]:
        """What a name was given at the top of a program, followed through imports; the expression itself if nothing."""
        module, _, name = (self.meaning(program, node) or "").rpartition(".")
        home = self.programs.get(module)
        if home is None or depth > 4:
            return program, node
        if name in home.values:
            return self.constant(home, home.values[name], depth + 1)
        if name in home.imports and home.imports[name] != f"{module}.{name}":
            return self.constant(home, ast.Name(name), depth + 1)
        return program, node

    def words(self, program: Program, node: ast.expr, depth: int = 0) -> set[str]:
        """The known words this expression says, itself or by the name of a constant."""
        said = text_of(node)
        if said is not None:
            return {said.partition(":")[0]} & WORDS
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return {w for one in node.elts for w in self.words(program, one, depth)}
        if isinstance(node, ast.Dict):
            return {w for key, value in zip(node.keys, node.values) for w in self.words(program, key or value, depth)}
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("frozenset", "set", "tuple") and node.args:
            return self.words(program, node.args[0], depth)
        home, value = self.constant(program, node)
        return self.words(home, value, depth + 1) if value is not node and depth < 4 else set()


class Follow(ast.NodeVisitor):
    """One function, or a file's own lines: what each name holds, and each use of a name as it was."""

    def __init__(self, seat: Seat, program: Program, where: ast.FunctionDef | ast.AsyncFunctionDef | None) -> None:
        self.seat, self.program, self.where, self.held = seat, program, where, {}  # type: ignore[var-annotated]
        self.me = (program.module, where.name if where else "")
        if where is not None:
            args = where.args
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
                self.held[arg.arg] = seat.known(seat.given, (*self.me, arg.arg), self.me)
                if arg.annotation is not None and "sqlite3.Row" in ast.unparse(arg.annotation):
                    self.held[arg.arg] |= {Origin(ROW, program.path, arg.lineno, sql="*")}

    def run(self) -> None:
        body = self.where.body if self.where else self.program.tree.body
        for _ in range(3):  # a loop's end reaches its start
            before = dict(self.held)
            for node in body:
                self.visit(node)
            if self.held == before:
                return

    # -- what holds what ------------------------------------------------------------------------------------
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Followed by itself."""

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def hold(self, target: ast.expr, what: Taint) -> None:
        if isinstance(target, ast.Name):
            self.held[target.id] = self.held.get(target.id, NONE) | what
        elif isinstance(target, (ast.Tuple, ast.List)):
            for one in target.elts:
                self.hold(one, what)
        elif isinstance(target, ast.Starred):
            self.hold(target.value, what)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.generic_visit(node)
        for target in node.targets:
            if isinstance(target, ast.Tuple) and self._each_given(target, node.value):
                continue
            if self._heard(node.value):  # ``reason = both_names.heard(reason)``: from here on it is as it is known
                self.held.update({n.id: NONE for n in ast.walk(target) if isinstance(n, ast.Name)})
            pairs = [(ast.Name(name), value) for name, value in _paired(target, node.value)]
            for one, value in pairs or [(target, node.value)]:
                self.hold(one, self.of(value))

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.generic_visit(node)
        if node.value is not None:
            self.hold(node.target, self.of(node.value))

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.generic_visit(node)
        self.hold(node.target, self.of(node.value))

    def visit_For(self, node: ast.For) -> None:
        self.hold(node.target, self.of(node.iter))
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.hold(node.target, self.of(node.iter))
        self.generic_visit(node)

    def visit_withitem(self, node: ast.withitem) -> None:
        self.generic_visit(node)
        if node.optional_vars is not None:
            self.hold(node.optional_vars, self.of(node.context_expr))

    def visit_Return(self, node: ast.Return) -> None:
        self.generic_visit(node)
        if self.where is not None and node.value is not None:
            self.seat.learn(self.seat.gives, self.me, self.of(node.value))
            for at, one in enumerate(node.value.elts if isinstance(node.value, ast.Tuple) else ()):
                self.seat.learn(self.seat.gives, (*self.me, str(at)), self.of(one))

    def _loops_first(self, node: ast.AST) -> None:
        for loop in node.generators:  # type: ignore[attr-defined]
            self.visit(loop)
        self.generic_visit(node)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _loops_first

    def _each_given(self, target: ast.Tuple, value: ast.expr) -> bool:
        """``a, b = f()`` where ``f`` returns a pair: each name holds its own half."""
        module, _, name = (self.seat.meaning(self.program, getattr(value, "func", value)) or "").rpartition(".")
        home = self.seat.programs.get(module)
        returns = _returns(home.functions[name]) if home and name in home.functions else []
        if not returns or any(not isinstance(r, ast.Tuple) or len(r.elts) != len(target.elts) for r in returns):
            return False
        for at, one in enumerate(target.elts):
            self.hold(one, self.seat.known(self.seat.gives, (module, name, str(at)), self.me))
        return True

    def _heard(self, node: ast.expr) -> bool:
        """The whole of it comes out of ``both_names``."""
        inner = node.elt if isinstance(node, (ast.GeneratorExp, ast.ListComp)) else node
        return isinstance(inner, ast.Call) and _is_both_names(self.seat.meaning(self.program, inner.func))

    # -- what an expression is ------------------------------------------------------------------------------
    def of(self, node: ast.AST | None) -> Taint:
        if isinstance(node, ast.Name) and node.id in self.held:
            return self.held[node.id]
        if isinstance(node, (ast.Name, ast.Attribute, ast.Constant, ast.JoinedStr)):
            said = {Origin(WORD, self.program.path, node.lineno, sql=w) for w in self.seat.words(self.program, node)}
            first = node.values[0] if isinstance(node, ast.JoinedStr) and node.values else None
            return frozenset(said | {o for o in self.of(first) if o.kind == WORD})  # f"{kind}:{id}"
        if isinstance(node, ast.Call):
            return self._called(node)
        if isinstance(node, ast.Subscript):  # one value of what is made here has none of its keys
            return self._at(node.value, node.slice)
        if isinstance(node, (ast.Starred, ast.Await, ast.NamedExpr, ast.FormattedValue)):
            return self.of(node.value)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self.of(node.elt)
        if isinstance(node, ast.DictComp):
            return self.of(node.value)
        if isinstance(node, ast.IfExp):
            return self.of(node.body) | self.of(node.orelse)
        if isinstance(node, (ast.BoolOp, ast.Tuple, ast.List, ast.Set)):
            return self._all(node.values if isinstance(node, ast.BoolOp) else node.elts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitOr, ast.Add)):
            return self.of(node.left) | self.of(node.right)
        if isinstance(node, ast.Dict):
            return self._made(node)
        return NONE

    def _at(self, held: ast.expr, key: ast.AST | None) -> Taint:
        name = text_of(key) or ""
        return frozenset(o._replace(key=name or o.key) for o in self.of(held) if o.kind != MADE)

    def _all(self, nodes: Iterable[ast.AST]) -> Taint:
        return frozenset(one for node in nodes for one in self.of(node))

    def _made(self, node: ast.Dict) -> Taint:
        spread = self._all(v for k, v in zip(node.keys, node.values) if k is None)
        inside = {o for v in node.values for o in self.of(v) if o.kind == MADE}
        known = {k for key in node.keys if (k := text_of(key)) in FIELDS}
        return spread | inside | {Origin(MADE, self.program.path, node.lineno, sql=k) for k in sorted(known)}

    def _called(self, node: ast.Call) -> Taint:
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        meaning = self.seat.meaning(self.program, node.func) or ""
        args = [*node.args, *(k.value for k in node.keywords)]
        if name == "map" and args:  # ``map(both_names.stored_word, values)``
            meaning = self.seat.meaning(self.program, args[0]) or meaning
        here = (self.program.path, node.lineno)
        if _is_both_names(meaning) and name in _HEARS:
            return frozenset({Origin(MADE, *here, sql="what both_names heard")})
        if _is_both_names(meaning) or name in _PLAIN:
            return NONE
        if name in _QUERY and isinstance(node.func, ast.Attribute):
            sql = self._sql(node)
            own = re.search(r"sqlite_master|PRAGMA", sql)  # what the database says of its tables, which is no row
            return NONE if own else frozenset({Origin(ROW, *here, sql=sql)})
        if name in ("read_text", "read_bytes") or meaning.endswith(".open") or name == "open":
            return frozenset({Origin(TEXT, *here, file=True)})
        if name in _LOADS and meaning.partition(".")[0] in ("json", "yaml"):
            columns = {n.value for a in args for n in ast.walk(a) if isinstance(n, ast.Constant)}
            named = {Origin(SAID, *here)} if any(str(c).endswith("_json") for c in columns) else set()  # by its name
            return named | frozenset(
                Origin(SAID, *here, o.file) if o.kind not in (MADE, WRITTEN) else o for o in self._all(args)
            )
        module, _, last = meaning.rpartition(".")
        home = self.seat.programs.get(module)
        if home and last in home.functions:
            return self.seat.known(self.seat.gives, (module, last), self.me)
        if meaning == "json.dumps":
            return frozenset(o._replace(kind=WRITTEN) if o.kind == MADE else o for o in self._all(args))
        if isinstance(node.func, ast.Attribute) and name in ("get", "pop", "setdefault") and args:
            return self._at(node.func.value, args[0]) | self._all(args[1:])
        if isinstance(node.func, ast.Attribute) and meaning != "copy.deepcopy":
            return self.of(node.func.value)
        return self._all(args)

    def _sql(self, node: ast.Call) -> str:
        first = node.args[0] if node.args else None
        if isinstance(first, ast.Name) and self.where is not None:
            said = [n.value for n in ast.walk(self.where) if isinstance(n, ast.Assign)
                    and any(getattr(t, "id", "") == first.id for t in n.targets)]  # fmt: skip
            if said:
                return " ".join(ast.unparse(s) for s in said)
        if first is None:
            return "*"
        found = self.seat.constant(self.program, first)[1]
        return ast.unparse(found) if found is not first or not isinstance(first, ast.Name) else "*"

    # -- a name as it was -----------------------------------------------------------------------------------
    def use(self, origin: Origin, name: str, how: str, into: str = "") -> None:
        self.seat.found.add(Use(origin.path, origin.line, name, how, into))

    def _words(self, node: ast.expr) -> set[str]:
        """The known words said here, by a name given in this function too."""
        given = [n.value for n in ast.walk(self.where) if isinstance(n, ast.Assign)
                 and any(getattr(t, "id", "") == node.id for t in n.targets)
                 ] if isinstance(node, ast.Name) and self.where is not None else []  # fmt: skip
        return {w for one in (node, *given) for w in self.seat.words(self.program, one)}

    def _says(self, origin: Origin) -> bool:
        """The field is one whose words were renamed, or it cannot be told which it is."""
        asked = re.search(rf"(\w+)\s+AS\s+{origin.key}\b", origin.sql) if origin.key else None
        return not origin.key or (asked.group(1) if asked else origin.key) in both_names._SAYS

    def _file(self, node: ast.expr) -> str:
        """The file a write names, itself or by what its path was given here; else the program that writes it."""
        near = [node]
        if isinstance(node, ast.Name) and self.where is not None:
            near += [n.value for n in ast.walk(self.where) if isinstance(n, ast.Assign)
                     and any(getattr(t, "id", "") == node.id for t in n.targets)]  # fmt: skip
        parts = [self.seat.constant(self.program, n)[1] for at in near for n in ast.walk(at) if isinstance(n, ast.expr)]
        named = [s for p in parts if re.fullmatch(r"[\w-]+\.(jsonl?|ya?ml)", s := text_of(p) or "")]
        return named[0] if named else self.program.path

    def _asked(self, held: Taint, key: ast.AST | None) -> None:
        name = text_of(key) or ""
        for origin in held:
            if origin.kind == SAID and name in (FILE_FIELDS if origin.file else FIELDS):
                self.use(origin, name, "a field of what is read here is asked for by its known name")
            if origin.kind == ROW and name in FIELDS and "*" in origin.sql and f"AS {name}" not in origin.sql:
                self.use(origin, name, "a column of the row read here is asked for by its known name")

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if isinstance(node.ctx, ast.Load):
            self._compared(node.slice, node.value)
            self._asked(self.of(node.value), node.slice)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        sides = [node.left, *node.comparators]
        for side in sides:
            for other in sides:
                if other is side:
                    continue
                if isinstance(node.ops[0], (ast.In, ast.NotIn)) and other is node.left:
                    self._asked(self.of(side), other)
                self._compared(side, other)
        self.generic_visit(node)

    def _compared(self, stored: ast.expr, word: ast.expr) -> None:
        said = self._words(word) | {o.sql for o in self.of(word) if o.kind == WORD}
        for origin in self.of(stored) if said else ():
            if origin.kind in (ROW, SAID) and self._says(origin):
                for one in said:
                    self.use(origin, one, "a word stored in what is read here is compared with its known spelling")

    def visit_Call(self, node: ast.Call) -> None:
        self.generic_visit(node)
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if isinstance(node.func, ast.Attribute) and name in ("get", "pop", "setdefault") and node.args:
            self._asked(self.of(node.func.value), node.args[0])
            self._compared(node.args[0], node.func.value)  # a table looked up by a stored word
        if isinstance(node.func, ast.Attribute) and name in ("startswith", "removeprefix") and node.args:
            self._compared(node.func.value, node.args[0])
        if isinstance(node.func, ast.Attribute) and name in _QUERY | _WRITE:
            self._stored(node, name in _QUERY)
        if self.seat.meaning(self.program, node.func) == "json.dump" and node.args:
            for origin in self.of(node.args[0]):
                if origin.kind == MADE:
                    self.use(origin, origin.sql, _MADE_STORED, self.program.path)
        self._hand_on(node)

    def _stored(self, node: ast.Call, query: bool) -> None:
        table = re.search(r"(?:INSERT(?: OR \w+)? INTO|UPDATE)\s+(\w+)", self._sql(node)) if query else None
        into = table.group(1) if table else self.program.path if query else self._file(node.func.value)  # type: ignore[attr-defined]
        for arg in node.args[1:] if query else node.args:
            for origin in self.of(arg):
                if origin.kind == WRITTEN:
                    self.use(origin, origin.sql, _MADE_STORED, into)
                if origin.kind == WORD and query:
                    here = Origin(WORD, self.program.path, node.lineno)
                    self.use(here, origin.sql, "a query is given a stored word in its known spelling", into)

    def _hand_on(self, node: ast.Call) -> None:
        """What a seat's own function is called with is what its parameters hold."""
        module, _, last = (self.seat.meaning(self.program, node.func) or "").rpartition(".")
        home = self.seat.programs.get(module)
        if not home or last not in home.functions or module.endswith("both_names"):
            return
        args = home.functions[last].args
        names = [a.arg for a in (*args.posonlyargs, *args.args)]
        if names[:1] in (["self"], ["cls"]):
            names = names[1:]
        given = [*zip(names, node.args), *((k.arg, k.value) for k in node.keywords if k.arg)]
        for name, value in given:
            self.seat.learn(self.seat.given, (module, last, name), self.of(value))

    def visit_Constant(self, node: ast.Constant) -> None:
        self._query_text(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        self._query_text(node)
        self.generic_visit(node)

    def _query_text(self, node: ast.expr) -> None:
        said = text_of(node) or ""
        here = Origin(SAID, self.program.path, node.lineno)
        for name in _PATH.findall(said) if "json" in said else ():
            self.use(here, name, "a query asks a stored JSON text for a field by its known name")
        if re.search(r"\b(WHERE|SET|VALUES|IN|AND|OR)\b", said):
            for word in _WORD.findall(said):
                self.use(here, word, "a query says a stored word in its known spelling")

    def visit_Expr(self, node: ast.Expr) -> None:
        if text_of(node.value) is None:  # a docstring says nothing to a store
            self.generic_visit(node)


def uses(sources: dict[str, str]) -> list[Use]:
    """Each use of a stored name in the spelling before, by the line that read or made what holds it."""
    return sorted(Seat(sources).found)


def seat_sources(operator: Path, roots: Iterable[str]) -> dict[str, str]:
    left = {"tests", "tests_e2e", "build", ".venv", "node_modules"}
    return {
        str(p.relative_to(operator)): p.read_text(encoding="utf-8")
        for root in roots
        for p in (operator / root).rglob("*.py")
        if not left & set(p.parts)
    }
