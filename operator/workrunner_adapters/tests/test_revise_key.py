"""A hand-finished revision replayed through today's revision code at $0 (revise_key.py). Invented documents."""

from __future__ import annotations

import json
from pathlib import Path

from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_revise_located import BRIEF, FACTS_1, FACTS_2, FACTS_3, FAULT, INTRO, SPECIALS
from workrunner_adapters import revise_key

ASK = (
    "Please take out the Ex. 4 cites throughout. Rewrite the timeline as a narrative. "
    "Add the $12,500 wage loss figure to the damages section. Thanks!"
)


def _brief(intro: str, facts: tuple[str, ...], fault: str, specials: str, liability: str = "LIABILITY") -> bytes:
    p, r, h = rs.para, rs.run, rs._heading
    head = p(r("SUPERIOR COURT OF THE STATE OF CALIFORNIA", rs.BOLD)) + p(r("Case No.: 25CV0311"), p_pr="<w:pPr/>")
    head += p(r("PLAINTIFF'S MEDIATION BRIEF", rs.BOLD))
    body = h("INTRODUCTION") + p(r(intro)) + h("STATEMENT OF FACTS") + "".join(p(r(f)) for f in facts)
    body += h(liability) + p(r(fault)) + h("DAMAGES") + p(r(specials))
    body += h("CONCLUSION") + p(r("Plaintiff asks for a fair settlement."))
    return rs.docx(head + body + p(r("Respectfully submitted,")) + p(r("/s/ Ana Vale")))


def _pair(tmp: Path, revised: bytes) -> tuple[Path, Path, Path]:
    d, v = tmp / "delivered", tmp / "revised"
    d.mkdir()
    v.mkdir()
    (d / BRIEF).write_bytes(_brief(INTRO, (FACTS_1, FACTS_2, FACTS_3), FAULT, SPECIALS))
    (v / BRIEF).write_bytes(revised)
    (tmp / "ask.txt").write_text(ASK)
    return d, v, tmp / "ask.txt"


def test_a_hand_revision_inside_the_asks_would_now_be_filed(tmp_path: Path, capsys) -> None:
    hand = _brief(
        "This case arises from a rear-end collision on Elm Road. Plaintiff seeks a fair settlement.",
        (
            "The defendant was looking at a phone. Plaintiff was stopped at the light.",
            FACTS_2,
            "The crash happened on 3/2; Plaintiff went to the ER on 3/3 and had an MRI on 3/9.",
        ),
        FAULT,
        SPECIALS + " Plaintiff also lost $12,500 in wages.",
    )
    d, v, ask = _pair(tmp_path, hand)
    assert revise_key.main(["--delivered", str(d), "--revised", str(v), "--ask-file", str(ask)]) == 0
    line = json.loads(capsys.readouterr().out)
    assert line["located"] and line["filed"] and line["held"] is None
    assert line["units_changed"] == 3 and line["spans"] >= 3
    assert "Elm" not in json.dumps(line)  # codes and counts, never the document's words


def test_a_hand_revision_that_reworded_a_heading_is_reported_not_filed(tmp_path: Path) -> None:
    renamed = _brief(INTRO, (FACTS_1, FACTS_2, FACTS_3), FAULT, SPECIALS, liability="FAULT")
    d, v, ask = _pair(tmp_path, renamed)
    line = revise_key.key(d, v, ASK)
    assert not line["filed"] and line["held"] == {"code": "changed_heading", "file": BRIEF}


def test_a_hand_revision_that_took_a_paragraph_out_whole_would_now_be_filed(tmp_path: Path) -> None:
    """The 2026-12-14 shape: "remove this throughout" changed one paragraph and took another out entirely
    (one paragraph fewer), right after the one it changed."""
    from packs.law_ca.tests.test_revise_remove_unit import LINES, MEMO, OAK

    def memo(lines: tuple[str, ...]) -> bytes:
        return rs.docx("".join(rs.para(rs.run(x)) for x in lines))

    d, v = tmp_path / "delivered", tmp_path / "revised"
    d.mkdir()
    v.mkdir()
    (d / MEMO).write_bytes(memo(LINES))
    (v / MEMO).write_bytes(memo((OAK, LINES[1], LINES[3], LINES[4])))
    line = revise_key.key(d, v, "Please remove the Ex. 4 references throughout.")
    assert line["filed"] and line["held"] is None and line["units_changed"] == 2
    # Taken out right beside the paragraph it changed: structure cannot tell which of the two stayed, and
    # likeness is never used to guess (review of #4647), so the replay says the units differ.
    (v / MEMO).write_bytes(memo((LINES[0], "Plaintiff was treated that evening.", LINES[3], LINES[4])))
    line = revise_key.key(d, v, "Please remove the Ex. 4 line and say that evening.")
    assert not line["filed"] and line["held"] == {"code": "units_differ", "file": MEMO}
