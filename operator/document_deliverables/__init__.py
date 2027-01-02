"""The Document Deliverables System (README.md): its Coordinator and Supervisor, on a firm's ops workspace."""

import sys as _sys
from os.path import realpath as _real

#: The python an agent is told to run the one tool with, as settings.json allows it: the venv ops-machine/run makes.
PYTHON = "runners/tasks/.venv/bin/python"

# Each file here, its tests apart, runs and is imported by its full name alone, so a rule in settings.json has one to know.
_at, _here = _sys._getframe(), _real(__file__).removesuffix("__init__.py")
while _at := _at.f_back:
    _file, _name = _real(_at.f_globals.get("__file__") or "/"), getattr(_at.f_globals.get("__spec__"), "name", "")
    if _file.startswith(_here) and "/tests/" not in f"/{_file[len(_here) :]}" and _name.split(".")[0] != __name__:
        raise ImportError(f"{_file} goes by its full name alone, {__name__}.<name>, from the operator folder")
