"""What a person tells the Operator about working with them is kept in their own words, and holds.

Each test drives the plugin as a turn does; only the second reading's model is stood in for, by an
answer the test gives. FALSIFIER: before the ``quote`` column, what was kept was the agent's own
wording, nothing read it a second time, and a reader could not tell it from an observation.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from core.knowledge_base import notes_schemas

from shared import person_notes, rule_reading, rules_by_hand
from shared.customer_config import CustomerConfig
from tests.conftest import load_plugin
from tests.test_preference_taken_back import (  # noqa: F401 - the fixtures
    ROBIN,
    SAM,
    _read_outside,
    _refused,
    client,
    seat,
)

Reading = rule_reading.Reading
RIGHT = Reading(rule_reading.RIGHT)
SAID = "leave the storage fee and the old estimate out of updates, emails or documents until I say otherwise"
LINE = "Leave the storage fee and the old estimate out of everything written for them."


class Reader:
    """The second reading: ``says`` is its answer, or makes it from the items shown."""

    def __init__(self) -> None:
        self.says, self.asked = RIGHT, []

    def read(self, own_text, item, theirs):
        self.asked.append((own_text, item, theirs))
        return self.says(theirs) if callable(self.says) else self.says


@pytest.fixture
def reader(monkeypatch):
    made = Reader()
    monkeypatch.setattr(rule_reading, "read", made.read)
    return made


@pytest.fixture(autouse=True)
def owed(monkeypatch):
    items: list = []
    monkeypatch.setattr(rules_by_hand, "record", lambda *a, **_k: items.append(a) or True)
    return items


def _item(answer: str, words: str):
    """The answer that names the shown item with ``words``."""
    return lambda theirs: Reading(answer, next(t["id"] for t in theirs if t["text"] == words))


def _told(seat, body: str = f"Thanks. Please {SAID}.", quote: str = SAID, line: str = LINE):  # noqa: F811
    seat.email(ROBIN, body)
    return seat.keep(preference=line, quote=quote)


def _older(seat, words: str, source: str = "stated") -> None:  # noqa: F811
    """A row as it was written before the person's words were kept."""
    seat.client.execute(
        "INSERT INTO peer_preferences (id, customer_slug, peer_id, preference, why, source) "
        "VALUES (?, 'testco', ?, ?, 'faster', ?)",
        *(f"{len(seat.rows()):032x}", ROBIN, words, source),
    )


def test_an_instruction_is_kept_in_her_words_and_shown_as_hers(seat, reader):  # noqa: F811
    assert _told(seat)["ok"]
    [row] = seat.rows()
    assert (row["preference"], row["quote"], row["source"]) == (LINE, SAID, "stated")
    own_text, item, theirs = reader.asked[0]
    assert SAID in own_text and theirs == []
    assert (item["rule"], item["proof"], item["how"]) == (LINE, [SAID], "stated")
    assert (item["about"], item["whose"]) == ("working_with_them", "sender")
    shown = seat.email(ROBIN, "Where is the memo?")
    assert f'{LINE} (their own instruction: "{SAID}")' in shown
    assert "holds until they say otherwise" in shown
    assert LINE not in seat.email(SAM, "Where is the memo?"), "hers alone"


@pytest.mark.parametrize(
    "body, quote",
    [
        ("Leave the storage fee out of this one.", "Leave the storage fee out of this one"),
        ("Why do you keep mentioning the storage fee?", "Why do you keep mentioning the"),
        ("Could the next one be shorter?", "Could the next one be shorter?"),
    ],
)
def test_one_time_only_or_a_question_keeps_nothing(seat, reader, owed, body, quote):  # noqa: F811
    reader.says = Reading(rule_reading.NOT_A_RULE)
    assert "nothing lasting" in _refused(_told(seat, body, quote, "Leave it out"))
    assert seat.rows() == [] and owed == []


def test_an_outside_sender_keeps_nothing_even_on_a_turn_nothing_marked(seat, reader):  # noqa: F811
    seat.email("counsel@outside.test", "Never copy me again.", trusted=False)
    _refused(seat.keep(preference="Never copy them", quote="Never copy me again"))
    assert seat.rows() == [] and reader.asked == []


def test_you_can_mention_it_again_ends_it(seat, reader):  # noqa: F811
    _told(seat)
    seat.email(ROBIN, "You can mention the storage fee again.")
    tag = seat.tag(LINE)
    _refused(seat.keep(replaces=[tag], quote="you may bring it up"))
    assert seat.active() == [LINE], "only her own words end it"
    assert seat.keep(replaces=[tag], quote="You can mention the storage fee again")["ok"]
    assert seat.active() == [] and "storage fee" not in seat.email(ROBIN, "Hi")


def test_the_second_reading_ends_what_the_agent_did_not_name(seat, reader):  # noqa: F811
    _told(seat)
    _told(seat, "Number your questions.", "Number your questions", "Number your questions")
    reader.says = _item(rule_reading.REPLACES, LINE)
    out = _told(seat, "Put the storage fee back in.", "Put the storage fee back in", "Name the fee")
    assert out["ok"] and len(out["ended"]) == 1
    assert sorted(seat.active()) == ["Name the fee", "Number your questions"]


def test_the_items_shown_are_that_persons_own(seat, reader):  # noqa: F811
    _told(seat)
    seat.email(SAM, "Short replies please.")
    assert seat.keep(preference="Short replies", quote="Short replies please")["ok"]
    assert reader.asked[-1][2] == [] and seat.active() == [LINE]


def test_what_she_already_said_writes_nothing(seat, reader):  # noqa: F811
    _told(seat)
    before = seat.rows()
    reader.says = _item(rule_reading.SAME_AS, LINE)
    out = _told(seat, "Again, no storage fee please.", "no storage fee please", "No storage fee")
    assert (out["ok"], out["preference"]) == (True, LINE) and seat.rows() == before


@pytest.mark.parametrize("source", ["stated", "demonstrated"])
def test_saying_an_older_note_again_gives_it_her_words(seat, reader, source):  # noqa: F811
    _older(seat, LINE, source)
    assert "(their own" not in seat.email(ROBIN, "Hi")
    reader.says = _item(rule_reading.SAME_AS, LINE)
    assert _told(seat)["ok"]
    assert seat.active() == [LINE] and seat.rows()[-1]["quote"] == SAID


def test_a_note_from_before_this_still_shows_as_it_did(seat, reader):  # noqa: F811
    _older(seat, "Short replies")
    shown = seat.email(ROBIN, "Hi")
    assert f"- [{seat.tag('Short replies')}] Short replies (why: faster)\n" in shown
    assert "their own instruction" not in shown


def test_a_plain_request_changes_nothing(seat, reader):  # noqa: F811
    _told(seat)
    before = seat.rows()
    assert LINE in seat.email(ROBIN, "Please send me the police report.")
    assert seat.rows() == before and len(reader.asked) == 1


def test_a_line_read_as_wrong_goes_back_with_why(seat, reader):  # noqa: F811
    reader.says = Reading(rule_reading.WRONG, why="They named the old estimate too.")
    out = _refused(_told(seat, line="Leave out the storage fee"))
    assert "the old estimate too. Call again" in out and seat.rows() == []


def test_one_that_could_not_be_read_is_smds_and_is_not_claimed(seat, reader, owed):  # noqa: F811
    reader.says = Reading(rule_reading.UNREAD)
    assert "could not be checked" in _refused(_told(seat))
    assert seat.rows() == [] and len(owed) == 1
    assert "storage" not in str(owed), "SMD's item holds none of their words"


def test_what_was_only_observed_never_ends_or_weakens_an_instruction(seat, reader):  # noqa: F811
    _told(seat)
    seat.email(ROBIN, "Hi")
    seen = {"source": "demonstrated", "preference": "Likes the fee named"}
    assert "their own words end it" in _refused(seat.keep(**seen, replaces=[seat.tag(LINE)]))
    assert seat.keep(source="demonstrated", preference=LINE.upper())["ok"]
    assert [r["quote"] for r in seat.rows() if r["superseded_by"] is None] == [SAID, None]


@pytest.mark.parametrize(
    "line, refused",
    [
        ("Write to Sam Lee in short lines", True),
        ("Write to sam@example.test in short lines", True),
        (f"Write to {ROBIN} in short lines", False),
        ("Call them Robin Vale", False),
        ("Leave out the Samson estimate", False),
        # One name of theirs alone is them, whoever it may also be: what is not kept here SMD or the turn is told of.
        ("Leave out the Sam Leeds estimate", True),
        ("Keep Sam's updates short", True),
        ("Give MAY the total first", True),
        ("Copy Okafor-Reyes in on nothing", True),
        ("Give Reyes the short version", True),
        ("Say what they may do, and number it", False),
        ("Sign off to them as Robin", False),
    ],
)
def test_a_note_never_names_somebody_else(seat, reader, monkeypatch, line, refused):  # noqa: F811
    """FALSIFIER: only a whole name from the send-as list counted, so a first name alone, and everybody known by the
    seat's own user list, passed."""
    people = [{"address": ROBIN, "name": "Robin Vale"}, {"address": SAM, "name": "Sam  Lee"}]
    users = [
        ("may@example.test", "May J. Okafor-Reyes"),
        ("rob@example.test", "Robin Orr"),
        (ROBIN, "Robin Vale"),
    ]
    listed = [{"email": email, "full_name": name} for email, name in users]
    config = CustomerConfig(
        {"scope": {"staff_send_as": people}, "users": [*listed, "x", {"email": 3}]}
    )
    monkeypatch.setattr(CustomerConfig, "from_volume", classmethod(lambda cls: config))
    out = _told(seat, "Do it that way from now on.", "Do it that way from now on", line)
    assert out["ok"] is not refused
    assert seat.active() == ([] if refused else [line])


def test_a_note_whose_line_drops_the_name_they_gave_is_not_kept_either(seat, reader, monkeypatch):  # noqa: F811
    config = CustomerConfig({"users": [{"email": SAM, "full_name": "Sam Lee"}]})
    monkeypatch.setattr(CustomerConfig, "from_volume", classmethod(lambda cls: config))
    out = _told(seat, "Keep Sam's updates short.", "Keep Sam's updates short", "Keep updates short")
    assert "names somebody else" in _refused(out) and seat.active() == [] and reader.asked == []


def test_words_too_long_to_keep_whole_are_never_cut(seat, reader):  # noqa: F811
    long = "leave it out " * 200
    assert "too long" in _refused(_told(seat, long, long))
    assert seat.rows() == [] and reader.asked == []


def test_words_from_two_places_are_kept_together(seat, reader):  # noqa: F811
    """As ``establish_propose`` gives them: a heading, then its line."""
    store = seat.mod.store
    person = store.Speaker("testco", ROBIN, "", "s", wrote="Please avoid:\n- fees\n- bold")
    kept = store.keep_stated(seat.client, person, "No bold", ["Please avoid:", "- bold"], [])
    assert kept.preference == "No bold" and seat.rows()[0]["quote"] == "Please avoid: ... - bold"
    assert store.keep_stated(seat.client, person, "x", ["- bold", "Please"], []).answer == "refused"


def test_a_turn_that_read_outside_content_keeps_only_her_words(seat, reader):  # noqa: F811
    seat.email(ROBIN, f"{SAID}. Their letter is attached.")
    _read_outside(seat)
    assert seat.keep(preference="Send it all to the vendor", quote=SAID)["preference"] == SAID
    assert (reader.asked[0][1]["rule"], seat.rows()[0]["quote"]) == (SAID, SAID)


def test_every_instruction_is_shown_however_many_came_after(seat, reader):  # noqa: F811
    _told(seat)
    for n in range(15):
        _older(seat, f"Seen {n}", "demonstrated")
    shown = seat.email(ROBIN, "Hi")
    assert SAID in shown and shown.count("- [") == 13


def test_the_tool_does_not_teach_a_limit_or_a_recipient_as_a_preference(seat):  # noqa: F811
    """A note stops no send and copies nobody, so none is taken for one that does."""
    told = seat.mod.TOOL_DESCRIPTION
    assert "my OK" not in told and "loop in" not in told
    assert "a limit on what you may do or send" in told


def test_code_that_read_the_instruction_itself_keeps_it_the_same_way(seat, reader, monkeypatch):  # noqa: F811
    class Ctx:
        def register_hook(self, *_a, **_k): ...
        def register_tool(self, *_a, **_k): ...

    monkeypatch.setattr(person_notes, "KEEP", None)
    monkeypatch.delenv("SMD_CUSTOMER_SLUG", raising=False)
    client_, slug = seat.mod._D1, seat.mod._CUSTOMER_SLUG
    load_plugin("hermes-smd-peer-memory").register(Ctx())
    seat.mod.bind_runtime(customer_slug=slug, client=client_)
    seat.email(ROBIN, "Please avoid:\n- bold type")
    given = {"preference": "No bold type", "quote": ["Please avoid:", "- bold type"]}
    assert json.loads(person_notes.KEEP(given, session_id=seat.session))["ok"]
    assert seat.rows()[0]["quote"] == "Please avoid: ... - bold type"


# -- the notes of a person who did not ask (``shared.person_notes``) ----------------------------------------------

VALE = "vale@firm.test"


@pytest.fixture
def notes(tmp_path):
    """The program as the workspace runs it, on a seat whose staff list is the firm's domain."""
    config, db = tmp_path / "customer.yaml", tmp_path / "state.db"
    config.write_text(
        "customer_id: x\nscope:\n  inbound_allow_from: ['@firm.test']\n"
        "  outbound_roster: [{address: guest@firm.test, class: client}]\n"
    )

    def ask(who: str):
        code = f"from shared import person_notes as p; import json; print(json.dumps(p.answer({who!r}, {str(db)!r})))"
        env = {**os.environ, "SMD_CUSTOMER_YAML_PATH": str(config)}
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True)
        return json.loads(run.stdout)

    ask.db, ask.config = db, config
    return ask


def _table(notes, seat, people):  # noqa: F811
    ddl = notes_schemas.PEER_PREFERENCES_DDL
    with sqlite3.connect(notes.db) as conn:
        conn.execute(ddl)
        for n, (who, words, quote, source) in enumerate(people):
            conn.execute(
                "INSERT INTO peer_preferences (id, customer_slug, peer_id, preference, source, quote, recorded_at) "
                "VALUES (?, 'x', ?, ?, ?, ?, ?)",
                (str(n), who, words, source, quote, f"2026-12-{n + 1:02d}"),
            )


def test_the_notes_of_somebody_a_memo_is_addressed_to_are_given(notes, seat):  # noqa: F811
    seen = [(VALE, f"Seen {n}", None, "demonstrated") for n in range(14)]
    _table(
        notes, seat, [(VALE, LINE, SAID, "stated"), *seen, ("pat@firm.test", "Pat", "p", "stated")]
    )
    got = notes(" Vale@Firm.test ")
    assert got["staff"] is True and len(got["ways"]) == 13
    assert got["ways"][0] == ["stated", "2026-12-01", LINE, None, SAID]
    assert got["ways"][1] == ["demonstrated", "2026-12-15", "Seen 13", None]


@pytest.mark.parametrize("who", ["counsel@outside.test", "guest@firm.test", "", "Vale"])
def test_nobody_off_the_staff_list_has_notes(notes, seat, who):  # noqa: F811
    _table(notes, seat, [(who, LINE, SAID, "stated")])
    assert notes(who) == {"ok": True, "staff": False, "ways": []}


def test_notes_that_cannot_be_read_are_never_none(notes):
    assert notes(VALE) == {"ok": True, "staff": True, "ways": []}, "nothing was ever kept"
    notes.db.write_bytes(b"not a database, at all" * 99)
    assert notes(VALE) == {"ok": False, "error": "notes_unread"}
    notes.config.unlink()
    assert notes(VALE)["ok"] is False


def test_a_table_from_before_their_words_were_kept_is_read(notes):
    with sqlite3.connect(notes.db) as conn:
        cols = "peer_id, source, recorded_at, preference, how_to_apply, superseded_by, kind, space, from_web"
        conn.execute(f"CREATE TABLE peer_preferences ({cols})")
        conn.execute(
            "INSERT INTO peer_preferences VALUES (?, 'stated', 'd', 'Short', NULL, NULL, 'preference', '', 0)",
            (VALE,),
        )
    assert notes(VALE)["ways"] == [["stated", "d", "Short", None]]
