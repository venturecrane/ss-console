"""The words of a caption value: which piece is a party's name, which is a
description ("a public entity"), a fictitious defendant ("DOES 1-50") or a
corporate suffix, and the parties a value names when it splits cleanly
(``entities``). Read by ``parties`` (the request's parties) and its
record-backed split; moved out of ``parties`` unchanged (2026-12-03, the
module-size ceiling)."""

from __future__ import annotations

import re


#: "DOES 1 through 50", "Does 1 - 100", "ROES 1 to 10": fictitious defendants, never a party served.
_DOE_RANGE = r"(?:does?|roes?)\s+\d+\s*(?:-|–|to|through|thru)\s*\d+\b"
_FICTITIOUS = re.compile(r"(?i)^(?:and\s+)?" + _DOE_RANGE)
#: The same entry after "and" inside one comma piece ("BETA LLC and DOES 1-25"): cut, never a party.
_FICTITIOUS_TAIL = re.compile(r"(?i)\s+and\s+" + _DOE_RANGE + r".*$")
#: What a caption prints after a name, describing it ("a public entity", "inclusive").
_DESCRIBES = re.compile(r"(?i)^(?:inclusive\b|et\s+al\b|individually\b|jointly\b|erroneously\b|sued\s+as\b)")


#: "a public entity", "an individual", "a California corporation": an a/an piece
#: is a description only when it ends in a description word. "A PLUS TOWING" and
#: "AN EXAMPLE SERVICES CORP" are parties (review, 2026-12-03: both were dropped).
_A_DESCRIBES = re.compile(
    r"(?i)^an?\s+(?:[\w.'&-]+\s+){0,5}?(?:entity|entities|corporation|individual|individuals|company|partnership"
    r"|municipality|proprietorship|association|minor|unknown)\b[\s.,;]*$"
)


def _describes(text: str) -> bool:
    """A description a caption prints after a name; an a/an piece naming an
    entity word before its description word ("AN EXAMPLE SERVICES CORPORATION")
    is a party, never a description."""
    t = text.strip()
    if _DESCRIBES.match(t):
        return True
    if not _A_DESCRIBES.match(t):
        return False
    return not any(w in _ENTITY for w in _words_all(t)[1:-1])


#: A corporate suffix printed after a comma ("Smith and Sons, Inc."): part of the name before it.
_SUFFIX = re.compile(r"(?i)^(?:inc|llc|l\.l\.c|corp|corporation|co|ltd|lp|llp|pc|p\.c|n\.a)\.?$")
#: A jurisdiction a caption may print after an agency's name, or as a party of its own: code cannot tell.
_QUALIFIER = re.compile(r"(?i)^(?:the\s+)?(?:state|county|city|commonwealth|territory)\s+of\s+\S")
#: Words that make one word, or one phrase, a whole entity name.
_ENTITY = frozenset(
    "city county district state department board authority agency commission school college university hospital "
    "inc llc corporation corp company association trust regents trustees bank group partners partnership services "
    "center clinic church police sheriff transit".split()
)


class Undecided(ValueError):
    """A caption value code cannot split into whole parties with confidence."""


def _entity(piece: str) -> bool:
    """A piece that reads as a whole party name on its own."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'.&-]*", piece)
    caps = [w for w in words if w[:1].isupper() or w[:1].isdigit()]
    if not caps or not piece.strip()[:1].isalnum():
        return False
    return len(caps) >= 2 or any(w.lower().strip(".") in _ENTITY for w in words)


def _noise(text: str) -> bool:
    """Not a name: a fictitious defendant, a description or a suffix alone."""
    return bool(_FICTITIOUS.match(text) or _describes(text) or _SUFFIX.match(text))


# ---- a party line's words that name no party (``party_lines``) -----------------------------

#: Words a party line prints around its names: role words, joiners, a generational
#: suffix, a corporate suffix, "et al." and its kin. Never a party's own word.
LINE_FILLER = frozenset(
    "plaintiff plaintiffs defendant defendants cross petitioner petitioners respondent respondents appellant "
    "appellants claimant claimants complainant complainants intervenor intervenors the of a an and et al inclusive "
    "individually jointly severally jr sr ii iii iv inc llc l c corp corporation co company ltd lp llp pc".split()
)
#: What an "as <X>" phrase names runs to the next comma, semicolon or " and "
#: (where a second responding party may start), never past it.
_TO_PIECE_END = r"[^,;]*?(?=\s+and\s+|\s*[,;]|\s*$)"
#: Phrases that describe the party beside them and name none: a guardian ad litem
#: (and the guardian's name, who is not the responding party), "a minor", "an
#: individual", "a California corporation", a fictitious range, a role phrase
#: ("Real Party in Interest"), and a capacity or other name of the same party
#: (dba, successor in interest, trustee, aka, sued as): its <X> is never a second
#: responding party.
LINE_DESCRIBES = (
    re.compile(r"(?i)\breal\s+part(?:y|ies)\s+in\s+interest\b"),
    re.compile(r"(?i),?\s*\bon\s+behalf\s+of\s+(?:all\s+)?others\s+similarly\s+situated\b"),
    re.compile(
        r"(?i),?\s*(?:\bindividually\s+and\s+)?(?:\bd\s*/\s*b\s*/\s*a\b\.?|\bd\.b\.a\.?|\bdba\b\.?"
        r"|\bdoing\s+business\s+as\b)\s+" + _TO_PIECE_END
    ),  # fmt: skip
    re.compile(
        r"(?i),?\s*\bas\s+(?:the\s+)?successors?[\s-]+in[\s-]+interest\s+(?:to|of)\s+"
        + _TO_PIECE_END
        + r"(?:\s*,\s*deceased\b)?"
    ),  # fmt: skip
    re.compile(r"(?i),?\s*\bas\s+(?:co-?)?trustees?\s+of\s+" + _TO_PIECE_END),
    re.compile(r"(?i),?\s*(?:\ba\.k\.a\.?|\baka\b\.?|\balso\s+known\s+as\b)\s+" + _TO_PIECE_END),
    re.compile(r"(?i),?\s*\b(?:erroneously\s+)?sued\s+(?:herein\s+)?as\s+" + _TO_PIECE_END),
    re.compile(
        r"(?i)\bby\s+and\s+through\s+(?:his|her|their|its)?\s*guardians?\s+ad\s+litem\b,?(?:[ \t]*[\w.'-]+){0,4}"
    ),
    re.compile(r"(?i)(?:\b(?!and\b)[\w.'-]+[ \t]+){0,4}?(?:\b(?!and\b)[\w.'-]+),?\s*guardians?\s+ad\s+litem\s+for\b"),
    re.compile(
        r"(?i),?\s*\ban?\s+(?:[\w.'&-]+\s+){0,5}?(?:entity|entities|corporation|individual|individuals|company"
        r"|partnership|municipality|proprietorship|association|minor|unknown)\b"
    ),
    re.compile(r"(?i)\b" + _DOE_RANGE),
)


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9']+", text or "")]


def _words_all(text: str) -> list[str]:
    return [t for t, _a, _b in _tokens(text)]


def entities(value: str) -> list[str]:
    """The parties one caption value names when it splits CLEANLY, each as
    printed: at commas and semicolons (a suffix stays with its name, a
    description and a fictitious entry are dropped), then at "and" only where
    every piece is a whole name. ``Undecided`` when a piece is a jurisdiction
    after a name ("<District>, City of X, State of CA": one party or three?)
    or is no name at all."""
    pieces: list[str] = []
    boundary = True  # the next piece starts a party
    for raw in re.split(r"([;,])", str(value or "")):
        if raw == ";":
            boundary = True
            continue
        p = raw.strip()
        if not p or p == ",":
            continue
        if _SUFFIX.match(p) and pieces:
            pieces[-1] = f"{pieces[-1]}, {p}"
            continue
        if re.match(r"(?i)^and\s+", p):
            p, boundary = re.sub(r"(?i)^and\s+", "", p).strip(), True
        if _FICTITIOUS.match(p) or _describes(p):
            boundary = True
            continue
        p = _FICTITIOUS_TAIL.sub("", p)
        if _QUALIFIER.match(p) and not boundary and pieces:
            raise Undecided(f'"{p[:80]}" after "{pieces[-1][:60]}" in the caption\'s "{str(value)[:200]}"')
        pieces.append(p)
        boundary = False
    out: list[str] = []
    for p in pieces:
        parts = [x.strip() for x in re.split(r"(?i)\s+and\s+", p)]
        if len(parts) > 1 and all(_entity(x) for x in parts):
            out += parts
        elif _entity(p) or len(pieces) == 1:
            out.append(p)
        else:
            raise Undecided(f'"{p[:80]}" in the caption\'s "{str(value)[:200]}"')
    return out
