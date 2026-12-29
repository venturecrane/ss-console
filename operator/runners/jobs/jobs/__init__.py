"""The old name of ``tasks``: ``import jobs.x`` is the module ``tasks.x`` itself, and ``python -m jobs.x`` runs it.

For the firm's workspace and our tools, which are released apart from the seat and still say ``jobs``. Goes in
piece 5 of docs/plans/product-definition/code-names.md.
"""

import importlib
import importlib.abc
import importlib.util
import sys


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
}


def _now(name):
    """``jobs.medchron.workspace_job`` as it is called now."""
    return ".".join(["tasks", *(_RENAMED.get(part, part) for part in name.split(".")[1:])])


class _SameModule(importlib.abc.MetaPathFinder, importlib.abc.InspectLoader):
    def find_spec(self, name, path=None, target=None):
        # ``from jobs import job_measures`` asks for ``tasks.job_measures``: the package it was given is ``tasks``.
        if not name.startswith(("jobs.", "tasks.")) or _now(name) == name:
            return None
        real = importlib.util.find_spec(_now(name))
        if real is None:
            return None
        spec = importlib.util.spec_from_loader(name, self, origin=real.origin, is_package=self.is_package(name))
        spec.has_location = real.has_location
        spec.submodule_search_locations = real.submodule_search_locations
        return spec

    def create_module(self, spec):
        module = importlib.import_module(_now(spec.name))
        self._specs = {**getattr(self, "_specs", {}), spec.name: module.__spec__}
        return module

    def exec_module(self, module):
        # The import system has just written the old name's spec on the one module there is.
        module.__spec__ = self._specs.pop(module.__spec__.name)

    def is_package(self, name):
        return importlib.util.find_spec(_now(name)).submodule_search_locations is not None

    def get_code(self, name):
        return importlib.util.find_spec(_now(name)).loader.get_code(_now(name))

    def get_source(self, name):
        return importlib.util.find_spec(_now(name)).loader.get_source(_now(name))


sys.meta_path.insert(0, _SameModule())
sys.modules[__name__] = importlib.import_module("tasks")
