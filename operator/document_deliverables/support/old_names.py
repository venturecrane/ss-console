"""An old package's name as the package it is now: ``import eight.tool`` is the module ``document_deliverables.tool``
itself, and ``python -m eight.tool`` runs it.

For what was begun before a workspace pulled the move and goes on after it: an agent's session whose instructions say
the old command, a run whose driver starts its next step by the old name. The three old packages each hold one call of
``stand_in``. Goes in slice F of docs/plans/product-definition/code-names.md, with them.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys
from collections.abc import Sequence
from importlib.machinery import ModuleSpec
from types import CodeType, ModuleType


class _SameModule(importlib.abc.MetaPathFinder, importlib.abc.InspectLoader):
    """First on ``sys.meta_path``, so an old folder a pull left behind (its ``__pycache__``) is never looked in."""

    def __init__(self, old: str, new: str) -> None:
        self.old, self.new = old, new
        self._specs: dict[str, ModuleSpec | None] = {}

    def _now(self, name: str) -> str:
        return self.new + name[len(self.old) :]

    def _spec(self, name: str) -> ModuleSpec:
        spec = importlib.util.find_spec(self._now(name))
        if spec is None:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return spec

    def _loader(self, name: str) -> importlib.abc.InspectLoader:
        loader = self._spec(name).loader
        assert isinstance(loader, importlib.abc.InspectLoader)
        return loader

    def find_spec(
        self, fullname: str, path: Sequence[str] | None = None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        if not fullname.startswith(self.old + "."):
            return None
        real = importlib.util.find_spec(self._now(fullname))
        if real is None:
            return None
        spec = ModuleSpec(fullname, self, origin=real.origin, is_package=real.submodule_search_locations is not None)
        spec.has_location = real.has_location
        spec.submodule_search_locations = real.submodule_search_locations
        return spec

    def create_module(self, spec: ModuleSpec) -> ModuleType:
        module = importlib.import_module(self._now(spec.name))
        self._specs[spec.name] = module.__spec__
        return module

    def exec_module(self, module: ModuleType) -> None:
        # The import system has just written the old name's spec on the one module there is.
        said = module.__spec__
        assert said is not None
        module.__spec__ = self._specs.pop(said.name)

    def is_package(self, fullname: str) -> bool:
        return self._spec(fullname).submodule_search_locations is not None

    def get_code(self, fullname: str) -> CodeType | None:
        return self._loader(fullname).get_code(self._now(fullname))

    def get_source(self, fullname: str) -> str | None:
        return self._loader(fullname).get_source(self._now(fullname))


def stand_in(old: str, new: str) -> None:
    """The package ``old``, and everything under it, is the package ``new``. Called by ``old``'s own ``__init__``."""
    sys.meta_path.insert(0, _SameModule(old, new))
    sys.modules[old] = importlib.import_module(new)
