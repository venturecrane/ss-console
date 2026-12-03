"""The paper reader on the papers the Operator itself renders, written back
unchanged, refused when staff left tracked changes, and fingerprinted per
unit. Every paper is invented (``paper_rendered_kit``)."""

from __future__ import annotations

import copy
import io
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from lxml import etree

import paper_rendered_kit as kit
from jobs.drafting.paper import blocks, fingerprint, read, responses, write
from jobs.drafting.paper.model import Paper, Unread

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SAMPLES = list(kit.samples())


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out = tmp_path_factory.mktemp("rendered")
    return {s.name: kit.render(s, out) for s in SAMPLES}


def _read(blob: bytes) -> Paper | Unread:
    """As every caller that carries or re-files a paper reads it."""
    bl = blocks.from_document(docx.Document(io.BytesIO(blob)))
    return read.unfinished(bl) or read.read(bl)


def _paper(blob: bytes) -> Paper:
    got = _read(blob)
    assert isinstance(got, Paper), got
    return got


def _body(blob: bytes) -> bytes:
    return etree.tostring(docx.Document(io.BytesIO(blob)).element.body, method="c14n")


# ---- every paper the Operator renders reads ---------------------------------------------------------


@pytest.mark.parametrize("sample", SAMPLES, ids=[s.name for s in SAMPLES])
def test_every_rendered_paper_reads_with_its_type_and_numbers(rendered, sample):
    paper = _paper(rendered[sample.name].read_bytes())
    assert paper.type == sample.type
    assert tuple(it.key for it in paper.items) == sample.keys
    assert paper.service.ids, "the proof of service is its own region"
    if sample.cls == "discovery_response":
        rs = responses.of(paper)
        assert all(r.head_id and r.answered and not r.heading_missing for r in rs.items)
        assert paper.verification.ids
        assert len(rs.index) == (2 if sample.type == "responses_to_requests_for_production" else 0)


#: Every label phrase the renderer styles as an item label
#: (``docx_classes._DISCOVERY_LABEL``), by the kind of paper it numbers.
RENDERER_WORDS = {
    "srog": ("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES"),
    "rfp": (
        "REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", "REQUEST FOR INSPECTION", "REQUESTS FOR INSPECTION",
        "INSPECTION DEMAND", "INSPECTION DEMANDS", "DEMAND FOR PRODUCTION", "DEMANDS FOR PRODUCTION",
        "DEMAND FOR INSPECTION", "DEMANDS FOR INSPECTION",
    ),
    "rfa": ("REQUEST FOR ADMISSION", "REQUESTS FOR ADMISSION"),
}  # fmt: skip
WORDED = [(kind, w) for kind, words in RENDERER_WORDS.items() for w in words]


def test_the_reader_knows_every_label_the_renderer_styles():
    from smokeball_connector.docx_classes import _DISCOVERY_LABEL

    from jobs.drafting.paper import vocab

    for _, w in WORDED:
        for line in (f"{w} NO. 3:", f"RESPONSE TO {w} NO. 3:"):
            assert _DISCOVERY_LABEL.match(line), line
        m = vocab.LABEL.match(f"{w} NO. 3:")
        assert m and m.group(2) == "3" and vocab.label_word(m.group(1)) in vocab.LABEL_TYPES, w
        assert vocab.RESPONSE.match(f"RESPONSE TO {w} NO. 3:"), w
    for w in ("FORM INTERROGATORY", "FORM INTERROGATORIES"):
        assert _DISCOVERY_LABEL.match(f"{w} NO. 2.1:")
        m = vocab.DOTTED_LABEL.match(f"{w} NO. 2.1:")
        assert m and (m.group(2), m.group(3)) == ("2", "1") and vocab.label_word(m.group(1)) in vocab.LABEL_TYPES


@pytest.mark.parametrize("kind, word", WORDED, ids=[f"{k}-{w}" for k, w in WORDED])
def test_papers_labelled_with_any_renderer_label_read(tmp_path, kind, word):
    typ = kit.KINDS[kind][2]
    lay = kit.LAYOUTS["shell"]
    for cls, md, want in (
        ("discovery_response", kit.response_md(kind, lay, 3, label=word), f"responses_to_{typ}"),
        ("discovery_set", kit.set_md(kind, lay, 3, label=word), typ),
    ):
        s = kit.Sample(f"{cls}-{kind}", cls, want, ("1", "2", "3"), md, True)
        paper = _paper(kit.render(s, tmp_path).read_bytes())
        assert (paper.type, [it.key for it in paper.items]) == (want, ["1", "2", "3"])


def test_a_response_paper_whose_labels_are_unknown_is_unread_never_an_index_alone(tmp_path):
    md = kit.response_md("rfp", kit.LAYOUTS["shell"], 3, label="RFP")
    got = _read(kit.render(kit.Sample("rfp-unknown", "discovery_response", "", (), md, True), tmp_path).read_bytes())
    assert isinstance(got, Unread) and got.region == "items"


def test_the_kit_covers_every_kind_and_layout():
    kinds = {(s.cls, s.type) for s in SAMPLES}
    assert len(kinds) == 7  # three sets, four responses (special, production, admission, form)
    assert len(SAMPLES) == 52


# ---- round trip: read, write back with no change, the same file --------------------------------------


@pytest.mark.parametrize("sample", SAMPLES, ids=[s.name for s in SAMPLES])
def test_writing_back_with_no_change_gives_the_same_body_and_parts(rendered, sample):
    blob = rendered[sample.name].read_bytes()
    out = write.write(_paper(blob), [], blob)
    assert out.problems == []
    assert _body(out.blob) == _body(blob)


@pytest.mark.parametrize("sample", SAMPLES, ids=[s.name for s in SAMPLES])
def test_setting_every_paragraph_to_its_own_words_changes_no_formatting(rendered, sample):
    blob = rendered[sample.name].read_bytes()
    paper = _paper(blob)
    same: list[write.PaperEdit] = [write.SetText(b.id, b.text) for b in paper.blocks if not b.in_table]
    out = write.write(paper, same, blob)
    assert out.problems == []
    assert _body(out.blob) == _body(blob)


# ---- tracked changes: never read as accepted or rejected ---------------------------------------------


def _edit(blob: bytes, fn: Any) -> bytes:
    d = docx.Document(io.BytesIO(blob))
    fn(d)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _para(d: Any, starts: str) -> Any:
    return next(p for p in d.paragraphs if p.text.startswith(starts))


REV = 'w:id="901" w:author="Invented Staff" w:date="2026-01-01T00:00:00Z"'


def _wrap(tag: str, text_tag: str = "t") -> Any:
    def fn(d: Any) -> None:
        p = _para(d, "Without waiving these objections, Responding Party answers: invented answer 2")
        p._p.append(parse_xml(f"<w:{tag} {nsdecls('w')} {REV}><w:r><w:{text_tag}>more</w:{text_tag}></w:r></w:{tag}>"))

    return fn


def _all_deleted(d: Any) -> None:
    """A whole paragraph struck with tracks on: its words survive only as deleted text."""
    p = _para(d, "Without waiving these objections, Responding Party answers: invented answer 3")
    words = p.text
    for r in list(p._p.iter(f"{W}r")):
        r.getparent().remove(r)
    p._p.append(parse_xml(f"<w:del {nsdecls('w')} {REV}><w:r><w:delText>{words}</w:delText></w:r></w:del>"))


def _ppr_change(d: Any) -> None:
    p = _para(d, "Without waiving these objections, Responding Party answers: invented answer 4")
    ppr = p._p.get_or_add_pPr()
    ppr.append(parse_xml(f'<w:pPrChange {nsdecls("w")} {REV}><w:pPr><w:jc w:val="center"/></w:pPr></w:pPrChange>'))


def _rpr_change(d: Any) -> None:
    r = _para(d, "Without waiving these objections, Responding Party answers: invented answer 1").runs[0]
    r._r.get_or_add_rPr().append(parse_xml(f"<w:rPrChange {nsdecls('w')} {REV}><w:rPr><w:b/></w:rPr></w:rPrChange>"))


def _in_caption_table(d: Any) -> None:
    cell = d.tables[0].rows[0].cells[0].paragraphs[0]
    cell._p.append(parse_xml(f"<w:ins {nsdecls('w')} {REV}><w:r><w:t> et al.</w:t></w:r></w:ins>"))


TRACKED = {
    "inserted words": _wrap("ins"),
    "deleted words": _wrap("del", "delText"),
    "moved words": _wrap("moveTo"),
    "a paragraph deleted whole": _all_deleted,
    "changed paragraph formatting": _ppr_change,
    "changed run formatting": _rpr_change,
    "inserted words in the caption table": _in_caption_table,
}


@pytest.mark.parametrize("change", list(TRACKED), ids=list(TRACKED))
def test_a_staff_save_with_tracked_changes_is_unread(rendered, change):
    blob = rendered["response-srog-shell"].read_bytes()
    assert isinstance(_read(blob), Paper)  # the same file without the change reads
    got = _read(_edit(blob, TRACKED[change]))
    assert isinstance(got, Unread)
    assert got.region == "revisions" and got.why.startswith("tracked_changes:")
    assert got.block_id


def test_a_tracked_change_in_a_signature_text_box_is_unread(tmp_path):
    from paper_testkit import SetSpec, set_docx

    blob = set_docx(tmp_path / "set.docx", SetSpec(n=3, signature="textbox", declaration=False)).read_bytes()
    assert isinstance(_read(blob), Paper)

    def fn(d: Any) -> None:
        box = next(d.element.body.iter(f"{W}txbxContent"))
        box.find(f"{W}p").append(parse_xml(f"<w:ins {nsdecls('w')} {REV}><w:r><w:t>, Esq.</w:t></w:r></w:ins>"))

    got = _read(_edit(blob, fn))
    assert isinstance(got, Unread) and got.why.startswith("tracked_changes:")
    assert ".x" in (got.block_id or "")


def _placeholder(d: Any) -> None:
    _para(d, "Without waiving these objections, Responding Party answers: invented answer 2").add_run(" {{x_field}}")


@pytest.mark.parametrize("change", [_wrap("ins"), _placeholder], ids=["tracked", "placeholder"])
def test_every_caller_that_carries_or_refiles_refuses_an_unfinished_paper(rendered, tmp_path, change):
    from jobs.drafting.finisher import accept
    from jobs.drafting.paper import ops, profile

    edited = _edit(rendered["response-srog-shell"].read_bytes(), change)
    path = tmp_path / "base.docx"
    path.write_bytes(edited)
    code = "tracked_changes" if change is not _placeholder else "unfilled_placeholder"
    got = responses.read_docx(path)
    assert isinstance(got, Unread) and got.why.startswith(code)
    prof = profile.StyleProfile(type="responses_to_special_interrogatories", detectors={"title": ["bold"]})
    filed = ops.read_filed(blocks.read_docx(path), prof)
    assert isinstance(filed, Unread) and filed.why.startswith(code)
    refused = accept.accept(edited, "Please change answer 2.", [], {}, coverage=False)
    assert isinstance(refused, accept.Refused) and refused.codes == [code]


@pytest.mark.parametrize("change", [_wrap("ins"), _placeholder], ids=["tracked", "placeholder"])
def test_the_finishers_protected_regions_are_found_on_an_unfinished_base(rendered, change):
    from jobs.drafting.finisher import structure

    blob = rendered["response-srog-shell"].read_bytes()
    plain = structure._paper(docx.Document(io.BytesIO(blob)))
    assert {"caption", "title", "verification", "service"} <= set(plain)
    got = structure._paper(docx.Document(io.BytesIO(_edit(blob, change))))
    assert {k: len(v) for k, v in got.items()} == {k: len(v) for k, v in plain.items()}


# ---- comments change no words: the paper reads as without them -------------------------------------


def _commented(blob: bytes) -> bytes:
    def fn(d: Any) -> None:
        for starts in ("SPECIAL INTERROGATORY NO. 2:", "Without waiving these objections, Responding Party answers"):
            p = _para(d, starts)
            d.add_comment(p.runs, text="An invented staff comment.", author="Invented Staff", initials="IS")

    return _edit(blob, fn)


def test_comments_alone_read_as_the_paper_without_them_and_write_back_unchanged(rendered):
    blob = rendered["response-srog-shell"].read_bytes()
    with_comments = _commented(blob)
    assert len(list(docx.Document(io.BytesIO(with_comments)).element.body.iter(f"{W}commentReference"))) == 2
    plain, commented = _paper(blob), _paper(with_comments)
    assert [(b.id, b.text) for b in commented.blocks] == [(b.id, b.text) for b in plain.blocks]
    assert [(it.key, it.request, it.objections, it.answer) for it in commented.items] == [
        (it.key, it.request, it.objections, it.answer) for it in plain.items
    ]
    out = write.write(commented, [], with_comments)
    assert out.problems == []
    assert _body(out.blob) == _body(with_comments)


# ---- unit fingerprints --------------------------------------------------------------------------------


def test_fingerprints_cover_every_item_and_filled_region_and_survive_a_resave(rendered):
    blob = rendered["response-rfp-shell"].read_bytes()
    paper = _paper(blob)
    fp = fingerprint.fingerprints(paper, blob)
    assert [k for k in fp if k.isdigit()] == ["1", "2", "3", "4", "5"]
    assert {"caption", "title", "ident", "front", "index", "verification", "service"} <= set(fp)
    assert len(set(fp.values())) == len(fp)
    resaved = write.write(paper, [], blob).blob
    assert fingerprint.fingerprints(_paper(resaved), resaved) == fp


def _ids(paper: Paper, key: str) -> list[str]:
    return next(it for it in paper.items if it.key == key).answer


def test_a_word_change_in_one_answer_changes_only_that_items_fingerprint(rendered):
    blob = rendered["response-srog-shell"].read_bytes()
    paper = _paper(blob)
    before = fingerprint.fingerprints(paper, blob)
    bid = _ids(paper, "3")[0]
    text = next(b.text for b in paper.blocks if b.id == bid)
    after_blob = write.write(paper, [write.SetText(bid, text + " An invented added sentence.")], blob).blob
    after = fingerprint.fingerprints(_paper(after_blob), after_blob)
    assert [k for k in before if before[k] != after[k]] == ["3"]


def test_a_paragraph_added_elsewhere_moves_ids_but_changes_no_items_fingerprint(rendered):
    blob = rendered["response-srog-shell"].read_bytes()
    paper = _paper(blob)
    before = fingerprint.fingerprints(paper, blob)
    first = paper.front.ids[-1]
    edit = write.Insert(after=first, like=first, text="An invented added front paragraph.", new_id="new1")
    after_blob = write.write(paper, [edit], blob).blob
    after_paper = _paper(after_blob)
    assert _ids(after_paper, "1") != _ids(paper, "1")  # every later block id moved
    after = fingerprint.fingerprints(after_paper, after_blob)
    assert [k for k in before if before[k] != after[k]] == ["front"]


def _answer_para(d: Any, n: int) -> Any:
    return _para(d, f"Without waiving these objections, Responding Party answers: invented answer {n}")


def test_a_formatting_change_in_one_item_changes_only_that_item(rendered):
    from docx.shared import Inches

    blob = rendered["response-srog-shell"].read_bytes()
    before = fingerprint.fingerprints(_paper(blob), blob)
    indented = _edit(blob, lambda d: setattr(_answer_para(d, 2).paragraph_format, "left_indent", Inches(1)))
    bolded = _edit(blob, lambda d: setattr(_answer_para(d, 4).runs[0], "bold", True))
    for edited, key in ((indented, "2"), (bolded, "4")):
        after = fingerprint.fingerprints(_paper(edited), edited)
        assert [k for k in before if before[k] != after[k]] == [key]


def test_run_splits_session_ids_and_root_namespaces_change_no_fingerprint(rendered):
    blob = rendered["response-srog-shell"].read_bytes()
    before = fingerprint.fingerprints(_paper(blob), blob)

    def resave_noise(d: Any) -> None:
        p = _answer_para(d, 2)._p
        run = p.find(f"{W}r")
        t = run.find(f"{W}t")
        twin = copy.deepcopy(run)
        twin.find(f"{W}t").text = t.text[10:]
        t.text = t.text[:10]
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        run.addnext(twin)
        p.set(f"{W}rsidR", "00AB12CD")
        run.set(f"{W}rsidRPr", "00EF3456")

    noisy = _edit(blob, resave_noise)
    assert _paper(noisy).blocks == _paper(blob).blocks
    assert fingerprint.fingerprints(_paper(noisy), noisy) == before


def test_a_paper_not_read_from_the_file_is_refused(rendered, tmp_path):
    from paper_testkit import response_docx

    srog = _paper(rendered["response-srog-shell"].read_bytes())
    with pytest.raises(fingerprint.NotThisFile):
        fingerprint.fingerprints(srog, response_docx(tmp_path / "small.docx", n=1).read_bytes())
    # the same layout, other words at the same ids: still not this file
    blob = rendered["response-srog-shell"].read_bytes()

    def reword(d: Any) -> None:
        _para(d, "Without waiving these objections, Responding Party answers: invented answer 2").add_run(" more")

    with pytest.raises(fingerprint.NotThisFile):
        fingerprint.fingerprints(srog, _edit(blob, reword))


def test_a_filed_versions_fingerprints_come_from_the_file_alone(rendered):
    blob = rendered["response-srog-shell"].read_bytes()
    assert fingerprint.of_file(blob) == fingerprint.fingerprints(_paper(blob), blob)
    assert fingerprint.of_file(_note("Notes: Responses to Special Interrogatories, Set Two", NOTE_BULLETS)) is None


def test_a_filed_version_records_its_units_and_a_file_that_does_not_read_records_none(rendered, tmp_path):
    import hashlib
    import json

    from test_drafting_revise import VersionSeat, _plan

    from jobs.drafting.revise import versions

    seat = VersionSeat({"draft-0001": b"filed brief", "notes-0001": b"filed notes"})
    plan = _plan(tmp_path, seat)
    draft = rendered["response-srog-shell"].read_bytes()
    Path(plan[0]["local_path"]).write_bytes(draft)  # the draft a Word paper; the notes stay plain bytes
    plan[0].update(sha256=hashlib.sha256(draft).hexdigest(), bytes=len(draft))
    versions.file_versions(seat, "m", plan, tmp_path, lambda m: None, folder_id="folder-0001", pause=0)
    state = json.loads((tmp_path / "versions.json").read_text())
    assert state["draft"]["units"] == fingerprint.of_file(draft) and "1" in state["draft"]["units"]
    assert state["attorney_notes"]["units"] is None and "units" in state["attorney_notes"]


def test_a_fingerprint_that_raises_still_leaves_the_filed_version_proven(rendered, tmp_path, monkeypatch):
    import json

    from test_drafting_revise import VersionSeat, _plan

    from jobs.drafting.revise import versions

    def boom(_source: Any) -> None:
        raise fingerprint.NotThisFile("an odd file")

    monkeypatch.setattr(fingerprint, "of_file", boom)
    seat = VersionSeat({"draft-0001": b"filed brief", "notes-0001": b"filed notes"})
    proof = versions.file_versions(
        seat, "m", _plan(tmp_path, seat), tmp_path, lambda m: None, folder_id="folder-0001", pause=0
    )
    assert len(proof) == 2
    state = json.loads((tmp_path / "versions.json").read_text())
    assert all(state[k]["proven"] is True and state[k]["units"] is None for k in ("draft", "attorney_notes"))


def test_learning_a_style_from_a_tracked_file_refuses(rendered, tmp_path):
    from jobs.drafting.paper import learn

    good = tmp_path / "good.docx"
    good.write_bytes(rendered["response-srog-shell"].read_bytes())
    assert learn.learn("responses_to_special_interrogatories", [good]).documents == 1
    tracked = tmp_path / "tracked.docx"
    tracked.write_bytes(_edit(good.read_bytes(), _wrap("ins")))
    with pytest.raises(learn.LearnError, match="tracked_changes"):
        learn.learn("responses_to_special_interrogatories", [good, tracked])


def test_the_rehearsal_counts_an_unfinished_file_as_not_read(rendered, tmp_path, capsys):
    from jobs.drafting.paper import rehearse

    (tmp_path / "a.docx").write_bytes(_edit(rendered["response-srog-shell"].read_bytes(), _wrap("ins")))
    assert rehearse.rehearse(tmp_path, None) == 1
    assert "tracked_changes" in capsys.readouterr().out


def test_a_renumbered_relationship_id_changes_no_fingerprint():
    def props(rid: str) -> str:
        el = parse_xml(f'<w:rPr {nsdecls("w", "r")}><w:b/><w:x r:id="{rid}"/></w:rPr>')
        return fingerprint._props(el)

    assert props("rId5") == props("rId9")
    bold = parse_xml(f'<w:rPr {nsdecls("w", "r")}><w:x r:id="rId5"/></w:rPr>')
    assert fingerprint._props(bold) != props("rId5")  # the rest of the properties still count


# ---- papers that are not a set or a response: a closed reason of their own -----------------------


def _note(title: str, bullets: list[str]) -> bytes:
    """An attorney's change summary in the shape seen: one Heading 1 naming the
    response, a Heading 2, then bullets that open "No. n:", "Response n:",
    "Request n:" or a typed "n." and no label paragraph of its own."""
    d = docx.Document()
    d.add_heading(title, level=1)
    d.add_heading("What changed", level=2)
    for text in bullets:
        d.add_paragraph(text, style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


NOTE_BULLETS = [
    "No. 3: tightened the overbreadth objection to the invented date range.",
    "Response 4: added the invented clinic visit.",
    "Request 5: narrowed to the invented account.",
    "6. answered after a reasonable inquiry.",
]


@pytest.mark.parametrize(
    "title",
    [
        "Notes: Responses to Special Interrogatories, Set Two",
        "Summary: Responses to Fenwick Quillon, Set Three",  # the type masked: the title still names a response
        "Notes on Requests for Production, Set One",
    ],
)
def test_an_attorney_note_about_a_response_is_not_a_set(title):
    got = _read(_note(title, NOTE_BULLETS))
    assert isinstance(got, Unread)
    assert got.why.startswith("not_a_set:") and got.region == "items"


def test_a_note_bullet_never_becomes_an_item_under_a_profile_either():
    from jobs.drafting.paper import profile

    prof = profile.StyleProfile(type="responses_to_special_interrogatories", detectors={"items": ["label"]})
    doc = docx.Document(io.BytesIO(_note("Notes: Responses to Special Interrogatories, Set Two", NOTE_BULLETS)))
    got = read.read(blocks.from_document(doc), prof)
    assert isinstance(got, Unread) and got.why.startswith("not_a_set:")


def test_a_paper_naming_no_set_keeps_the_plain_no_items_reason():
    got = _read(_note("Notes from the invented call", NOTE_BULLETS))
    assert isinstance(got, Unread) and got.why.startswith("no items found")


def test_a_note_whose_title_names_three_types_keeps_type_conflict():
    title = "Notes: Responses to Form Interrogatories, Special Interrogatories and Requests for Production, Set One"
    bullets = ["REQUEST FOR ADMISSION NO. 1: invented change.", "REQUEST FOR ADMISSION NO. 2: invented change."]
    got = _read(_note(title, bullets))
    assert isinstance(got, Unread) and got.why.startswith("type_conflict:")


def _notice() -> bytes:
    d = docx.Document()
    d.add_paragraph("NOTICE OF INVENTED HEARING").runs[0].bold = True
    d.add_paragraph("TO ALL PARTIES: the hearing in {{matter_name}} is set for {{hearing_date}}.")
    d.add_paragraph("Dated: {{date}}")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_a_notice_with_unfilled_placeholders_is_unread():
    got = _read(_notice())
    assert isinstance(got, Unread)
    assert got.region == "placeholder" and got.why.startswith("unfilled_placeholder: 2 block(s)")


def test_a_placeholder_left_in_a_paper_that_otherwise_reads_is_unread(rendered):
    blob = rendered["response-srog-shell"].read_bytes()

    def fn(d: Any) -> None:  # split across runs, as Word saves a typed field
        p = _para(d, "Without waiving these objections, Responding Party answers: invented answer 2")
        p.add_run(" {{")
        p.add_run("invented_field}}")

    got = _read(_edit(blob, fn))
    assert isinstance(got, Unread) and got.why.startswith("unfilled_placeholder: 1 block(s)")
    assert got.block_id


@pytest.mark.parametrize(
    "marker",
    [
        "{{NOT IN RECORD: invented date}}",
        "{{ATTORNEY: decision reserved}}",
        "{{CLIENT: confirm with the client}}",
        "{{ATTORNEY: CANDIDATE OBJECTION: privacy | {{NOT IN RECORD: basis}} }}",
    ],
)
def test_the_operators_own_drafting_markers_are_not_unfilled_placeholders(rendered, marker):
    blob = rendered["response-srog-shell"].read_bytes()
    assert b"{{FILL:" in docx.Document(io.BytesIO(blob)).part.blob  # every rendered response carries one

    def fn(d: Any) -> None:
        _para(d, "Without waiving these objections, Responding Party answers: invented answer 2").add_run(" " + marker)

    assert isinstance(_read(_edit(blob, fn)), Paper)


def test_a_form_response_with_the_lanes_client_marker_reads(tmp_path):
    from jobs.drafting import outcome

    lay = kit.LAYOUTS["shell"]
    md = kit.form_md(lay).replace(
        "Invented sentence: not known after a diligent search.",
        "Invented sentence: not known after a diligent search. {{CLIENT: confirm with the client}}",
    )
    assert outcome.MARKERS.search(md), "the marker is the lane's own"
    p = kit.render(kit.Sample("form-client", "discovery_response", "", (), md, True), tmp_path)
    got = _read(p.read_bytes())
    assert isinstance(got, Paper) and got.type == "responses_to_form_interrogatories"


def test_the_exempt_markers_have_one_home_with_the_lanes_markers():
    from jobs.drafting import outcome

    assert set(outcome.MARKER_WORDS) < set(outcome.DRAFT_MARKER_WORDS)
    for word in outcome.MARKER_WORDS:
        assert outcome.MARKERS.fullmatch("{{%s: x}}" % word)
        assert not read._PLACEHOLDER.search("{{%s: x}}" % word)
    assert read._PLACEHOLDER.search("{{CLIENTNAME}}") and read._PLACEHOLDER.search("{{client_name}}")


# ---- a plural label in a sentence is not an item --------------------------------------------------

PLURAL_LINES = {
    "srog": (
        "Responding party objects to each request to the extent it seeks privileged material.",
        "Special Interrogatories Nos. 3 through 5 seek private financial information and are objected to on that ground.",
    ),
    "rfp": (
        "Responding party objects to each request to the extent it seeks privileged material.",
        "Requests for Production Nos. 2 and 4 seek documents in the possession of defendant.",
    ),
    "rfp-answer": (
        "Without waiving these objections, Responding Party will produce the invented records attached as Exhibit B.",
        "Requests for Production Nos. 1 and 3 call for the same records; see the response above.",
    ),
}


@pytest.mark.parametrize("case", list(PLURAL_LINES))
def test_a_plural_label_in_a_sentence_never_becomes_an_item(tmp_path, case):
    after, line = PLURAL_LINES[case]
    kind = case.split("-")[0]
    md = kit.response_md(kind, kit.LAYOUTS["shell"])
    assert after in md
    md = md.replace(after, f"{after}\n\n{line}", 1)
    p = kit.render(kit.Sample(f"plural-{case}", "discovery_response", "", (), md, True), tmp_path)
    got = _paper(p.read_bytes())
    assert [it.key for it in got.items] == ["1", "2", "3", "4", "5"]


def test_a_plural_label_with_a_singular_number_is_still_an_item():
    from jobs.drafting.paper import vocab

    m = vocab.LABEL.match("SPECIAL INTERROGATORIES NO. 4:")
    assert m and m.group(2) == "4"
    assert vocab.LABEL.match("SPECIAL INTERROGATORY NOS. 4:")  # a singular word keeps either spelling
    assert not vocab.LABEL.match("Requests for Production Nos. 2 and 4 seek documents")


@pytest.mark.parametrize("label", ["RFP", "SROG", "RFA"])
def test_a_response_with_headings_the_detectors_cannot_label_is_never_a_note(tmp_path, label):
    kind = {"RFP": "rfp", "SROG": "srog", "RFA": "rfa"}[label]
    md = kit.response_md(kind, kit.LAYOUTS["shell"], label=label)
    got = _read(kit.render(kit.Sample(f"abbr-{label}", "discovery_response", "", (), md, True), tmp_path).read_bytes())
    assert isinstance(got, Unread) and not got.why.startswith("not_a_set")
