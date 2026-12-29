"""``tasks`` for a caller with only this folder on its path (the firm's workspace, until its own piece): the package
beside this one, itself. Not in the wheel, where ``tasks`` is installed by name."""

import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[2] / "tasks" / "tasks"
_spec = spec_from_file_location(__name__, _PACKAGE / "__init__.py", submodule_search_locations=[str(_PACKAGE)])
assert _spec is not None and _spec.loader is not None
sys.modules[__name__] = _package = module_from_spec(_spec)
_spec.loader.exec_module(_package)
