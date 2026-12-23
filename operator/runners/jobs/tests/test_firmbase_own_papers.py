"""Choosing a firm's own finished papers for its Document Library. Every name, matter
and word here is invented; nothing reaches a document system."""

from __future__ import annotations

import dataclasses
import hashlib
import io

import docx
import pytest

from jobs.firmbase import hunt as H, hunt_rules, own_papers as O

ROSTER = ["Dana Whitlow", "Marcus Lee"]
OFF = "Priya Hollander"


def _docx(*, top: list[str] = (), body_words: int = 2000, body: list[str] = (), tail: list[str] = ()) -> bytes:
    d = docx.Document()
    for p in [*top, *body, " ".join(["word"] * body_words), *tail]:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _sig(name: str) -> list[str]:
    return ["Dated: March 3, 2026", "By: /s/ " + name, name, "Attorneys for Plaintiff"]


def _caption(name: str) -> list[str]:
    return [f"{name} (SBN 123456)", "Example Law Group", "Attorneys for Plaintiff", "SUPERIOR COURT OF EXAMPLE COUNTY"]


def _row(fid: str = "f1", name: str = "Mediation Brief.docx", saved: str = "2026-03-01T00:00:00Z", **more) -> dict:
    return {"id": fid, "matter_id": "m1", "name": name, "dateModified": saved, "versionId": "v1", **more}


def _judge(kind, blob, name="Mediation Brief.docx", responsible=None, ours=False):
    return O.judge(kind, _row(name=name), blob, ROSTER, responsible, ours)


def test_every_skip_code_is_declared_once():
    assert len(set(O.SKIP_CODES)) == len(O.SKIP_CODES)


def test_signature_names_the_attorney():
    blob = _docx(tail=_sig("Dana Whitlow"))
    pick = _judge("mediation_brief", blob)
    assert isinstance(pick, O.Pick)
    assert (pick.attorney_name, pick.attorney_key, pick.set_type) == ("Dana Whitlow", "dana whitlow", None)
    assert (pick.sha256, pick.size, pick.version, pick.file_id) == (
        hashlib.sha256(blob).hexdigest(),
        len(blob),
        "v1",
        "f1",
    )


def test_signature_beats_caption():
    pick = _judge("mediation_brief", _docx(top=_caption("Marcus Lee"), tail=_sig("Dana Whitlow")))
    assert pick.attorney_name == "Dana Whitlow"


def test_caption_alone_is_enough():
    pick = _judge("mediation_brief", _docx(top=_caption("Marcus Lee")))
    assert pick.attorney_name == "Marcus Lee"


def test_a_paper_another_firms_lawyer_signed_is_nobodys_even_on_our_attorneys_matter():
    blob = _docx(
        top=[*_caption(OFF), "TO PLAINTIFF AND HER ATTORNEY OF RECORD, Dana Whitlow:"],
        tail=_sig(OFF),
    )
    assert _judge("mediation_brief", blob, responsible="Dana Whitlow") == O.Skip("no_roster_signer")


def test_our_attorney_on_a_proof_of_service_list_is_not_its_signer():
    blob = _docx(top=_caption(OFF), tail=[*_sig(OFF), "PROOF OF SERVICE", "Dana Whitlow, Esq.", "Example Law Group"])
    assert _judge("mediation_brief", blob) == O.Skip("no_roster_signer")


def test_two_signers_and_two_heads_are_skipped():
    two = _sig("Dana Whitlow") + ["Marcus Lee"]
    assert _judge("mediation_brief", _docx(tail=two)) == O.Skip("several_signers")
    heads = ["Dana Whitlow (SBN 1)", "Marcus Lee (SBN 2)", "SUPERIOR COURT"]
    assert _judge("mediation_brief", _docx(top=heads)) == O.Skip("several_signers")


def test_a_signed_kind_never_falls_back_to_the_matter():
    assert _judge("mediation_brief", _docx(), responsible="Dana Whitlow") == O.Skip("no_roster_signer")


def test_unsigned_kind_takes_the_matters_attorney():
    blob = _docx(tail=_sig(OFF))
    pick = _judge("memo", blob, name="Case Evaluation Memo.docx", responsible="  marcus   LEE ")
    assert pick.attorney_name == "Marcus Lee"
    assert _judge("memo", blob, name="Memo.docx", responsible=OFF) == O.Skip("no_matter_attorney")
    assert _judge("memo", blob, name="Memo.docx", responsible=None) == O.Skip("no_matter_attorney")


def test_ours_unreadable_and_length():
    assert _judge("memo", _docx(), responsible="Dana Whitlow", ours=True) == O.Skip("operator_paper")
    assert _judge("memo", b"not a word file", responsible="Dana Whitlow") == O.Skip("unreadable")
    assert _judge("memo", _docx(body_words=50), responsible="Dana Whitlow") == O.Skip("words_out_of_band")


@pytest.mark.parametrize(
    ("kind", "name", "want"),
    [
        ("discovery_set", "Plaintiff SROGs Set Two.docx", "special_interrogatories"),
        ("discovery_set", "RFA_set_1.docx", "requests_for_admission"),
        ("discovery_response", "Resp to RPD 1.docx", "requests_for_production"),
        ("discovery_response", "Responses to FROGs.docx", "form_interrogatories"),
    ],
)
def test_set_type_from_the_name(kind, name, want):
    pick = O.judge(kind, _row(name=name), _docx(tail=_sig("Dana Whitlow")), ROSTER, None, False)
    assert pick.set_type == want


def test_set_type_from_the_body():
    labelled = ["REQUEST FOR ADMISSION NO. 1:", "Admit that it rained.", "REQUEST FOR ADMISSION NO. 2:", "Admit."]
    pick = O.judge(
        "discovery_set",
        _row(name="Discovery to Defendant.docx"),
        _docx(body=labelled, tail=_sig("Dana Whitlow")),
        ROSTER,
        None,
        False,
    )
    assert pick.set_type == "requests_for_admission"
    resp = ["RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY NO. 1:", "RESPONSE:"]
    pick = O.judge(
        "discovery_response",
        _row(name="Discovery Responses.docx"),
        _docx(body=resp, tail=_sig("Marcus Lee")),
        ROSTER,
        None,
        False,
    )
    assert pick.set_type == "special_interrogatories"


def test_set_type_ambiguous_is_skipped():
    blob = _docx(tail=_sig("Dana Whitlow"))
    assert O.judge("discovery_set", _row(name="RFA and RFP.docx"), blob, ROSTER, None, False) == O.Skip(
        "set_type_unclear"
    )
    mixed = ["REQUEST FOR ADMISSION NO. 1:", "Admit.", "SPECIAL INTERROGATORY NO. 1:", "State."]
    assert O.judge(
        "discovery_set", _row(name="Discovery.docx"), _docx(body=mixed, tail=_sig("Dana Whitlow")), ROSTER, None, False
    ) == O.Skip("set_type_unclear")
    assert O.judge("discovery_set", _row(name="Discovery.docx"), blob, ROSTER, None, False) == O.Skip(
        "set_type_unclear"
    )


@pytest.mark.parametrize(
    "name",
    [
        "Mediation Brief DRAFT.docx",
        "mediation brief_redline.docx",
        "Copy of Mediation Brief.docx",
        "Mediation Brief - old.docx",
        "MSC brief template.docx",
        "mediation brief shell2.docx",
    ],
)
def test_unfinished_names_are_not_candidates(name):
    counts: dict[str, int] = {}
    assert O.candidates("mediation_brief", [_row(name=name)], counts) == []
    assert counts == {"not_final": 1}


@pytest.mark.parametrize(
    "name", ["Coldwell Mediation Brief.docx", "Mediation Brief re sampled tissue.docx", "Mediation Brief Oldham.docx"]
)
def test_whole_words_only(name):
    assert len(O.candidates("mediation_brief", [_row(name=name)])) == 1


def test_candidates_newest_first_and_size_cap():
    rows = [
        _row("a", saved="2025-01-01"),
        _row("b", saved="2026-06-01"),
        _row("c", saved="2024-01-01"),
        _row("big", saved="2026-07-01", sizeBytes=O.MAX_BYTES + 1),
        _row("x", name="Invoice.docx"),
    ]
    counts: dict[str, int] = {}
    assert [r["id"] for r in O.candidates("mediation_brief", rows, counts)] == ["b", "a", "c"]
    assert counts == {"too_large": 1}


def _pick(fid: str, sha: str, who: str = "dana whitlow", size: int = 100, kind: str = "memo", st=None) -> O.Pick:
    return O.Pick(kind, st, who.title(), who, fid, "m1", "v1", sha, "", 1000, size)


def test_plan_cap_counts_what_the_library_holds():
    picks = [_pick("a", "1"), _pick("b", "2"), _pick("c", "3"), _pick("d", "4", who="marcus lee")]
    counts: dict[str, int] = {}
    got = O.plan(picks, set(), set(), {("memo", None, "dana whitlow"): 2}, counts=counts)
    assert [p.file_id for p in got] == ["a", "d"]
    assert counts == {"at_cap": 2}


def test_plan_cap_is_per_set_type():
    picks = [_pick(str(i), str(i), kind="discovery_set", st=st) for i, st in enumerate(["x", "x", "y"])]
    assert len(O.plan(picks, (), (), {}, target=1)) == 2


def test_plan_never_takes_held_retired_or_repeated_bytes():
    picks = [_pick("a", "s1"), _pick("b", "s1"), _pick("c", "s2"), _pick("held", "s3"), _pick("d", "s4")]
    counts: dict[str, int] = {}
    got = O.plan(picks, held={"held"}, retired={"s2"}, counts_held={}, target=10, counts=counts)
    assert [p.file_id for p in got] == ["a", "d"]
    assert counts == {"same_bytes": 1, "retired": 1, "in_library": 1}


def test_plan_byte_cap_per_kind():
    picks = [_pick("a", "1", size=60), _pick("b", "2", size=60), _pick("c", "3", size=30, who="marcus lee")]
    counts: dict[str, int] = {}
    assert [p.file_id for p in O.plan(picks, (), (), {}, byte_cap=100, counts=counts)] == ["a", "c"]
    assert counts == {"over_byte_cap": 1}


def test_every_library_slot_has_a_rule_or_a_stated_reason():
    """Parity: a slot the registry gives the library (``stock.EXAMPLE_KINDS``, the one list the lead's
    ``row_tools library`` call and the root writer read) that the keeper has no rule for starts empty forever.
    Each is ruled, or excluded in the data with why; none is ``no_rule``, and no rule is for a slot that is not."""
    from jobs.library_setup.stock import EXAMPLE_KINDS

    assert O.unruled() == hunt_rules.UNRULED
    assert set(O.kinds()) | set(O.unruled()) == set(EXAMPLE_KINDS)
    assert not set(O.kinds()) & set(O.unruled())
    assert "no_rule" not in O.unruled().values()
    assert set(hunt_rules.RULES) <= set(EXAMPLE_KINDS), "a rule for a slot the library does not have"
    for kind in ("complaint", "cross_complaint", "answer", "motion_package", "osc_response", "pleadings_chart"):
        assert kind in O.kinds()


def test_the_parity_check_fails_on_a_slot_with_no_rule(monkeypatch):
    from jobs.library_setup import stock

    monkeypatch.setattr(stock, "EXAMPLE_KINDS", (*stock.EXAMPLE_KINDS, "petition_for_writ"))
    assert O.unruled()["petition_for_writ"] == "no_rule"
    assert "petition_for_writ" not in O.kinds()


def test_signed_is_declared_beside_the_rule():
    unsigned = {k for k, r in hunt_rules.RULES.items() if not r.signed}
    assert unsigned == {
        "memo", "depo_outline", "medical_chronology", "settlement_statement", "pleadings_chart",
        "production_list", "trial_binder",
    }  # fmt: skip
    for court_paper in ("complaint", "cross_complaint", "answer", "motion_package", "separate_statement",
                        "osc_response", "minors_compromise"):  # fmt: skip
        assert hunt_rules.RULES[court_paper].signed and hunt_rules.RULES[court_paper].caption
    assert hunt_rules.RULES["letter"].signed and not hunt_rules.RULES["letter"].caption
    assert H.RULES is hunt_rules.RULES and H._paragraphs is hunt_rules.paragraphs


@pytest.mark.parametrize(
    "name",
    [
        "Medical Chronology - Final.docx",
        "Med Chron updated 2025.docx",
        "MedChron.docx",
        "Chronology of Treatment.docx",
        "Rivera Chrono.docx",
        "Treatment chron.docx",
    ],
)
def test_a_chronology_by_its_name(name):
    assert H.classify("medical_chronology", name)


@pytest.mark.parametrize(
    "name",
    [
        "Request for Medical Chronology.docx",
        "Chronology Invoice.docx",
        "Med Chron Bill 4.docx",
        "Chronology Index.docx",
        "Records Summary chronology.docx",
        "Synchronous notes.docx",
        "Chronic pain intake.docx",
        "Letter re chronology.docx",
    ],
)
def test_what_also_says_chronology_is_something_else(name):
    assert not H.classify("medical_chronology", name)


def test_unmatched_counts_rows_no_rule_reads():
    rows = [_row(name="Mediation Brief.docx"), _row(name="Settlement Statement Final.docx"), _row(name="Notes.docx")]
    assert O.unmatched(rows) == 1


def test_chronology_takes_the_matters_attorney():
    blob = _docx(body_words=5000)
    pick = O.judge("medical_chronology", _row(name="Med Chron.docx"), blob, ROSTER, "Dana Whitlow", False)
    assert (pick.kind, pick.attorney_key, pick.words) == ("medical_chronology", "dana whitlow", 5000)


@pytest.mark.parametrize(
    "heading",
    [
        "PROOF OF PERSONAL SERVICE",
        "Certificate of Service by Mail",
        "DECLARATION OF SERVICE",
        "AFFIDAVIT OF ELECTRONIC SERVICE (C.C.P. § 1010.6)",
        "PROOF OF SERVICE VIA OVERNIGHT DELIVERY",
        "SERVICE LIST",
        "Mailing List:",
    ],
)
def test_any_service_heading_ends_the_signature(heading):
    blob = _docx(top=_caption(OFF), tail=[*_sig(OFF), heading, "Dana Whitlow, Esq.", "Example Law Group"])
    assert _judge("mediation_brief", blob) == O.Skip("no_roster_signer")


@pytest.mark.parametrize(
    "line",
    [
        "Defendant never filed a proof of service of the summons, as Dana Whitlow noted.",
        "The certificate of service attached was defective.",
        "SERVICE OF PROCESS",
    ],
)
def test_a_sentence_about_service_does_not_cut_the_paper(line):
    blob = _docx(top=_caption(OFF), tail=[line, *_sig("Dana Whitlow")])
    assert _judge("mediation_brief", blob).attorney_name == "Dana Whitlow"


def _made(fid: str, sha: str, made: str | None) -> O.Pick:
    return dataclasses.replace(_pick(fid, sha), made_sha=made)


def test_plan_refuses_a_held_or_retired_made_sha():
    picks = [_made("a", "s1", "m1"), _made("b", "s2", "m2"), _made("c", "s3", "m3"), _made("d", "s4", None)]
    counts: dict[str, int] = {}
    got = O.plan(picks, held={"m1"}, retired={"m2"}, counts_held={}, target=10, counts=counts)
    assert [p.file_id for p in got] == ["c", "d"]
    assert counts == {"in_library": 1, "retired": 1}


def test_plan_treats_equal_made_sha_as_the_same_paper():
    picks = [_made("a", "s1", "same"), _made("b", "s2", "same"), _made("c", "s3", None)]
    counts: dict[str, int] = {}
    assert [p.file_id for p in O.plan(picks, (), (), {}, target=10, counts=counts)] == ["a", "c"]
    assert counts == {"same_bytes": 1}
