"""The callables of the code rows of control/checklist.toml, by the names it gives them. Each is written in
control/items/."""

from __future__ import annotations

from control.items.code_look import exhibit_covers, layout, table_rows
from control.items.code_pack import pack_rules, pack_rules_past_fixing
from control.items.code_result import (
    changed_elsewhere,
    folder,
    no_new_message,
    not_already_held,
    reply_names_files,
    result_form,
    revision_base,
)
from control.items.code_words import (
    other_details,
    other_persons_page,
    our_marks,
    quotes,
    social_security,
    totals,
    walled,
)

__all__ = [
    "changed_elsewhere",
    "exhibit_covers",
    "folder",
    "layout",
    "no_new_message",
    "not_already_held",
    "other_details",
    "other_persons_page",
    "our_marks",
    "pack_rules",
    "pack_rules_past_fixing",
    "quotes",
    "reply_names_files",
    "result_form",
    "revision_base",
    "social_security",
    "table_rows",
    "totals",
    "walled",
]
