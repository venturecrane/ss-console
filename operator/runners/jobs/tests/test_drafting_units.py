"""The drafting job's deterministic parts: the firm inputs' closed schema, the
envelope, the Howell table, the caption diff, and the section 2030.050 rule.

Every value is invented. Each rule has a case that must FAIL alongside the
case that passes, so a check that cannot fail is caught here.
"""

from __future__ import annotations

import json

import pytest
import yaml

from drafting_testkit import CAPTION, COMPLAINT, envelope, make_inputs
from jobs.drafting import caption, caption_read, firm as firm_mod, howell, job as job_mod, render

# ---- firm inputs ---------------------------------------------------------------------


def test_the_inputs_load_and_every_file_is_pinned(tmp_path):
    root = make_inputs(tmp_path / "in")
    firm = firm_mod.load(root)
    assert firm.model("compose") == "claude-sonnet-5"
    assert firm.rehearsal_matters == ("OPS-LIBRARY",)
    (root / "house-style.md").write_text("edited by hand", encoding="utf-8")
    with pytest.raises(firm_mod.DraftingConfigError, match="does not match the pin"):
        firm_mod.load(root)


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda d: d["budget"].update(per_job_cap=5), "unknown key"),
        (lambda d: d.update(switches={}), "unknown section"),
        (lambda d: d.update(levers={"check_scope": "all"}), "levers.check_scope"),
        (lambda d: d["classes"].pop("depo_outline"), "classes.depo_outline: required"),
        (lambda d: d["format"]["mediation_brief_sections"].pop(), "exactly 11"),
        (lambda d: d["format"].update(discovery_label_style="italic"), "discovery_label_style"),
        (lambda d: d["classes"]["memo"]["prompts"].pop("audit"), "prompts: expected exactly"),
        (lambda d: d["inputs"].pop("pos.md"), "attachments.pos: pos.md is not pinned"),
        (lambda d: d["selection"].pop("exclude_name_patterns"), "exclude_name_patterns: required"),
        (lambda d: d["models"].update(compose="claude-unknown-9"), "no known output maximum"),
        (lambda d: d["format"]["layout"]["memo"].update(spacing=2), "layout.memo.spacing: unknown key"),
        (lambda d: d["format"]["layout"]["mediation_brief"].update(heading_underline=[True]), "expected bool3"),
        (lambda d: d["format"]["layout"].update(letter={}), "layout.letter: unknown class"),
    ],
)
def test_a_schema_miss_refuses_rather_than_defaulting(tmp_path, mutate, match):
    root = make_inputs(tmp_path / "in")
    data = yaml.safe_load((root / "drafting-firm.yaml").read_text())
    mutate(data)
    (root / "drafting-firm.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(firm_mod.DraftingConfigError, match=match):
        firm_mod.load(root)
    assert firm_mod.main([str(root)]) == 1


def test_delivery_is_optional_and_absent_means_no_rehearsal_matter(tmp_path):
    root = make_inputs(tmp_path / "in")
    data = yaml.safe_load((root / "drafting-firm.yaml").read_text())
    data.pop("delivery")
    (root / "drafting-firm.yaml").write_text(yaml.safe_dump(data))
    assert firm_mod.load(root).rehearsal_matters == ()


# ---- the envelope ------------------------------------------------------------------------


def _stamped(**over):
    return {**envelope(), "slug": "example", "month_cents_used": 0, **over}


def test_the_envelope_parses_and_files_to_its_own_matter_by_default(tmp_path):
    j = job_mod.parse(_stamped(), tmp_path)
    assert (j.document_class, j.file_to_id, j.file_to_number) == ("mediation_brief", j.matter_id, "100001")


@pytest.mark.parametrize(
    "over, match",
    [
        ({"kind": "demand"}, "not a drafting job"),
        ({"document_class": "letter"}, "document_class"),
        ({"file_to_matter_id": "0f0f0f0f-0000-4000-8000-000000000002"}, "come together"),
        ({"requester": "nobody"}, "email"),
        ({"month_cents_used": None}, "unmetered is refused"),
        ({"job_id": "not-a-ulid"}, "ULID"),
    ],
)
def test_a_bad_envelope_is_refused(tmp_path, over, match):
    with pytest.raises(job_mod.DraftingJobError, match=match):
        job_mod.parse(_stamped(**over), tmp_path)


# ---- the Howell table --------------------------------------------------------------------

BILL = {"id": "b1", "name": "Northfield PT bill.pdf"}
BILL2 = {"id": "b2", "name": "Northfield PT second bill.pdf"}
EOB = {"id": "e1", "name": "Northfield PT EOB.pdf"}
LEDGER = {"id": "g1", "name": "Northfield PT payment ledger.pdf"}
LIEN = {"id": "l1", "name": "Northfield PT lien letter.pdf"}


def test_a_figure_the_document_does_not_print_is_dropped():
    rows, notes = howell.verify(
        [
            {
                "provider": "Northfield PT",
                "kind": "bill",
                "row_type": "line_item",
                "date_of_service": "02/01/2026",
                "billed": "$900.00",
                "paid": "$450.00",
            }
        ],
        "Northfield PT statement. 02/01/2026 therapy $900.00",
        BILL,
    )
    assert rows[0]["billed"] == "$900.00" and rows[0]["paid"] is None and rows[0]["row_type"] == "line_item"
    assert notes and "450.00" in notes[0]


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Dollars and cents in separate boxes (CMS-1500 box 28, UB-04 totals): the
        # 2026-11-03 defect read these at 100 times their printed amount.
        ("$ 8300 00", "8300.00"),
        ("8300 00", "8300.00"),
        ("91275 00", "91275.00"),
        ("0 00", "0.00"),
        ("8,300 00", "8300.00"),
        ("$8300  45", "8300.45"),
        ("(8300 00)", "-8300.00"),
        # The ordinary shapes stay as they were.
        ("8,300.00", "8300.00"),
        ("$8,300.00", "8300.00"),
        ("$ 8,300.00", "8300.00"),
        ("8300.00", "8300.00"),
        ("8300", "8300"),
        ("8300.5", "8300.5"),
        ("-$45.10", "-45.10"),
        ("$-45.10", "-45.10"),
        ("(45.10)", "-45.10"),
        (1250.5, "1250.5"),
    ],
)
def test_a_printed_amount_reads_at_its_printed_value(raw, expected):
    from decimal import Decimal

    assert howell.money(raw) == Decimal(expected)


@pytest.mark.parametrize(
    "raw",
    # Ambiguous or not one figure: never guessed, so never inflated.
    ["1 234 56", "8 300", "8300 0", "8300 000", "8300.00 00", "8300 00.00", "$", "", None, "n/a", "8300 l 00"],
)
def test_an_ambiguous_amount_reads_as_none(raw):
    assert howell.money(raw) is None


def test_a_split_cents_bill_figure_is_kept_and_totals_at_its_printed_value():
    rows, notes = howell.verify(
        [{"provider": "Northfield PT", "kind": "bill", "row_type": "stated_total", "billed": "8300 00"}],
        "CMS-1500  28. TOTAL CHARGE  $ 8300 00  29. AMOUNT PAID $ 0 00",
        BILL,
    )
    assert not notes and rows[0]["billed"] == "8300 00"
    [t] = howell.build(rows, [])
    assert t["billed"]["value"] == "$8,300.00"


def _row(doc, kind, dos, row_type="line_item", payer=None, **f):
    return {
        "provider": "Northfield PT",
        "kind": kind,
        "row_type": row_type,
        "payer": payer,
        "doc": doc,
        "date_of_service": dos,
        "billed": None,
        "paid": None,
        "outstanding": None,
        **f,
    }


def test_line_items_and_the_bills_own_total_count_once():
    rows = [
        _row(BILL, "bill", "02/01/2026", billed="$900.00"),
        _row(BILL, "bill", "02/08/2026", billed="$300.00"),
        _row(BILL, "bill", None, row_type="stated_total", billed="$1,200.00"),
    ]
    [t] = howell.build(rows, [])
    assert t["billed"] == {"value": "$1,200.00", "sources": [BILL]}


def test_two_real_same_day_charges_on_one_bill_both_count():
    rows = [_row(BILL, "bill", "02/01/2026", billed="$150.00"), _row(BILL, "bill", "02/01/2026", billed="$150.00")]
    [t] = howell.build(rows, [])
    assert t["billed"]["value"] == "$300.00"


def test_the_same_payment_on_an_eob_and_a_ledger_counts_once():
    rows = [
        _row(BILL, "bill", "02/01/2026", billed="$900.00"),
        _row(EOB, "eob", "02/01/2026", payer="Example Health", paid="$410.25"),
        _row(LEDGER, "ledger", "02/01/2026", payer="Example Health", paid="$410.25"),
        _row(LIEN, "lien", None, outstanding="$489.75"),
    ]
    [t] = howell.build(rows, [])
    assert t["paid"]["value"] == "$410.25" and {s["id"] for s in t["paid"]["sources"]} == {"e1", "g1"}
    assert t["outstanding"] == {"value": "$489.75", "sources": [LIEN]}


def test_documents_that_disagree_on_paid_go_to_the_attorney_never_added():
    rows = [
        _row(EOB, "eob", "02/01/2026", paid="$410.25"),
        _row(LEDGER, "ledger", None, paid="$400.00"),  # undated beside a dated figure
    ]
    [t] = howell.build(rows, [])
    v = t["paid"]["value"]
    assert v.startswith("{{ATTORNEY: confirm paid amount, sources disagree:") and "$810.25" not in v
    assert "$410.25 (Northfield PT EOB.pdf)" in v and "$400.00 (Northfield PT payment ledger.pdf)" in v


def test_bills_for_different_dates_add_across_documents():
    rows = [_row(BILL, "bill", "02/01/2026", billed="$900.00"), _row(BILL2, "bill", "03/01/2026", billed="$300.00")]
    [t] = howell.build(rows, [])
    assert t["billed"]["value"] == "$1,200.00"


def test_a_missing_paid_figure_is_the_marker_never_billed():
    [t] = howell.build([_row(BILL, "bill", "02/01/2026", billed="$900.00")], [])
    assert t["paid"] == {"value": howell.NOT_IN_RECORD, "sources": []}
    assert t["outstanding"]["value"] == howell.NOT_IN_RECORD  # never billed minus paid
    assert howell.totals([t]) == {
        "billed": "$900.00",
        "paid": howell.NOT_IN_RECORD,
        "outstanding": howell.NOT_IN_RECORD,
    }
    md = howell.markdown([t])
    assert "$900.00 (source: Northfield PT bill.pdf)" in md and "| Total | | $900.00 | {{NOT IN RECORD}} |" in md


def test_the_medicals_tab_supplies_billed_only_when_no_document_does():
    tab = [{"provider": "Southfield Imaging, Inc.", "charges": [{"amount": "1500.00", "start": "2026-03-02"}]}]
    table = howell.build([_row(BILL, "bill", "02/01/2026", billed="$900.00")], tab)
    imaging = next(t for t in table if t["provider"].startswith("Southfield"))
    assert imaging["billed"] == {"value": "$1,500.00", "sources": [howell.MEDICALS_TAB]}
    assert imaging["paid"]["value"] == howell.NOT_IN_RECORD
    first = [t["provider"] for t in table][0]
    assert first.startswith("Northfield PT") and howell.OFF_TAB in first  # not on the tab: marked


def test_conflicting_stated_balances_go_to_the_attorney():
    rows = [_row(LIEN, "lien", None, outstanding="$789.75"), _row(LEDGER, "ledger", None, outstanding="$700.00")]
    [t] = howell.build(rows, [])
    assert t["outstanding"]["value"].startswith("{{ATTORNEY: the record states different balances")


class _Doorway:
    def __init__(self, text: str, stop: str = "end_turn") -> None:
        self.text, self.stop, self.calls = text, stop, []

    def call(self, stage, **kw):
        from types import SimpleNamespace

        self.calls.append(kw)
        return SimpleNamespace(text=self.text, stop_reason=self.stop)


def _billing_corpus(tmp_path):
    import json as _json

    data = tmp_path / "data"
    (data / "text").mkdir(parents=True)
    tp = data / "text" / "b1.txt"
    tp.write_text("Northfield PT itemized statement 02/01/2026 $900.00", encoding="utf-8")
    row = {"id": "b1", "name": "Northfield PT bill", "text_path": str(tp)}
    (data / "extracted.jsonl").write_text(_json.dumps(row) + "\n", encoding="utf-8")
    return data


@pytest.mark.parametrize("text, stop", [('[{"provider": "x"', "max_tokens"), ("I could not read it.", "end_turn")])
def test_an_unfinished_or_unreadable_billing_read_fails_and_caches_nothing(tmp_path, text, stop):
    data = _billing_corpus(tmp_path)
    with pytest.raises(howell.ExtractionError):
        howell.extract(data, _Doorway(text, stop), "claude-sonnet-5", 1, lambda _m: None)
    assert not (data / "howell" / "b1.json").exists()


class _SeqDoorway:
    """Answers in order, one per call."""

    def __init__(self, *texts: str) -> None:
        self.texts, self.calls = list(texts), []

    def call(self, stage, **kw):
        from types import SimpleNamespace

        self.calls.append(kw)
        return SimpleNamespace(text=self.texts[len(self.calls) - 1], stop_reason="end_turn")


ROW = '{"provider": "Northfield PT", "kind": "bill", "row_type": "line_item", "billed": "$900.00"}'


@pytest.mark.parametrize(
    "answer",
    [
        f"Here is the array:\n[{ROW}]\nNote: [see attached] for detail.",  # brackets after the array broke the greedy match
        f"```json\n[{ROW}]\n```",
        f"The visit [02/01/2026] is billed below.\n[{ROW}]",  # a bracketed word before the array
    ],
)
def test_the_array_is_read_from_an_answer_with_words_around_it(tmp_path, answer):
    data = _billing_corpus(tmp_path)
    rows, _ = howell.extract(data, _SeqDoorway(answer), "claude-sonnet-5", 1, lambda _m: None)
    assert [r["billed"] for r in rows] == ["$900.00"]


def test_an_unreadable_answer_is_retried_once_and_kept_for_diagnosis(tmp_path):
    data = _billing_corpus(tmp_path)
    door = _SeqDoorway("This part of the demand restates the bills.", f"[{ROW}]")
    rows, _ = howell.extract(data, door, "claude-sonnet-5", 1, lambda _m: None)
    assert [r["billed"] for r in rows] == ["$900.00"] and len(door.calls) == 2
    assert door.calls[1]["messages"][-1]["content"] == howell.RETRY
    kept = data / "howell" / ".b1.0.0.unparsed.txt"
    assert kept.read_text(encoding="utf-8") == "This part of the demand restates the bills."


def test_two_unreadable_answers_fail_the_read_and_keep_both(tmp_path):
    data = _billing_corpus(tmp_path)
    with pytest.raises(howell.ExtractionError):
        howell.extract(data, _SeqDoorway("no.", "still no."), "claude-sonnet-5", 1, lambda _m: None)
    assert not (data / "howell" / "b1.json").exists()
    assert (data / "howell" / ".b1.0.1.unparsed.txt").read_text(encoding="utf-8") == "still no."


def test_a_billing_read_asks_for_the_models_output_maximum(tmp_path):
    from jobs.demand.gapaudit import OUTPUT_MAX

    data, door = _billing_corpus(tmp_path), _Doorway("[]")
    rows, _ = howell.extract(data, door, "claude-sonnet-5", 1, lambda _m: None)
    assert rows == [] and door.calls[0]["max_tokens"] == OUTPUT_MAX["claude-sonnet-5"]
    assert (data / "howell" / "b1.json").is_file()  # an honest empty answer is cached


# ---- the caption ----------------------------------------------------------------------------


def _fields(text: str = COMPLAINT, **cap) -> dict:
    """The complaint's caption as the reader returns it, verified against ``text``."""
    got = {"caption": caption_read.parse(json.dumps({**CAPTION, **cap})), "text_chars": len(text), "text": text}
    return caption_read.fields(got, ("firm.example",), True)


def test_caption_fields_are_the_court_papers_and_verified_against_its_text():
    got = _fields()
    assert got["case_number"] == {"value": "CV-0001", "verified": True, "quote": "Case No. CV-0001"}
    assert got["court_name"]["value"] == "SUPERIOR COURT OF THE STATE OF CALIFORNIA" and got["county"]["verified"]
    assert [p["value"] for p in got["plaintiffs"]] == ["GAMMA EXAMPLE"] and got["defendants"][0]["verified"]
    assert got["attorney_email"]["value"] == "alpha@firm.example"
    misread = _fields(case_number="CV-0007")  # a value the page does not print is never verified
    assert misread["case_number"]["verified"] is False


def test_a_null_field_is_not_read_and_another_firms_email_is_not_ours():
    got = _fields(case_number=None, attorney={**CAPTION["attorney"], "email": "beta@other.example"})
    assert "case_number" not in got and "attorney_email" not in got


def test_discrepancies_quote_the_document_and_low_confidence_is_not_reported():
    record = {
        "case_number": "CV-0010",
        "court": "Superior Court",
        "county": "Exampletown",
        "parties": [
            {"side": "client", "name": "Gamma Exampel"},
            {"side": "other", "name": "Epsilon Unrelated Holdings"},
        ],
        "attorney_email": "",  # read, and empty
    }
    diffs, compared = caption.compare(_fields(), record, "Complaint 2-1-26.pdf")
    out = {d["field"]: d for d in diffs}
    assert set(out) == {"case_number", "plaintiff", "attorney_email"}
    assert out["case_number"]["quote"] == "Case No. CV-0001" and out["case_number"]["source"] == "Complaint 2-1-26.pdf"
    assert "no email" in out["attorney_email"]["why"]
    assert all("fix" not in d for d in diffs)  # no contact to write to, and CV-0010 is another number
    assert set(compared) == {"case_number", "court", "county", "attorney_email", "plaintiff", "defendant"}


def test_a_case_number_far_from_the_record_is_another_matter_not_a_typo():
    diffs, _ = caption.compare(_fields(), {"case_number": "ZZ-998877-QQ"}, "c")
    assert diffs == []


def test_a_field_the_record_does_not_carry_is_never_compared_or_reported():
    diffs, compared = caption.compare(
        _fields(), {"case_number": None, "court": None, "county": None, "attorney_email": None}, "c"
    )
    assert diffs == [] and compared == []


def test_a_matching_record_reports_nothing():
    record = {
        "case_number": "cv-0001",
        "court": "Superior Court of the State of California",
        "county": "County of Exampletown",
        "plaintiffs": ["Gamma Example"],
        "defendants": ["Delta Example."],
        "attorney_email": "alpha@firm.example",
    }
    diffs, compared = caption.compare(_fields(), record, "x")
    assert diffs == [] and {"court", "county", "plaintiff", "defendant"} <= set(compared)


def test_the_source_is_the_latest_complaint_then_an_answer_then_a_notice(tmp_path):
    rows = []
    for i, name in enumerate(
        ("Notice of Hearing 3-1-26", "Answer to Complaint 4-1-26", "Complaint 2-1-26", "First Amended Complaint 5-1-26")
    ):
        src, txt = tmp_path / f"{i}.pdf", tmp_path / f"{i}.txt"
        src.write_bytes(b"%PDF")
        txt.write_text(COMPLAINT, encoding="utf-8")
        rows.append({"id": str(i), "name": name, "text_path": str(txt), "source_path": str(src)})

    def pick(subset: list[dict]) -> str:
        (tmp_path / "extracted.jsonl").write_text("\n".join(json.dumps(r) for r in subset), encoding="utf-8")
        got = caption.source_document(tmp_path)
        return f"{got['name']} ({got['kind']})" if got else "none"

    assert pick(rows) == "First Amended Complaint 5-1-26 (pleading)"
    assert pick(rows[:2]) == "Answer to Complaint 4-1-26 (answer)"
    assert pick(rows[:1]) == "Notice of Hearing 3-1-26 (notice)"
    docx = {**rows[3], "source_path": str(tmp_path / "x.docx")}
    assert pick([docx]) == "none"  # page 1 of a .docx cannot be rendered


def test_an_unreadable_record_raises_never_reads_as_agreement():
    class NoClient:
        pass

    with pytest.raises(caption.RecordUnreadable):
        caption.read_record(NoClient(), "m", {})

    class Broken:
        def get(self, path):
            raise TimeoutError("timed out")

    class Seat:
        client = Broken()

    with pytest.raises(caption.RecordUnreadable):
        caption.read_record(Seat(), "m", {})


# ---- section 2030.050: cumulative ----------------------------------------------------------


def _set(n: int, responding: str = "DELTA EXAMPLE") -> str:
    items = "\n\n".join(f"SPECIAL INTERROGATORY NO. {i}\n\nState a fact." for i in range(1, n + 1))
    return (
        "| | |\n| --- | --- |\n| PROPOUNDING PARTY: | GAMMA EXAMPLE |\n"
        f"| RESPONDING PARTY: | {responding} |\n\n# DEFINITIONS\n\n{items}\n\n**PROOF OF SERVICE**\n\nServed.\n"
    )


def _digest(*lines: str) -> str:
    return "## MEDICAL | x\nnothing\n\n## DISCOVERY-SETS\n" + "\n".join(lines) + "\n\n## FILES-SEEN\n- x\n"


PRIOR20 = "Special Interrogatories, Set One | One | Gamma Example -> Delta Example | special interrogatories | 20 | 03/01/2026 | FILE: SROG set one.pdf, p. 1"
PRIOR10 = PRIOR20.replace("| 20 |", "| 10 |")
UNREADABLE = PRIOR20.replace("| 20 |", "| not readable |")
#: The served copy: the set's own title and its proof of service.
SERVED = {
    "SROG set one.pdf": (
        "PLAINTIFF GAMMA EXAMPLE'S SPECIAL INTERROGATORIES, SET ONE\nPROPOUNDING PARTY: GAMMA EXAMPLE\n"
        "RESPONDING PARTY: DELTA EXAMPLE\nSET NO.: ONE\n...\nPROOF OF SERVICE\nServed by mail."
    )
}
#: The 2026-10-12 incident's shape: a matter memo ABOUT discovery, indexed as a set.
MEMO_ROW = (
    "Sprogs uploaded | not readable | Gamma Example -> Delta Example | special interrogatories | not readable | "
    "undated | FILE: Note re discovery.pdf, p. 1"
)
MEMO = {"Note re discovery.pdf": "DRAFTED FORM ROGS, RFAS AND SPROGS UPLOADED TO THE RESPONSE TOOL."}
UNSERVED = {
    "SROG set one.pdf": (
        "PLAINTIFF GAMMA EXAMPLE'S SPECIAL INTERROGATORIES, SET ONE\nPROPOUNDING PARTY: GAMMA EXAMPLE\n"
        "RESPONDING PARTY: DELTA EXAMPLE\nDraft, not served."
    )
}


@pytest.mark.parametrize(
    "n, lines, corpus, attach",
    [
        (20, [PRIOR20], SERVED, True),  # (a) 20 + 20 served before
        (36, [], {}, True),  # (b) 36, no prior
        (20, [PRIOR10], SERVED, False),  # (c) 20 + 10
        (20, [PRIOR20], {}, False),  # a row no served copy bears out never counts
        (20, [PRIOR20], UNSERVED, False),  # the set itself, but nothing shows it served
        (36, [UNREADABLE], SERVED, True),  # over on this set alone; paragraph 4 to the attorney
        (20, [UNREADABLE], SERVED, False),  # an unreadable count never turns into a declaration
        (35, [MEMO_ROW], MEMO, False),  # the incident: exactly 35 and a memo about discovery
        (20, [PRIOR20.replace("Delta Example", "Someone Else")], SERVED, False),  # prior to another party
        (35, [], {}, False),
    ],
)
def test_the_declaration_rule_counts_only_served_prior_sets(n, lines, corpus, attach):
    d = render.decl_decision(_set(n), _digest(*lines), corpus)
    assert d.attach is attach


def test_a_set_whose_parties_are_not_stated_never_gets_a_declaration_from_a_prior_set():
    unstated = _set(20, responding="`{{FILL: responding party | pleading}}`")
    d = render.decl_decision(unstated, _digest(PRIOR20), SERVED)
    assert d.attach is False and d.unreadable


def test_the_incident_memo_is_read_as_a_mention_and_said_so():
    doc, notes = render.attach(_set(35), "discovery_set", _Firm(), _digest(MEMO_ROW), MEMO)
    assert "DECLARATION" not in doc
    assert any("is a note about discovery, not a served set, so paragraph 4 does not count it" in n for n in notes)
    assert any("35 special interrogatories to this party" in n and "no declaration" in n for n in notes)


class _Firm:
    def attachment(self, key: str) -> str:
        from drafting_testkit import DECL, POS

        return {"decl_2030_050": DECL, "pos": POS}[key]


def test_the_declaration_is_attached_before_the_proof_of_service_with_its_counts_filled():
    doc, notes = render.attach(_set(20), "discovery_set", _Firm(), _digest(PRIOR20), SERVED)
    assert doc.index("DECLARATION FOR ADDITIONAL DISCOVERY") < doc.index("PROOF OF SERVICE")
    assert "authoring comment" not in doc
    assert "a total of 20 interrogatories" in doc and "contains 20 specially" in doc
    assert any("40 special interrogatories to this party" in n for n in notes)


def test_an_unreadable_prior_count_leaves_paragraph_4_to_the_attorney():
    doc, notes = render.attach(_set(36), "discovery_set", _Firm(), _digest(UNREADABLE), SERVED)
    assert (
        "{{ATTORNEY: the file shows a prior set served, but its count is not readable" in doc
        and "{{FILL: number of interrogatories" not in doc
    )
    assert any("paragraph 4 is left to the attorney" in n for n in notes)


def test_a_model_written_declaration_and_proof_of_service_are_replaced_by_the_firms():
    model = _set(5).replace(
        "**PROOF OF SERVICE**", "**DECLARATION FOR ADDITIONAL DISCOVERY**\n\nI declare.\n\n**PROOF OF SERVICE**"
    )
    doc, notes = render.attach(model, "discovery_set", _Firm(), _digest())
    assert "DECLARATION" not in doc and "I declare." not in doc and "Served." not in doc
    assert doc.count("PROOF OF SERVICE") == 1 and "# PROOF OF SERVICE" in doc
    assert notes[0].startswith("the firm's own declaration and proof of service forms")


@pytest.mark.parametrize("cls", ["discovery_set", "discovery_response"])
def test_the_job_appends_the_proof_of_service_last_with_at_service_slots_verbatim(cls):
    body = "| | |\n| --- | --- |\n| RESPONDING PARTY: | DELTA EXAMPLE |\n\nSignature block.\n"
    doc, notes = render.attach(body, cls, _Firm(), _digest())
    assert doc.rstrip().endswith("I served the foregoing document.")
    assert doc.index("Signature block.") < doc.index("# PROOF OF SERVICE")
    assert "`{{FILL: date of service | at service}}`" in doc and "authoring comment" not in doc
    assert render.attach(body, "memo", _Firm(), "") == (body, [])


def test_order_is_document_then_declaration_then_proof_of_service():
    doc, _ = render.attach(_set(36).split("**PROOF OF SERVICE**")[0], "discovery_set", _Firm(), _digest())
    assert doc.index("SPECIAL INTERROGATORY NO. 36") < doc.index("# DECLARATION") < doc.index("# PROOF OF SERVICE")


def test_the_drafters_refusal_and_the_notes_split():
    assert render.needs_attorney("=== NEEDS THE ATTORNEY ===\nThe request does not name the deponent.") == (
        "The request does not name the deponent."
    )
    assert render.needs_attorney("# A draft") is None
    doc, notes = render.split_notes("# Draft\n\nBody.\n\n=== ATTORNEY NOTES ===\n\n## NOT IN RECORD\n")
    assert "ATTORNEY NOTES" not in doc and notes.startswith("## NOT IN RECORD")


def test_reserved_judgment_removes_settlement_figures_and_restores_the_marker():
    md = "# X. SUMMARY OF CASE VALUE\n\nOur settlement target figure is $250,000 and the bracket $200,000.\n\n# XI. CONCLUSION\n\nEnd."
    out, notes = render.reserve_judgment(md, "mediation_brief")
    assert "$250,000" not in out and "$200,000" not in out
    assert out.count("{{ATTORNEY") >= 2
    assert render.reserve_judgment(md, "memo") == (md, [])


def test_a_digest_without_discovery_sets_reads_no_prior():
    assert render.prior_sets("## MEDICAL\nx\n") == []
    assert len(render.prior_sets(_digest(PRIOR20, PRIOR20))) == 1  # deduplicated across chunks


def test_a_court_name_typo_is_reported_but_its_wording_variants_are_not():
    base = {"case_number": None, "attorney_email": "alpha@firm.example"}
    same, _ = caption.compare(_fields(), {**base, "court": "Superior Court of California"}, "c")
    assert same == []
    typo, _ = caption.compare(_fields(), {**base, "court": "Superor Court"}, "c")
    assert [d["field"] for d in typo] == ["court"]
