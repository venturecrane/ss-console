"""Whether a name and birth date printed on a page are the client's: the two comparisons whose.py decides from.

A NAME is the client's only when it holds the client's first name and its last name is the client's
last name, word for word (order free: "Smith, Mary A." and "MARY ANN SMITH" are Mary Ann Smith; a middle
name or initial may be there or not; "Mary Smith-Jones" is not Mary Ann Smith unless the matter records
Smith-Jones as another name of hers). Another name the client is known by (a maiden or married name, from the matter's client
record) counts the same. A printed name that shares the surname but not the first name ("Ann Smith" for
Mary Ann Smith, her mother) is a surname match only, and a page that names more than one person is never
taken as the client's on its name alone.

A BIRTH DATE is compared on what is printed: a two-digit year matches the last two digits of the client's
year (03/04/38 is 1938 for a client born in 1938, never a mismatch for reading as 2038). A four-digit year
is compared whole. A printed birth date in the future is not a mismatch by itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from packs.law_ca.chronology import values

#: Words that join two people in one printed name field.
_SEVERAL = re.compile(r"\s(?:and|&)\s|;|/|\n", re.IGNORECASE)
#: Words that title a person's name ("Mr. Whitcombe"): set aside when asking whether a name is a surname alone.
_TITLES = frozenset({"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "mstr", "master"})
_NUMERIC = re.compile(r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)")


@dataclass(frozen=True)
class Name:
    first: str
    last: tuple[str, ...]  # every word of the last name: ("smith", "jones") for Smith-Jones


def name_of(full: str) -> Name | None:
    """A name of the client as the matter records it: "First Middle Last", or "Last, First Middle"."""
    if "," in full:
        last_part, _, rest = full.partition(",")
        given = values.name_words(rest)
        surname = values.name_words(last_part)
    else:
        parts = full.split()
        given = values.name_words(" ".join(parts[:-1]))
        surname = values.name_words(parts[-1] if parts else "")
    if not given or not surname:
        return None
    return Name(given[0], tuple(surname))


def name_match(printed: str | None, names: list[Name]) -> str | None:
    """``full``, ``surname``, ``several``, ``other``, or None when no name is printed."""
    if not isinstance(printed, str) or not values.name_words(printed):
        return None
    if _SEVERAL.search(printed):
        return "several"
    seen = name_of(printed)
    words = set(values.name_words(printed))
    if seen is not None and any(n.first in words and seen.last == n.last for n in names):
        return "full"
    if any(words & set(n.last) for n in names):
        return "surname"
    return "other"


def names_person(text: str | None, names: list[Name]) -> bool:
    """Whether ``text`` (a provider name, a file name) carries one of ``names`` as a person: the first name next
    to the whole last name, in either order, a middle name between allowed ("Dana Whitcombe file", "Whitcombe,
    Dana M"). One shared word is not a person: "St. Brendan Hospital" for a client named Brendan, "Halvorsen Physical
    Therapy" for a client surnamed Halvorsen. The whole last name alone is a person too, once titles, initials and
    punctuation are set aside ("Whitcombe", "Mr. Whitcombe", "Whitcombe, M."): the patient's own name lifted from a
    page's header as if it were the provider."""
    words = values.name_words(text)
    bare = [w for w in words if w not in _TITLES]
    for n in names:
        last, k = list(n.last), len(n.last)
        if bare == last:
            return True
        for i, w in enumerate(words):
            if w != n.first:
                continue
            if words[max(0, i - k) : i] == last or any(words[j : j + k] == last for j in (i + 1, i + 2)):
                return True
    return False


def born_match(printed: str | None, client_born: str | None, today: date) -> bool | None:
    """Whether a printed birth date is the client's; None when there is nothing to compare."""
    if not isinstance(printed, str) or client_born is None:
        return None
    client = date.fromisoformat(client_born)
    numeric = _NUMERIC.search(printed)
    if numeric is not None:
        month, day, year = int(numeric.group(1)), int(numeric.group(2)), numeric.group(3)
        if len(year) == 2:
            return (month, day, int(year)) == (client.month, client.day, client.year % 100)
        seen = values.date_of(numeric.group(0))
    else:
        seen = values.date_of(printed)
    if seen is None:
        return None
    if date.fromisoformat(seen) > today:
        return None  # a misread or a typo, never by itself someone else's
    return seen == client_born
