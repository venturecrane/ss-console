"""Finding the kinds of work: every ``*/kind.toml`` under the given roots.

The runner holds only declarations; it never imports a plug-in. ``load_plugin``
is used by the step's child process, which loads plugin.py by path under a
private module name, so two kinds' plug-ins never collide and no plug-in is
reachable as an ordinary import.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from document_deliverables.runs.core.declaration import DeclarationError, KindDecl, load


@dataclass(frozen=True)
class Kind:
    decl: KindDecl
    dir: Path

    @property
    def plugin_path(self) -> Path:
        return self.dir / self.decl.plugin

    @property
    def module_name(self) -> str:
        return private_module_name(self.dir, self.decl.kind, self.decl.version)


@dataclass(frozen=True)
class Refused:
    dir: Path
    code: str
    detail: str
    kind: str | None = None


def plugin_problem(kind_dir: Path, plugin: str) -> tuple[str, str] | None:
    """(code, detail) when ``plugin`` is not a plain file of the kind's own directory.

    A kind runs only code that ships beside its declaration: a path, a parent
    reference, or a link that leads outside the directory would let one
    declaration load code from anywhere.
    """
    if "/" in plugin or "\\" in plugin or ".." in plugin or not plugin:
        return "plugin_outside_kind", f"plugin {plugin!r} is not a file name in {kind_dir}"
    path = kind_dir / plugin
    if not path.is_file():
        return "plugin_missing", plugin
    if path.resolve().parent != kind_dir.resolve():
        return "plugin_outside_kind", f"plugin {plugin!r} resolves to {path.resolve()}, outside {kind_dir}"
    return None


class Registry:
    def __init__(self, roots: Sequence[Path]) -> None:
        self.roots = tuple(Path(r) for r in roots)
        self._kinds: dict[str, Kind] = {}
        self.refused: list[Refused] = []
        self.scan()

    def scan(self) -> None:
        found: dict[str, list[Kind]] = {}
        refused: list[Refused] = []
        for root in self.roots:
            for toml in sorted(root.glob("*/kind.toml")):
                try:
                    decl = load(toml)
                except DeclarationError as exc:
                    refused.append(Refused(toml.parent, exc.code, exc.detail))
                    continue
                problem = plugin_problem(toml.parent, decl.plugin)
                if problem is not None:
                    refused.append(Refused(toml.parent, problem[0], problem[1], decl.kind))
                    continue
                found.setdefault(decl.kind, []).append(Kind(decl, toml.parent))
        kinds: dict[str, Kind] = {}
        for name, candidates in found.items():
            if len(candidates) == 1:
                kinds[name] = candidates[0]
                continue
            # Neither wins: which one ran would depend on directory order, so both are refused.
            dirs = ", ".join(str(k.dir) for k in candidates)
            refused += [Refused(k.dir, "duplicate_kind", f"{name} is declared in {dirs}", name) for k in candidates]
        self._kinds, self.refused = kinds, refused

    def get(self, kind: str) -> Kind | None:
        return self._kinds.get(kind)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._kinds))


def private_module_name(kind_dir: Path, kind: str, version: int) -> str:
    digest = hashlib.sha256(str(kind_dir.resolve()).encode()).hexdigest()[:12]
    safe = "".join(c if c.isalnum() else "_" for c in kind)
    return f"_workrunner_kind_{safe}_{version}_{digest}"


def load_plugin(path: Path, module_name: str) -> ModuleType:
    """Load a plug-in file by path. It must define run_step and check_step."""
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load a plug-in from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    for name in ("run_step", "check_step"):
        if not callable(getattr(module, name, None)):
            raise ImportError(f"{path} defines no {name}()")
    return module
