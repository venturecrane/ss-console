"""Every program that reads a seat's settings does the same on a file in the new words as on the same file in the old.

Run, not read: each row of the caller table (contracts/seat-config-callers.json) over every real customer.yaml in both
spellings, then the four readers whose answer a client feels first: what the gate allows, what a save outside the gate
is allowed, what Hermes is configured with, and what the live config applier does with the renamed file.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from adapter.evidence import packet
from bin.lib.seat_callers.capture import _brief, run_site
from bin.lib.seat_callers.canon import Normaliser, digest
from bin.lib.seat_callers.discover import SiteSpec, discover
from bin.tests import answer_key_settings as key
from bin.tests import settings_words as words
from bin.tests import test_seat_limit_parity as parity
from bootstrap.translate import translate_customer_yaml
from bootstrap.validate import validate_customer_yaml
from core.caretaker import settings as applier
from operator_connector_sdk import seat_limit
from safety_substrate.invariants import trust_plugin
from shared import capabilities, exposure_override, seat_doc
from workspace_broker import litigation_intake, msgraph_reply_files, send_as_acts

REPO = words.OPERATOR.parent
CHANGES = (None, "autonomous", "confirm", "draft_for_review", "refused")


def _id(path: Path) -> str:
    return str(words.EVERY.index(path))


live = pytest.mark.parametrize("path", words.LIVE, ids=_id)
every = pytest.mark.parametrize("path", words.EVERY, ids=key.name)


def _spells_a_renamed_setting(site: SiteSpec) -> list[str]:
    """The old words written, as strings, by a reader that hands on the file as parsed and by whatever calls it."""
    called = re.compile(rf"\b(?:{Path(site.file).stem}|_H)\.{site.qualname}\(")
    old = [k["old"] for k in words.CONTRACT["keys"]]
    old += [word for rule in words.CONTRACT["values"] for word in rule["map"].values()]
    spelled = re.compile(rf"""["'](?:{"|".join(old)})["']""")
    found = []
    for source in words.OPERATOR.rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        if source == REPO / site.file or (called.search(text) and "tests" not in source.parts):
            found += [f"{source.relative_to(REPO)}: {hit}" for hit in spelled.findall(text)]
    return found


def _whole(doc: Any) -> tuple[str, str]:
    """The digests of a whole file: as parsed, and as the evidence packet copies it."""
    return digest(doc, Normaliser([])), digest(packet.redact_customer_yaml(doc), Normaliser([]))


def _hands_on(old: str, new: str, wholes: list[tuple[str, str]]) -> bool:
    """Both answers are the whole file in one form: as parsed in both spellings, or redacted in both."""
    return any(a in old and b in new for a, b in zip(*wholes, strict=True))


def test_a_reader_that_redacts_in_one_spelling_only_is_not_handing_on() -> None:
    wholes = [("parsed-old", "redacted-old"), ("parsed-new", "redacted-new")]
    assert _hands_on("return parsed-old", "return parsed-new", wholes)
    assert _hands_on("return redacted-old", "return redacted-new", wholes)
    assert not _hands_on("return redacted-old", "return parsed-new", wholes)


def test_every_reader_answers_alike_in_both_spellings() -> None:
    """FALSIFIER: parse the file with ``yaml.safe_load`` in any reader of a renamed setting and its row differs.

    Two kinds of row may differ. A loader whose whole answer is the file as parsed (or as the evidence packet copies
    it, redacted): only while neither it nor anything that calls it spells a renamed setting, since what is never asked
    for cannot be read as unset. And a site that asks the shared reader which words a file is in: only by that answer."""
    assert len(words.LIVE) >= 8
    pairs = [words.pair(path) for path in words.EVERY]
    old, new = ([(f"real-{i}", spelled[n]) for i, spelled in enumerate(pairs)] for n in (0, 1))
    as_parsed = [{i: _whole(words.yaml.safe_load(t)) for i, t in reals} for reals in (old, new)]
    sites = [s for s in discover(REPO) if s.concept == "customer-yaml" and "/tests" not in s.file]
    assert len(sites) > 90
    with ThreadPoolExecutor(max_workers=max(2, os.cpu_count() or 2)) as pool:
        jobs = [(site, reals) for site in sites for reals in (old, new)]
        ran = list(pool.map(lambda job: run_site(job[0], REPO, sys.executable, job[1]), jobs))
    differ, answered, handed_on = [], 0, []
    for n, site in enumerate(sites):
        one, other = (
            {r["input"]: _brief(r, True) for r in ran[2 * n + k].get("runs", []) if r.get("real")} for k in (0, 1)
        )
        assert set(one) == set(other), site
        answered += any(said.startswith("return") for said in one.values())
        if all(call.startswith("seat_config.uses_new_names(") for call in site.calls):
            assert all(s.startswith("return false") for s in one.values()), site
            assert all(s.startswith("return value:bool") for s in other.values()), site
            continue
        changed = [i for i in one if one[i] != other[i]]
        if changed and all(_hands_on(one[i], other[i], [whole[i] for whole in as_parsed]) for i in changed):
            handed_on.append(site)
            continue
        differ += [f"{site.file} {site.qualname} {i}: {one[i]} / {other[i]}" for i in changed]
    assert not differ, "\n".join(differ)
    assert [line for site in handed_on for line in _spells_a_renamed_setting(site)] == []
    assert answered > 80  # the comparison is of answers, not of the same refusal twice


# ------------------------------------------------------------- the gate and the save outside it


@live
def test_the_gate_and_the_save_outside_it_agree_whatever_the_client_changed(path: Path, tmp_path, monkeypatch) -> None:
    doc = words.read(path)
    seat, gate = doc["customer_id"], trust_plugin.enforce_module()
    levels = set()
    for who in [p["slug"] for p in doc["personas"]]:
        env = {"HERMES_ACTIVE_PROFILE": who, "SMD_CUSTOMER_SLUG": seat}
        for change in CHANGES:
            answers = []
            for spelled in words.pair(path):
                folder = tmp_path / f"{who}-{change}-{len(answers)}"
                folder.mkdir()
                kinds = sorted(exposure_override._OVERRIDABLE_ACTIONS)
                rows = tuple((seat, who, kind, change) for kind in kinds) if change else None
                laid = parity.Seat(folder, monkeypatch, parity.Case("", "", rows=rows, text=spelled, gateway=env))
                laid._env(env)
                effective = {k.value: v.value for k, v in gate._resolve_persona_exposure(who).items()}
                save = laid.reader(env)
                assert (save == parity.OK) == laid.gate_allows()
                answers.append((effective, save))
            assert answers[0] == answers[1] and answers[0][0]
            levels |= set(answers[0][0].values())
    assert len(levels) > 1


def test_a_level_in_the_new_words_is_not_read_as_unwritten(tmp_path, monkeypatch) -> None:
    """The failure this exists for: an unread word is an absent permission, and an absent one is a refusal."""
    persona = {"slug": "operator", "status": "active", "permissions": {"set": {parity.KIND: "handles_it"}}}
    seat = parity.Seat(tmp_path, monkeypatch, parity.Case("", "", [persona]))
    assert seat.reader(parity.GATEWAY) == seat_limit.refused(parity.KIND) == parity.OK
    assert seat.gate_allows()


# ------------------------------------------------------------- the answer key (answer_key_settings.py)


def test_the_answer_key_holds_every_settings_file_and_no_other() -> None:
    held, files = key.load(), sorted(key.name(path) for path in words.EVERY)
    assert [sorted(held[part]) for part in ("seat", "boot", "portal")] == [files] * 3
    assert all(set(rows) == set(key.KINDS) for rows in held["seat"].values())
    assert all(set(row) == set(key.CHANGES) for rows in held["seat"].values() for row in rows.values())


@every
def test_what_a_seat_allows_is_the_answer_key(path: Path, tmp_path: Path, monkeypatch) -> None:
    found: dict[str, dict[str, dict[str, str]]] = {}
    for shape, spelled in key.shapes(path).items():
        rows = found[shape] = {kind: {} for kind in key.KINDS}
        for change in key.CHANGES:
            folder = tmp_path / f"{shape}-{change}"
            folder.mkdir()
            for kind, row in key.answers(spelled, change, folder, monkeypatch).items():
                rows[kind][change] = row
    if key.WRITE:
        key.save("seat", key.name(path), found["as written"])
    held = key.load()["seat"][key.name(path)]
    moved = [
        f"{kind}, saved change {change}, {shape}:\n  key  {held[kind][change]}\n  now  {row}"
        for shape, rows in found.items()
        for kind, row_of in rows.items()
        for change, row in row_of.items()
        if row != held[kind][change]
    ]
    assert not moved, f"{path.parent.name}\n" + "\n".join(moved)


@every
def test_what_an_operator_boots_with_is_the_answer_key(path: Path, tmp_path: Path, monkeypatch) -> None:
    found = {}
    for shape, spelled in key.shapes(path).items():
        (tmp_path / shape).mkdir()
        found[shape] = key.boot(spelled, tmp_path / shape, monkeypatch)
    if key.WRITE:
        key.save("boot", key.name(path), found["as written"])
    held = key.load()["boot"][key.name(path)]
    moved = [
        f"{shape}, {part}, {name}: key {held[part].get(name)}, now {now[part].get(name)}"
        for shape, now in found.items()
        for part in held
        for name in sorted({*held[part], *now[part]})
        if held[part].get(name) != now[part].get(name)
    ]
    moved += [
        f"{shape}, {part}: the order changed"
        for shape, now in found.items()
        for part in held
        if not moved and list(now[part]) != list(held[part])
    ]
    assert not moved, f"{path.parent.name}, generated files in {tmp_path}\n" + "\n".join(moved)


# ------------------------------------------------------------- what Hermes is given


def _translated(tmp: Path, spelled: str) -> dict[str, bytes]:
    """The whole of Hermes' home as the boot writes it, from the same paths each time."""
    home = tmp / "hermes"
    shutil.rmtree(home, ignore_errors=True)
    source = tmp / "customer.yaml"
    source.write_text(spelled, encoding="utf-8")
    slugs = translate_customer_yaml(
        customer_yaml_path=str(source),
        hermes_home=str(home),
        skills_dir=str(words.OPERATOR / "skills"),
        roles_dir=str(words.OPERATOR / "roles"),
    )
    assert slugs
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*")) if p.is_file()}


@live
def test_a_file_that_still_prepares_a_save_runs_as_one_that_makes_it(path: Path, tmp_path: Path, monkeypatch) -> None:
    """The word a forgotten seat's file may hold, set and limit, in both spellings: it boots, tells the Operator the
    same, and saves at the gate and outside it. FALSIFIER: empty ``older_levels`` and every one of these fails."""
    monkeypatch.setenv("SMD_SPEC_ROOT", str(tmp_path / "no-specs"))
    source = tmp_path / "customer.yaml"
    now, older = words.saving_at(path, "autonomous"), words.saving_at(path, "draft_for_review")
    want = _translated(tmp_path, words.text(now))
    for n, doc in enumerate((older, words.in_new_words(older))):
        assert "internal_write: autonomous" not in words.text(doc)
        source.write_text(words.text(doc), encoding="utf-8")
        assert validate_customer_yaml(source) == []
        assert _translated(tmp_path, words.text(doc)) == want
        for who in [p["slug"] for p in now["personas"]]:
            env = {"HERMES_ACTIVE_PROFILE": who, "SMD_CUSTOMER_SLUG": now["customer_id"]}
            folder = tmp_path / f"{n}-{who}"
            folder.mkdir()
            seat = parity.Seat(folder, monkeypatch, parity.Case("", "", text=words.text(doc), gateway=env))
            seat._env(env)
            assert seat.reader(env) == parity.OK and seat.gate_allows()


@live
def test_hermes_is_configured_byte_for_byte_alike(path: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SMD_SPEC_ROOT", str(tmp_path / "no-specs"))
    old, new = (_translated(tmp_path, spelled) for spelled in words.pair(path))
    assert sorted(old) == sorted(new) and any(name.endswith("config.yaml") for name in old)
    assert [name for name in old if old[name] != new[name]] == []


# ------------------------------------------------------------- the renamed file arriving on a running seat


@live
def test_the_renamed_file_applies_live_and_changes_nothing(path: Path, tmp_path: Path) -> None:
    """A rename touches rebuild-class places (memory, people), so a diff that saw words would hold it for a rebuild."""
    old, new = (s.encode("utf-8") for s in words.pair(path))
    volume = tmp_path / "customer.yaml"
    for before, after in ((old, new), (new, old)):
        volume.write_bytes(before)
        s3 = SimpleNamespace(get_object=lambda after=after, **_: {"Body": io.BytesIO(after)})
        rows: list[tuple[Any, ...]] = []
        audit = SimpleNamespace(execute=lambda *row, rows=rows: rows.append(row))
        done = applier.apply(s3_client=s3, bucket="b", slug="example-seat", volume_path=volume, audit_client=audit)
        assert (done.outcome, done.changed, done.reasons) == (applier.ApplyOutcome.APPLIED, (), ())
        assert volume.read_bytes() == after
        assert json.loads(rows[0][-1])["changed_count"] == 0


@pytest.mark.parametrize("text", ["a: [", "x: 2026-02-30", "[" * 5000], ids=["syntax", "date", "nesting"])
def test_a_file_yaml_cannot_read_is_an_error_not_a_crash(text: str, tmp_path: Path) -> None:
    """The live applier refuses a file by the validator's errors; an exception would escape it."""
    source = tmp_path / "customer.yaml"
    source.write_text(text, encoding="utf-8")
    (error,) = validate_customer_yaml(source)
    assert "not valid YAML" in error


# ------------------------------------------------------------- one setting under both words


@live
def test_a_bad_level_is_refused_as_often_in_the_new_words(path: Path, tmp_path: Path) -> None:
    """FALSIFIER: hand the checks after the conflict check the file as written and the new spelling passes clean."""
    source = tmp_path / "customer.yaml"

    def errors(level: str, limit: str | None) -> list[int]:
        doc = words.read(path)
        persona = doc["personas"][0]["entitlements"]
        persona["exposure"]["internal_write"] = level
        if limit:
            persona["exposure_ceiling"] = {**(persona.get("exposure_ceiling") or {}), "internal_write": limit}
        counts = []
        for spelled in (doc, words.in_new_words(doc)):
            source.write_text(words.text(spelled), encoding="utf-8")
            counts.append(len(validate_customer_yaml(source)))
        return counts

    sound = errors("autonomous", "autonomous")
    assert sound == [0, 0]
    for level, limit in (
        ("bogus", None),
        ("confirm", None),
        ("draft_for_review", "refused"),
    ):  # none, not one saving has, too high
        old, new = errors(level, limit)
        assert old == new > 0, (level, limit)


@live
def test_the_document_the_gateway_plugins_share_is_in_the_old_words(path: Path, tmp_path: Path, monkeypatch) -> None:
    """``shared.seat_doc.live_doc`` hands them what ``shared.capabilities.read`` answers, already translated."""
    source = tmp_path / "customer.yaml"
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(source))
    for spelled in words.pair(path):
        source.write_text(spelled, encoding="utf-8")
        assert seat_doc.live_doc() == words.read(path)


def _by_path(file: str) -> Any:
    spec = importlib.util.spec_from_file_location(Path(file).stem.replace("-", "_"), words.OPERATOR / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WHOLE_FILE_READERS = {
    "capabilities.read": capabilities.read,
    "ensure-disabled-skills": _by_path("templates/ensure-disabled-skills.py")._load_yaml,
    "ensure-operator-identity": _by_path("templates/ensure-operator-identity.py")._load_yaml,
    "msgraph_reply_files": msgraph_reply_files._config,
    "skill_helpers": _by_path("templates/skill_helpers.py").load_customer_yaml,
}


@pytest.mark.parametrize("reader", WHOLE_FILE_READERS.values(), ids=WHOLE_FILE_READERS)
@live
def test_a_reader_of_the_whole_file_answers_as_the_plain_parse_of_the_old_words(path: Path, reader, tmp_path) -> None:
    """These parsed the file plainly until 2026-12-27. FALSIFIER: put ``yaml.safe_load`` back in one."""
    source = tmp_path / "customer.yaml"
    old, new = words.pair(path)
    before = words.text(words.yaml.safe_load(old))
    assert words.text(words.yaml.safe_load(new)) != before  # the plain parse does not answer this
    for spelled in (old, new):
        source.write_text(spelled, encoding="utf-8")
        assert words.text(reader(source)) == before


@live
def test_a_file_with_both_words_is_refused_and_a_running_reader_takes_the_old(path: Path, tmp_path: Path) -> None:
    doc = words.read(path)
    persona = doc["personas"][0]
    persona["entitlements"]["exposure"]["external_send_as_staff"] = "confirm"
    persona["permissions"] = {"set": {"external_send_as_staff": "handles_it"}}
    source = tmp_path / "customer.yaml"
    source.write_text(words.text(doc), encoding="utf-8")
    (error,) = validate_customer_yaml(source)
    assert "personas[0].permissions" in error and "personas[0].entitlements" in error
    assert send_as_acts._authors_confirm(send_as_acts._seat(source))
    del persona["entitlements"]
    source.write_text(words.text(doc), encoding="utf-8")
    assert not send_as_acts._authors_confirm(send_as_acts._seat(source))


def test_sending_as_a_staff_member_is_read_in_the_new_words(tmp_path: Path) -> None:
    source = tmp_path / "customer.yaml"
    source.write_text("personas: [{permissions: {set: {external_send_as_staff: asks_first}}}]\n")
    assert send_as_acts._authors_confirm(send_as_acts._seat(source))


def test_the_broker_reads_a_routines_cap_in_the_new_word_and_a_firm_file_as_written(tmp_path, monkeypatch) -> None:
    source = tmp_path / "customer.yaml"
    source.write_text("personas: [{skills: [{name: litigation-status, settings: {per_task_cap_usd: 7}}]}]\n")
    assert litigation_intake.settings_of(litigation_intake.skill_entry(source)) == {"per_job_cap_usd": 7}
    firm = tmp_path / "litigation-firm.yaml"
    firm.write_text("per_job_cap_usd: 7\nbudget: {per_job_cap_usd: 7}\nmonthly_budget_usd: 70\n")
    assert litigation_intake.firm_config(firm) == words.as_written(firm)
