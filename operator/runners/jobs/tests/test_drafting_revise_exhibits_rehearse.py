"""The $0 rehearsal of a revision that builds its exhibits (rule keeper R2):
the keyed answer client, the offline stand-ins and the score.

Every name, number and word here is invented and made in the test.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs.drafting import exhibit_reads as R
from jobs.drafting.replay import keyed, recorded
from jobs.drafting.revise import exhibits_rehearse as xr, set_rehearse

GRID = "rulebook-grid"


# ---- the keyed answer client -----------------------------------------------------------------
def _call(client: recorded.RecordedClient, tmp: Path, stage: str, user: str) -> str:
    client.stage = stage
    door = recorded.doorway(tmp, client)
    msgs = [{"role": "user", "content": user}]
    return door.call(stage, model="recorded", system="SYS", messages=msgs, max_tokens=100).text


def _answers(tmp: Path, *rows: dict[str, Any]) -> list[dict[str, Any]]:
    p = tmp / "answers.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return keyed.load(p)


def test_a_keyed_answer_answers_its_stage_and_is_counted(tmp_path):
    ans = _answers(tmp_path, {"id": "ask-1 grid", "stage": GRID, "contains": ["Response 4"], "text": '{"items": []}'})
    client = keyed.KeyedClient({}, answers=ans)
    assert _call(client, tmp_path, GRID, "the clauses ... Response 4 ... the index") == '{"items": []}'
    assert [k["id"] for k in client.keyed] == ["ask-1 grid"]
    assert keyed.unproven(client.keyed) == [GRID] and keyed.label(GRID) == "grid"
    assert client.needed == []


def test_a_recording_answers_before_a_keyed_answer_and_is_not_counted(tmp_path):
    user = "Response 4"
    sha = recorded.request_sha({"system": "SYS", "messages": [{"role": "user", "content": user}]})
    ans = _answers(tmp_path, {"stage": GRID, "contains": ["Response 4"], "text": "keyed"})
    client = keyed.KeyedClient({sha: {"sha": sha, "text": "recorded"}}, answers=ans)
    assert _call(client, tmp_path, GRID, user) == "recorded"
    assert client.keyed == []


def test_any_other_call_still_needs_its_recording(tmp_path):
    ans = _answers(tmp_path, {"stage": GRID, "contains": ["Response 4"], "text": "keyed"})
    client = keyed.KeyedClient({}, answers=ans)
    with pytest.raises(recorded.NeedsModelCall):
        _call(client, tmp_path, "instructions", "Response 4")  # another stage: the key is never borrowed
    with pytest.raises(recorded.NeedsModelCall):
        _call(client, tmp_path, GRID, "Response 9")  # its stage, words it does not hold
    assert [n["stage"] for n in client.needed] == ["instructions", GRID] and client.keyed == []


def test_two_keyed_answers_fitting_one_call_stop_the_rehearsal(tmp_path):
    ans = _answers(tmp_path, {"id": "one", "stage": GRID, "contains": ["Response"], "text": "a"},
                   {"id": "two", "stage": GRID, "contains": ["Response 4"], "text": "b"})  # fmt: skip
    client = keyed.KeyedClient({}, answers=ans)
    with pytest.raises(keyed.KeyedAmbiguous) as exc:
        _call(client, tmp_path, GRID, "Response 4")
    assert exc.value.ids == ["one", "two"] and client.needed[0]["ambiguous"] and client.keyed == []


def test_an_answers_file_that_does_not_read_is_refused_whole(tmp_path):
    p = tmp_path / "answers.json"
    p.write_text(json.dumps({"answers": [{"stage": GRID, "text": "x"}]}), encoding="utf-8")
    with pytest.raises(keyed.KeyedFileError, match="contains"):
        keyed.load(p)


# ---- the offline stand-ins -----------------------------------------------------------------
def test_offline_reads_only_what_is_stored_counts_the_rest_and_restores(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / R.READS).write_text(json.dumps({"id": "7", "page": 1, "text": "invented page text"}) + "\n")
    matter = tmp_path / "matter"
    (matter / "raw").mkdir(parents=True)
    (matter / "scope.json").write_text(json.dumps({"files": [{"id": "7", "category": "billing"}]}))
    (matter / "exhibits-built.json").write_text("{}")  # made by the job: never copied
    from jobs.drafting import response_scope

    real_read, real_looks, real_scope = R.Readers.read, R.Readers.looks, response_scope.scope
    before = os.environ.get(xr.PROOF_ENV)
    with xr.offline(matter, None) as off:
        rd = R.Readers(data, None, {}, read_model="m", look_model="m", log=lambda _m: None)
        got = rd.read([("7", 1), ("7", 2)])
        assert got == {("7", 1): "invented page text"} and off.unread == {("7", 2)}
        with pytest.raises(R.ReadFailed) as exc:
            rd.looks([("7", 1)], "Client Invented", None)
        assert exc.value.code == "look_failed"
        assert off.unlooked == {("7", 1)} and os.environ[xr.PROOF_ENV] == "1"
        from jobs.drafting.revise import write_asks

        write_asks.read_file(None, tmp_path / "pulled")
        (tmp_path / "pulled" / "scope.json").write_text("{}")  # scoped again from a pruned extract: replaced
        assert response_scope.scope(tmp_path / "pulled", {}, []) == {"files": [{"id": "7", "category": "billing"}]}
        assert off.pulled == 1
    pulled = tmp_path / "pulled"
    assert (pulled / "scope.json").is_file() and (pulled / "raw").is_symlink()
    assert not (pulled / "exhibits-built.json").exists()
    assert R.Readers.read is real_read and R.Readers.looks is real_looks and response_scope.scope is real_scope
    assert json.loads((pulled / "scope.json").read_text())["files"][0]["category"] == "billing"
    assert os.environ.get(xr.PROOF_ENV) == before


def test_the_folder_seat_lists_and_files_nothing():
    seat = xr.FolderSeat([{"id": "f1", "name": "Index.docx"}])
    assert seat.list_files("m") == [{"id": "f1", "name": "Index.docx"}]
    with pytest.raises(RuntimeError, match="nothing is filed"):
        seat.add_file("m", "folder", "x.pdf", b"")


def test_the_seat_serves_only_a_listed_file_the_ask_saved(tmp_path):
    """A hand-filed index the folder guard reads comes from the ask's own copy; a
    listed file with no saved copy is never minted. FALSIFIER: mint every row and
    the guard's fetch fails on a file the rehearsal cannot have."""
    from jobs.matter import pull as matter_pull

    (tmp_path / "hand.docx").write_bytes(b"invented index bytes")
    seat = xr.FolderSeat([{"id": "f1", "name": "Index", "local_path": "hand.docx"}, {"id": "f2", "name": "Other"}],
                         tmp_path)  # fmt: skip
    assert seat.list_files("m") == [{"id": "f1", "name": "Index"}, {"id": "f2", "name": "Other"}]
    assert matter_pull.mint_one(seat, "m", "f2") == {}
    row = matter_pull.mint_one(seat, "m", "f1")
    dest = tmp_path / "got.docx"
    assert seat.fetch(row["url"], dest, None) == len(b"invented index bytes")
    assert dest.read_bytes() == b"invented index bytes"


def test_the_firm_view_keeps_every_real_attribute_and_swaps_the_book(tmp_path):
    real = SimpleNamespace(data={"format": {}}, read=lambda p: f"real {p}", model=lambda r: r, firm_base="fb",
                           styles_base="sb")  # fmt: skip
    book = tmp_path / "book.json"
    f = xr.firm_view(real, book, "[]")
    assert f.firm_base == "fb" and f.styles_base == "sb" and f.read(str(book)) == "[]" and f.read("x") == "real x"
    assert f.data["phrase_book"]["path"] == str(book) and "phrase_book" not in real.data


def test_offline_lays_the_index_as_plain_paragraphs_and_says_so(tmp_path):
    """The firm's library is on the seat: the index is written, never laid out, and
    the score says the layout is unproven. FALSIFIER: leave pick_base live and it
    reaches for the seat's library the rehearsal does not have."""
    from jobs.drafting import library_pick
    from jobs.drafting.revise import exhibits_run

    real_pick, real_lay = library_pick.pick_base, exhibits_run._lay_index
    with xr.offline(tmp_path, None) as off:
        assert library_pick.pick_base(object()) is None
        out = exhibits_run._lay_index(object(), "INDEX OF EXHIBITS\n\nEXHIBIT A: RECORDS", tmp_path / "o" / "i.docx")
        assert "EXHIBIT A: RECORDS" in xr.docx_to_md(out)
    assert (off.unpicked, off.unlaid) == (1, 1)
    assert library_pick.pick_base is real_pick and exhibits_run._lay_index is real_lay
    got = xr.score([], None, [], {}, lambda n, x: (set(), "table"), off=off)
    assert got["index_laid_out"] is False


# ---- what a document left ------------------------------------------------------------------
MD = (
    "RESPONSES TO REQUESTS FOR PRODUCTION\n\n"
    "REQUEST FOR PRODUCTION NO. 1:\n\nAll invented bills.\n\n"
    "RESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\nResponding Party will produce Exhibit B.\n\n"
    "REQUEST FOR PRODUCTION NO. 2:\n\nAll invented wage records.\n\n"
    "RESPONSE TO REQUEST FOR PRODUCTION NO. 2:\n\nResponding Party will produce.\n\n"
    "DATED: January 1, 2030\n"
)


class _Run:
    def __init__(self, tmp: Path) -> None:
        self.tmp, self.dirs, self.data = tmp, [tmp / "units-in" / "prod"], tmp / "data"
        self.files: dict[str, Any] = {
            "base.json": {"set_type": "requests_for_production", "in_scope": True},
            "stage.json": {"applied": [{"source": "r1", "item": "1", "key": "produce"}],
                           "left": [{"source": "r1", "item": "2", "reason": "exhibit_unresolved"}]},
        }  # fmt: skip
        self._udir(0).joinpath("base.md").write_text(MD, encoding="utf-8")

    def _udir(self, k: int) -> Path:
        d = self.tmp / "units" / f"{k:02d}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _ujson(self, _k: int, name: str) -> Any:
        return self.files.get(name)


def test_a_documents_phrases_unresolved_rows_and_cited_letters(tmp_path):
    book = SimpleNamespace(entries={"produce": SimpleNamespace(text="Responding Party will produce them as Exhibit {exhibit}."),
                                    "object": SimpleNamespace(text="Objection, overbroad.")})  # fmt: skip
    u = xr.unit_facts(_Run(tmp_path), 0, xr.slot_keys(book))
    assert xr.slot_keys(book) == {"produce"}
    assert u["phrases"] == 2 and u["with_letter"] == 1 and u["unresolved"] == ["2"]
    assert u["cited"] == {"1": ["B"]}


def test_a_response_the_job_refused_for_a_letter_with_no_pdf_counts_unresolved_once(tmp_path):
    """``exhibits_run.refuse`` drops a change that names a letter with no PDF; its
    rule still shows applied. FALSIFIER: count it applied too and the phrase is
    counted twice, so the score reads a phrase with no letter."""
    from jobs.drafting.revise import exhibits_run

    book = SimpleNamespace(
        entries={"produce": SimpleNamespace(text="Responding Party will produce them as Exhibit {exhibit}.")}
    )
    run = _Run(tmp_path)
    run.files["stage.json"]["applied"].append({"source": "r1", "item": "3", "key": "produce"})
    d = run.data / exhibits_run.DIR
    d.mkdir(parents=True)
    (d / exhibits_run.REFUSED).write_text(
        json.dumps({"00": [["3", "exhibit_unresolved", "r1"]], "01": [["9", "x", "y"]]})
    )
    u = xr.unit_facts(run, 0, xr.slot_keys(book))
    assert u["unresolved"] == ["2", "3"] and u["phrases"] == 3 and u["with_letter"] == 1


def test_the_index_letters_read_from_the_index_the_run_made(tmp_path):
    d = tmp_path / "data" / "revise-exhibits"
    d.mkdir(parents=True)
    assert xr.index_letters(tmp_path / "data") is None
    (d / "exhibit-index.md").write_text("INDEX OF EXHIBITS\n\nEXHIBIT B: BILLS\n\n1. a.pdf (Request No. 1)\n\n"
                                        "EXHIBIT A: RECORDS\n\n1. b.pdf (Request No. 3)\n")  # fmt: skip
    assert xr.index_letters(tmp_path / "data") == ["A", "B"]


# ---- the score -----------------------------------------------------------------------------
def _pdf(tmp: Path, letter: str) -> str:
    p = tmp / f"Exhibit {letter}.pdf"
    p.write_bytes(b"%PDF invented")
    return str(p)


def _case(tmp: Path) -> dict[str, Any]:
    out = tmp / "prod.docx"
    out.write_bytes(b"invented docx bytes")
    units = [{"document": "prod", "out": str(out), "phrases": 2, "with_letter": 2, "unresolved": [],
              "cited": {"1": ["A"], "2": ["A", "B"]}}]  # fmt: skip
    recs = [{"hold": None, "built": [{"letter": "A", "path": _pdf(tmp, "A"), "documents": [{"id": "10"}]},
                                     {"letter": "B", "path": _pdf(tmp, "B"), "documents": [{"id": "20"}, {"id": "21"}]}]}]  # fmt: skip
    cats = {"10": "medical_records", "20": "billing", "21": "other"}
    table = {"A": {"medical_records"}, "B": {"billing"}}
    return {"units": units, "index": ["A", "B"], "recs": recs, "categories": cats,
            "want": lambda _n, x: (table.get(x, set()), "table")}  # fmt: skip


def test_a_clean_ask_scores_ok(tmp_path):
    c = _case(tmp_path)
    base = tmp_path / "baseline"
    base.mkdir()
    (base / "prod.docx").write_bytes(b"invented docx bytes")
    rep = xr.score(**c, baseline=base, expect="built", off=xr.Offline(unread={("9", 1)}))
    assert rep["ok"], rep["mismatches"]
    assert rep["phrases"] == {"total": 2, "with_letter": 2} and rep["unresolved"] == []
    assert rep["cited"] == ["A", "B"] and rep["pdfs"] == ["A", "B"] and rep["baseline"] == {"prod": True}
    assert rep["pages_needing_read"] == 1 and all(x["ok"] for x in rep["categories"])
    assert set_rehearse.print_exhibits(rep) is True


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda c: c.update(index=["A"]), "the index lists ['A'], the responses cite ['A', 'B']"),
        (lambda c: c.update(index=None), "the index lists nothing"),
        (lambda c: c["recs"][0]["built"].pop(), "cited with no built PDF: B"),
        (lambda c: c["units"][0].update(with_letter=1), "1 production phrase(s) with no letter"),
        (lambda c: c["units"][0].update(with_letter=1, unresolved=["4"]), "1 exhibit_unresolved row(s)"),
        (lambda c: c["categories"].update({"10": "billing"}), "request 1: Exhibit A holds no medical_records"),
        (
            lambda c: c.update(
                want=lambda n, x: (
                    ({"employment_wage"}, "request") if n == "2" else ({"medical_records", "billing"}, "table")
                )
            ),
            "request 2: Exhibit A holds no employment_wage",
        ),  # fmt: skip
    ],
)
def test_each_mismatch_fails_the_ask(tmp_path, change, says, capsys):
    """FALSIFIER: every pass condition, broken alone, refuses the rehearsal."""
    c = _case(tmp_path)
    change(c)
    rep = xr.score(**c)
    assert not rep["ok"] and any(says in m for m in rep["mismatches"]), rep["mismatches"]
    assert set_rehearse.print_exhibits(rep) is False
    assert "MISMATCH" in capsys.readouterr().out


def test_an_output_that_differs_from_its_baseline_fails(tmp_path):
    c = _case(tmp_path)
    base = tmp_path / "baseline"
    base.mkdir()
    (base / "prod.docx").write_bytes(b"other bytes")
    rep = xr.score(**c, baseline=base)
    assert rep["baseline"] == {"prod": False} and "prod: not byte-identical to its baseline" in rep["mismatches"]


def test_exhibits_that_end_otherwise_than_expected_fail(tmp_path):
    """Example 3: a hand-filed folder must end held; built is a mismatch."""
    rep = xr.score(**_case(tmp_path), expect="held")
    assert rep["outcome"] == "built" and "the exhibits ended built, expected held" in rep["mismatches"]
    held = xr.score([], [], [{"hold": "exhibit_hold: exhibits already filed by hand", "built": []}], {},
                    lambda _n, _x: (set(), "table"), expect="held")  # fmt: skip
    assert held["ok"] and held["hold"].startswith("exhibit_hold")


# ---- the run the exhibit stage reads -----------------------------------------------------------
def test_attach_gives_the_run_the_firm_a_zero_dollar_session_and_a_seat_that_files_nothing(tmp_path, pricing_path):
    from drafting_testkit import make_inputs

    from jobs.drafting import firm as firm_mod
    from jobs.drafting.revise import book_rehearse

    firm = firm_mod.load(str(make_inputs(tmp_path / "inputs")))
    matter = tmp_path / "matter"
    matter.mkdir()
    (matter / "facts.json").write_text(json.dumps({"client_name": "Avery Invented", "matter_id": "M-1"}))
    (matter / "folder.json").write_text(json.dumps({"folder_id": "F-9", "files": [{"id": "x", "name": "a.docx"}]}))
    book = tmp_path / "book.json"
    book.write_text("{}", encoding="utf-8")
    (tmp_path / "units").mkdir()
    run = book_rehearse.RehearsalRun(tmp_path / "units", tmp_path / "w", "invented request", book, None, None)
    client = keyed.KeyedClient({})
    xr.attach(run, firm, matter, client, pricing_path, book)
    assert run.doorway.client is client and run.budget.refresh() == 0
    assert run.limits.cap_usd == float(firm.data["budget"]["per_job_cap_usd"])
    assert run.job.matter_id == "M-1" and run.job.request_text == "invented request" and run.job.cap_cents is None
    assert run.revise["folder_id"] == "F-9" and run.seat.list_files("M-1") == [{"id": "x", "name": "a.docx"}]
    assert json.loads((run.data / "facts.json").read_text())["client_name"] == "Avery Invented"
    assert run.firm.read(str(book)) == "{}" and run.firm.data["phrase_book"]["path"] == str(book)
    assert run.firm.model("transcription") == firm.model("transcription")  # the page store's read method


# ---- end to end: the command the workspace runs ---------------------------------------------
BOOK_X = [{"key": "found", "kind": "disposition", "text": "Responsive documents can be found at Exhibit {exhibit}.",
           "names": ["found"], "sets": [], "source": "invented"}]  # fmt: skip


def _ask(root: Path, cites: dict[str, str]) -> Path:
    """An ask as the workspace saves it, every value invented: the filed production
    response and its hand key, the rules, the book, the delivering job's matter
    files and folder listing, and a keyed answer for the email read."""
    import hashlib

    import exhibits_build_kit as K
    from test_drafting_revise_book import NO_DOCS_RULE
    from test_drafting_revise_exhibits import MATTER_FILES
    from test_drafting_revise_set import response_doc

    unit = root / "units" / "rfp"
    unit.mkdir(parents=True)
    (unit / "base.docx").write_bytes(response_doc("rfp"))
    key = {n: f"Responding party answers item {n}. {w}" for n, w in cites.items()}
    (unit / "key.docx").write_bytes(response_doc("rfp", key))
    (unit / "set_type").write_text("requests_for_production")
    (root / "request.txt").write_text("Please revise the production responses with all firm rules.")
    (root / "rules.json").write_text(json.dumps({"rules": [NO_DOCS_RULE]}))
    (root / "phrase-book.json").write_text(json.dumps(BOOK_X))
    (root / "answers.jsonl").write_text(json.dumps({"id": "email read", "stage": "revise-request",
                                                    "contains": ["THE ATTORNEY'S EMAIL"], "text": '{"items": []}'}))  # fmt: skip
    m = root / "matter"
    (m / "raw").mkdir(parents=True)
    corpus, listed = [], []
    for f in MATTER_FILES:
        blob = K.pdf(f.pages)
        p = m / "raw" / f"{f.id}.pdf"
        p.write_bytes(blob)
        corpus.append({"id": f.id, "name": f.name, "folder": f.folder, "ext": ".pdf", "ok": True, "kind": "file",
                       "path": str(p), "sha256": hashlib.sha256(blob).hexdigest(), "pages": len(f.pages)})  # fmt: skip
        listed.append({"id": f.id, "name": f.name, "folder": f.folder, "category": f.category, "pages": len(f.pages),
                       "read": False})  # fmt: skip
    (m / "corpus.json").write_text(json.dumps(corpus))
    (m / "extracted.jsonl").write_text("")
    (m / "scope.json").write_text(json.dumps({"needed": [], "files": listed}))
    (m / "facts.json").write_text(json.dumps({**K.FACTS, "matter_id": "M-INVENTED"}))
    (m / "folder.json").write_text(json.dumps({"folder_id": "F-INVENTED", "files": [
        {"id": "file-rfp", "name": "Plaintiff's Responses", "ext": ".docx", "size": 1, "folderId": "F-INVENTED",
         "deleted": False}]}))  # fmt: skip
    return root


@pytest.mark.parametrize("case", ["clean", "no-document"])
def test_the_workspace_command_builds_the_exhibits_offline_and_scores_them(tmp_path, monkeypatch, capsys, case):
    """The whole command over a saved ask at $0: the job's own exhibit build, the
    letters, the index from the cited letters, nothing filed. FALSIFIER: a grid
    that cites Exhibit E (wage loss: the matter has no such document) is refused
    by the job, counted exhibit_unresolved, and never reaches the index."""
    from jobs_testkit import PRICING
    from test_drafting_revise_exhibits import CITES, TABLE, _inputs

    from jobs.drafting.revise import book_run, rehearse
    from jobs.drafting.rulebook.types import Applied, StageResult

    cites = dict(CITES)
    if case == "no-document":
        cites["1"] = "Responding party will produce the documents attached as Exhibit E."

    def grid(_job, doc):  # the grid stood in: it writes the letters; KEYED answers are tested above
        md, applied = doc.md, []
        for n, words in cites.items():
            md = md.replace(f"answers item {n}. No documents exist.", f"answers item {n}. {words}", 1)
            applied.append(Applied("rule:wr-plain", n, "found"))
        return StageResult(md=md, applied=tuple(applied))

    monkeypatch.setattr(book_run.rule_stage, "run", grid)
    ask = _ask(tmp_path / "ask", cites)
    (tmp_path / "pricing.json").write_text(json.dumps(PRICING))
    inputs = _inputs(tmp_path / "inputs", TABLE)
    code = rehearse.main(["--units", str(ask / "units"), "--request", str(ask / "request.txt"),
                          "--rules", str(ask / "rules.json"), "--book", str(ask / "phrase-book.json"),
                          "--inputs", str(inputs), "--exhibits", str(ask / "matter"),
                          "--answers", str(ask / "answers.jsonl"), "--pricing", str(tmp_path / "pricing.json"),
                          "--expect", "built", "--out", str(tmp_path / "out")])  # fmt: skip
    out = capsys.readouterr().out
    x = json.loads((tmp_path / "out" / "rehearsal.json").read_text())["exhibits"]
    assert x["outcome"] == "built" and x["pdfs"] == ["A", "B"], (out, x)
    assert "KEYED: stage revise-request answered by email read" in out, out
    assert "index layout unproven" in out and x["pages_needing_read"] == 0
    assert x["index"] == x["cited"] and "E" not in x["cited"]
    if case == "clean":
        assert x["phrases"] == {"total": 2, "with_letter": 2} and x["index"] == ["A", "B"], x
        assert all(c["ok"] for c in x["categories"]) and x["mismatches"] == [] and x["unresolved"] == []
        assert code == 0 and "REHEARSAL OK" in out, out
    else:
        assert x["unresolved"] == [{"document": "rfp", "item": "1"}], x
        assert x["phrases"] == {"total": 2, "with_letter": 1}, x
        assert code == 1 and "MISMATCH: 1 exhibit_unresolved row(s)" in out and "REHEARSAL REFUSED" in out, out
