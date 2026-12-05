"""The words a court paper prints around a person's or a party's name, in one
place: a party's role on the caption, the small words between names, a
company's suffix, a generational suffix and a person's title.

Every reader that sets these words aside when it reads a name builds its own
set from the groups here plus the words only it needs, so a word added to a
group reaches every reader at once (2026-12-04: the same words were kept in
about nine separate lists). Lower case, no punctuation: each reader compares a
word lowered and stripped of its stop.

The Smokeball connector (``operator/connectors/smokeball``) is a separate
install and keeps its own generational suffixes in ``matter_resolution``.
"""

from __future__ import annotations

#: The two sides of an ordinary caption, singular.
SIDES = frozenset({"plaintiff", "defendant"})
#: The two sides with their plurals.
ROLES = SIDES | frozenset({"plaintiffs", "defendants"})
#: Every role a caption's party line may print, with "cross" of "cross-complainant".
CAPTION_ROLES = ROLES | frozenset(
    "cross petitioner petitioners respondent respondents appellant appellants claimant claimants "
    "complainant complainants intervenor intervenors".split()
)
#: The small words a caption prints between and before names.
JOINERS = frozenset("the of a an and".split())
#: A company's suffix ("l c" is "L.C." read as two words).
CORPORATE = frozenset("inc llc l c corp corporation co company ltd lp llp pc".split())
#: Words after a person's name that are no part of the surname.
GENERATIONAL = frozenset("jr sr ii iii iv".split())
#: A person's title before a surname ("Mr. Smith").
TITLES = frozenset("mr mrs ms miss dr".split())
