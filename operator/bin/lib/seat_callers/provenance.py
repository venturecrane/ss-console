"""Which calls read customer.yaml's settings, followed from where each value comes.

A yaml load reads a client's settings when what it is handed came from
customer.yaml: not when its file happens to mention that name (a firm config's
loader says so in its docstring) and not only when it does (a broker module is
handed the path by its caller and never says it). So values are followed, over
every module of the tree at once, to a fixed point. Four are:

  * customer.yaml ITSELF, its path or its text (``holds``). An expression SAYS it
    when it holds an identifier such as ``CUSTOMER_YAML`` or ``customer_path``, a
    string that is a path ending in customer.yaml, or the environment name that
    points at it. A call holds it when the function called returns it, or, for a
    function outside the tree (``Path``, ``open``, ``read_text``), when it is
    given it. It ends at the parse: what a load returns is a DOCUMENT, and a path
    named inside that document is another file. So do ``.parent`` and a join onto
    another name;
  * that document, whole (``DOC``);
  * a function that parses or translates it, by what it IS and not how it is
    spelled: an import under another name, a value handed on as an argument, a
    class's field;
  * a function or class of the tree, so a call through a name reaches it.

Each passes through a name, an attribute of ``self``, a parameter (from any caller
in the tree, through imports), a field of a class built with it, and a return.

A READ (``reads``) is then: a yaml load applied to customer.yaml; a call into the
shared reader; or handing a parser to a function that applies it to customer.yaml,
because which parser it is was decided there. What the shared reader's functions do
is read from its own source (``reader_functions``), so a new one needs no entry here.

Not followed: a value that reaches the call only through a container, a subclass, or
an attribute of an object other than ``self`` whose name does not say it.
"""

from __future__ import annotations

import ast
import functools
import re
from collections.abc import Collection, Iterator
from pathlib import Path

from .scopes import Class, Fact, FunctionNode, Module, Scope, Slot, imports_of, nodes, params_of, place

NAME_SAYS = re.compile(r"customer_(ya?ml|path)|SMD_CUSTOMER_CONFIG", re.I)
STRING_SAYS = re.compile(r"(^|[/}])customer\.ya?ml$|^(\w+_)?CUSTOMER_(YAML|CONFIG)")
#: What leads from customer.yaml's path to something that is not customer.yaml.
LEAVES = {"parent", "parents", "name", "stem", "suffix", "with_name", "with_suffix", "dirname", "relative_to"}
#: The shared reader's module (operator/contracts/skill-shared-modules.yaml).
READER = "seat_config"
#: A function of the yaml package that parses, by its full name.
YAML_LOAD = re.compile(r"(^|\.)yaml\.(\w+_)?load(_all)?$")

#: The parsed customer.yaml, whole.
DOC = "<document>"
#: A yaml load. A function of the shared reader is ``seat_config.<name>``.
LOAD = "<yaml load>"


def parsing_functions(source: str) -> tuple[frozenset[str], frozenset[str]]:
    """The public functions of a module's text that (parse what they are given, are handed something but do not)."""
    functions = {n.name: n for n in ast.parse(source).body if isinstance(n, FunctionNode)}
    calls = {
        name: [ast.unparse(c.func) for c in ast.walk(node) if isinstance(c, ast.Call)]
        for name, node in functions.items()
    }
    parses: set[str] = set()
    while more := {n for n, made in calls.items() if any(YAML_LOAD.search(c) or c in parses for c in made)} - parses:
        parses |= more
    handed = {n for n, node in functions.items() if node.args.posonlyargs or node.args.args} - parses
    return _public(parses), _public(handed)


def _public(names: set[str]) -> frozenset[str]:
    return frozenset(n for n in names if not n.startswith("_"))


@functools.cache
def reader_functions() -> tuple[frozenset[str], frozenset[str]]:
    """``parsing_functions`` of the shared reader this tree holds."""
    return parsing_functions((Path(__file__).resolve().parents[1] / f"{READER}.py").read_text(encoding="utf-8"))


def reader_call(node: ast.Call, module: str, names: tuple[str, ...]) -> bool:
    """``<module>.<name>(...)``: a call into one of the shared readers."""
    f = node.func
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == module and f.attr in names


def _known(full: str) -> set[Fact]:
    """A yaml load or a function of the shared reader, by its full name; nothing for any other."""
    of, _, name = full.rpartition(".")
    parses, handed = reader_functions()
    if YAML_LOAD.search(full) or full == "safe_load":
        return {LOAD}
    return {f"{READER}.{name}"} if of.rpartition(".")[2] == READER and name in parses | handed else set()


class Provenance:
    """Every module of ``tree`` ({path: text}), followed to a fixed point.

    ``handed`` names the modules (a shell script's programs) whose arguments hold customer.yaml."""

    def __init__(self, tree: dict[str, str], roots: list[str], handed: Collection[str] = ()) -> None:
        self.handed = handed
        self.modules: dict[str, Module] = {}
        self.attributes: set[tuple[str, str, str]] = set()  # (file, class, attribute) that holds it
        self.carried: dict[tuple[str, str, str], set[Fact]] = {}  # the same, by what else it is
        self.applied: set[Slot] = set()  # a parser landing here is applied to customer.yaml
        self._asking: set[tuple[str, str]] = set()  # names being followed through imports now: a circle ends
        self._written: dict[ast.expr, frozenset[Fact]] = {}  # what a name's own text says never changes
        for rel, text in tree.items():
            try:
                code = ast.parse(text)
            except SyntaxError:
                continue
            module = Module(rel)
            imports_of(module, code, tree, roots)
            top = Scope(rel, "", None, None, None)
            module.scopes[""] = top
            nodes(top, code.body, module)
            self.modules[rel] = module
        self._importers: dict[str, list[Module]] = {}
        for m in self.modules.values():
            for rel in {rel for rel, _ in m.imports.values()}:
                self._importers.setdefault(rel, []).append(m)
        self._callers: dict[Scope, set[Scope]] = {}
        # in order, so two runs follow the same way
        self._again = dict.fromkeys(s for m in self.modules.values() for s in m.scopes.values())
        while self._again:
            self._follow(self._again.popitem()[0])

    # -------------------------------------------------------- what a value is

    def _member(self, rel: str, name: str) -> set[Fact]:
        """What a name of another module is, its own or one it imported in turn."""
        module = self.modules.get(rel)
        if module is None or (rel, name) in self._asking:
            return set()
        self._asking.add((rel, name))
        try:
            return _known(module.says.get(name, "")) or self._named(name, module.scopes[""])
        finally:
            self._asking.discard((rel, name))

    def _full_name(self, node: ast.expr, scope: Scope) -> str:
        """``yaml.safe_load`` for that function however it was imported; "" for what no import names."""
        if isinstance(node, ast.Name):
            return self.modules[scope.rel].says.get(node.id, "")
        if isinstance(node, ast.Attribute):
            base = self._full_name(node.value, scope)
            return f"{base}.{node.attr}" if base else ""
        return ""

    def _says(self, node: ast.Name | ast.Attribute, scope: Scope) -> frozenset[Fact]:
        """What an expression is by its own text: a yaml load or a function of the shared reader."""
        parses, handed = reader_functions()
        if isinstance(node, ast.Attribute) and "load" not in node.attr and node.attr not in parses | handed:
            return frozenset()
        if node not in self._written:
            # A name no import explains (a program's, a value of importlib's) is taken at its word.
            self._written[node] = frozenset(_known(self._full_name(node, scope) or ast.unparse(node)))
        return self._written[node]

    def _named(self, name: str, scope: Scope) -> set[Fact]:
        scopes = self.modules[scope.rel].scopes
        at: Scope | None = scope
        while at is not None:
            out = set(at.carries.get(name, ()))
            local = scopes.get(f"{at.qualname}.{name}" if at.qualname else name)
            if local is not None:
                out.add(local)
            if at.node is None and name in self.modules[scope.rel].classes:
                out.add(Class(scope.rel, name))
            if out or (at.node is not None and name in params_of(at.node)):
                return out
            at = at.outer
        rel, original = self.modules[scope.rel].imports.get(name, ("", None))
        return self._member(rel, original) if original else set()

    def _of(self, node: ast.Attribute, scope: Scope) -> set[Fact]:
        if not isinstance(node.value, ast.Name):
            return set()
        if node.value.id in ("self", "cls"):
            found = self.carried.get((scope.rel, scope.owner or "", node.attr), set())
            method = self.modules[scope.rel].scopes.get(f"{scope.owner}.{node.attr}")
            return found | ({method} if method else set())
        rel, original = self.modules[scope.rel].imports.get(node.value.id, ("", None))
        if rel in self.modules and original is None:
            return self._member(rel, node.attr)
        method = self.modules[scope.rel].scopes.get(f"{node.value.id}.{node.attr}")
        return {method} if method else set()

    def carries(self, node: ast.expr, scope: Scope) -> set[Fact]:
        """What an expression's value is, besides customer.yaml itself (``holds``)."""
        if isinstance(node, ast.Name | ast.Attribute):
            said = self._says(node, scope)
            if said:
                return set(said)
            return self._named(node.id, scope) if isinstance(node, ast.Name) else self._of(node, scope)
        if isinstance(node, ast.Call):
            return self._result(node, scope)
        if isinstance(node, ast.IfExp):
            return self.carries(node.body, scope) | self.carries(node.orelse, scope)
        if isinstance(node, ast.BoolOp):
            return set().union(*(self.carries(v, scope) for v in node.values))
        if isinstance(node, ast.NamedExpr | ast.Await):
            return self.carries(node.value, scope)
        if isinstance(node, ast.Lambda) and isinstance(node.body, ast.Call):  # a parser under a name of its own
            return {f for f in self.carries(node.body.func, scope) if isinstance(f, str) and f != DOC}
        return set()

    def _result(self, call: ast.Call, scope: Scope) -> set[Fact]:
        out: set[Fact] = set()
        for f in self.carries(call.func, scope):
            if isinstance(f, Scope):
                out |= f.gives
            elif isinstance(f, str) and self._is_given_it(call, scope):
                out.add(DOC)
        if self._full_name(call.func, scope) == "functools.partial" and call.args:
            out |= self.carries(call.args[0], scope)
        return out

    def _given(self, call: ast.Call) -> list[ast.expr]:
        return [*call.args, *[k.value for k in call.keywords]]

    def _is_given_it(self, call: ast.Call, scope: Scope) -> bool:
        """Whether a call is handed customer.yaml, or the document it parsed to."""
        return any(self.holds(a, scope) or DOC in self.carries(a, scope) for a in self._given(call))

    def _functions(self, call: ast.Call, scope: Scope) -> list[Scope]:
        """The functions of the tree a call may reach (a class: its ``__init__``)."""
        found = []
        for f in self.carries(call.func, scope):
            init = self.modules[f.rel].scopes.get(f"{f.name}.__init__") if isinstance(f, Class) else f
            if isinstance(init, Scope):
                found.append(init)
        return found

    # -------------------------------------------------------- what holds customer.yaml itself

    def _name(self, name: str, scope: Scope) -> bool:
        if NAME_SAYS.search(name):
            return True
        at: Scope | None = scope
        while at is not None:
            if name in at.holds:
                return True
            if at.node is not None and name in params_of(at.node):
                return False
            at = at.outer
        rel, original = self.modules[scope.rel].imports.get(name, ("", None))
        return bool(original) and rel in self.modules and original in self.modules[rel].scopes[""].holds

    def _attribute(self, node: ast.Attribute, scope: Scope) -> bool:
        if NAME_SAYS.search(node.attr):
            return True
        if node.attr in LEAVES:
            return False
        if node.attr == "argv" and scope.rel in self.handed:
            return True
        if isinstance(node.value, ast.Name):
            if node.value.id in ("self", "cls"):
                return (scope.rel, scope.owner or "", node.attr) in self.attributes
            rel, original = self.modules[scope.rel].imports.get(node.value.id, ("", None))
            if rel in self.modules and original is None:
                return node.attr in self.modules[rel].scopes[""].holds
        return self.holds(node.value, scope)

    def _call(self, node: ast.Call, scope: Scope) -> bool:
        reached = self.carries(node.func, scope)
        if any(isinstance(f, str) for f in reached):
            return False
        functions = self._functions(node, scope)
        if functions:
            return any(f.hands_back for f in functions)
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in LEAVES:
                return False
            if self.holds(node.func.value, scope):
                return True
        return any(self.holds(a, scope) for a in self._given(node))

    def holds(self, node: ast.AST, scope: Scope) -> bool:
        """Whether an expression's value is customer.yaml: its path, a handle on it, or its text."""
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str) and bool(STRING_SAYS.search(node.value))
        if isinstance(node, ast.JoinedStr):
            return bool(node.values) and self.holds(node.values[-1], scope)
        if isinstance(node, ast.Name):
            return self._name(node.id, scope)
        if isinstance(node, ast.Attribute):
            return self._attribute(node, scope)
        if isinstance(node, ast.Call):
            return self._call(node, scope)
        if isinstance(node, ast.BinOp):
            return self.holds(node.right, scope)
        if isinstance(node, ast.IfExp):
            return self.holds(node.body, scope) or self.holds(node.orelse, scope)
        if isinstance(node, ast.Compare | ast.Lambda | ast.UnaryOp | ast.Dict | ast.DictComp):
            return False
        if isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp):
            return self.holds(node.elt, scope)
        return any(self.holds(c, scope) for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr))

    # -------------------------------------------------------- following

    def _look_again(self, scope: Scope) -> None:
        """What a scope holds changed: it, the functions inside it, and for a module every importer."""
        for s in self.modules[scope.rel].scopes.values():
            if scope.node is None or s is scope or s.qualname.startswith(f"{scope.qualname}."):
                self._again[s] = None
        if scope.node is None:
            for m in self._importers.get(scope.rel, ()):
                self._again.update(dict.fromkeys(m.scopes.values()))

    def _land(self, slot: Slot, value: ast.expr, scope: Scope) -> None:
        """A value reaches a name or an attribute."""
        held = self.holds(value, scope)
        facts = self.carries(value, scope)
        if len(slot) == 3:
            known, top = self.carried.setdefault(slot, set()), self.modules[slot[0]].scopes[""]
            changed = (held and slot not in self.attributes) or not facts <= known
            if held:
                self.attributes.add(slot)
        else:
            top, name = slot
            known = top.carries.setdefault(name, set())
            changed = (held and name not in top.holds) or not facts <= known
            if held:
                top.holds.add(name)
        known |= facts
        if changed:
            self._look_again(top)

    def _targets(self, targets: list[ast.expr], scope: Scope) -> Iterator[Slot]:
        for t in targets:
            if isinstance(t, ast.Name):
                yield scope, t.id
            elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
                yield scope.rel, scope.owner or "", t.attr

    def _landings(self, call: ast.Call, scope: Scope) -> list[tuple[Slot, ast.expr]]:
        """Where each argument of a call lands: a parameter, or a field of a class that has no ``__init__``."""
        out: list[tuple[Slot, ast.expr]] = []
        for f in self.carries(call.func, scope):
            if isinstance(f, Class) and f"{f.name}.__init__" not in self.modules[f.rel].scopes:
                fields = self.modules[f.rel].classes[f.name]
                given = [*zip(fields, call.args), *[(k.arg, k.value) for k in call.keywords if k.arg]]
                out += [((f.rel, f.name, name), v) for name, v in given]
        for function in self._functions(call, scope):
            if function.node is None:
                continue
            params = params_of(function.node)
            if params and params[0] in ("self", "cls"):
                params = params[1:]
            given = [*zip(params, call.args), *[(k.arg, k.value) for k in call.keywords if k.arg in params]]
            out += [((function, name), v) for name, v in given if name]
        return out

    def _slots(self, node: ast.expr, scope: Scope, seen: frozenset[str] = frozenset()) -> set[Slot]:
        """The parameters and attributes an expression's value came in by."""
        if isinstance(node, ast.IfExp | ast.BoolOp):
            parts = node.values if isinstance(node, ast.BoolOp) else [node.body, node.orelse]
            return set().union(*(self._slots(p, scope, seen) for p in parts))
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
            return {(scope.rel, scope.owner or "", node.attr)}
        if not isinstance(node, ast.Name) or node.id in seen:
            return set()
        at: Scope | None = scope
        while at is not None:
            bound = [v for ts, v in at.binds if any(isinstance(t, ast.Name) and t.id == node.id for t in ts)]
            here: set[Slot] = {(at, node.id)} if at.node is not None and node.id in params_of(at.node) else set()
            if here or bound:
                return here.union(*(self._slots(v, at, seen | {node.id}) for v in bound))
            at = at.outer
        return set()

    def _apply(self, slots: set[Slot]) -> None:
        """What lands in ``slots`` is applied to customer.yaml: whoever fills one is looked at again."""
        for slot in slots - self.applied:
            self.applied.add(slot)
            if len(slot) == 3:
                self._look_again(self.modules[slot[0]].scopes[""])
            else:
                self._again.update(dict.fromkeys(self._callers.get(slot[0], ())))

    def _follow(self, scope: Scope) -> None:
        for targets, value in scope.binds:
            for slot in self._targets(targets, scope):
                self._land(slot, value, scope)
                if slot in self.applied:
                    self._apply(self._slots(value, scope))
        for call in scope.calls:
            for function in self._functions(call, scope):
                self._callers.setdefault(function, set()).add(scope)
            for slot, value in self._landings(call, scope):
                self._land(slot, value, scope)
                if slot in self.applied:
                    self._apply(self._slots(value, scope))
            if self._is_given_it(call, scope):
                self._apply(self._slots(call.func, scope))
        gives = set().union(*(self.carries(r, scope) for r in scope.returns))
        hands_back = scope.hands_back or any(self.holds(r, scope) for r in scope.returns)
        if hands_back != scope.hands_back or not gives <= scope.gives:
            scope.hands_back = hands_back
            scope.gives |= gives
            self._again.update(dict.fromkeys(self._callers.get(scope, ())))

    # -------------------------------------------------------- the answer

    def _reads(self, call: ast.Call, scope: Scope) -> bool:
        parses = {f"{READER}.{name}" for name in reader_functions()[0]}
        reached = {f for f in self.carries(call.func, scope) if isinstance(f, str)}
        if reached & parses or (reached - {DOC} and self._is_given_it(call, scope)):
            return True
        return any(
            slot in self.applied and any(isinstance(f, str) and f != DOC for f in self.carries(value, scope))
            for slot, value in self._landings(call, scope)
        )

    def reads(self, rel: str) -> set[tuple[int, int, int, int]]:
        """Where one module reads customer.yaml's settings (``place`` of each call)."""
        return {
            place(call)
            for scope in self.modules[rel].scopes.values()
            for call in scope.calls
            if self._reads(call, scope)
        }
