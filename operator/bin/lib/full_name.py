"""What ``document_deliverables/__init__.py`` asks as the package loads: each of its files runs, and is imported, by its full
name alone. By any other, as ``python -m support.x`` from inside the folder, it is refused, so a rule about an act
(``document_deliverables/settings.json``) has one name to know. It lies here because it is no part of the Coordinator or
of what the Coordinator calls, whose size the package's own test holds.
"""

from __future__ import annotations

import sys
from os.path import realpath

#: This run's python, as ``settings.json`` allows it: the venv ops-machine/run chose, or the one before it.
PYTHON = f"runners/{'jobs' if '/runners/jobs/' in sys.executable else 'tasks'}/.venv/bin/python"


def by_full_name_only(package: str, init: str) -> None:
    """Raises ImportError when a file of the package, its tests apart, is among those loading it by another name."""
    at, here = sys._getframe(), realpath(init).removesuffix("__init__.py")
    while at := at.f_back:
        file = realpath(at.f_globals.get("__file__") or "/")
        name = getattr(at.f_globals.get("__spec__"), "name", "")
        if file.startswith(here) and "/tests/" not in f"/{file.removeprefix(here)}" and name.split(".")[0] != package:
            raise ImportError(f"{file} goes by its full name alone, {package}.<name>, from the operator folder")
