"""The model every agent run of a drafting job runs on, named per step: one setting each, in models.toml.

Until 2026-12-11 no workspace run named a model, so each ran on whatever the agent program chose for the
credential it had (the teardown of that day: "no model is named on any workspace run"). Each run is now
named explicitly, set to what it ran on (models.toml says which and why). No step changes tier here; a
change of tier is a change to that table.

Keyed by the run's call key, as documents/job.py and documents/revise/flow.py ask for runs. A call key with
no entry is refused (``of``), so a new run cannot start without a named model.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

#: Every drafting run's model, by its call key (models.toml beside this file).
MODELS: dict[str, str] = dict(
    tomllib.loads((Path(__file__).resolve().parent / "models.toml").read_text(encoding="utf-8"))["models"]
)


def of(call_key: str) -> str:
    """The model a run under ``call_key`` runs on; KeyError for a run no setting names."""
    return MODELS[call_key]


__all__ = ["MODELS", "of"]
