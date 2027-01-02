"""The paragraph kinds of the firm's NUMBERED demand layout.

The layout's reference is the firm's own letter with every word of client content
removed and one prototype of each kind left behind, tagged ``PROTO:<kind>``;
``library_setup/demand_make.py`` makes it and reads the kinds from here.
"""

from __future__ import annotations


KINDS = (
    "date",
    "mail",
    "addr",
    "re",
    "banner",
    "banner_sub",
    "banner_note",
    "salute",
    "lead",
    "section",
    "subhead",
    "body",
    "callout",
    "quote",
    "note",
    "bullet",
    "bullet2",
    "numbered",
    "kv",
    "summary",
    "grid",
    "chronology",
    "specials",
    "future",
    "causation",
    "sign",
    "signfirm",
    "signscript",
    "signname",
    "exh_head",
    "exh_intro",
    "exhibits",
    "exh_sub",
    "exh_item",
)
