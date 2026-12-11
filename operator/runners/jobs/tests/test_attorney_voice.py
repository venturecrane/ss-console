"""Every drafted document is written in the firm's baseline voice, varied for the attorney it is for, and the
seat's drafting lane and the client workspace's route choose that voice the same way (2026-12-10).

The attorney is the matter's responsible attorney unless the request names another of the firm's
attorneys; who sent the request never decides it. The voice is the SDK's one selection
(operator_connector_sdk.library.voice): the firm's own finished documents, the attorney's own, the wording
rules by whom they name, and the attorney's recorded preferences. Every firm, attorney, file, rule and
preference here is invented.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import library_testkit as lt
from operator_connector_sdk.library import EXAMPLE, MemoryLibrary, voice
from operator_connector_sdk.library.caller import VOICE, record_problems
from jobs import wording_rules_store
from jobs.drafting import attorney_voice, compose, firm_rules, library_examples as LE, library_pick
from test_drafting_exemplars_by_set_type import _firm
from test_drafting_library_examples import _paper

OPERATOR = Path(__file__).resolve().parents[3]
if str(OPERATOR) not in sys.path:
    sys.path.insert(0, str(OPERATOR))

RESPONSE, SROG = "discovery_response", "special_interrogatories"
ANN, BO, CY = "Ann Field", "Bo Grant", "Cy Hale"
ROSTER = {
    "schema_version": 1,
    "attorneys": [
        {"name": ANN, "emails": ["ann@firm.example"]},
        {"name": BO, "emails": ["bo@firm.example"]},
        {"name": CY, "emails": ["cy@firm.example"]},
    ],
}
#: A paralegal: sends requests, is no attorney, has no voice of their own.
PARALEGAL = "pat@firm.example"


def _rule(rule_id: str, attorney: str | None) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "text": f"Rule {rule_id}.",
        "wording": [f"Rule {rule_id} words."],
        "doc_kinds": [RESPONSE],
        "attorney": attorney,
        "property": "voice",
        "at": "2026-12-01T00:00:00Z",
        "instructed_by": "admin@firm.example",
        "applied_by": "admin@firm.example",
    }


RULES = [_rule("f1f1f1f1", None), _rule("a1a1a1a1", ANN), _rule("b1b1b1b1", BO)]


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A seat with a roster, a library holding the firm's and two attorneys' finished responses, wording
    rules for the firm and each attorney, and Ann's recorded preferences."""
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))
    roster_dir = tmp_path / "roster"
    roster_dir.mkdir()
    (roster_dir / "attorneys.json").write_text(json.dumps(ROSTER))
    monkeypatch.setenv("SMD_ATTORNEY_ROSTER_DIR", str(roster_dir))
    yaml = tmp_path / "customer.yaml"
    yaml.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(yaml))
    lib = MemoryLibrary()
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    entries = []
    for fid, who in (("firm-srog", None), ("ann-srog", "ann field"), ("bo-srog", "bo grant")):
        e = lt.entry(lib, fid, RESPONSE, _paper(fid), attorney=who)
        entries.append(replace(e, contract=EXAMPLE, set_type=SROG, accepted_by=f"smd:from-firm-filing:{fid}"))
    lt.install(spec, *entries)
    blob = json.dumps({"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": RULES}).encode()
    (spec / wording_rules_store.WORDING_REL).parent.mkdir(parents=True, exist_ok=True)
    (spec / wording_rules_store.WORDING_REL).write_bytes(blob)
    manifest = json.loads((spec / "manifest.json").read_text())  # the library's, as root commits both
    manifest[wording_rules_store.MANIFEST_KEY] = {
        wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
    }
    (spec / "manifest.json").write_text(json.dumps(manifest))
    pref = json.dumps({"schema_version": 1, "person": "ann@firm.example", "body": "Never use Latin phrases."}).encode()
    (spec / "preferences").mkdir()
    (spec / "preferences" / "ann.json").write_bytes(pref)
    prefs = {
        "preferences": {
            "ann": {
                "person": "ann@firm.example",
                "rel_path": "preferences/ann.json",
                "sha256": hashlib.sha256(pref).hexdigest(),
            }
        }
    }
    (spec / voice.PREFS_MANIFEST).write_text(json.dumps(prefs))
    return SimpleNamespace(spec=spec, roster=roster_dir, lib=lib, entries=entries, tmp=tmp_path)


def _run(seat: SimpleNamespace, responsible: str, request: str, requester: str = PARALEGAL, name: str = "job") -> Any:
    data = seat.tmp / name
    data.mkdir()
    (data / "facts.json").write_text(json.dumps({"responsible_attorney": responsible}))
    job = SimpleNamespace(request_text=request, requester=requester)
    return SimpleNamespace(firm=_firm(seat.tmp / name / "firm", {}), cls=RESPONSE, seat=None, data=data, job=job)


def _drafted(run: Any) -> compose.Drafter:
    unit = run.data / "u1"
    unit.mkdir()
    d = compose.Drafter(unit, None, run.firm, RESPONSE, "the request", [], 1, print, skeleton="SKEL", set_type=SROG)
    return LE.attach(d, run, "u1")


def _voice(run: Any) -> dict[str, Any]:
    return json.loads((run.data / "u1" / attorney_voice.CHOICE).read_text())["voice"]


def test_a_paralegal_asking_on_an_attorneys_matter_gets_that_attorneys_voice(seat) -> None:
    run = _run(seat, ANN, "Please draft responses to the special interrogatories.")
    system = _drafted(run).compose_system()
    v = _voice(run)
    assert v["attorney"] == "ann field" and v["code"] == voice.OWN
    assert v["own"] == {"finals": ["ann-srog"], "rules": ["a1a1a1a1"], "preferences": [v["own"]["preferences"][0]]}
    assert v["firm"] == {"finals": ["firm-srog"], "rules": ["f1f1f1f1"], "preferences": []}
    # The drafter reads Ann's own finished response and the firm's, and is told which is which.
    assert "LIBRARY EXAMPLE ann-srog\n" in system and "LIBRARY EXAMPLE firm-srog\n" in system
    assert "bo-srog" not in system
    assert voice.HEADING in system and "This document is Ann Field's" in system
    assert "> Never use Latin phrases." in system


def test_two_attorneys_with_different_finals_get_different_voice_inputs(seat) -> None:
    ann = _drafted(_run(seat, ANN, "Draft the responses.", name="a")).compose_system()
    bo_run = _run(seat, BO, "Draft the responses.", name="b")
    bo = _drafted(bo_run).compose_system()
    assert "ann-srog" in ann and "bo-srog" not in ann
    assert "bo-srog" in bo and "ann-srog" not in bo
    assert "Never use Latin" not in bo  # Ann's preference is Ann's alone
    assert _voice(bo_run)["own"]["rules"] == ["b1b1b1b1"]


def test_an_attorney_with_no_finals_gets_the_firm_baseline_recorded(seat) -> None:
    run = _run(seat, CY, "Draft the responses.")
    system = _drafted(run).compose_system()
    v = _voice(run)
    assert v["code"] == voice.BASELINE_ONLY == "attorney_has_no_finals"
    assert v["own"]["finals"] == [] and v["firm"]["finals"] == ["firm-srog"]
    assert "LIBRARY EXAMPLE firm-srog\n" in system and "no finished document of Cy Hale's" in system
    assert voice.record_problems({"u1": v}) == []


def test_a_request_naming_another_attorney_gets_that_attorneys_voice_and_rules(seat) -> None:
    run = _run(seat, ANN, "Please draft responses for Bo Grant to sign.")
    system = _drafted(run).compose_system()
    assert _voice(run)["attorney"] == "bo grant" and "bo-srog" in system and "ann-srog" not in system
    # The job's rules were frozen for the matter's attorney before the request's door closed; behind it,
    # before anything is composed, they are frozen again for the attorney the request names.
    from jobs import firm_wording

    (run.data / firm_wording.FILE).unlink(missing_ok=True)
    firm_wording.freeze(run.data, RESPONSE, ANN, None)
    assert attorney_voice.refreeze_for_named(run, {})
    rec = firm_wording.record(run.data)
    assert rec["attorney"] == BO and [r["rule_id"] for r in rec["rules"]] == ["f1f1f1f1", "b1b1b1b1"]
    assert not attorney_voice.refreeze_for_named(run, {})  # once: now it is that attorney's


def test_the_request_is_read_for_an_attorney_only_behind_its_door(seat) -> None:
    run = _run(seat, ANN, "Please draft responses for Bo Grant to sign.")
    run._door_closed = False
    assert attorney_voice.named(run) is None and attorney_voice.whose(run).name == ANN
    run._door_closed = True
    assert attorney_voice.named(run) == BO and attorney_voice.whose(run).name == BO


def test_the_record_carries_the_voice_by_ids_and_codes() -> None:
    v = voice.select([], SROG, "ann field").to_json()
    base = {
        "schema_version": 1,
        "path": "drafting_job",
        "kind": RESPONSE,
        "resolution": {},
        "base": {},
        "overridden": None,
    }
    assert voice.record_problems({"u1": v}) == []
    assert any("voice.u1" in p for p in record_problems({**base, VOICE: {"u1": {**v, "code": "made_up"}}}))


def _workspace_examples(seat: SimpleNamespace) -> list[dict[str, Any]]:
    """The library's examples as the workspace's seat script returns them (voice_inputs.VOICE_SCRIPT)."""
    return [
        {
            "file_id": e.file_id,
            "sha256": e.sha256,
            "attorney": e.attorney,
            "set_type": e.set_type,
            "data": base64.b64encode(_paper(e.file_id)).decode(),
        }
        for e in seat.entries
    ]


@pytest.mark.parametrize(
    ("responsible", "request_text", "requester"),
    [
        (ANN, "Draft the responses.", PARALEGAL),
        (ANN, "Draft the responses for Bo Grant.", "ann@firm.example"),
        (CY, "Draft the responses.", "cy@firm.example"),
    ],
)
def test_both_routes_choose_the_same_voice_for_the_same_matter(seat, responsible, request_text, requester) -> None:
    from workrunner_adapters import voice_inputs

    run = _run(seat, responsible, request_text, requester)
    _drafted(run)
    on_the_seat = _voice(run)
    who = attorney_voice.whose(run)
    whose = {"key": who.key, "name": who.name}
    spec = seat.spec

    def read(rel: str) -> bytes | None:
        p = spec / rel
        return p.read_bytes() if p.is_file() else None

    chosen = voice_inputs.select(
        RESPONSE,
        whose,
        _workspace_examples(seat),
        (seat.roster / "attorneys.json").read_bytes(),
        (spec / wording_rules_store.WORDING_REL).read_bytes(),
        read,
    )
    assert chosen["voices"][SROG].to_json() == on_the_seat
    # And each route tells its drafter the same words, file names aside.
    folder = seat.tmp / f"ws-{responsible}" / "examples"
    folder.mkdir(parents=True)
    voice_inputs.lay_out(folder, chosen, _workspace_examples(seat))
    told = (folder / voice_inputs.TEXT).read_text()
    labels = {i: f"examples/voice/x-{i}" for i in [*on_the_seat["own"]["finals"], *on_the_seat["firm"]["finals"]]}
    seat_said = attorney_voice.brief(json.loads((run.data / "u1" / attorney_voice.CHOICE).read_text()), labels)
    strip = lambda t: [ln.split("(")[0] for ln in t.splitlines()]  # noqa: E731 - the file names differ by route
    assert strip(told.strip()) == strip(seat_said.strip())
    assert json.loads((folder / voice_inputs.RECORD).read_text())[SROG] == on_the_seat


def test_the_proof_names_each_attorneys_voice_by_counts_and_ids_only(seat) -> None:
    from workrunner_adapters import voice_inputs

    def stores(kind: str) -> dict[str, Any]:
        return {
            "examples": _workspace_examples(seat) if kind == RESPONSE else [],
            "roster": (seat.roster / "attorneys.json").read_bytes(),
            "wording": (seat.spec / wording_rules_store.WORDING_REL).read_bytes(),
            "read": lambda rel: (seat.spec / rel).read_bytes() if (seat.spec / rel).is_file() else None,
        }

    rows = {(r["kind"], r["attorney"]): r for r in voice_inputs.proof(stores, (RESPONSE, "memo"))}
    assert rows[(RESPONSE, ANN)]["own"] == {
        "finals": 1,
        "final_ids": ["ann-srog"],
        "rules": 1,
        "rule_ids": ["a1a1a1a1"],
        "preferences": 1,
    }
    assert rows[(RESPONSE, CY)]["code"] == voice.BASELINE_ONLY and rows[(RESPONSE, CY)]["firm"]["final_ids"] == [
        "firm-srog"
    ]
    assert rows[(RESPONSE, None)]["code"] == voice.NO_ATTORNEY
    assert rows[("memo", ANN)]["code"] == voice.NO_FINALS
    said = json.dumps(list(rows.values()))
    assert "Latin" not in said and "LIBRARY EXAMPLE" not in said and "words" not in said  # no text


def test_the_workspaces_seat_op_lays_out_the_voice_from_the_seats_stores(seat, monkeypatch) -> None:
    """RealSeat's ``voice`` op, its script run here on the fixture's spec store: only the ssh hop is replaced."""
    import subprocess

    from operator_connector_sdk.library import roster as roster_mod
    from workrunner_adapters import seat_calls, voice_inputs

    real = seat_calls.RealSeat("hermes-example", OPERATOR.parent, log=lambda _line: None)

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        assert argv[:4] == ["python3", "-I", "-c", voice_inputs.VOICE_SCRIPT] and argv[5] == RESPONSE
        here = [sys.executable, "-I", "-c", argv[3], str(seat.spec), argv[5]]
        return subprocess.run(here, capture_output=True, check=True)  # noqa: S603 - this interpreter, a fixed script

    def read_file(path: str) -> bytes | None:
        local = {seat_calls.SPECS: seat.spec, roster_mod.DEFAULT_DIR: seat.roster}
        for prefix, there in local.items():
            if path.startswith(prefix + "/"):
                p = there / path[len(prefix) + 1 :]
                return p.read_bytes() if p.is_file() else None
        return None

    monkeypatch.setattr(real, "_root", root)
    monkeypatch.setattr(real, "_read_file", read_file)
    examples = seat.tmp / "inputs" / "examples"
    examples.mkdir(parents=True)
    got = real("voice", {"kind": RESPONSE, "whose": {"key": "ann field", "name": ANN}, "dest": str(examples)})
    assert got == {"ok": True, "finals": 2, "codes": [voice.OWN]}
    assert sorted(p.name for p in (examples / voice_inputs.FOLDER).iterdir()) == [
        "special interrogatories - ann field - 1.docx",
        "special interrogatories - firm - 1.docx",
    ]
    told = (examples / voice_inputs.TEXT).read_text()
    assert "This document is Ann Field's" in told and "> Never use Latin phrases." in told
    assert "examples/voice/special interrogatories - firm - 1.docx" in told
    assert [p.name for p in examples.iterdir() if p.suffix == ".docx"] == []  # the format checks' folder is untouched


def test_a_kind_with_no_set_types_keeps_the_attorneys_voice_on_both_routes(seat, monkeypatch) -> None:
    """A memo's finals name no kind of set: the seat's lane and the workspace still give Ann's own beside the
    firm's, and the same record."""
    from workrunner_adapters import voice_inputs

    memo = "memo"
    entries = []
    for fid, who in (("firm-memo", None), ("ann-memo", "ann field")):
        e = lt.entry(seat.lib, fid, memo, _paper(fid), attorney=who)
        entries.append(replace(e, contract=EXAMPLE, set_type=None, accepted_by=f"smd:from-firm-filing:{fid}"))
    lt.install(seat.spec, *seat.entries, *entries)
    manifest = json.loads((seat.spec / "manifest.json").read_text())
    blob = (seat.spec / wording_rules_store.WORDING_REL).read_bytes()
    manifest[wording_rules_store.MANIFEST_KEY] = {
        wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
    }
    (seat.spec / "manifest.json").write_text(json.dumps(manifest))
    run = _run(seat, ANN, "Please draft a memo on the lien.")
    run.cls = memo
    unit = run.data / "u1"
    unit.mkdir()
    d = LE.attach(compose.Drafter(unit, None, run.firm, memo, "the request", [], 1, print, skeleton="S"), run, "u1")
    system = d.compose_system()
    on_the_seat = _voice(run)
    assert on_the_seat["code"] == voice.OWN
    assert on_the_seat["own"]["finals"] == ["ann-memo"] and on_the_seat["firm"]["finals"] == ["firm-memo"]
    assert "LIBRARY EXAMPLE ann-memo\n" in system and "LIBRARY EXAMPLE firm-memo\n" in system
    ws = [
        {"file_id": e.file_id, "sha256": e.sha256, "attorney": e.attorney, "set_type": None, "data": ""}
        for e in entries
    ]
    chosen = voice_inputs.select(
        memo,
        {"key": "ann field", "name": ANN},
        ws,
        (seat.roster / "attorneys.json").read_bytes(),
        blob,
        lambda rel: (seat.spec / rel).read_bytes() if (seat.spec / rel).is_file() else None,
    )
    assert chosen["voices"][""].to_json() == on_the_seat
