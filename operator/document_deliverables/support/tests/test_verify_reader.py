"""The check's independent reader (verify_reader.py): one fresh call per page, fixed words only, spend on the ledger.

Every value here is invented: the page, the statements, the provider and the amounts. The client is a fake that
records each request; no call reaches the network.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from packs.law_ca.documents import models as model_table
from document_deliverables.support import verify_reader as vr
from document_deliverables.support.prepare_reads import RUNS, row_spent
from document_deliverables.support.wrapper_api import api_error

PAGE = "Invented Imaging Center\nStatement of account\nCharges: $6,900.00\nPaid: $4,210.00\nDate of service: 03/04/25"
STATEMENTS = ["Invented Imaging Center billed $4,210.00.", "The scan was on March 4, 2025."]
BEFORE = ["The client was seen after the fall.", "Invented Imaging Center billed $4,210.00."]


def _message(text: str) -> Any:
    usage = SimpleNamespace(input_tokens=900, output_tokens=40, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)  # fmt: skip
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage)


class Fake:
    """messages.create answers each call from ``answers`` in turn (a string, or an exception to raise)."""

    def __init__(self, *answers: Any) -> None:
        self.answers, self.calls = list(answers), []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **params: Any) -> Any:
        self.calls.append(params)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return _message(answer)


def _good(*pairs: tuple[str, str]) -> str:
    return json.dumps([{"n": i, "verdict": v, "part": p} for i, (v, p) in enumerate(pairs, 1)])


def test_the_request_carries_the_page_and_numbered_statements_and_their_context_and_nothing_else(
    tmp_path: Path,
) -> None:
    fake = Fake(_good(("differs", "amount"), ("states", "date")))
    got = vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    assert got == [vr.Verdict("differs", "amount"), vr.Verdict("states", "date")]
    (params,) = fake.calls
    assert params["model"] == "claude-sonnet-5-5"
    assert "tools" not in params and "tool_choice" not in params
    assert [b["text"] for b in params["system"]] == [vr.BRIEF]
    (message,) = params["messages"]
    (block,) = message["content"]
    text = block["text"]
    assert PAGE in text
    listed = json.loads(text.split("STATEMENTS:\n", 1)[1])
    assert listed == [{"n": 1, "before": BEFORE[0], "statement": STATEMENTS[0]},
                      {"n": 2, "before": BEFORE[1], "statement": STATEMENTS[1]}]  # fmt: skip
    # Nothing else: the page block, the list and their two headings.
    assert text == f"PAGE:\n<<<\n{PAGE}\n>>>\n\nSTATEMENTS:\n{json.dumps(listed, ensure_ascii=False, indent=1)}"


def test_the_order_is_the_callers(tmp_path: Path) -> None:
    fake = Fake(_good(("states", "date"), ("differs", "amount")))
    reverse = list(reversed(STATEMENTS))
    got = vr.read(PAGE, reverse, list(reversed(BEFORE)), model="claude-opus-5-5", home=tmp_path, client=fake)
    listed = json.loads(fake.calls[0]["messages"][0]["content"][0]["text"].split("STATEMENTS:\n", 1)[1])
    assert [x["statement"] for x in listed] == reverse
    assert got == [vr.Verdict("states", "date"), vr.Verdict("differs", "amount")]


def test_parse_accepts_the_strict_shape_in_any_order_and_drops_other_fields() -> None:
    text = json.dumps([{"n": 2, "verdict": "silent", "part": "other", "why": "invented free text"},
                       {"n": 1, "verdict": "no_fact", "part": "quote"}])  # fmt: skip
    got = vr.parse(text, 2)
    assert got == [vr.Verdict("no_fact", "quote"), vr.Verdict("silent", "other")]
    assert all(set(vars(v)) == {"verdict", "part"} for v in got)
    assert vr.parse(f"```json\n{text}\n```", 2) == got


@pytest.mark.parametrize(
    "text",
    [
        "",
        "the page states it",
        '{"n": 1, "verdict": "states", "part": "date"}',
        _good(("states", "date")),  # one answer for two statements
        _good(("states", "date"), ("states", "date"), ("states", "date")),
        json.dumps([{"n": 1, "verdict": "states", "part": "date"}, {"n": 1, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": 1, "verdict": "states", "part": "date"}, {"n": 3, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": "1", "verdict": "states", "part": "date"}, {"n": 2, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": True, "verdict": "states", "part": "date"}, {"n": 2, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": 1, "verdict": "agrees", "part": "date"}, {"n": 2, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": 1, "verdict": "states", "part": "dosage"}, {"n": 2, "verdict": "states", "part": "date"}]),
        json.dumps([{"n": 1, "verdict": "states"}, {"n": 2, "verdict": "states", "part": "date"}]),
        json.dumps([["states", "date"], {"n": 2, "verdict": "states", "part": "date"}]),
        _good(("states", "date"), ("states", "date")) + " and that is all",
    ],
)
def test_parse_rejects_every_other_shape(text: str) -> None:
    with pytest.raises(ValueError):
        vr.parse(text, 2)


def test_an_unparseable_answer_is_asked_once_more(tmp_path: Path) -> None:
    fake = Fake("not json", _good(("states", "amount"), ("silent", "date")))
    got = vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    assert len(fake.calls) == 2
    assert got == [vr.Verdict("states", "amount"), vr.Verdict("silent", "date")]


def test_two_unparseable_answers_are_unavailable_and_no_third_call(tmp_path: Path) -> None:
    fake = Fake("not json", _good(("states", "amount")), _good(("states", "amount"), ("states", "date")))
    with pytest.raises(vr.Unavailable):
        vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    assert len(fake.calls) == 2


def test_a_model_that_cannot_be_reached_is_unavailable(tmp_path: Path) -> None:
    pytest.importorskip("anthropic")  # the wrapper's client is the task runner's
    fake = Fake(api_error("HTTP 401"))
    with pytest.raises(vr.Unavailable):
        vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    assert len(fake.calls) == 1


def test_a_client_with_no_key_is_unavailable_and_never_called(tmp_path: Path) -> None:
    class NoKey(Fake):
        def ready(self) -> bool:
            return False

    fake = NoKey(_good(("states", "amount"), ("states", "date")))
    with pytest.raises(vr.Unavailable) as got:
        vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    assert fake.calls == [] and got.value.permanent  # waiting will not bring a key


def test_no_statement_or_page_word_is_written_under_home_and_the_spend_is_on_the_ledger(tmp_path: Path) -> None:
    marker = "PLANTEDWORDZQXV"
    statements = [f"Invented provider {marker} billed $4,210.00.", "The scan was on March 4, 2025."]
    fake = Fake("not json", _good(("differs", "amount"), ("states", "date")))
    vr.read(PAGE, statements, [marker, ""], model="claude-sonnet-5-5", home=tmp_path, client=fake)
    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert written == [vr.ledger_path(tmp_path)]
    assert vr.ledger_path(tmp_path).parent == tmp_path / RUNS
    for path in written:
        body = path.read_text(encoding="utf-8")
        assert marker not in body and "Invented" not in body and "4,210" not in body
    rows = [json.loads(x) for x in vr.ledger_path(tmp_path).read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 and all(r["stage"] == vr.STAGE and r["in"] == 900 for r in rows)
    assert row_spent(tmp_path) == 0.0  # the ledger alone is not a run's result: the caller settles it


def test_models_are_the_two_keys_of_the_one_table() -> None:
    assert vr.models() == (model_table.of("verify:a"), model_table.of("verify:b"))
    assert vr.models() == ("claude-sonnet-5-6", "claude-opus-5-6")


def test_project_is_positive_and_grows_with_the_page_and_the_statements() -> None:
    short = vr.project(PAGE, STATEMENTS, "claude-sonnet-5-5")
    longer = vr.project(PAGE * 40, STATEMENTS, "claude-sonnet-5-5")
    more = vr.project(PAGE, STATEMENTS * 6, "claude-sonnet-5-5")
    assert 0 < short < longer and short < more
    assert vr.project(PAGE, STATEMENTS, "claude-opus-5-5") > short  # the dearer model costs more


def test_project_covers_what_a_call_is_charged(tmp_path: Path) -> None:
    from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner

    from document_deliverables.support import direct_model

    fake = Fake(_good(("differs", "amount"), ("states", "date")))
    vr.read(PAGE, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake)
    (row,) = [json.loads(x) for x in vr.ledger_path(tmp_path).read_text(encoding="utf-8").splitlines()]
    assert Pricing.load(direct_model.PRICING).price_row(row) <= vr.project(PAGE, STATEMENTS, "claude-sonnet-5-5")


def test_a_refused_request_is_permanent_and_an_outage_is_not() -> None:
    class Refused(Exception):
        status_code = 401

    class Busy(Exception):
        status_code = 429

    for exc, permanent in ((Refused("x"), True), (Busy("x"), False), (TimeoutError("x"), False)):
        wrapped = RuntimeError("stage failed")
        wrapped.__cause__ = exc
        assert vr._refused(wrapped) is permanent
    assert vr.Unavailable("no_client_key", permanent=True).permanent and not vr.Unavailable("unreachable").permanent


# -- a page given as its picture (verify_pictures.py) ------------------------------------------------------------

PICTURE = "iVBORw0KGgoinventedpicture"
TOKEN = "<<picture>> verify-picture-v1 render-v1 abc 3 lead_only"


def test_a_picture_is_sent_as_an_image_block_then_the_statements_and_never_the_page_string(tmp_path: Path) -> None:
    fake = Fake(_good(("silent", "amount"), ("states", "date")))
    got = vr.read(TOKEN, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake, picture=PICTURE)
    assert got == [vr.Verdict("silent", "amount"), vr.Verdict("states", "date")]
    (params,) = fake.calls
    assert [b["text"] for b in params["system"]] == [vr.PICTURE_BRIEF]
    image, text = params["messages"][0]["content"]
    assert image == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PICTURE}}
    assert text["type"] == "text" and text["text"].startswith("STATEMENTS:\n")
    assert TOKEN not in json.dumps(params) and "PAGE:" not in text["text"]


def test_the_picture_brief_has_its_own_version_and_the_text_brief_is_unchanged() -> None:
    assert vr.BRIEF_VERSION == "verify-v2" and vr.PICTURE_BRIEF_VERSION != vr.BRIEF_VERSION
    assert vr.PICTURE_BRIEF_VERSION in vr.PICTURE_BRIEF and vr.BRIEF_VERSION not in vr.PICTURE_BRIEF
    assert "picture" in vr.PICTURE_BRIEF and "picture" not in vr.BRIEF
    assert "handwritten" in vr.PICTURE_BRIEF and "with certainty" in vr.PICTURE_BRIEF


def test_a_picture_projection_counts_the_picture_and_not_the_page_string() -> None:
    from document_deliverables.support.verify_pictures import PICTURE_TOKENS

    text = vr.project(TOKEN, STATEMENTS, "claude-sonnet-5-5")
    pic = vr.project(TOKEN, STATEMENTS, "claude-sonnet-5-5", picture=True)
    long_token = vr.project(TOKEN * 50, STATEMENTS, "claude-sonnet-5-5", picture=True)
    assert pic > text and long_token == pic  # the page string is excluded from a picture's projection
    assert PICTURE_TOKENS == 4800


def test_a_picture_projection_covers_what_a_picture_call_is_charged(tmp_path: Path) -> None:
    from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner

    from document_deliverables.support import direct_model

    fake = Fake(_good(("states", "amount"), ("states", "date")))
    vr.read(TOKEN, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake, picture=PICTURE)
    (row,) = [json.loads(x) for x in vr.ledger_path(tmp_path).read_text(encoding="utf-8").splitlines()]
    assert Pricing.load(direct_model.PRICING).price_row(row) <= vr.project(
        TOKEN, STATEMENTS, "claude-sonnet-5-5", picture=True
    )


def test_a_thin_page_sends_its_files_own_layer_beside_the_picture_and_projects_it(tmp_path: Path) -> None:
    fake = Fake(_good(("states", "amount"), ("states", "date")))
    layer = "Invented Records Desk fax header"
    vr.read(TOKEN, STATEMENTS, BEFORE, model="claude-sonnet-5-5", home=tmp_path, client=fake, picture=PICTURE,
            layer=layer)  # fmt: skip
    _image, text = fake.calls[0]["messages"][0]["content"]
    assert text["text"].startswith(f"PRINTED TEXT LAYER:\n<<<\n{layer}\n>>>\n\nSTATEMENTS:\n")
    assert "PRINTED TEXT LAYER" in vr.PICTURE_BRIEF
    assert "The picture decides only what the layer does not hold" in vr.PICTURE_BRIEF  # the layer is exact
    assert vr.PICTURE_BRIEF_VERSION == "verify-picture-v3"
    bare = vr.project(TOKEN, STATEMENTS, "claude-sonnet-5-5", picture=True)
    assert vr.project(TOKEN, STATEMENTS, "claude-sonnet-5-5", picture=True, layer=layer * 200) > bare
