"""``tasks`` for a caller with only this folder on its path (the firm's workspace, until its own piece): the package
beside this one, itself. Not in the wheel, where ``tasks`` is installed by name."""

from pathlib import Path

__file__ = str(Path(__file__).resolve().parents[2] / "tasks" / "tasks" / "__init__.py")
__path__ = [str(Path(__file__).parent)]
exec(compile(Path(__file__).read_text(encoding="utf-8"), __file__, "exec"))  # noqa: S102 - our own package beside this one
