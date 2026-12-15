"""The renderer's firm style keys a formatting item or a firm's layout rule may set, and their check.

One home for the keys (``drafting-firm.yaml`` ``format.layout.<class>``, brief-format's schema): the
firm's standing layout rules (``firm_rules``) and an attorney's formatting ask both check a value here.
"""

from __future__ import annotations

import re
from typing import Any

#: The renderer's firm style keys a formatting item may set
#: (``drafting-firm.yaml`` ``format.layout.<class>``, brief-format's schema).
LAYOUT_KEYS: dict[str, tuple[Any, Any, Any]] = {
    "line_spacing": (float, 1.0, 3.0),
    "heading_line_spacing": (float, 1.0, 3.0),
    # Exact points; each wins over its multiple (a body at exact 24 pt is a
    # 12 pt brief double spaced; its headings then take 24 pt too).
    "line_spacing_pt": (float, 6.0, 72.0),
    "heading_line_spacing_pt": (float, 6.0, 72.0),
    "heading_space_before_pt": (float, 0.0, 48.0),
    "heading_space_after_pt": (float, 0.0, 48.0),
    "table_font_pt": (float, 8.0, 20.0),
    "table_border_pt": (float, 0.0, 6.0),
    "table_header_fill": (str, None, None),
    "table_total_fill": (str, None, None),
    # The first page and signature block (briefpage.py, frontpage.py).
    "front_single_spaced": (bool, None, None),
    "front_attorney_gap_lines": (int, 0, 10),
    "front_court_gap_lines": (int, 0, 10),
    "front_caption_gap_lines": (int, 0, 10),
    "caption_rule_below": ("rule", None, None),
    "signature_date_beside": (bool, None, None),
    "signature_single_spaced": (bool, None, None),
    "signature_gap_lines": (int, 0, 10),
    # Lettered subparts of a form interrogatory response, in inches (subparts.py).
    "subpart_indent_in": (float, 0.0, 3.0),
}
_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")


def layout_problems(layout: Any) -> list[str]:
    if not isinstance(layout, dict) or not layout:
        return ["a formatting item carries params.layout, a non-empty object"]
    out = []
    for k, v in layout.items():
        spec = LAYOUT_KEYS.get(k)
        if spec is None:
            out.append(f"layout key {k!r} is not one of {sorted(LAYOUT_KEYS)}")
            continue
        typ, lo, hi = spec
        if typ is str:
            if not (isinstance(v, str) and _HEX.match(v)):
                out.append(f"layout {k} is a six-digit RRGGBB colour")
        elif typ is bool:
            if not isinstance(v, bool):
                out.append(f"layout {k} is true or false")
        elif typ == "rule":
            if not (isinstance(v, bool) or v == "left"):
                out.append(f'layout {k} is true, false or "left" (ending at the caption\'s vertical line)')
        elif typ is int:
            if not (isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi):
                out.append(f"layout {k} is a whole number from {lo} to {hi}")
        elif not (isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= float(v) <= hi):
            out.append(f"layout {k} is a number from {lo} to {hi}")
    return out
