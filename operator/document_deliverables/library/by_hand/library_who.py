"""Whose examples and rules the workspace's lead is given (``row_tools library``), and what the lead is told of it.

WHO SIGNS IS THE LEAD'S TO DECIDE, from the whole thread. Code never reads who signs from a request's phrasing
(review of #4743, 2026-12-16: a list of phrases missed 14 of 20 ordinary wordings and took past mentions as signing).
Code picks a starting point from facts:

1. the attorney the lead names (``library --for``);
2. the sender, when the firm's roster lists that address as an attorney's: an attorney who asks for a document on a
   colleague's matter signs it unless the thread says otherwise;
3. the drafting recipe's own rule (library_choice.decide), unchanged: the one attorney a request names, else the
   matter's; else the firm's own.

Every other rostered attorney the request or its thread names is told to the lead, with how to ask again.
"""

from __future__ import annotations

import re
from typing import Any

from document_deliverables.library.by_hand import library_choice
from document_deliverables.library.by_hand.library_choice import Whose

FROM_LEAD, FROM_SENDER = "lead", "sender"
#: The lead's name fits no one attorney: ``reason`` is nothing but that, and the roster's names are given.
NOT_ONE = "signer_not_one_attorney"
WHY = {
    FROM_LEAD: "named with --for",
    FROM_SENDER: "the attorney who sent the request",
    library_choice.FROM_REQUEST: "the one attorney the request names",
    library_choice.FROM_MATTER: "the matter's responsible attorney",
}
#: The same, as the task's record keeps it.
KEPT = {FROM_LEAD: "named", library_choice.FROM_REQUEST: "named", library_choice.NOBODY: "firm"}
_TITLE = re.compile(r"^(?:mr|mrs|ms|mx|miss|dr|hon|atty|attorney)\.?\s+", re.I)
_SUFFIX = re.compile(r"(?:,?\s+|,)(?:esq(?:uire)?|jr|sr|ii|iii|iv)\.?$", re.I)


def bare(name: str) -> str:
    """A name without the title before it or the letters after it."""
    out = " ".join(name.split()).strip(" ,")
    while (cut := _SUFFIX.sub("", _TITLE.sub("", out)).strip(" ,")) != out and cut:
        out = cut
    return out


def _fits(asked: str, name: str) -> bool:
    """Whether ``asked`` is this attorney: the full name, or the surname alone."""
    want, full = bare(asked).casefold(), bare(name).casefold()
    return bool(want) and want in (full, full.split(" ")[-1])


#: What follows a first name at the start of a sentence when it is a name there, and not a word that is also one
#: ("Will you", "Mark the exhibit"): a possessive, or a verb no imperative or question puts next.
_THEN_A_VERB = re.compile(
    r"(?:['\u2019]s\b|[ \t]+(?:can|could|will|would|should|must|shall|is|was|has|had|does|did|signs|signed)\b)"
)


def _first_name_used(text: str, first: str) -> bool:
    """Whether a capitalised first name stands in the text as a person's: not as part of a title or of somebody
    else's full name, and at the start of a sentence only where what follows shows it."""
    for m in re.finditer(rf"(?<![\w@.'\u2019-]){re.escape(first[:1].upper() + first[1:])}(?![\w@-]|\.\w)", text):
        before, after = text[max(0, m.start() - 200) : m.start()], text[m.end() : m.end() + 200]
        if re.match(r"[ \t]+[A-Z]", after):  # "Lee Johnson", "Grant Deed"
            continue
        if re.search(r"(?:^|\n|:)[\s>]*$", before) and re.match(r"[ \t]*[,.]?[ \t]*(?:\r?\n|$)", after):
            return True  # alone on its line, or after a label: a greeting, a signature, "Signer: Lee"
        if re.search(r"(?:^|[.!?:;\n>])[\s>\"(]*$", before):
            if _THEN_A_VERB.match(after):
                return True
            continue
        title = re.search(r"(\S+)[ \t]+([A-Z][\w.]*)[ \t]+$", before)  # a capitalised word before it, mid-sentence
        if title is None or title.group(1)[-1:] in ".!?:;>":
            return True
    return False


def also_named(text: str, names: list[str], everyone: list[str] | None = None) -> list[str]:
    """Which of ``names`` the text mentions: a full name however it is typed, a surname written as a name, or a first
    name written as one that fits no other of the firm's attorneys (``everyone``)."""
    parts = [bare(n).casefold().split(" ") for n in everyone or names]
    out = []
    for name in names:
        full = bare(name)
        surname = re.escape(full.split(" ")[-1])
        whole = r"\s+".join(re.escape(w) for w in full.split(" "))
        if re.search(rf"(?i)\b{whole}\b", text) or re.search(
            rf"(?<![@.\w-])(?:{surname[:1].upper()}{surname[1:]}|{surname.upper()})(?![@\w])", text
        ):
            out.append(name)
            continue
        first = full.split(" ")[0]
        if sum(first.casefold() in (p[0], p[-1]) for p in parts) == 1 and _first_name_used(text, first):
            out.append(name)
    return out


def decide(
    responsible: str | None, request: str, roster_json: bytes, sender: str = "", signer: str = "", thread: str = ""
) -> dict[str, Any]:
    """``{"whose", "also", "roster"}``: the module's order, the other attorneys the request or its thread names, and,
    where the lead's name fits no one attorney, every attorney's name."""
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the tasks venv's
    from operator_connector_sdk.library.caller import attorney_key  # pyright: ignore[reportMissingImports]

    roster = roster_mod.parse(roster_json.decode("utf-8", "replace")) if roster_json.strip() else None
    names = [p.name for p in roster.attorneys] if roster is not None and roster.status == roster_mod.OK else []
    asker = roster.by_email(sender) if roster is not None and names else None
    if signer.strip():
        # No roster to look in: the matter's attorney when the name is theirs, else the name as it is given.
        fits = [n for n in names or [responsible or ""] if _fits(signer, n)] or ([] if names else [bare(signer)])
        if roster is not None and not names:  # installed and not readable: never a guess
            whose = Whose(hold="roster_unreadable")
        elif len(fits) != 1:
            return {"whose": Whose(hold=NOT_ONE).to_json(), "also": [], "roster": names}
        else:
            whose = Whose(attorney_key(fits[0]), fits[0], FROM_LEAD)
    elif asker is not None:
        whose = Whose(asker.key, asker.name, FROM_SENDER)
    else:
        whose = library_choice.decide(responsible, request, roster_json)
    rest = [n for n in names if n != whose.name and (asker is None or n != asker.name)]
    return {"whose": whose.to_json(), "also": also_named(f"{request}\n{thread}", rest, names), "roster": []}


def said(got: dict[str, Any], revision: bool) -> list[str]:
    """The lead's lines: who was chosen and why, who else is named, and, for a revision, whose document it stays."""
    whose = got.get("whose") or {}
    name = str(whose.get("name") or whose.get("key") or "")
    if whose.get("hold"):
        out = [f"CHOSEN FOR nobody ({whose['hold']}): every attorney's examples and the firm's rules"]
    elif name:
        out = [f"CHOSEN FOR {name}: {WHY.get(str(whose.get('source')), '')}".rstrip(": ")]
    else:
        out = ["CHOSEN FOR the firm: no attorney sent it or is on the case; every attorney's examples"]
    if also := got.get("also"):
        out.append(
            f'ALSO NAMED: {", ".join(also)}. If one of them signs this document, ask again with --for "{also[0]}".'
        )
    if revision:
        out.append(
            f"A REVISION: keep the signer of the live document; if that isn't {name or 'the one chosen'}, ask again with --for."
        )
    return out


__all__ = ["FROM_LEAD", "FROM_SENDER", "KEPT", "NOT_ONE", "WHY", "also_named", "bare", "decide", "said"]
