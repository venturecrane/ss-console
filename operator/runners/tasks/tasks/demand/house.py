"""The paragraph kinds of the firm's house demand layout.

The layout's reference is the firm's own letter with every word of client content
removed and one prototype of each kind left behind, tagged ``PROTO:<kind>``;
``library_setup/demand_make.py`` makes it and reads the kinds from here.
``FRONT_KEYS`` are the values the letter's front matter carries.
"""

from __future__ import annotations


KINDS = (
    "date",
    "blank",
    "attn",
    "re_first",
    "re_line",
    "banner",
    "salute",
    "body",
    "heading",
    "icd",
    "subhead",
    "bullet",
    "quote",
    "totalhead",
    "specials",
    "demand",
    "sign",
    "signfirm",
    "exh_head",
    "exh_intro",
    "exh_item",
)
FRONT_KEYS = ("date", "attn", "client", "insured", "claim", "dol", "banner", "expires", "salutation", "signer")
