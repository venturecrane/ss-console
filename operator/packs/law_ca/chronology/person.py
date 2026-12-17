"""Whether a name and birth date printed on a page are the client's: the two comparisons whose.py decides from.

A NAME is the client's only when it holds the client's first name and its last name is the client's
last name, word for word (order free: "Smith, Mary A." and "MARY ANN SMITH" are Mary Ann Smith; a middle
name or initial may be there or not; a title, a suffix and anything holding a digit, such as a record number, are
set aside: "SMITH MARY ANN JR MRN 4521" is her too; "Mary Smith-Jones" is not Mary Ann Smith unless the matter records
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


#: A generational suffix as printed, and the one value it stands for: part of who a person is (a father and son
#: in the same crash differ by it), so it must agree whenever either name prints one.
_GENERATIONS = {"jr": "jr", "junior": "jr", "jnr": "jr", "sr": "sr", "senior": "sr", "snr": "sr", "ii": "ii",
                "2nd": "ii", "iii": "iii", "3rd": "iii", "iv": "iv", "4th": "iv", "vi": "vi"}  # fmt: skip
#: Professional credentials: a name carrying one is a clinician's ("Mary Smith MD", "Mary Smith PA-C"), never the
#: patient's. A credential word that is part of the client's own name ("Do" as a surname) does not count.
_CREDENTIALS = frozenset({"md", "do", "pa", "pac", "np", "dc", "rn", "lpn", "lvn", "dpt", "otr", "dds", "dmd", "phd",
                          "psyd", "fnp", "aprn", "crna", "cnm", "dnp", "lcsw", "lmft", "mph", "facs", "esq"})  # fmt: skip


@dataclass(frozen=True)
class Name:
    first: str
    last: tuple[str, ...]  # every word of the last name: ("smith", "jones") for Smith-Jones
    generation: str = ""  # "jr", "sr", "ii"...: "" when the name prints none


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[\s,;()\[\]]+", text) if t]


def _generations(text: str) -> set[str]:
    """The generational suffixes a printed name holds, each as the one value it stands for."""
    found = {_GENERATIONS.get(t.lower().strip(".")) for t in _tokens(text)}
    return {g for g in found if g}


def _groups(text: str) -> list[list[str]]:
    """A printed name's words, one group per printed word ("Garcia-Lopez" is one group of two): titles,
    generational suffixes, initials and anything holding a digit ("MRN", "4455", "(F)") set aside."""
    out = []
    for token in _tokens(text):
        if any(c.isdigit() for c in token) or token.lower().strip(".") in _GENERATIONS:
            continue
        words = [w for w in values.name_words(token) if w not in _TITLES]
        if words:
            out.append(words)
    return out


def name_of(full: str) -> Name | None:
    """A name of the client as the matter records it: "First Middle Last", or "Last, First Middle"."""
    if "," in full:
        last_part, _, rest = full.partition(",")
        given = [w for g in _groups(rest) for w in g]
        surname = [w for g in _groups(last_part) for w in g]
    else:
        groups = _groups(full)
        given = [w for g in groups[:-1] for w in g]
        surname = groups[-1] if groups else []
    if not given or not surname:
        return None
    return Name(given[0], tuple(surname), min(_generations(full), default=""))


def _runs(groups: list[list[str]], last: tuple[str, ...]) -> list[tuple[int, int]]:
    """Every place the whole last name is printed as words of its own: (first group, last group) of each, one
    hyphenated word or several words in a row, never part of a longer hyphenated surname."""
    out = []
    for i in range(len(groups)):
        run: list[str] = []
        for j in range(i, len(groups)):
            run += groups[j]
            if len(run) >= len(last):
                break
        if tuple(run) == last:
            out.append((i, j))
    return out


def _full(printed: str, groups: list[list[str]], name: Name, run: tuple[int, int]) -> bool:
    """The name printed once is hers: her first name among the other words, the same generation (or none on either
    side), and with a comma, nothing but her last name before it ("Smith, Mary"; "Mary Smith, John Doe" is not)."""
    i, j = run
    rest = {w for g in groups[:i] + groups[j + 1 :] for w in g}
    if name.first not in rest or _generations(printed) != ({name.generation} - {""}):
        return False
    if "," not in printed:
        return True
    return tuple(w for g in _groups(printed.partition(",")[0]) for w in g) == name.last


def name_match(printed: str | None, names: list[Name]) -> str | None:
    """``full``, ``surname``, ``several``, ``other``, or None when no name is printed. Word order is free:
    "WHITCOMBE DANA M", "Whitcombe, Dana" and "DANA WHITCOMBE MRN 4455" are all Dana Whitcombe. A last name
    printed twice ("Mary Smith, John Smith") is two people; a credential makes the name a clinician's. Missing a
    match is safer than a false one: a page left out is listed for the attorney, a wrong page is not."""
    if not isinstance(printed, str) or not values.name_words(printed):
        return None
    if _SEVERAL.search(printed):
        return "several"
    groups = _groups(printed)
    words = {w for g in groups for w in g}
    runs = [(n, _runs(groups, n.last)) for n in names]
    if any(len(r) > 1 for _, r in runs):
        return "several"
    if any(words & (_CREDENTIALS - {n.first, *n.last}) for n in names):
        return "other"
    if any(r and _full(printed, groups, n, r[0]) for n, r in runs):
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
