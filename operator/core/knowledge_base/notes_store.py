"""Pure store + render helpers for per-peer working-preference memory.

Everything here takes an explicit :class:`shared.d1_client.D1Client` (or any
object with the same ``execute`` / ``query`` contract) so it is unit-testable
against a tmp sqlite file with no Machine env. The hook glue lives in
``__init__``; the policy (validation, supersession, rendering) lives here.

What a person states in an email has one way in, :func:`keep_stated`: their own
words checked, the one-line reading of them read a second time
(``shared.rule_reading``), then the write.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from shared import rule_reading, stated_rules
from core.knowledge_base.wording_rules_store import LEARNED, STATED

from core.knowledge_base import notes_schemas as schemas

# Accepted provenance for a captured preference. ``stated`` = the person said
# it; ``demonstrated`` = observed concretely in how they worked. Anything else
# is rejected — there is no inference path (that would be Honcho by the back
# door, rejected per ADR 0048).
VALID_SOURCES: frozenset[str] = frozenset({"stated", "demonstrated"})

#: Characters of a row's id that name it to the agent (:func:`tag_of`).
TAG_CHARS = 8


class NotListed(ValueError):
    """A tag that does not name exactly one of this person's active preferences; says so."""


# Soft caps so a single capture can't bloat the injected context or the row.
_FIELD_CAP = 600
#: A person's own words are refused past this, never cut: words cut short may say something else.
_QUOTE_CAP = 2000

# Active preferences injected per turn are capped so a chatty history can't
# crowd the system prompt. Newest-first; the cap keeps the most recent.
_RENDER_CAP = 12

# Columns read for the active set / export shape.
_SELECT_COLS = "id, peer_id, persona_slug, preference, why, how_to_apply, source, recorded_at, quote"


def ensure_schema(client: Any) -> None:
    """Create the peer_preferences table, add any column a table created before
    it lacks (``schemas.PEER_PREFERENCES_ADDED_COLUMNS``), then the indexes.
    Idempotent: a second run finds every column present and adds nothing."""
    for ddl in schemas.PEER_MEMORY_TABLE_DDLS:
        client.execute(ddl)
    present = {str(row.get("name")) for row in client.query("PRAGMA table_info(peer_preferences)")}
    for column, ddl in schemas.PEER_PREFERENCES_ADDED_COLUMNS:
        if column not in present:
            client.execute(ddl)
    for ddl in schemas.PEER_MEMORY_INDEX_DDLS:
        client.execute(ddl)


def clip(value: Any) -> str | None:
    """Normalize an optional free-text field: trimmed str or None, capped."""
    if isinstance(value, str) and value.strip():
        return value.strip()[:_FIELD_CAP]
    return None


def tag_of(row: dict[str, Any]) -> str:
    """How a listed preference is named by the agent: the start of its row id."""
    return str(row.get("id") or "")[:TAG_CHARS]


def is_instruction(row: dict[str, Any]) -> bool:
    """Whether a row is the person's own instruction: they stated it, and their words for it are kept."""
    return row.get("source") == "stated" and bool(row.get("quote"))


def parse_capture_args(args: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate the agent-supplied capture args.

    Returns ``(clean, None)`` on success or ``(None, error)`` on rejection.
    ``preference`` may be left out only when ``replaces`` names what is taken
    back; ``source`` defaults to ``stated`` and must be one of
    :data:`VALID_SOURCES`; ``why`` / ``how_to_apply`` / ``quote`` are optional
    here. No trait/label field is accepted by construction.
    """
    if not isinstance(args, dict):
        return None, "args must be an object"

    replaces = args.get("replaces") or []
    if not isinstance(replaces, list) or not all(isinstance(t, str) for t in replaces):
        return None, "replaces must be a list of tags"

    preference = clip(args.get("preference"))
    if preference is None and (args.get("preference") is not None or not replaces):
        return None, "preference must be a non-empty string, left out only to end a listed one"

    source = args.get("source")
    if source is None or source == "":
        source = "stated"
    if source not in VALID_SOURCES:
        return None, "source must be 'stated' or 'demonstrated'"

    return (
        {
            "preference": preference,
            "why": clip(args.get("why")),
            "how_to_apply": clip(args.get("how_to_apply")),
            "source": source,
            "replaces": list(dict.fromkeys(t.strip().strip("[]").strip() for t in replaces)),
            "quote": args.get("quote"),
        },
        None,
    )


#: Whose rows a write may touch: one person's, in one persona, space and kind.
_OWN_ACTIVE = (
    "customer_slug = ? AND peer_id = ? AND persona_slug = ? AND space = ? AND kind = ? AND superseded_by IS NULL"
)
_END = "UPDATE peer_preferences SET superseded_by = ?, ended_at = datetime('now'), ended_in = ? WHERE "


def record_preference(
    client: Any,
    *,
    customer_slug: str,
    peer_id: str,
    persona_slug: str,
    preference: str | None,
    why: str | None,
    how_to_apply: str | None,
    source: str,
    session_id: str,
    new_id: str | None = None,
    space: str = "",
    kind: str = "preference",
    from_web: bool = False,
    replaces: Sequence[str] = (),
    quote: str | None = None,
) -> str | None:
    """Keep one preference and end the ones it ``replaces``; return the new id.

    ``replaces`` are tags (:func:`tag_of`) of this person's own active rows.
    With no ``preference`` those rows are only taken back, and the return is
    ``None``. A tag that is not exactly one such row raises :class:`NotListed`
    and nothing at all is written: every write here lands together or not at
    all. An active row with the same words (case-insensitive, trimmed) is ended
    too, so a restatement leaves one row; other preferences coexist. An ended
    row keeps its words, with ``superseded_by``, ``ended_at`` and ``ended_in``
    saying by what, when and where. ``recorded_at`` is the table default.

    ``space`` and ``kind`` (ADR 0091) default to the values every row written
    before them carries, so a seat with no spaces writes and supersedes exactly
    as before. What is said in one space never ends a row kept in another: the
    two rows have different readers.

    ``quote`` is the person's own words, already checked (:func:`keep_stated`). A row
    without them never ends one that has them for being worded alike, and what was only
    observed of a person never ends their instruction at all.
    """
    if kind not in schemas.KINDS:
        raise ValueError(f"kind must be one of {sorted(schemas.KINDS)}")
    scope = (customer_slug, peer_id, persona_slug, space, kind)
    ending = [_listed_id(client, tag, scope, session_id, source) for tag in replaces]
    pref_id = new_id or uuid.uuid4().hex
    by = (schemas.TAKEN_BACK if preference is None else pref_id, session_id)

    writes: list[tuple[str, tuple]] = [(f"{_END}id = ? AND {_OWN_ACTIVE}", (*by, row_id, *scope)) for row_id in ending]
    if preference is not None:
        same_words = "AND lower(trim(preference)) = lower(trim(?))"
        same_words += "" if quote else " AND quote IS NULL"
        writes.append((f"{_END}{_OWN_ACTIVE} {same_words}", (*by, *scope, preference)))
        writes.append(
            (
                "INSERT INTO peer_preferences "
                "(id, customer_slug, peer_id, persona_slug, space, kind, preference, why, "
                "how_to_apply, source, session_id, from_web, quote) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *(pref_id, *scope, preference, why, how_to_apply, source, session_id),
                    *(int(from_web), quote),
                ),
            )
        )
    client.execute_all(writes)
    return None if preference is None else pref_id


def _listed_id(client: Any, tag: str, scope: tuple[str, ...], session_id: str, source: str) -> str:
    """The one active row in ``scope`` that ``tag`` names."""
    found = client.query(
        f"SELECT id, source, quote FROM peer_preferences WHERE {_OWN_ACTIVE} AND substr(id, 1, ?) = ?",  # noqa: S608 - fixed column and clause text of this module; every value is a bound parameter
        *scope,
        TAG_CHARS,
        tag,
    )
    if len(found) != 1:
        ended_here = client.query(
            "SELECT id FROM peer_preferences WHERE customer_slug = ? AND peer_id = ? AND "
            "persona_slug = ? AND space = ? AND kind = ? AND ended_in = ? AND substr(id, 1, ?) = ?",
            *scope,
            session_id,
            TAG_CHARS,
            tag,
        )
        if ended_here and not found:
            raise NotListed(f"[{tag}] was already ended in this conversation: call again without it.")
        raise NotListed(f"[{tag}] is not the tag of one of this person's listed preferences.")
    if source == "demonstrated" and is_instruction(found[0]):
        raise NotListed(f"[{tag}] is this person's own instruction: only their own words end it.")
    return str(found[0]["id"])


@dataclass(frozen=True)
class Speaker:
    """One person on one turn, and where what they say is kept. ``wrote`` is what they provably wrote
    themselves, and is "" for anybody who is not one of the client's own people (``__init__._wrote``).
    ``others`` are the names of the other people there."""

    customer_slug: str
    peer_id: str
    persona_slug: str
    session_id: str
    wrote: str
    space: str = ""
    others: tuple[str, ...] = ()
    named: tuple[str, ...] = ()


#: :attr:`Kept.answer` beside the second reading's own: a check in code said no, and what they said was ended.
REFUSED, ENDED = "refused", "ended"
NOT_QUOTED = (
    "`quote` is not in what the person wrote in this email. If they did say it "
    "there, call again with `quote` copied exactly from their own words."
)
_TOO_LONG = "`quote` is too long: copy only the words that say it."
_ANOTHERS = "it names somebody else, and what is kept here is only how to work with the person who wrote."
_WORD = re.compile(r"\w+(?:['\u2019]\w+)*")
_ADDRESS = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass(frozen=True)
class Kept:
    """What :func:`keep_stated` did. ``preference`` is the line now in force, "" when none is; ``ended`` holds
    the tags of the rows that ended; ``why`` says what was wrong."""

    answer: str
    preference: str = ""
    ended: tuple[str, ...] = ()
    why: str = ""


def rows_of(client: Any, person: Speaker) -> list[dict[str, Any]]:
    """The active preferences what ``person`` says now may repeat, change or end, newest first."""
    return client.query(
        f"SELECT {_SELECT_COLS} FROM peer_preferences WHERE {_OWN_ACTIVE} ORDER BY recorded_at DESC, rowid DESC",  # noqa: S608 - fixed column and clause text of this module; every value is a bound parameter
        *(person.customer_slug, person.peer_id, person.persona_slug, person.space, "preference"),
    )


def _names_another(words: str, person: Speaker) -> bool:
    """Whether ``words`` name somebody else the seat's settings do, by their address, their whole name in any case, or
    any one part of it written as a name (``will`` is a word, and ``Will`` may be a colleague). An initial names
    nobody, and a part that is also this person's own is taken as theirs."""
    if any(a.lower() != person.peer_id.lower() for a in _ADDRESS.findall(words)):
        return True
    said = " ".join(words.split())
    whole = {name.casefold() for name in person.others}
    parts = _parts(person.others) - _parts(person.named)
    return any(_stands_in(name, said.casefold()) for name in whole) or any(
        _stands_in(p, said) or _stands_in(p.upper(), said) for p in parts
    )


def _parts(names: Sequence[str]) -> set[str]:
    words = (p for name in names for p in _WORD.findall(name))
    return {p for p in words if len(p) > 1 and p[0].isupper()}


def _stands_in(name: str, words: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", words))


def keep_stated(
    client: Any,
    person: Speaker,
    line: str | None,
    proof: Any,
    theirs: Sequence[dict[str, Any]],
    *,
    ends: Sequence[str] = (),
) -> Kept:
    """The one way in for what a person states in an email about how to work with them.

    ``line`` is the one-line reading of it, ``proof`` their exact words (one run of them, or several in order) and
    ``theirs`` their active rows (:func:`rows_of`). ``ends`` are the tags of rows their words change or
    end; with no ``line`` those rows only end. Code checks that the words are theirs and that the line names nobody
    else; the second reading says whether the line is what they meant, and whether it repeats or replaces a row.
    Repeating their instruction writes nothing; repeating a row that has no words of theirs gives it these.
    Raises :class:`NotListed` for a tag that is not one of their active rows, and what a failed write raises.
    """
    pieces = stated_rules.own_words(proof, person.wrote)
    if not pieces:
        return Kept(REFUSED, why=NOT_QUOTED)
    quote = " ... ".join(pieces)
    if len(quote) > _QUOTE_CAP:
        return Kept(REFUSED, why=_TOO_LONG)
    where = {
        "customer_slug": person.customer_slug,
        "peer_id": person.peer_id,
        "persona_slug": person.persona_slug,
        "session_id": person.session_id,
        "space": person.space,
        "why": None,
        "how_to_apply": None,
        "source": "stated",
    }
    if line is None:
        record_preference(client, **where, preference=None, replaces=ends)
        return Kept(ENDED, ended=tuple(ends))
    if _names_another(f"{line}\n{quote}", person):
        return Kept(REFUSED, why=_ANOTHERS)
    item = {"rule": line, "proof": pieces, "how": STATED}
    item |= {"about": stated_rules.ABOUT_PERSON, "whose": "sender"}
    shown = [
        {
            "id": str(row["id"]),
            "text": row["preference"],
            "how": STATED if row["source"] == "stated" else LEARNED,
        }
        for row in theirs
    ]
    reading = rule_reading.read(person.wrote, item, shown)
    row = next((r for r in theirs if reading.rule_id and str(r["id"]) == reading.rule_id), None)
    if row is None and reading.answer != rule_reading.RIGHT:
        return Kept(reading.answer, why=reading.why)
    if row is not None and reading.answer == rule_reading.SAME_AS and is_instruction(row):
        return Kept(reading.answer, preference=row["preference"])
    ending: tuple[str, ...] = tuple(dict.fromkeys([*ends, *([tag_of(row)] if row is not None else [])]))
    record_preference(client, **where, preference=line, quote=quote, replaces=ending)
    return Kept(reading.answer, preference=line, ended=ending)


def active_preferences(
    client: Any,
    *,
    peer_id: str,
    persona_slug: str | None = None,
    limit: int = 200,
    customer_slug: str | None = None,
) -> list[dict[str, Any]]:
    """Return a peer's active (non-superseded) preferences, newest first.

    When ``persona_slug`` is falsy the read spans all personas for the peer
    (the safe superset when the active persona is unknown); when set it filters
    to that persona. ``rowid DESC`` breaks ties on the second-granularity
    ``recorded_at`` so ordering is stable.

    ``customer_slug``, when given, scopes the read to that customer's rows.
    The table lives in a per-seat sqlite file on the seat's own volume
    (``shared.d1_client``), so rows of another customer should never be
    there; the scope makes that a property of the query, not of where the
    file happens to live. Every write already stamps it.
    """
    clauses = ["peer_id = ?", "superseded_by IS NULL"]
    params: list[Any] = [peer_id]
    if customer_slug:
        clauses.insert(0, "customer_slug = ?")
        params.insert(0, customer_slug)
    if persona_slug:
        clauses.append("persona_slug = ?")
        params.append(persona_slug)
    return client.query(
        f"SELECT {_SELECT_COLS} FROM peer_preferences WHERE {' AND '.join(clauses)} "  # noqa: S608 - fixed column and clause text of this module; every value is a bound parameter
        "ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
        *params,
        limit,
    )


# The capture-side instruction, injected on every sender-attributed turn.
# Without this the learned lane never fills: the 2026-07-15 live probe (ss
# #1941) found ZERO peer_preferences rows on every seat because the tool
# existed but nothing ever instructed the agent to use it. The read side
# (preferences above) and the write side (this nudge) ship together so the
# capability is wired into behavior, not just registered.
#
# The nudge also carries the SILENCE half (ss-console#2552). Telling the agent to
# record, and nothing else, produced a confirm email reading "That preference is
# recorded to your profile" — which to a colleague reads as being profiled. A
# person who tells you how they like something done expects "got it", not a
# receipt from a filing system. Keeping the record is fine; narrating it is not.
#
# This clause is an INSTRUCTION, not a control: it lowers the rate, it cannot
# guarantee. The enforcing floor is the record-narration-about-a-person marker in
# the outbound provenance gate.
_CAPTURE_NUDGE = (
    "If this person states a preference about how they want you to work with "
    "them, what to put in or leave out of what you write or make for them included, "
    "or demonstrates one, record it with the "
    "record_peer_preference tool: one working preference per call, "
    "marked stated or demonstrated. How your emails to everyone here should read is a rule "
    "for establish_propose, not theirs. Never record a trait label or a guess. "
    "Copy what they said into `quote`. When it changes or ends a preference listed "
    "above, give that line's tag in `replaces`, with the new preference, or alone "
    "when they only want it ended. An exception for "
    "this one time changes nothing. Never show a tag to anyone. When the tool "
    "answers that nothing was kept, do not say anything was kept, changed or ended. "
    "Do this silently. Acknowledge what they asked for in terms of what you "
    "will now do, and never tell them a preference was recorded, that a record "
    "or profile about them exists, or where it is kept. If they ask you "
    "directly what you know about how they like to work, answer completely."
)


#: What the agent is told of a line marked :data:`_MARK`.
_MARK = "their own instruction"
_INSTRUCTIONS = (
    f"A line marked '{_MARK}' holds until they say otherwise: follow it in every reply to them and in "
    "everything made for them, except where this message itself asks for something else."
)


def _preference_lines(rows: list[dict[str, Any]], space: str = "") -> list[str]:
    """The person's active preferences as context lines, or nothing when there are
    none. A line starts with its tag when this turn can change it: a row kept in
    another space has none (:func:`record_preference`)."""
    if not rows:
        return []
    # What they told you comes first, and none of it is left out: it holds until they say otherwise.
    told = [row for row in rows if is_instruction(row)]
    shown = told + [row for row in rows if not is_instruction(row)][:_RENDER_CAP]
    lines = [
        "How the person you are replying to likes you to work with them "
        "(captured from what they have stated or demonstrated, never assumed). "
        "Apply these in how you respond:"
    ]
    if told:
        lines.append(_INSTRUCTIONS)
    for row in shown:
        tag = tag_of(row) if (row.get("space") or "") == space else ""
        line = f"- [{tag}] {row['preference']}" if tag else f"- {row['preference']}"
        if row.get("why"):
            line += f" (why: {row['why']})"
        if row.get("how_to_apply"):
            line += f" [apply: {row['how_to_apply']}]"
        if is_instruction(row):
            line += f' ({_MARK}: "{" ".join(row["quote"].split())}")'
        lines.append(line)
    return [*lines, ""]


def render_preference_block(rows: list[dict[str, Any]], *, peer_id: str) -> str:
    """Render the per-peer context block for pre_llm_call.

    Always ends with the capture instruction (the write side of the lane —
    ADR 0048 §3); when active preferences exist they render first (the read
    side). ``peer_id`` is intentionally NOT printed — it may be a raw email
    and carries no meaning for the model; the block is framed as "the person
    you are replying to".
    """
    return "\n".join([*_preference_lines(rows), _CAPTURE_NUDGE])


# ---------------------------------------------------------------------------
# Space mode (ADR 0091, ss-console #3264): a seat several people share.
# ---------------------------------------------------------------------------

#: Memories injected per turn, newest first.
_MEMORY_RENDER_CAP = 40


def parse_remember_args(args: Any) -> tuple[str | None, str | None]:
    """Validate the agent-supplied ``remember`` args: ``(fact, None)`` or
    ``(None, error)``. The tool takes the fact only; WHERE it is kept is never
    an argument (it is the turn's space, resolved structurally)."""
    if not isinstance(args, dict):
        return None, "args must be an object"
    fact = args.get("fact")
    if not isinstance(fact, str) or not fact.strip():
        return None, "fact is required and must be a non-empty string"
    return fact.strip()[:_FIELD_CAP], None


def space_rows(
    client: Any,
    *,
    customer_slug: str,
    readable: frozenset[str] | set[str],
    speaker: str | None,
    persona_slug: str | None = None,
    limit: int = 200,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(memories, preferences)`` a turn may see, newest first.

    Only this customer's rows whose ``space`` is in ``readable`` are read; the
    SQL carries both, so a row outside them never leaves the database. Person
    ids are seat-local slugs (``person:p1`` on every couples seat), so the
    customer scope is what keeps one seat's p1 from ever being another's.
    Memories are the space's (anyone in it may see them, whichever persona kept
    them); preferences are additionally the speaker's own and, as on any seat,
    the active persona's. An empty ``readable`` or a missing ``customer_slug``
    reads nothing and does not query.
    """
    keys = sorted(k for k in readable if isinstance(k, str) and k)
    if not keys or not customer_slug:
        return [], []
    marks = ", ".join("?" for _ in keys)
    persona_clause = " AND persona_slug = ?" if persona_slug else ""
    persona_args = (persona_slug,) if persona_slug else ()
    cols = f"{_SELECT_COLS}, customer_slug, space, kind, from_web"
    memories = client.query(
        f"SELECT {cols} FROM peer_preferences "  # noqa: S608 - fixed column and clause text of this module; every value is a bound parameter
        f"WHERE customer_slug = ? AND kind = 'memory' AND space IN ({marks}) "
        "AND superseded_by IS NULL "
        "ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
        customer_slug,
        *keys,
        limit,
    )
    preferences: list[dict[str, Any]] = []
    if speaker:
        preferences = client.query(
            f"SELECT {cols} FROM peer_preferences "  # noqa: S608 - fixed column and clause text of this module; every value is a bound parameter
            f"WHERE customer_slug = ? AND kind = 'preference' AND peer_id = ? "
            f"AND space IN ({marks}) AND superseded_by IS NULL{persona_clause} "
            "ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
            customer_slug,
            speaker,
            *keys,
            *persona_args,
            limit,
        )
    # Defense in depth: the SQL already filtered, and a row that somehow did not
    # match is dropped rather than shown.
    allowed = set(keys)

    def ok(row: dict[str, Any]) -> bool:
        return row.get("space") in allowed and row.get("customer_slug") == customer_slug

    return [r for r in memories if ok(r)], [r for r in preferences if ok(r)]


_REMEMBER_NUDGE = (
    "To keep something for later, use the remember tool. It is kept in the "
    "space this conversation is in: said in one person's private conversation, it "
    "stays private to them; said where both people are, both can see it. Never "
    "carry anything from one person's private conversation to the other person "
    "unless that person asks you to."
)

_PRIVATE_SPACE_NOTE = (
    "This is a private conversation with one person. What they tell you here is "
    "theirs: never repeat it to the other person unless they ask you to."
)


def render_space_block(
    memories: list[dict[str, Any]],
    preferences: list[dict[str, Any]],
    *,
    private: bool,
    space: str,
) -> str:
    """The per-turn context block on a space-mode seat, in the turn's ``space``.
    Each memory is labeled with whether it is shared or private to the person in
    this conversation."""
    lines: list[str] = []
    if private:
        lines.extend([_PRIVATE_SPACE_NOTE, ""])
    if memories:
        lines.append("Things you were asked to remember (newest first):")
        for row in memories[:_MEMORY_RENDER_CAP]:
            tag = "shared" if row.get("space") == "shared" else "private to this person"
            if row.get("from_web"):
                tag += ", from a web search"
            lines.append(f"- [{tag}] {row['preference']}")
        lines.append("")
    lines.extend(_preference_lines(preferences, space))
    lines.append(_REMEMBER_NUDGE)
    lines.append(_CAPTURE_NUDGE)
    return "\n".join(lines)


__all__ = [
    "ENDED",
    "Kept",
    "NOT_QUOTED",
    "NotListed",
    "REFUSED",
    "Speaker",
    "TAG_CHARS",
    "VALID_SOURCES",
    "active_preferences",
    "clip",
    "is_instruction",
    "keep_stated",
    "parse_remember_args",
    "render_space_block",
    "space_rows",
    "ensure_schema",
    "parse_capture_args",
    "record_preference",
    "render_preference_block",
    "rows_of",
    "tag_of",
]
