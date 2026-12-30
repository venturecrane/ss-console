"""The settings-name table and its translation (shared/seat_config.py), on the real customer.yaml files.

A client's settings may be written in the new words or the old ones
(contracts/client-settings-names.yaml). ``canonical`` hands every program the old
ones, so a rename never makes a program read a setting as unset. The programs
themselves are run over both spellings in test_settings_names_readers.py.
"""

from __future__ import annotations

import copy
import logging
import random
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from bin.tests import settings_words as words
from safety_substrate.invariants import trust_plugin
from shared import seat_config as sc

WRONG: list[Any] = [None, [], {}, "a word", 7, True, ["a", {"b": 1}], {"a": ["b"]}, [None, [], 3], {1: {2: 3}}]


def _id(path: Path) -> str:
    return str(words.EVERY.index(path))


def test_the_embedded_table_is_the_contract() -> None:
    assert words.CONTRACT["version"] == sc.SETTINGS_NAMES
    assert [(k["at"], k["new"], k["old"]) for k in words.CONTRACT["keys"]] == list(sc.SETTING_KEYS)
    values = [(v["at"], bool(v.get("each_value")), v["map"]) for v in words.CONTRACT["values"]]
    assert values == list(sc.SETTING_VALUES)
    assert words.CONTRACT["older_levels"] == sc.OLDER_LEVELS
    assert set(words.CONTRACT) == {"version", "scale", "keys", "values", "older_levels"}


def test_the_scale_is_the_seats_order_and_the_settings_words() -> None:
    """The console reads ``scale``, the most strict first; the seat ranks by ``LEVELS``, the least strict first."""
    scale = words.CONTRACT["scale"]
    assert [level["value"] for level in scale] == list(reversed(sc.LEVELS))
    assert [level.value for level in trust_plugin.enforce_module().Ceiling] == list(sc.LEVELS)
    word_for = {level["word"]: level["value"] for level in scale}
    levels = [v["map"] for v in words.CONTRACT["values"] if v.get("each_value")]
    assert levels and all(m.items() <= word_for.items() for m in levels)


@pytest.mark.parametrize("path", words.EVERY, ids=_id)
def test_a_current_file_is_read_exactly_as_before(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    plain, before = yaml.safe_load(source), yaml.safe_load(source)
    if words.read(path) != plain:
        pytest.skip("this file has a new word or an older level; the tests below read those")
    assert sc.canonical(plain) == before and sc.canonical(plain) is not plain and plain == before
    # The dump too: key order and YAML's shared nodes are what a program writes back out.
    assert yaml.safe_dump(sc.parse(source), sort_keys=False) == yaml.safe_dump(before, sort_keys=False)
    assert sc.load(path, encoding="utf-8", on_missing="raise") == before
    assert sc.name_conflicts(plain) == []


@pytest.mark.parametrize("path", words.EVERY, ids=_id)
def test_a_file_in_the_new_words_is_read_as_the_old_one(path: Path) -> None:
    old = words.read(path)
    new = words.in_new_words(old)
    assert new != old and sc.uses_new_names(new) and sc.name_conflicts(new) == []
    kept = copy.deepcopy(new)
    got = sc.canonical(new)
    assert got == old and new == kept and sc.load(path, encoding="utf-8", on_missing="raise") == old
    assert words.text(got) == words.text(old)  # the keys' order as well
    assert sc.canonical(got) == got


@pytest.mark.parametrize("where", ["exposure", "exposure_ceiling"])
@pytest.mark.parametrize("spelled", ["draft_for_review", "prepares_it"])
def test_an_older_level_is_read_as_the_one_that_took_its_place(where: str, spelled: str) -> None:
    """Only for the kind that no longer has it, only among its levels, and a file in the old words stays one."""
    levels = {"internal_write": spelled, "external_send": spelled, "commitment": spelled}
    doc = {"personas": [{}, {"entitlements": {where: levels}}], "internal_write": spelled}
    got = sc.canonical(doc)
    sends = "draft_for_review"
    want = {"internal_write": "autonomous", "external_send": sends, "commitment": sends}
    assert got["personas"][1]["entitlements"] == {where: want} and got["internal_write"] == spelled
    assert sc.canonical(got) == got and doc["personas"][1]["entitlements"][where] is levels
    assert sc.uses_new_names(doc) is (spelled == "prepares_it")
    assert sc.changed_level("internal_write", sends) == "autonomous" and sc.changed_level("commitment", sends) == sends


def test_a_files_words_are_told_from_its_text_too() -> None:
    for path in words.LIVE:
        for spelled, new in zip(words.pair(path), (False, True), strict=True):
            assert sc.uses_new_names(spelled) is sc.uses_new_names(spelled.encode("utf-8")) is new
    with pytest.raises(yaml.YAMLError):
        sc.uses_new_names("a: [")
    with pytest.raises(yaml.YAMLError):
        sc.uses_new_names(b"\xff\xfe\x00")


def test_every_row_of_the_table_is_exercised() -> None:
    """The real files do not carry all of it, so one document that does; each row is worth nothing to the others."""
    whole = {
        "personas": [
            {
                "entitlements": {
                    "exposure": {"a": "autonomous", "b": "confirm", "c": "draft_for_review", "d": "refused"},
                    "exposure_ceiling": {"a": "confirm"},
                },
                "skills": [{"settings": {"per_job_cap_usd": 7}}],
            }
        ],
        "people": [{"channel": "telegram"}],
        "memory": {"user_profile_enabled": False},
        "machine": {"lane_memory_mb": {"demand": 512}},
        "users": [{"role": "principal"}, {"role": "staff"}],
    }
    new = words.in_new_words(whole)
    written = set(re.findall(r"\w+", words.text(new)))
    renames = [(word, old) for _, word, old in sc.SETTING_KEYS]
    renames += [pair for _, _, each in sc.SETTING_VALUES for pair in each.items()]
    for word, old in renames:
        assert word in written and old not in written
    assert sc.canonical(new) == whole


# ------------------------------------------------------------- files nobody wrote out


def _spots(doc: Any) -> list[tuple[Any, Any]]:
    """Every (container, key) on the way to, or at, a place the table names."""
    out: list[tuple[Any, Any]] = []
    for at in {rule["at"] for rule in (*words.CONTRACT["keys"], *words.CONTRACT["values"])}:
        steps = at.split(".")
        for n in range(1, len(steps) + 1):
            for _, node in words.places(doc, ".".join(steps[:n])):
                if isinstance(node, dict):
                    out += [(node, key) for key in node]
                elif isinstance(node, list):
                    out += [(node, i) for i in range(len(node))]
    return out + [(doc, key) for key in doc]


def _spoil(doc: Any, rng: random.Random) -> Any:
    """A real file with a few of its settings made some other shape, or a level nobody knows."""
    out = copy.deepcopy(doc)
    for _ in range(rng.randrange(4)):
        holder, key = rng.choice(_spots(out))
        holder[key] = copy.deepcopy(rng.choice([*WRONG, "handles_something"]))
    return out


@pytest.mark.parametrize("path", words.EVERY, ids=_id)
def test_any_mix_of_words_and_shapes_reads_as_the_old_file(path: Path) -> None:
    """A new key with old levels, one persona renamed and one not, an unknown level, a list where a mapping belongs:
    drawn from the real files, at places drawn at random. Whatever the shape, what is read is the old file."""
    real = words.read(path)
    mixed = 0
    for seed in range(150):
        rng = random.Random(seed)
        old = _spoil(real, rng)
        assert sc.canonical(old) == old
        share = rng.random()
        new = words.in_new_words(old, lambda where, rng=rng, share=share: rng.random() < share)
        kept = copy.deepcopy(new)
        assert sc.canonical(new) == old, seed
        assert new == kept and sc.name_conflicts(new) == []
        assert sc.uses_new_names(new) == (new != old)
        mixed += old != new != words.in_new_words(old)
    assert mixed > 20  # the draw really made files in both words at once


@pytest.mark.parametrize("doc", [None, "", "permissions", 3, [], ["personas"], [{"personas": []}]], ids=repr)
def test_a_file_that_is_no_mapping_comes_back_as_it_was(doc: Any) -> None:
    assert sc.canonical(doc) == doc and sc.name_conflicts(doc) == [] and not sc.uses_new_names(doc)


def test_a_value_no_word_could_be_is_left_alone() -> None:
    odd = [["handles_it"], {"handles_it": "handles_it"}, None, 1.5, True, float("inf")]
    doc = {
        "users": [{"role": v} for v in odd],
        "personas": [{"permissions": {"set": {i: v for i, v in enumerate(odd)}}}],
    }
    got = sc.canonical(doc)
    assert got["users"] == doc["users"]
    assert got["personas"][0]["entitlements"]["exposure"] == doc["personas"][0]["permissions"]["set"]


def test_a_document_that_holds_itself_is_read() -> None:
    doc = yaml.safe_load("personas: &p\n  - permissions: *p\n    entitlements: *p\n")
    assert sc.canonical(doc)["personas"][0]["entitlements"] is not None
    assert len(sc.name_conflicts(doc)) >= 1


# ------------------------------------------------------------- the same words elsewhere


def test_the_same_word_off_its_path_is_another_setting() -> None:
    """A firm file's own job cap, a police agency's channel, and the new words where the table does not name them."""
    doc = {
        "budget": {"per_job_cap_usd": 9, "per_task_cap_usd": 8},
        "form_letters": {"agencies": [{"channel": "mail", "communication_channel": "portal"}]},
        "permissions": {"set": {"a": "handles_it"}},
        "personas": [{"skills": [{"per_task_cap_usd": 1, "settings": {"set": "asks_first"}}], "role": "administrator"}],
        "scope": {"people": [{"communication_channel": "x"}], "role": "administrator"},
        "personas[]": {"permissions": 1},
        "memory": [{"relationships_enabled": True}],
        "machine": {"machine": {"work_memory_mb": 1}},
    }
    assert sc.canonical(doc) == doc and not sc.uses_new_names(doc)


def test_the_real_files_own_letter_channels_are_untouched() -> None:
    seen = 0
    for path in words.EVERY:
        old = words.read(path)
        rest = {k: v for k, v in old.items() if k not in {"personas", "people", "users", "memory", "machine"}}
        got = sc.canonical(words.in_new_words(old))
        assert {k: got[k] for k in rest} == rest
        seen += "channel: " in words.text(rest)
    assert seen  # some real file does carry one


def _beside() -> list[Path]:
    """Every other YAML document the seat's reader could be handed: what lies beside a customer.yaml, and firm files."""
    near = [p for p in words.CUSTOMERS.rglob("*.yaml") if p.name != "customer.yaml"]
    firm = [p for p in words.OPERATOR.rglob("*firm*.yaml") if "node_modules" not in p.parts]
    return sorted({*near, *firm})


def test_no_file_beside_customer_yaml_is_changed_by_the_reader() -> None:
    files = _beside()
    assert len(files) > 15 and {"initiation-card.yaml", "routine-grid.yaml"} <= {p.name for p in files}
    for path in files:
        try:
            plain = words.as_written(path)
        except yaml.YAMLError:
            continue  # a fixture that is not meant to parse
        assert sc.load(path, encoding="utf-8", on_missing="raise") == plain, path
        assert not sc.uses_new_names(plain), path


# ------------------------------------------------------------- both words at once


def test_the_old_word_stands_and_a_difference_is_logged_once_without_its_values(caplog: Any) -> None:
    source = (
        "personas:\n"
        "- permissions: {set: {external_send: handles_it}, limit: {external_send: handles_it}}\n"
        "  entitlements: {exposure: {external_send: confirm}, limit: {external_send: asks_first}}\n"
        "machine: {work_memory_mb: {demand: 4321}, lane_memory_mb: {demand: 512}}\n"
    )
    with caplog.at_level(logging.WARNING):
        got = sc.parse(source)
    assert got["personas"][0]["entitlements"] == {
        "exposure": {"external_send": "confirm"},
        "exposure_ceiling": {"external_send": "confirm"},
    }
    assert got["machine"] == {"lane_memory_mb": {"demand": 512}}
    (record,) = caplog.records
    said = record.getMessage()
    assert "personas[0].permissions and personas[0].entitlements" in said
    assert "machine.work_memory_mb and machine.lane_memory_mb" in said
    assert not any(value in said for value in ("handles_it", "autonomous", "confirm", "4321", "512"))


def test_both_words_saying_one_thing_are_a_conflict_but_nothing_to_log(caplog: Any) -> None:
    source = "personas:\n- permissions: {set: {a: asks_first}}\n  entitlements: {exposure: {a: confirm}}\n"
    with caplog.at_level(logging.WARNING):
        got = sc.parse(source)
    assert got == {"personas": [{"entitlements": {"exposure": {"a": "confirm"}}}]} and not caplog.records
    assert sc.name_conflicts(yaml.safe_load(source)) == [("personas[0].permissions", "personas[0].entitlements")]


@pytest.mark.parametrize(("at", "new", "old"), sc.SETTING_KEYS)
def test_every_setting_carried_twice_is_named_by_both_its_paths(at: str, new: str, old: str) -> None:
    node: Any = {new: {"x": 1}, old: {"x": 2}}
    where = ""
    for step in reversed(at.split(".")):
        name = step.removesuffix("[]")
        node = {name: [{}, node] if name != step else node}
        where = f"{name}{'[1]' if name != step else ''}.{where}"
    assert sc.name_conflicts(node) == [(f"{where}{new}", f"{where}{old}")]
    assert old in words.text(sc.canonical(node)) and new not in words.text(sc.canonical(node))
