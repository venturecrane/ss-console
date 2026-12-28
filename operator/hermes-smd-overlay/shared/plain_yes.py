"""Is the whole of what a person wrote a plain yes?

A held act can delete, cost money or commit the firm, so a yes releases it only when the person's own text says yes
and nothing else: a greeting, agreement, courtesy and the act's own verb ("delete it"), then their sign-off to the
end. Anything left over asks again, whatever its words, so there is no list here of conditions.

The sign-off starts at a closing word, the sender's own name, a rule line, a line a mail app adds or a
confidentiality notice. It runs to the end unless a line in it reads as a sentence.
"""

from __future__ import annotations

import re

#: What a person answers "Should I go ahead?" with. "confirm" is absent: "please confirm" asks us for something.
AGREEMENT: tuple[str, ...] = (
    "yes", "yep", "yeah", "yup", "ok", "okay", "sure", "sure thing", "of course", "absolutely", "definitely",
    "certainly", "correct", "confirmed", "agreed", "i agree", "i approve", "approved", "that's right", "thats right",
    "that's correct", "go ahead", "do it", "do so", "please do", "proceed", "go for it", "apply that", "apply it",
    "let's do it", "let's go ahead", "sounds good", "sounds great", "looks good", "looks good to me", "that works",
    "works for me", "all good", "that's fine", "thats fine", "that is fine", "fine", "fine by me", "fine with me",
    "ok with me", "okay with me", "\U0001f44d",
)  # fmt: skip
#: Said beside agreement and changing nothing. Never agreement on its own.
_BESIDE: tuple[str, ...] = (
    "thanks", "thank you", "thanks so much", "thank you so much", "thank you very much", "many thanks", "thanks again",
    "thanks for asking", "thanks for checking", "thank you for asking", "thank you for checking", "please", "great",
    "perfect", "and", "you can", "you may", "with it", "with that", "with this", "no problem", "no problems",
    "no problem at all", "not a problem", "no worries", "no issue", "no issues", "no objection", "no objections",
)  # fmt: skip
#: Anything here in the sender's own text means they said something other than yes.
DEFEATERS: tuple[str, ...] = (
    "no", "not", "nope", "don't", "dont", "do not", "never", "cancel", "stop", "hold off", "wait", "actually",
    "change", "instead", "but", "rather", "except", "unless",
)  # fmt: skip

_PAUSE = r"[\s,.;:!\u2026\u2013\u2014-]*"
_GREETING = re.compile(
    r"(?i:hi|hello|hey|dear|(?:good )?(?:morning|afternoon|evening))(?:(?: [A-Z][\w'-]*){1,2}| [\w'-]+)?(?:[,.!:\u2013\u2014-]+|$)\s*"
)
#: "Thanks," or "Best regards, Christine Smith".
_CLOSING = re.compile(
    r"(?i:(?:(?:many |with )?(?:thanks|thank you|thx)(?: so much| very much| again| in advance)?"
    r"|(?:(?:with )?(?:best|kind|warm|warmest) )?regards|(?:all the |my )?best|sincerely|cheers|respectfully|cordially"
    r"|very truly yours|yours truly|have a (?:good|great|nice) (?:day|evening|weekend|one)))"
    r"(?:[\s,.!\u2013\u2014-]+[A-Z][\w.'-]*){0,3}\W*"
)
_APP_LINE = re.compile(r"(?:sent from|get outlook)(?: \S+){1,5}", re.I)
#: Pictures, tags, bold marks and invisible marks: nobody's words.
_NOT_WORDS = re.compile(
    r"\[(?:image|cid|logo)[^\]]*\]|\[(?:act|rule) [0-9a-f]{8}\]|[*\ufe0f\u200b\u200e\u200f\ufeff\U0001f3fb-\U0001f3ff]",
    re.I,
)
_ASKS_OR_ADDS = re.compile(r"\?(?:\s|$)|^p\.?\s?p?\.?\s?s\b", re.I | re.M)
_NUMBERED = re.compile(r"\bno\.\s*#?\w*\d\S*", re.I)  # "Bar No. 012345"
_NOTICE_OPENS = re.compile(
    r"\W*(?:this (?:\w+ )?(?:e-?mail|message|communication|transmission)\b|the (?:information|contents?) (?:contained|transmitted|of|in) "
    r"|if you (?:are not the intended|(?:have )?received this)\b|(?:important |legal )?(?:notice|disclaimer)\b"
    r"|(?:confidential(?:ity)?|privileged|attorney[- ]client)(?:\W*$|[:.]| (?:notice|and|&|privileged|communication)))",
    re.I | re.M,
)
_NOTICE_SAYS = re.compile(r"confidential|privileged|intended\s+recipient|in\s+error", re.I)


def normalize(text: str) -> str:
    """Lowercase, curly quotes folded to straight, whitespace collapsed."""
    lowered = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", lowered).strip()


def contains_phrase(text: str, phrase: str) -> bool:
    """Whole-word/phrase containment in :func:`normalize`-d text.

    A substring test makes "but" match "attribute" and "no" match "another"."""
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def _lines(text: str) -> list[str]:
    return [_NOT_WORDS.sub(" ", ln).replace("\u2019", "'").strip() for ln in text.splitlines()]


def _signed_by(line: str, who: str) -> bool:
    """The line holds a name of the sender's: a word of ``who``, or a long part of one ("Chris" for Christine)."""
    names = [n for n in re.findall(r"[^\W\d_]+", who.lower()) if len(n) > 1]
    words = re.findall(r"[^\W\d_]+", line.lower())
    return any(w in names or (len(w) > 3 and any(n.startswith(w) or n.endswith(w) for n in names)) for w in words)  # fmt: skip


def _is_notice(lines: list[str]) -> bool:
    """A notice opens at the first of ``lines``, and runs to the end unless a P.S. or a question is below it."""
    text = "\n".join(lines)
    return bool(
        _NOTICE_OPENS.match(text) and _NOTICE_SAYS.search(text) and not _ASKS_OR_ADDS.search(text)
    )


def without_notice(text: str) -> str:
    """``text`` less the confidentiality notice it ends with."""
    lines = _lines(text)
    at = next((i for i, ln in enumerate(lines) if i and _NOTICE_OPENS.match(ln)), len(lines))
    return "\n".join(text.splitlines()[:at]).strip() if _is_notice(lines[at:]) else text


def _reads_as_words(line: str) -> bool:
    """A sentence, a question, a postscript or a "not", where a signature should be."""
    if _CLOSING.fullmatch(line) or _APP_LINE.fullmatch(line):
        return False
    words, said = line.split(), normalize(_NUMBERED.sub(" ", line))
    lower = sum(re.fullmatch(r"[a-z][a-z'-]*[,.;:!]*", w) is not None for w in words)
    sentence = len(words) > 2 and (2 * lower > len(words) or re.search(r"\s[a-z]+[.!]$", line))
    return bool(sentence) or bool(_ASKS_OR_ADDS.search(line)) or any(contains_phrase(said, d) for d in DEFEATERS)  # fmt: skip


def _is_sign_off(lines: list[str], who: str) -> bool:
    """A sign-off starts at the first of ``lines`` and holds everything to the end."""
    first = lines[0]
    starts = (
        _CLOSING.fullmatch(first)
        or re.fullmatch(r"[-_=\u2013\u2014]{2,}", first)
        or re.match(r"sent (?:from|via)\b|get outlook\b", first, re.I)
        or _NOTICE_OPENS.match(first)
        or _signed_by(first, who)
    )
    end = next((i for i, ln in enumerate(lines) if _NOTICE_OPENS.match(ln)), len(lines))
    signed = starts and not any(_reads_as_words(ln) for ln in lines[:end] if ln)
    return bool(signed) and (end == len(lines) or _is_notice(lines[end:]))


def plain_yes(own: str, sender: str = "", act_text: str = "", name: str = "") -> bool:
    """The WHOLE of ``own`` (their text, signature included, quote already cut) is a yes to the act ``act_text``.

    ``sender`` is their address and ``name`` what the seat knows them as, if it does: how a bare name is a signature."""
    who = f"{sender.split('@')[0]} {name}"
    verb = re.match(r"\W*([a-z]+)", normalize(act_text))
    acts = rf"|{verb.group(1)} (?:it|that|this|them|these|those)" if verb else ""
    agrees, beside = (
        "|".join(re.escape(p) for p in sorted(said, key=len, reverse=True)) for said in (AGREEMENT, _BESIDE)
    )  # fmt: skip
    phrase = re.compile(rf"(?:(?P<agrees>{agrees}{acts})|{beside})(?![\w']){_PAUSE}", re.I)
    lines, agreed = _lines(own), False
    while lines and not lines[0]:
        lines.pop(0)
    for at, line in enumerate(lines):
        rest = line[found.end() :] if at == 0 and (found := _GREETING.match(line)) else line
        while rest:
            if agreed and _is_sign_off([rest, *lines[at + 1 :]], who):
                return True
            found = phrase.match(rest)
            if found is None:
                return False
            agreed = agreed or found["agrees"] is not None
            rest = rest[found.end() :]
    return agreed


__all__ = ["AGREEMENT", "DEFEATERS", "contains_phrase", "normalize", "plain_yes", "without_notice"]
