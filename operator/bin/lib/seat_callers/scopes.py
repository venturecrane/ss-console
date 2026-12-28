"""One module as names: its functions, what each binds, returns and calls, and what it imports.

The syntax half of ``provenance``, which follows customer.yaml through these.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class Class:
    """A class of the tree, built by calling it."""

    rel: str
    name: str


def place(call: ast.Call) -> tuple[int, int, int, int]:
    """Where a call is written. Its start alone is not enough: ``load(x).get(y)`` starts where ``load(x)`` does."""
    return call.lineno, call.col_offset, call.end_lineno or 0, call.end_col_offset or 0


@dataclass(eq=False)
class Scope:
    """One function, or a module's own code (``node`` None)."""

    rel: str
    qualname: str
    node: FunctionNode | None
    outer: Scope | None
    owner: str | None  # the class a method belongs to
    holds: set[str] = field(default_factory=set)
    binds: list[tuple[list[ast.expr], ast.expr]] = field(default_factory=list)
    returns: list[ast.expr] = field(default_factory=list)
    calls: list[ast.Call] = field(default_factory=list)
    hands_back: bool = False
    carries: dict[str, set[Fact]] = field(default_factory=dict)  # a name here -> what it is
    gives: set[Fact] = field(default_factory=set)  # what its return value is


#: What a value is: DOC, LOAD, a function of the shared reader, or a function or class of the tree.
Fact = str | Scope | Class
#: Where a value lands: a function's parameter, or a class's attribute (file, class, name).
Slot = tuple[Scope, str] | tuple[str, str, str]


@dataclass(eq=False)
class Module:
    rel: str
    scopes: dict[str, Scope] = field(default_factory=dict)
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    says: dict[str, str] = field(default_factory=dict)  # local name -> the full name it was imported as
    classes: dict[str, list[str]] = field(default_factory=dict)  # class -> its annotated fields, in order


def nodes(scope: Scope, body: list[ast.stmt], module: Module) -> None:
    """Sort one scope's code into bindings, returns and calls; each function below it is its own scope."""
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, FunctionNode):
            _function(node, scope, module, None)
            stack += [*node.decorator_list, *node.args.defaults, *[d for d in node.args.kw_defaults if d]]
            continue
        if isinstance(node, ast.ClassDef):
            module.classes[node.name] = [
                b.target.id for b in node.body if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name)
            ]
            for sub in node.body:
                if isinstance(sub, FunctionNode):
                    _function(sub, scope, module, node.name)
                else:
                    stack.append(sub)
            continue
        scope.binds += _bindings(node)
        if isinstance(node, ast.Return) and node.value is not None:
            scope.returns.append(node.value)
        if isinstance(node, ast.Call):
            scope.calls.append(node)
        stack += ast.iter_child_nodes(node)


def _function(node: FunctionNode, outer: Scope, module: Module, owner: str | None) -> None:
    prefix = f"{outer.qualname}." if outer.node else ""
    qualname = prefix + (f"{owner}." if owner else "") + node.name
    scope = Scope(module.rel, qualname, node, outer, owner or outer.owner)
    module.scopes[qualname] = scope
    a = node.args
    positional = [*a.posonlyargs, *a.args]
    for p, default in (
        *zip(positional[len(positional) - len(a.defaults) :], a.defaults),
        *zip(a.kwonlyargs, a.kw_defaults),
    ):
        if default is not None:
            scope.binds.append(([ast.Name(p.arg)], default))
    nodes(scope, node.body, module)


def params_of(node: FunctionNode) -> list[str]:
    a = node.args
    return [p.arg for p in (*a.posonlyargs, *a.args, *a.kwonlyargs)]


def _bindings(node: ast.AST) -> list[tuple[list[ast.expr], ast.expr]]:
    if isinstance(node, ast.Assign):
        return [pair for t in node.targets for pair in _unpacked(t, node.value)]
    if isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and node.value is not None:
        return [([node.target], node.value)]
    if isinstance(node, ast.withitem) and node.optional_vars is not None:
        return [([node.optional_vars], node.context_expr)]
    if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
        return [(_names(node.target), node.iter)]
    return []


def _names(target: ast.expr) -> list[ast.expr]:
    return list(target.elts) if isinstance(target, ast.Tuple | ast.List) else [target]


def _unpacked(target: ast.expr, value: ast.expr) -> list[tuple[list[ast.expr], ast.expr]]:
    names = _names(target)
    if len(names) > 1 and isinstance(value, ast.Tuple | ast.List) and len(value.elts) == len(names):
        return [([n], v) for n, v in zip(names, value.elts)]
    return [(names, value)]


def _in_tree(dotted: str, near: str, tree: dict[str, str], roots: list[str]) -> str | None:
    """The tracked file a dotted module name reaches, from beside ``near`` or from an import root."""
    tail = dotted.replace(".", "/")
    for root in [near, *roots]:
        for rel in (f"{root}/{tail}.py", f"{root}/{tail}/__init__.py"):
            if rel in tree:
                return rel
    return None


def imports_of(module: Module, code: ast.Module, tree: dict[str, str], roots: list[str]) -> None:
    here = module.rel.rsplit("/", 1)[0]
    for node in ast.walk(code):
        if isinstance(node, ast.Import):
            for a in node.names:
                module.says[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
                found = _in_tree(a.name, here, tree, roots)
                if found and (a.asname or "." not in a.name):
                    module.imports[a.asname or a.name] = (found, None)
        elif isinstance(node, ast.ImportFrom):
            base, where = here, roots
            if node.level:
                base, where = "/".join(here.split("/")[: len(here.split("/")) - node.level + 1]), []
            package = f"{base}/__init__.py"
            source = _in_tree(node.module, base, tree, where) if node.module else package if package in tree else None
            for a in node.names:
                module.says[a.asname or a.name] = f"{node.module}.{a.name}" if node.module else a.name
                whole = _in_tree(f"{node.module}.{a.name}" if node.module else a.name, base, tree, where)
                if whole:
                    module.imports[a.asname or a.name] = (whole, None)
                elif source:
                    module.imports[a.asname or a.name] = (source, a.name)


__all__ = ["Class", "Fact", "FunctionNode", "Module", "Scope", "Slot", "imports_of", "nodes", "params_of", "place"]
