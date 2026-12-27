"""The model each paid read on the firm's workspace runs on, named per read: one setting each, in models.toml.

Until 2026-12-11 no workspace run named a model, so each ran on whatever the agent program chose for the
credential it had. Each is named explicitly; a change of tier is a change to that table. A call key with no
entry is refused (``of``), so a new read cannot start without a named model.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

#: Every read's model, by its call key (models.toml beside this file).
MODELS: dict[str, str] = dict(
    tomllib.loads((Path(__file__).resolve().parent / "models.toml").read_text(encoding="utf-8"))["models"]
)


def of(call_key: str) -> str:
    """The model a run under ``call_key`` runs on; KeyError for a run no setting names."""
    return MODELS[call_key]


__all__ = ["MODELS", "of"]
