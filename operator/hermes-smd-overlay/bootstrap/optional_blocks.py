"""The optional blocks of customer.yaml whose rules each have a module of their own, checked together."""

from __future__ import annotations

from typing import Any

from bootstrap import document_readers, drafting_cost_limit, sender_enrollment_rules

_BLOCKS = (sender_enrollment_rules, drafting_cost_limit, document_readers)


def errors_for(cfg: dict[str, Any]) -> list[str]:
    """Every rule those blocks break, block by block."""
    return [error for block in _BLOCKS for error in block.errors_for(cfg)]


__all__ = ["errors_for"]
