"""What was learned from past work, in the client's Standards: marked, ranked last, and never a setting or an act.

A learned item is one attorney's, says where it came from, and is in the store only once a person said it or it was
seen twice. Everything stored before ``how`` existed is read, compiled and rendered byte for byte as it was. Every
person, matter and rule is made up.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
import types
from pathlib import Path

import pytest

from establish_intake import withdraw
from shared import layout_reach, wording_rules, wording_rules_store
from spec_applier.applier import MAX_ADJUSTMENTS, SCHEMA_VERSION, apply
from spec_applier.render import LEARNED_BLOCK, render_spec
from tests.test_establish_intake_firm_adjust import (
    KEY,
    FakeS3,
    _compilers_present,  # noqa: F401 - pytest finds the autouse fixture by name
    _result,
    adjustment,
    build_run,
    make_intake,
)

OVERLAY = Path(__file__).resolve().parents[1]
OPERATOR = OVERLAY.parent
AVERY, BLAKE = "Avery Quill", "Blake Orr"
WHO = "avery@firm.example"
BIG = "Use 14 point type in the memo."
SAID = {"kind": "said", "file": "F-901", "email": "M-901", "at": "2026-12-30"}
EDIT = {"kind": "edit", "file": "F-902", "at": "2026-12-31"}


def _adj(n: int = 1, text: str = "Put each party on its own line.", **over) -> dict:
    base = {
        "id": f"9a{n:06x}",
        "text": text,
        "instructed_by": WHO,
        "at": f"2026-12-01T00:{n:02}:00Z",
    }
    return {**base, "doc_kinds": ["memo"], **over}


def _learned(n: int = 2, **over) -> dict:
    return _adj(n, **{"attorney": AVERY, "how": "learned", "evidence": [SAID], **over})


def _apply(tmp_path: Path, name: str = "specs", **by_property) -> Path:
    classes = {"work_product": {p: {"adjustments": a} for p, a in by_property.items()}}
    raw = json.dumps({"schema_version": SCHEMA_VERSION, "classes": classes}).encode()

    class S3:
        def get_object(self, **_k):
            return {"Body": io.BytesIO(raw)}

    result = apply(s3_client=S3(), bucket="b", slug="s", spec_dir=tmp_path / name)
    assert result.applied, result
    return tmp_path / name


def _bytes(spec_dir: Path, name: str) -> bytes:
    path = spec_dir / "classes" / "work_product" / name
    return path.read_bytes() if path.exists() else b""


@pytest.fixture(params=[True, False], ids=["reach on", "reach off"])
def switch(request, tmp_path, monkeypatch):
    path = tmp_path / "customer.yaml"
    on = "logic_in_code:\n  wording_rules: enforce\n"
    path.write_text(on if request.param else "customer_id: x\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


# -- never a setting -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", [BIG, "Double space the body.", "Two blank lines before the court name."]
)
@pytest.mark.parametrize("mark", [{"how": "learned", "evidence": [SAID]}, {"matter": "9001"}])
def test_a_learned_item_or_one_matters_rule_leaves_layout_json_byte_identical(
    switch, tmp_path, text, mark
):
    stated = _adj(1, "Double space the body.")
    item = _adj(2, text, attorney=AVERY, **mark)
    before = _apply(tmp_path, "before", format=[stated])
    after = _apply(tmp_path, "after", format=[stated, item])
    assert _bytes(before, "layout.json") == _bytes(after, "layout.json") != b""
    [kept] = [r for r in wording_rules_store.read(after).rules if r["rule_id"] == item["id"]]
    assert kept["wording"] == [text], "it is said in words, whole"
    # The control: the same sentence, stated for every matter, is compiled.
    plain = _apply(tmp_path, "plain", format=[stated, _adj(2, text)])
    assert _bytes(plain, "layout.json") != _bytes(before, "layout.json")


def test_a_property_of_learned_items_alone_has_no_layout_at_all(tmp_path):
    spec_dir = _apply(tmp_path, format=[_learned(text=BIG)])
    assert _bytes(spec_dir, "layout.json") == b"" and _bytes(spec_dir, "wording.json")


@pytest.mark.parametrize(
    ("text", "said", "compiles"),
    [
        ("Double space the signature block.", "The signature block is single spaced.", False),
        ("Headings double spaced.", "Headings single spaced.", True),
        (
            "Leave a double gap above the court's name.",
            "Two blank lines before the court name.",
            False,
        ),
    ],
)
def test_a_rule_with_its_proof_compiles_from_its_own_sentence_and_is_always_said(
    text, said, compiles
):
    """FALSIFIER: compiled from the proof, a remark on what is wrong now became the setting, and
    the sentence that says the opposite was dropped."""
    adj = _adj(text=text, proof=[said])
    [rule] = layout_reach.compile_adjustments([adj], False)["rules"]
    [bare] = layout_reach.compile_adjustments([_adj(text=text)], False)["rules"]
    [other] = layout_reach.compile_adjustments([_adj(text=said)], False)["rules"]
    read, plain, remark = ([c["text"] for c in r["compiled"]] for r in (rule, bare, other))
    assert remark == [said] and read == plain == ([text] if compiles else [])
    assert wording_rules._wording("format", adj) == [text]


# -- who reads it, and how it is told ---------------------------------------------------------------------------------


def _ids(rules, *args, **kw) -> list[str]:
    return [r["rule_id"] for r in wording_rules_store.applicable(rules, *args, **kw)]


def test_an_item_reaches_its_attorneys_work_of_its_kind_on_its_matter_only(tmp_path):
    items = [
        _learned(1),
        _adj(2, matter="9001"),
        _adj(3, doc_kinds=["every_document"]),
        _adj(4, doc_kinds=["operator_emails"]),
        _adj(5, doc_kinds=["petition_for_review"]),
    ]
    rules = wording_rules_store.read(_apply(tmp_path, voice=items)).rules
    one, two, three, four, five = (i["id"] for i in items)
    assert _ids(rules, "memo", AVERY) == [one, three]
    assert _ids(rules, "memo", BLAKE) == _ids(rules, "memo") == [three]
    assert _ids(rules, "memo", BLAKE, matter=" 9001 ") == [two, three]
    assert _ids(rules, "memo", BLAKE, matter="9002") == [three]
    assert _ids(rules, "petition_for_review") == [three, five]
    assert _ids(rules, "operator_emails") == [four], "every document is no email"


@pytest.mark.parametrize("how", [None, "stated", "seen_in_a_dream"])
def test_only_learned_is_learned(how):
    assert wording_rules_store.learned({"how": how}) is False
    assert wording_rules_store.learned({"how": "learned"}) is True


def test_the_operator_agents_file_puts_what_was_learned_last_under_what_it_may_not_change(tmp_path):
    stated = _adj(3, "Open with the issues.")
    spec_dir = _apply(tmp_path, voice=[_learned(1), stated])
    text = _bytes(spec_dir, "voice.md").decode()
    first, last = text.split(LEARNED_BLOCK)
    assert first.rstrip("\n") == render_spec("", [stated]).rstrip("\n"), (
        "the stated block is as it was"
    )
    assert wording_rules_store.LEARNED_HEADING in last
    assert (
        f"- [learned {_learned(1)['id']}] (learned from {WHO}, for {AVERY}'s own work only: memos, "
        in last
    )
    for word in (
        "the request",
        "any stated rule",
        "who is written to",
        "what is sent",
        "what is checked",
    ):
        assert word in wording_rules_store.LEARNED_HEADING


def test_a_task_is_given_what_was_learned_apart_from_the_stated_rules(tmp_path):
    items = [_learned(1), _adj(2, "Open with the issues.")]
    rules = wording_rules_store.read(_apply(tmp_path, voice=items)).rules
    stated, learned = wording_rules_store.block(rules).split("\n\n## ")
    assert stated == wording_rules_store.block([rules[1]])
    assert learned.startswith(wording_rules_store.LEARNED_HEADING)
    assert "[learned 9a000001]" in learned and "[rule 9a000002]" in stated
    assert wording_rules_store.block([]) == ""


# -- the store's door -----------------------------------------------------------------------------------------------


def _install(tmp_path, s3, n, record, prop="voice"):
    intake, s3, spool = make_intake(tmp_path, s3=s3, classes=("work_product",))
    full = adjustment(**record)
    run = build_run(
        spool, run_id=f"run-{n}", output_class="work_product", property=prop, adjustment=full
    )
    intake.process_run(run)
    return _result(spool, f"run-{n}")


def _kept(s3, prop="voice") -> list[dict]:
    if KEY not in s3.objects:
        return []
    return json.loads(s3.objects[KEY])["classes"]["work_product"][prop]["adjustments"]


@pytest.mark.parametrize(
    "over",
    [
        {"evidence": [EDIT]},
        {"evidence": [EDIT, {**EDIT, "at": "2027-01-02"}]},
        {"evidence": None},
        {"evidence": []},
        {"evidence": [{**SAID, "words": "x"}]},
        {"evidence": [{"kind": "said"}]},
        {"evidence": [{**SAID, "kind": "guessed"}]},
        {"attorney": None},
        {"doc_kinds": ["every_document"]},
        {"doc_kinds": ["operator_emails"]},
        {"how": "noticed"},
        {"proof": ["a\nb"]},
        {"proof": "x"},
        {"matter": "9001\nx"},
    ],
)
def test_the_door_refuses_a_candidate_and_anything_malformed(tmp_path, over):
    """The broker's word alone puts nothing before a reader: root checks each again."""
    s3 = FakeS3()
    record = {k: v for k, v in {**_learned(), **over}.items() if v is not None}
    assert _install(tmp_path, s3, 1, record)["status"] == "rejected"
    assert _kept(s3) == []


@pytest.mark.parametrize("evidence", [[SAID], [EDIT, {**EDIT, "file": "F-903"}]])
def test_said_once_or_seen_twice_is_installed_with_where_it_came_from(tmp_path, evidence):
    s3 = FakeS3()
    record = _learned(evidence=evidence, proof=["each party on its own line"])
    assert _install(tmp_path, s3, 1, record)["status"] == "installed"
    [kept] = _kept(s3)
    assert {k: kept[k] for k in ("how", "evidence", "proof")} == {
        k: record[k] for k in ("how", "evidence", "proof")
    }


def test_the_same_thing_again_adds_its_evidence_and_changes_nothing_else(tmp_path):
    s3 = FakeS3()
    _install(tmp_path, s3, 1, _learned())
    [before] = _kept(s3)
    again = _learned(text="Other words for it.", evidence=[{**SAID, "at": "later"}, EDIT])
    for n in (2, 3):  # a run that comes round twice adds it once
        assert _install(tmp_path, s3, n, again)["status"] == "installed"
        assert _kept(s3) == [{**before, "evidence": [SAID, EDIT]}]


def test_what_was_learned_never_takes_more_than_its_share():
    kept = [_learned(n) for n in range(wording_rules.LEARNED_CAP)]
    added, why = wording_rules.append_rule(kept, _learned(40), MAX_ADJUSTMENTS)
    assert added is None and "learned" in why[0]
    assert wording_rules.append_rule(kept, _adj(41), MAX_ADJUSTMENTS)[0] is not None


def test_a_stated_rule_at_a_full_property_ends_the_oldest_learned_item_and_says_which(tmp_path):
    kept = [_learned(5), _learned(3), *(_adj(n) for n in range(10, 58))]
    vault = {"schema_version": 1, "classes": {"work_product": {"voice": {"adjustments": kept}}}}
    s3 = FakeS3({KEY: json.dumps(vault).encode()})
    result = _install(tmp_path, s3, 1, _adj(59))
    assert result["status"] == "installed" and result["ended"] == ["9a000003"]
    ids = [a["id"] for a in _kept(s3)]
    assert len(ids) == MAX_ADJUSTMENTS and "9a000003" not in ids and ids[-1] == "9a00003b"
    # A learned one there is refused; and with no learned one left, so is a stated one.
    assert _install(tmp_path, s3, 2, _learned(58))["status"] == "rejected"
    full = [_adj(n) for n in range(MAX_ADJUSTMENTS)]
    assert wording_rules.append_rule(full, _adj(59), MAX_ADJUSTMENTS)[0] is None


def test_a_person_replaces_their_own_in_other_words_and_a_lesson_only_for_its_attorney():
    old = _learned(1)
    proof = {"proof": ["on one line again"], "replaces": [old["id"]]}
    new = _learned(2, text="Put the parties on one line.", **proof)
    assert wording_rules.append_rule([old], dict(new), 50)[0] == [new]
    # Somebody else's lesson leaves only for a record about the same attorney's documents, with its proof.
    other = {**new, "instructed_by": "blake@firm.example"}
    assert wording_rules.append_rule([old], dict(other), 50)[0] == [other]
    for wrong in ({**other, "attorney": BLAKE}, {**other, "proof": []}):
        assert wording_rules.append_rule([old], wrong, 50)[0] is None
    not_theirs = {**_adj(1), "instructed_by": "blake@firm.example"}
    assert wording_rules.append_rule([not_theirs], dict(new), 50)[0] is None
    assert wording_rules.append_rule([_adj(1)], dict(new), 50)[0] is None, "a stated one stays"
    stated = _adj(2, "Put the parties on one line.", **proof)
    assert wording_rules.append_rule([old], stated, 50)[0] == [stated]


def test_a_run_that_only_brings_evidence_never_adds_the_rule():
    """FALSIFIER: taken after the removal, the run's own copy of the lesson was appended as new."""
    more = _learned(1, evidence=[EDIT])
    out, notes, _ = wording_rules.merge([_adj(5)], dict(more), 50, True)
    assert out is None and "no longer here" in notes[0]
    [kept] = wording_rules.merge([_learned(1)], dict(more), 50, True)[0]
    assert kept["evidence"] == [SAID, EDIT]


def test_smd_can_take_back_a_learned_item_whoever_recorded_it():
    learned, stated = _learned(1, applied_by="x@smd.example"), _adj(2, applied_by=WHO)
    entry = {"adjustments": [learned, stated]}
    out = withdraw.drop(entry["adjustments"], [learned["id"]])
    assert [a["id"] for a in out[0]] == [stated["id"]]
    assert withdraw.drop(entry["adjustments"], [stated["id"]])[0] is None


# -- everything from before ----------------------------------------------------------------------------------------


def _old_reader() -> types.ModuleType:
    """``wording_rules_store`` as it stood at d6f9b68f4, the day before any of this."""
    source = OVERLAY / "tests" / "fixtures" / "old_readers" / "wording_rules_store_d6f9b68f4.txt"
    old = types.ModuleType("old_wording_rules_store")
    sys.modules[old.__name__] = old  # its dataclass looks itself up
    exec(compile(source.read_text("utf-8"), str(source), "exec"), old.__dict__)  # noqa: S102
    return old


def test_a_reader_one_version_behind_works_as_before_and_is_never_shown_a_candidate(tmp_path):
    stated = [_adj(1), _adj(2, attorney=BLAKE), _adj(3, doc_kinds=["demand_letter"])]
    candidate = _learned(5, evidence=[EDIT])
    kept: list = list(stated)
    for item in (_learned(4), candidate):
        added, _notes, _ended = wording_rules.merge(kept, item, MAX_ADJUSTMENTS)
        kept = added if added is not None else kept
    old = _old_reader()
    only = old.read(_apply(tmp_path, "stated", voice=stated))
    now = old.read(_apply(tmp_path, "with", voice=kept))
    assert only.status == now.status == old.OK
    for kind, attorney in (("memo", None), ("memo", BLAKE), ("demand_letter", BLAKE)):
        args = (kind, attorney)
        assert old.applicable(now.rules, *args) == old.applicable(only.rules, *args) != []
    assert [r["rule_id"] for r in old.applicable(now.rules, "memo", AVERY)] == [
        stated[0]["id"],
        "9a000004",
    ]
    assert candidate["id"] not in json.dumps(now.rules)


#: A vault of every sort of record the store held before, and the bytes installed for it: the rule files whatever
#: makes a document reads, as d6f9b68f4 wrote them; and the whole store, whose .md lines have since 2026-12-30 said
#: what each rule covers (its kinds, whose work, written to whom).
BEFORE = {
    "voice": [
        _adj(1, "Never open with the bills.", applied_by=WHO),
        _adj(2, "Every petition is dated.", doc_kinds=["named_in_the_rule"]),
        _adj(3, "Short paragraphs.", doc_kinds=["operator_emails"]),
        _adj(4, "Plain words.", attorney=AVERY, reader="adjuster"),
        _adj(
            5,
            "State the objection first.",
            doc_kinds=["discovery_response"],
            set_types=["requests_for_admission"],
        ),
    ],
    "format": [
        _adj(6, "Double space the body; never use italics."),
        _adj(7, BIG, doc_kinds=["complaint"]),
        _adj(8, "See the caption. Bold it.", refers_to="See the caption.", replaces=["9a0000ff"]),
    ],
}
RULE_FILES = "04b78ed385f4193ee1cef9bf4b9ff50c08cf5c246039bc33c28e5a6abdbf5445"
GOLDEN = "f1337fa1a30ff8b057e252a86a4cade8bf5e3bb1c0672a6546b588baa74c03a6"


def _digest(spec_dir: Path, named: str = "*") -> str:
    files = sorted(p for p in (spec_dir / "classes").rglob(named) if p.is_file())
    whole = b"".join(p.relative_to(spec_dir).as_posix().encode() + p.read_bytes() for p in files)
    return hashlib.sha256(whole).hexdigest()


def test_every_record_from_before_is_installed_byte_for_byte_as_it_was(tmp_path, monkeypatch):
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "none.yaml"))
    installed = _apply(tmp_path, **BEFORE)
    assert (_digest(installed, "*.json"), _digest(installed)) == (RULE_FILES, GOLDEN)


# -- what it can never do ------------------------------------------------------------------------------------------

#: Every module that reads the installed rules, by what it does with them. None picks a recipient, sends, opens
#: access or decides whether a check runs. A new reader fails here until somebody has judged what it does.
READERS = {
    "how the Operator's own emails are written": {"hermes-smd-overlay/shared/stated_rules.py"},
    "installing them": {"hermes-smd-overlay/spec_applier/applier.py"},
    "what whoever writes or checks a document is shown": {
        "document_deliverables/plumbing/library.py",
        "document_deliverables/plumbing/reads.py",
        "runners/tasks/tasks/firm_wording.py",
        "document_deliverables/support/firm_rules.py",
        "document_deliverables/support/rehearse_asof.py",
        "document_deliverables/support/voice_inputs.py",
    },
    "keeping the rules themselves": {
        "workspace_broker/rule_store_read.py",
        "workspace_broker/library_stock_verbs.py",
        "workspace_broker/preference_purge.py",
        "workspace_broker/rule_held.py",
        "workspace_broker/rule_kept.py",
        "workspace_broker/rule_owed_close.py",
        "workspace_broker/rule_record.py",
        "workspace_broker/rule_record_replace.py",
        "workspace_broker/rule_record_stated.py",
        "workspace_broker/rule_record_verbs.py",
        "workspace_broker/rule_retire_verbs.py",
        "workspace_broker/rule_said.py",
        "workspace_broker/rule_undo.py",
    },
}
#: The two that hold the read itself, and the ways in to it.
STORE = "wording_rules_store"
BROKERS = "rule_store_read"
WAYS_IN = {
    STORE: {"read", "applicable", "block", "WORDING_REL"},
    BROKERS: {"wording_rules", "read_store", "adjustment_cap"},
}


def _reads_the_store(tree: ast.AST) -> bool:
    """Whether the module calls the store, imports a way in to it, or names its file."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            owner = getattr(node.value, "id", None) or getattr(node.value, "attr", None)
            if node.attr in WAYS_IN.get(owner, ()):
                return True
        elif isinstance(node, ast.ImportFrom):
            ways = WAYS_IN.get((node.module or "").rpartition(".")[2], ())
            if any(alias.name in ways for alias in node.names):
                return True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.endswith("/wording.json") or node.value == "wording.json":
                return True
    return False


def test_no_code_that_acts_reads_the_installed_rules():
    """A rule or a learned item can be words before a writer or a checker, and nothing else."""
    found = set()
    for path in OPERATOR.rglob("*.py"):
        rel = path.relative_to(OPERATOR)
        if {"tests", "build", "node_modules", ".venv"} & set(rel.parts) or path.stem == STORE:
            continue
        source = path.read_text("utf-8")
        named = any(name in source for name in (*WAYS_IN, "wording.json"))
        if named and _reads_the_store(ast.parse(source)):
            found.add(rel.as_posix())
    known = set().union(*READERS.values())
    assert found - known == set(), "judge what this reader does with a rule"
    assert {
        "hermes-smd-overlay/shared/stated_rules.py",
        "document_deliverables/support/voice_inputs.py",
        "workspace_broker/rule_undo.py",
    } <= found, "the search finds the readers there are"


@pytest.mark.parametrize(
    "source",
    [
        "from shared import wording_rules_store as w, x\nwording_rules_store.read(1)",
        "from tasks.wording_rules_store import applicable",
        "P = 'classes/work_product/wording.json'",
        "from . import rule_store_read\nrule_store_read.read_store()",
    ],
)
def test_the_search_sees_each_way_in(source):
    assert _reads_the_store(ast.parse(source))
    assert not _reads_the_store(ast.parse("from shared import wording_rules_store\nx = 1"))
