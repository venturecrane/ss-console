"""The system prompts kept as package data: the whose-page look (``stages/whose_page``), which the drafting
lane's exhibit reads still ask. The chronology run's own prompts went with its seat run (2026-12-12): the
firm's workspace makes every chronology (packs/law_ca/chronology)."""

from __future__ import annotations

from importlib import resources


def raw(name: str) -> str:
    """The prompt file as authored."""
    return resources.files(__name__).joinpath(f"{name}.md").read_text(encoding="utf-8")


__all__ = ["raw"]
