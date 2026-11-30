"""A propounded revision written by the paper writer (revise/propounded_paper.py),
behind ``logic_in_code.paper_revise``.

Driven through the real classes: ``PropoundedSetRun`` over the versioned seat
of ``test_drafting_revise_propounded_run``, the real paper reader and writer,
the real rehearsal. No model is called ($0). Every name, number and sentence
is invented. Each test names the line it defends.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import paper_testkit as kit
import pytest
from test_drafting_revise_propounded_run import NAMES, SROG, PropSeat, ScriptClient, _run, op, set_doc
from test_drafting_revise_propounded_run import world  # noqa: F401 - the seat fixture the job tests share

from jobs.drafting import set_items
from jobs.drafting.paper import blocks, ops as paper_ops, write as paper_write
from jobs.drafting.paper.model import Paper
from jobs.drafting.revise import (
    prior,
    propounded as pp,
    propounded_paper as ppr,
    propounded_rehearse as reh,
    propounded_set as ps,
    set_units as su,
)


class Fixed:
    """An oracle with fixed values: two follow-ups on No. 2 and one on No. 3, a definition, additions."""

    def __init__(self, pairs: list[tuple[int, str]] | None = None) -> None:
        self.pairs = pairs if pairs is not None else [(2, "Follow-up A on two."), (3, "Follow-up on three."),
                                                       (2, "Follow-up B on two.")]  # fmt: skip

    def definition(self, term: str, quote: str) -> str:
        return f'"{term}" means the invented example vehicle.'

    def additions(self, unit: str, md: str, variant: str, n: int, quote: str) -> list[str]:
        return [f"Describe invented added topic {k}." for k in range(n)]

    def follow_ups(self, unit: str, md: str, variant: str, n: int | None, quote: str) -> list[tuple[int, str]]:
        return self.pairs

    def ranking(self, unit, md, variant, n, protected, families) -> list[int]:
        return [it.number for it in reversed(set_items.read(md, variant))]


def _kit_set(tmp: Path, n: int = 4, **kw: Any) -> tuple[Path, str, pp.Unit]:
    f = kit.set_docx(tmp / "filed.docx", kit.SetSpec(n=n, declaration=False, **kw))
    md = prior.docx_to_md(f)
    return f, md, pp.read_unit(NAMES[SROG], SROG, md)


def _labels(path: Path) -> list[str]:
    return [b.text for b in blocks.read_docx(path)]


# ---- the follow-up ops ------------------------------------------------------------------------------
def test_follow_up_ops_run_from_the_last_parent_and_reverse_one_parents_words(tmp_path: Path) -> None:
    """FALSIFIER: emit the pairs in the model's order, and the second follow-up
    on No. 2 lands before the first, or No. 3's lands after a request that moved."""
    f, md, unit = _kit_set(tmp_path)
    res = ps.ask_unit(md, unit, [pp.Op("add", "add follow-up questions")], Fixed())
    assert res.ops == [
        {"op": "follow_up", "n": 3, "text": "Follow-up on three."},
        {"op": "follow_up", "n": 2, "text": "Follow-up B on two."},
        {"op": "follow_up", "n": 2, "text": "Follow-up A on two."},
    ]
    paper = paper_ops.read_filed(blocks.read_docx(f))
    assert isinstance(paper, Paper)
    rev = paper_ops.run(paper, res.ops)
    text = [b.text for b in rev.paper.blocks]
    at = text.index("State each fact about invented topic 2.")
    assert text[at + 1 : at + 7] == [
        "SPECIAL INTERROGATORY NO. 3:", "Follow-up A on two.", "SPECIAL INTERROGATORY NO. 4:", "Follow-up B on two.",
        "SPECIAL INTERROGATORY NO. 5:", "State each fact about invented topic 3.",
    ]  # fmt: skip
    assert "Follow-up on three." in text[at + 7 : at + 10]
    assert ps._follow_ops([(1, "a"), (4, "b"), (1, "c")]) == [
        {"op": "follow_up", "n": 4, "text": "b"},
        {"op": "follow_up", "n": 1, "text": "c"},
        {"op": "follow_up", "n": 1, "text": "a"},
    ]


def test_a_second_cut_is_numbered_as_the_paper_reads_after_the_first(tmp_path: Path) -> None:
    """FALSIFIER: hand the paper the markdown's numbers, which a cut never
    renumbers, and the second cut removes the wrong request."""
    _f, md, unit = _kit_set(tmp_path, n=6)
    res = ps.ask_unit(md, unit, [pp.Op("cut", "cut by 1", number_quote="by 1"),
                                 pp.Op("cut", "cut by 2", number_quote="by 2")], Fixed())  # fmt: skip
    assert [o for o in res.ops if o["op"] == "cut"] == [
        {"op": "cut", "numbers": [6]},
        {"op": "cut", "numbers": [4, 5]},
    ]


def test_the_revise_unit_text_is_unchanged_by_the_recorded_ops(tmp_path: Path) -> None:
    """FALSIFIER: let the ops change the markdown path, and today's filed text moves."""
    _f, md, unit = _kit_set(tmp_path)
    ops = [pp.Op("add", "add two more", number_quote="two more"), pp.Op("add", "add follow-up questions")]
    a = ps.revise_unit(md, unit, ops, Fixed())
    b = ps.ask_unit(md, unit, ops, Fixed())
    ps.close(b, unit)
    assert a.ops == b.ops and [ln for ln in a.lines if "follow-up" in ln] == [ln for ln in b.lines if "follow-up" in ln]


# ---- the code map ---------------------------------------------------------------------------------
@pytest.mark.parametrize("code", sorted(ppr.HELD_CODES))
def test_each_paper_refusal_holds_as_an_unsupported_set(code: str) -> None:
    """FALSIFIER: pass a paper code through, and the broker reads a code it has no reply for."""
    got = ppr.refusal("Set.docx", code, "invented why")
    assert isinstance(got, pp.Held) and got.code == "revise_set_unsupported" and code in got.why


def test_a_write_proof_that_fails_is_layout_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: save a file the proof refused, and the firm gets a set with an unnamed change."""
    f, _md, _u = _kit_set(tmp_path)
    monkeypatch.setattr(paper_write, "write", lambda *a, **k: paper_write.Written(b"x", ["a part changed"]))
    with pytest.raises(pp.Refused) as e:
        ppr.render(f, [{"op": "add", "items": ["Invented."]}], None, tmp_path / "out.docx")
    assert e.value.code == "revise_layout_lost" and not (tmp_path / "out.docx").exists()


# ---- the shadow -----------------------------------------------------------------------------------------
def test_the_shadow_never_raises(tmp_path: Path) -> None:
    """FALSIFIER: let a bad file raise, and the shadow fails the job it only watches."""
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a word file")
    rec = ppr.shadow(bad, [{"op": "cut", "numbers": [1]}], None)
    assert str(rec["refused"]).startswith("error:")
    f, _md, _u = _kit_set(tmp_path)
    rec = ppr.shadow(f, [{"op": "cut", "numbers": [99]}], None)
    assert rec["refused"] == "revise_scope_unclear"
    assert ppr.shadow(f, [{"op": "add", "items": ["Invented."]}], None)["problems"] == []


# ---- the job ------------------------------------------------------------------------------------------------
def _kit_seat(tmp: Path, n: int = 4) -> PropSeat:
    blob = kit.set_docx(tmp / "seed.docx", kit.SetSpec(n=n, declaration=False)).read_bytes()
    return PropSeat({"file-0001": (NAMES[SROG], blob, "folder-0001")})


def _add_client() -> ScriptClient:
    return ScriptClient(
        {"ops": [op("add", "add two more", "two more")], "other": []},
        items=["Describe the invented cause.", "Identify every invented witness."],
    )


def test_with_the_switch_absent_the_markdown_writer_files_as_before(world, monkeypatch) -> None:
    """FALSIFIER: route an absent switch to the paper writer, and a seat that
    never turned it on files a different file."""
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.OBSERVE)
    seat = PropSeat({"file-0001": (NAMES[SROG], set_doc(SROG), "folder-0001")})
    filed = seat.files["file-0001"][0]
    v, run = _run(world, seat, _add_client(), "Please add two more.")
    assert v.outcome == "delivered", (v.stage, v.reason)
    d = run.data / "units" / "00"
    assert not (d / ppr.OPS_FILE).exists() and (d / ppr.SHADOW_FILE).exists()
    # Today's path, made by hand: the markdown revision edited into the filed file.
    (world / "filed.docx").write_bytes(filed)
    md = prior.docx_to_md(world / "filed.docx")
    unit = pp.read_unit(NAMES[SROG], SROG, md)
    res = ps.revise_unit(md, unit, [pp.Op("add", "add two more", number_quote="two more")],
                         pp_oracle(["Describe the invented cause.", "Identify every invented witness."]))  # fmt: skip
    su.edit_file(world / "filed.docx", res.md, world / "today.docx")
    assert _parts(seat.files["file-0001"][-1]) == _parts((world / "today.docx").read_bytes())
    assert json.loads((run.data / "state.json").read_text())[ppr.SWITCH] == ppr.OBSERVE


def _parts(blob: bytes) -> dict[str, str]:
    """Each part of a Word file by its sha256 (a zip's own timestamps aside)."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}


def pp_oracle(items: list[str]) -> Fixed:
    o = Fixed()
    o.additions = lambda *a, **k: items  # type: ignore[method-assign]
    return o


def test_under_enforce_the_paper_writer_files_with_the_same_proof_keys(world, monkeypatch) -> None:
    """FALSIFIER: render the markdown under enforce, or drop the reply's lists,
    and the set is not the paper writer's or the reply has nothing to say."""
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.ENFORCE)
    seat = _kit_seat(world)
    filed = seat.files["file-0001"][0]
    v, run = _run(world, seat, _add_client(), "Please add two more.")
    assert v.outcome == "delivered", (v.stage, v.reason)
    d = run.data / "units" / "00"
    ops = json.loads((d / ppr.OPS_FILE).read_text())
    assert ops == [{"op": "add", "items": ["Describe the invented cause.", "Identify every invented witness."]}]
    assert not (d / "revised.md").exists()
    (world / "f.docx").write_bytes(filed)
    ppr.render(world / "f.docx", ops, None, world / "want.docx")
    assert _parts(seat.files["file-0001"][-1]) == _parts((world / "want.docx").read_bytes())
    assert {"changes", "set_lines", "sets_left"} <= set(v.proof)
    assert v.proof["changes"][0] == f"{NAMES[SROG]} (4 special interrogatories, now 6):"
    (line,) = v.proof["set_lines"]
    assert "Added 2 special interrogatories, Nos. 5, 6." in line and v.proof["sets_left"] == []


def test_the_frozen_mode_survives_a_resume(world, monkeypatch) -> None:
    """FALSIFIER: read the switch on every start, and a job switched mid-way
    files half with one writer and half with the other."""
    monkeypatch.setattr(ppr, "current_mode", lambda log: ppr.ENFORCE)
    seat = _kit_seat(world)
    v, run = _run(world, seat, _add_client(), "Please add two more.")
    assert v.outcome == "delivered"

    def boom(log: Any) -> str:
        raise AssertionError("a resumed job read the switch again")

    monkeypatch.setattr(ppr, "current_mode", boom)
    from jobs.drafting.revise.propounded_run import PropoundedSetRun

    again = PropoundedSetRun.__new__(PropoundedSetRun)
    again.data = run.data
    again.log = lambda m: None
    assert again._paper() is True


def test_a_set_another_file_cites_holds_under_enforce(tmp_path: Path) -> None:
    """FALSIFIER: renumber a set another file cites, and that file points at the wrong request."""
    f, md, unit = _kit_set(tmp_path)
    other = pp.Unit("Requests for Admission, Set One.docx", "requests_for_admission", unit.party, 1, True)
    omd = "REQUEST FOR ADMISSION NO. 1:\n\nAdmit Special Interrogatory No. 4 is true.\n"
    ops = [pp.Op("add", "add follow-up questions")]
    with pytest.raises(pp.Held) as e:
        ppr.revise_all([unit, other], [md, omd], [f, tmp_path / "none.docx"], ops, [[0]], Fixed([(1, "Invented.")]))
    assert e.value.code == "revise_scope_unclear"


# ---- the rehearsal ------------------------------------------------------------------------------------------
EMAIL = "Please add two more and add follow-up questions after No. 2."


def _answers(quote: str = "add two more") -> dict[str, Any]:
    return {
        "plan": {"ops": [op("add", quote, "two more"), op("add", "add follow-up questions after No. 2")], "other": []},
        "additions": [["Describe invented topic X.", "Describe invented topic Y."]],
        "follow_ups": [[[2, "Follow-up on invented topic 2."]]],
    }


def _units_dir(tmp: Path) -> Path:
    u = tmp / "units" / "srog"
    u.mkdir(parents=True)
    base = kit.set_docx(u / "base.docx", kit.SetSpec(n=4, declaration=False))
    paper = paper_ops.read_filed(blocks.read_docx(base))
    want = [{"op": "add", "items": ["Describe invented topic X.", "Describe invented topic Y."]},
            {"op": "follow_up", "n": 2, "text": "Follow-up on invented topic 2."}]  # fmt: skip
    rev = paper_ops.run(paper, want)  # type: ignore[arg-type]
    paper_write.write(paper, rev.edits, base).save(u / "key.docx")  # type: ignore[arg-type]
    (u / "set_type").write_text(SROG)
    return tmp / "units"


def test_rehearse_with_the_paper_writer_and_hand_answers_passes(tmp_path: Path) -> None:
    """FALSIFIER: compare anything but the job's own render to the key, or call a model, and it fails."""
    units = _units_dir(tmp_path)
    (tmp_path / "req.txt").write_text(EMAIL)
    (tmp_path / "answers.json").write_text(json.dumps(_answers()))
    argv = ["--units", str(units), "--request", str(tmp_path / "req.txt"), "--answers", str(tmp_path / "answers.json"),
            "--writer", "paper"]  # fmt: skip
    assert reh.main(argv) == 0


def test_hand_answers_a_cut_by_the_numbers_kept(tmp_path: Path) -> None:
    """FALSIFIER: rank the kept numbers first, and the cut removes the requests the firm kept."""
    from jobs.drafting.revise import propounded_answers, propounded_ask as pa

    _f, md, _u = _kit_set(tmp_path, n=5)
    ask = propounded_answers.AnswersAsk({"cuts": [{"keep": [1, 3, 5]}]})
    got = pa.ask_ranking(md, SROG, 2, set(), ask)
    assert [it.number for it in set_items.read(pp.cut(md, SROG, got, 2, set())[0], SROG)] == [1, 3, 5]


def test_paper_profiles_are_pinned_like_every_other_file() -> None:
    """FALSIFIER: leave the profile out of ``referenced_paths``, and an unreviewed profile is read."""
    from jobs.drafting import firm, paper_profiles

    data = {paper_profiles.KEY: {SROG: {"path": "profiles/srog.json"}}}
    assert ("paper_profiles.special_interrogatories", "profiles/srog.json") in paper_profiles.referenced_paths(data)
    assert paper_profiles.KEY in firm._OWN_SECTIONS
    assert paper_profiles.validate({"bogus_type": {"path": "x"}})
    assert paper_profiles.validate({SROG: {"path": "x"}}) == []


def test_rehearse_answers_whose_quote_is_not_the_email_fail(tmp_path: Path) -> None:
    """FALSIFIER: trust a hand answer's quote, and a rehearsal passes on an ask the email never made."""
    units = _units_dir(tmp_path)
    rep = reh.rehearse(units, EMAIL, tmp_path / "none.jsonl", answers=_answers("add twelve more"), writer="paper")
    assert rep["ok"] is False and rep["request"]["outcome"] == "held"
