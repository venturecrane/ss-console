"""The flag classes the visit check holds on and asks a paid repair for, by name.

A leaf: it imports nothing. Two readers need these names, the visit check stage
(``stages/visit_check.py``) and the firm config's validator
(``medchron/config.py``, ``levers.visit_check_hold`` / ``levers.visit_repair_on``).
The validator used to import them from the stage, whose import chain reaches the
seat's connector and needs httpx; the firm-inputs publish check runs
``config.load`` with pyyaml alone, so a one-line budget change could not be
published (2026-12-06). Keeping the names here keeps the config check light.
"""

from __future__ import annotations

#: The classes a firm may set to hold (``levers.visit_check_hold``): a citation
#: of a page not the visit's; a number on no kept page of the visit; a visit
#: with more than one entry or a non-history visit with none; a negation; a
#: positive finding the cited pages state only negated; coverage misses over
#: ``visit_check_max_misses``. A class not held is reported, never held.
HOLD_CLASSES = ("citation", "number", "repeats", "negation", "finding", "coverage")
HOLD_LEVER = "visit_check_hold"
DEFAULT_HOLD = ("citation", "number", "repeats")
#: The flags that ask the model for a paid repair (``levers.visit_repair_on``); the others are recorded and
#: reported and never asked about. 2026-12-05: under the fact-list writer the coverage rule asked back what the
#: list leaves out on purpose and lengthened correct entries (105 repairs on one real task, most for coverage
#: or a finding); then 100 of 102 were for negation, 9 of 10 sampled false. So by default only a wrong citation
#: or number, or an entry over its ceiling, is. A ``bare_number`` (on another page only) is of the number class.
REPAIR_CLASSES = ("citation", "number", "negation", "finding", "coverage", "length")
REPAIR_LEVER = "visit_repair_on"
DEFAULT_REPAIR_ON = ("citation", "number", "length")
