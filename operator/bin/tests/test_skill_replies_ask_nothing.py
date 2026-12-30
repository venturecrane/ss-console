"""No reply a law-firm skill tells the Operator Agent to send is one the seat would hold for asking.

A reply to the firm that closes on a question is held (``shared.firm_question``) and can end as "Let me look into
that". A skill that hands the Agent a question to send is how one gets there. So every reply template in every skill a
law-firm seat loads goes through the seat's own reader, whole and line by line, since one-line-per-item replies put any
line last. Skills and templates are found, never listed: the skills from each ``customer.yaml``, the templates by form:

* a code span that reads as a sentence, and a quoted one a saying verb introduces;
* a code fence that is a message, not a document (``#``), a file note (``[Operator]``), a new email (``Subject:``) or
  commands;
* a sample message in a blockquote, unless its label says Bad or it goes outside the firm: it greets a person by name,
  or the page opens by saying it is client-facing. A lienholder may be asked; the firm's staff may not.

A sender's own words quoted as an example ("any update?") are none of these."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from shared.firm_question import FIRM_VERTICALS, question_in

OPERATOR = Path(__file__).resolve().parents[2]
SKILLS = OPERATOR / "skills"

_FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", re.S | re.M)
_SPAN = re.compile(r"(?<!`)`([^`]+)`(?!`)")
_QUOTED = re.compile(r'"([^"]+)"')
_BLOCKQUOTE = re.compile(r"(?:^[ \t]*>[^\n]*\n)+", re.M)
#: The words just before a quoted span that make it the Agent's own: "reply", "say that", "the skill asks (".
_SAYING = re.compile(
    r"\b(?:reply|say|add|report|write|(?:skill|it|Operator)\s+(?:says|asks|follows\s+up\s+by\s+asking))\b(?:(?!\basks\b)[^\".]){0,40}$"
)
#: "Not entered:", "Held:". The seat's reader passes over a line that opens with a short label; a template never asks
#: behind one either.
_LABEL = re.compile(r"[A-Z][^:.?!]{0,40}:\s+")
_NOT_A_REPLY = re.compile(r"\s*(?:#|\[Operator\]|Subject:|hermes\s)")
_GREETING = re.compile(r"(?:Hi|Hello|Dear)\s")


def firm_skills(customers: Path = OPERATOR / "customers") -> set[str]:
    names: set[str] = set()
    for path in customers.glob("*/customer.yaml"):
        seat = yaml.safe_load(path.read_text())
        if seat.get("vertical") in FIRM_VERTICALS:
            names |= {s["name"] for p in seat.get("personas") or [] for s in p.get("skills") or []}
    return names


def pages(skills: Path = SKILLS) -> list[Path]:
    """What the Agent reads of each: the skill and its references, not its tests."""
    found = [p for n in sorted(firm_skills()) for p in sorted((skills / n).rglob("*.md"))]
    return [p for p in found if "tests" not in p.relative_to(skills).parts]


def templates(text: str) -> Iterator[tuple[int, str]]:
    """(line, words) of each reply template on a page."""

    def at(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    for m in _FENCE.finditer(text):
        if not _NOT_A_REPLY.match(m[1]):
            yield at(m.start()), m[1]
    prose = _FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)
    for m in _BLOCKQUOTE.finditer(prose):
        words = re.sub(r"^[ \t]*> ?", "", m[0], flags=re.M).strip()
        label = prose[: m.start()].rstrip().rsplit("\n\n", 1)[-1]
        outside = _GREETING.match(words) or "client-facing" in text.split("\n## ")[0].lower()
        if not (outside or re.match(r"\*\*Bad\b", label)):
            yield at(m.start()), " ".join(words.split())
    for m in _SPAN.finditer(prose):
        words = " ".join(m[1].split())
        if " " in words and words[-1] in ".?!":
            yield at(m.start()), words
    for m in _QUOTED.finditer(prose):
        if _SAYING.search(" ".join(prose[max(0, m.start() - 80) : m.start()].split())):
            yield at(m.start()), " ".join(m[1].split())


def asks(words: str) -> str:
    """The question the seat would hold, in the template whole or with any one of its lines last, label set aside."""
    lines = [words, *(ln.strip() for ln in words.splitlines())]
    return next(filter(None, map(question_in, [*lines, *(_LABEL.sub("", ln, count=1) for ln in lines)])), "")


def asking(text: str) -> list[tuple[int, str]]:
    return [(line, q) for line, words in templates(text) if (q := asks(words))]


def test_every_law_firm_seats_skills_were_read() -> None:
    names = firm_skills()
    assert names and all((SKILLS / n / "SKILL.md").is_file() for n in names)
    assert sum(1 for p in pages() for _ in templates(p.read_text())) > len(names)


@pytest.mark.parametrize("page", pages(), ids=lambda p: str(p.relative_to(SKILLS)))
def test_no_reply_template_is_one_the_seat_would_hold(page: Path) -> None:
    assert asking(page.read_text()) == []


def _returned_words(source: str) -> Iterator[tuple[int, str]]:
    """Each string a function returns, with ``<name>`` where a value goes."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Return) and isinstance(node.value, (ast.JoinedStr, ast.Constant)):
            parts = node.value.values if isinstance(node.value, ast.JoinedStr) else [node.value]
            yield node.lineno, "".join(str(p.value) if isinstance(p, ast.Constant) else "<name>" for p in parts)


def test_no_reply_a_connector_writes_is_one_the_seat_would_hold() -> None:
    """A skill passes a tool's ``reply_block`` on exactly as returned, so its words are held to the same."""
    sources = [p for p in (OPERATOR / "connectors").glob("*/*/*.py") if '"reply_block"' in p.read_text()]
    assert sources
    held = [(p.name, n, q) for p in sources for n, words in _returned_words(p.read_text()) if (q := asks(words))]
    assert held == []


@pytest.mark.parametrize(
    "page",
    [
        "Two facilities: reply `Not entered: <a>. Which of the two did\nyou mean?`\n",
        'If it is not there, say "I could not find the lease. Can you confirm whether it was signed?"\n',
        "| `held` | `Held: <file>. Let me know which matter it is for.` |\n",
        "Reply once:\n\n```\nShould I file it under billing or records?\nFiled: the invoice.\n```\n",
        "**Good - a note to the attorney:**\n\n> The notice names two dates.\n> Which one governs?\n",
    ],
)
def test_a_question_is_found_in_every_form(page: str) -> None:
    assert len(asking(page)) == 1


@pytest.mark.parametrize(
    "page",
    [
        'A chase ("any update?") or a client who asks "do I have a case?" is not this skill.\n',
        "Two facilities: reply `Not entered: <a> or <b>. Nothing written until I know which.`\n",
        "**Good - a chase to a clinic:**\n\n> Hi <name>, the balance is still open. Could you send it?\n",
        "**Bad - asks the attorney:**\n\n> The notice names two dates. Which one governs?\n",
        "```\nSubject: Open dates\n\nLet me know what is done.\n```\n",
    ],
)
def test_a_statement_a_senders_words_and_a_letter_outside_are_not(page: str) -> None:
    assert asking(page) == []
