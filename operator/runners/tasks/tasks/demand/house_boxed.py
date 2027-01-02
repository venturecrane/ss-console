"""The paragraph kinds of the firm's BOXED demand layout.

The layout's reference is the firm's own letter with every word of client content
removed and one prototype of each kind left behind, tagged ``PROTO:<kind>``;
``library_setup/demand_make.py`` makes it and reads the kinds from here.
"""

from __future__ import annotations


KINDS = (
    "date",
    "mail",
    "addr",
    "re_first",
    "re_line",
    "banner",
    "salute",
    "lead",
    "box999",
    "subhead",
    "minorhead",
    "section",
    "body",
    "bullet",
    "quote",
    "note",
    "providers",
    "specials",
    "future",
    "valediction",
    "signfirm",
    "signscript",
    "signname",
    "initials",
    "enclosures",
    "exh_head",
    "exh_item",
)
