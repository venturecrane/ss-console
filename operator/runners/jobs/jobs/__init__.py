"""The old name of ``tasks``: ``import jobs.x`` is the module ``tasks.x`` itself, and ``python -m jobs.x`` runs it.

For the firm's workspace and our tools, which are released apart from the seat and still say ``jobs``. Goes in
piece 5 of docs/plans/product-definition/code-names.md.
"""

import importlib
import importlib.abc
import importlib.util
import sys
from collections.abc import Sequence
from importlib.machinery import ModuleSpec
from types import CodeType, ModuleType

#: Modules whose own name changed too.
_RENAMED = {
    "job_lanes": "work_kinds",
    "lane_takers": "work_kind_takers",
    "lane_proof": "work_kind_proof",
    "lane_proof_cli": "work_kind_proof_cli",
    "lane_fingerprint": "work_kind_fingerprint",
    "lane_memory": "work_kind_memory",
    "job_lock": "task_lock",
    "job_measures": "task_measures",
    "job_notes": "task_notes",
    "demand_lane": "demand_work_kind",
    "drafting_lane": "drafting_work_kind",
    "litigation_lane": "litigation_work_kind",
    "negotiation_lane": "negotiation_work_kind",
    "library_setup_lane": "library_setup_work_kind",
    "workspace_job": "workspace_task",
    "handover_seat": "handed_seat",
    "handover_attach": "handed_attach",
    "handover_tick": "handed_tick",
    "lanes": "work_kind_modules",
}


def _now(name: str) -> str:
    """``jobs.medchron.workspace_job`` as it is called now."""
    return ".".join(["tasks", *(_RENAMED.get(part, part) for part in name.split(".")[1:])])


def _spec(name: str) -> ModuleSpec:
    spec = importlib.util.find_spec(_now(name))
    if spec is None:
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)
    return spec


def _loader(name: str) -> importlib.abc.InspectLoader:
    loader = _spec(name).loader
    assert isinstance(loader, importlib.abc.InspectLoader)
    return loader


class _SameModule(importlib.abc.MetaPathFinder, importlib.abc.InspectLoader):
    def __init__(self) -> None:
        self._specs: dict[str, ModuleSpec | None] = {}

    def find_spec(
        self, fullname: str, path: Sequence[str] | None = None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        name = fullname
        # ``from jobs import job_measures`` asks for ``tasks.job_measures``: the package it was given is ``tasks``.
        if not name.startswith(("jobs.", "tasks.")) or _now(name) == name:
            return None
        real = importlib.util.find_spec(_now(name))
        if real is None:
            return None
        spec = ModuleSpec(name, self, origin=real.origin, is_package=self.is_package(name))
        spec.has_location = real.has_location
        spec.submodule_search_locations = real.submodule_search_locations
        return spec

    def create_module(self, spec: ModuleSpec) -> ModuleType:
        module = importlib.import_module(_now(spec.name))
        self._specs[spec.name] = module.__spec__
        return module

    def exec_module(self, module: ModuleType) -> None:
        # The import system has just written the old name's spec on the one module there is.
        said = module.__spec__
        assert said is not None
        module.__spec__ = self._specs.pop(said.name)

    def is_package(self, fullname: str) -> bool:
        return _spec(fullname).submodule_search_locations is not None

    def get_code(self, fullname: str) -> CodeType | None:
        return _loader(fullname).get_code(_now(fullname))

    def get_source(self, fullname: str) -> str | None:
        return _loader(fullname).get_source(_now(fullname))


sys.meta_path.insert(0, _SameModule())
sys.modules[__name__] = importlib.import_module("tasks")
