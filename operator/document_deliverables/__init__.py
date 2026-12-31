"""The Document Deliverables System (README.md). Each file of it runs, and is imported, by its full name alone. By any other,
as ``python -m support.x`` from in here, it is refused: a rule about an act has one name to know."""

import sys
from os.path import realpath

_at, _here = sys._getframe(), realpath(__file__).removesuffix("__init__.py")
while _at := _at.f_back:
    _file = realpath(_at.f_globals.get("__file__") or "/")
    _name = getattr(_at.f_globals.get("__spec__"), "name", "")
    if _file.startswith(_here) and "/tests/" not in f"/{_file.removeprefix(_here)}" and _name.split(".")[0] != __name__:
        raise ImportError(f"{_file} goes by its full name alone, {__name__}.<name>, from the operator folder")
