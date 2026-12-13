"""Text as the hand-over's quote checks compare it: typography aside, word for word otherwise.

An email, a page and an agent's quote of either may write the same words with curly or straight quotes, an
en or em dash or a hyphen, and any run of spaces or line breaks. Both checks (``words.quote_in``: a change's
quote in the email; ``answer.findings``: an answer's quote on its page) read through this one function, so a
typographic form one of them allows the other cannot miss. Case and every other character still count.
"""

from __future__ import annotations

#: Each typographic quote or dash, and the plain character it is read as.
_PLAIN = str.maketrans(
    {
        "‘": "'",  # left single quote
        "’": "'",  # right single quote, the apostrophe
        "‚": "'",  # low single quote
        "‛": "'",  # reversed single quote
        "′": "'",  # prime
        "“": '"',  # left double quote
        "”": '"',  # right double quote
        "„": '"',  # low double quote
        "‟": '"',  # reversed double quote
        "″": '"',  # double prime
        "‐": "-",  # hyphen
        "‑": "-",  # non-breaking hyphen
        "‒": "-",  # figure dash
        "–": "-",  # en dash
        "—": "-",  # em dash
        "―": "-",  # horizontal bar
        "−": "-",  # minus sign
    }
)


def norm(text: str) -> str:
    """Every typographic quote and dash as its plain character, every run of whitespace one space."""
    return " ".join(text.translate(_PLAIN).split())
