"""Each shortening rule's off-switch restores the safe form (``visits/switches``), at $0.

One test per switch: the rule's own behaviour with every switch on (the
control), and the safe behaviour with that one switch off. Every file, name
and date here is invented.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from jobs.medchron import config as config_mod
from jobs.medchron.visits import (
    cut as CUT,
    labels as L,
    layout as LY,
    listing as LS,
    page_kinds as PGK,
    relation as RL,
    switches as SW,
)
from jobs.medchron.visits.__main__ import main as measure_main

CLINIC = "NORTHGATE MEDICAL CENTER"
CLAIM = RL.Claim("neck strain", "2025-03-04")

EOB = (
    "EXPLANATION OF BENEFITS\nDate of service: 04/02/2025\nClaim number 55120\n"
    "Provider charge 240.00\nPlan paid 180.00\nPatient owes 60.00\nThis is not a bill."
)
FILING = "SUPERIOR COURT OF THE STATE\nCOMPLAINT FOR DAMAGES\n1. Plaintiff resides in the county."
FILING_MORE = "2. Defendant did not stop at the signal and struck the plaintiff's vehicle. Damages exceed 25,000."
INSURER = (
    "Re: conditional payment letter\nMedicare Secondary Payer Recovery Contractor\n"
    "Our records show payments of 1,204.11 may be related to this claim. No action is needed."
)
MISC = (
    "Thank you for your request. Copies will be mailed within ten business days of the date we receive "
    "payment. No refunds are issued for duplicate requests made in error."
)
BLANK = "Fax received 3 pages"
NOTE = (
    "PROGRESS NOTE\nAssessment: neck tenderness on exam, improving.\nElectronically signed by the provider 04/02/2025"
)


class NoLabels(L.Labeller):
    def __init__(self) -> None:
        super().__init__(None)

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        return {}


def doc(*pages: str) -> str:
    return "".join(f"[p.{i + 1}]\n{body.strip()}\n" for i, body in enumerate(pages))


def visit(printed: str, *body: str) -> str:
    return f"{CLINIC}\nOFFICE VISIT\nDate of service: {printed}\n" + "\n".join(body)


def cut(*names: str, **files: list[str]) -> CUT.Cut:
    sw = SW.ALL_ON.off(names)
    c = CUT.cut({f"{k}.pdf": doc(*v) for k, v in files.items()}, labels=NoLabels(), switches=sw)
    assert CUT.partition_problems(None, c) == [] and c.switches == sw
    return c


def rules(c: CUT.Cut) -> dict[str, tuple[str, str]]:
    got = RL.decide(c, CLAIM)
    return {v.date: (got[v.vid].relation, got[v.vid].rule) for v in c.visits.values()}


def listed(c: CUT.Cut) -> list[tuple[str, list[int]]]:
    return [(r.kind, r.pages) for r in LS.listing(c, None)]


# ---------------------------------------------------------------------------
# The switches themselves
# ---------------------------------------------------------------------------


def test_every_switch_is_on_by_default_and_the_firm_config_turns_some_off():
    assert SW.ALL_ON.on() == list(SW.NAMES)
    cfg = config_mod.FirmConfig(
        path=config_mod.Path("firm.yaml"), data={"chronology": {"visits_off": ["window_copies"]}}
    )
    assert SW.from_cfg(cfg, ["listing_blank"]).on() == [
        n for n in SW.NAMES if n not in ("window_copies", "listing_blank")
    ]
    with pytest.raises(ValueError, match="unknown visit switch"):
        SW.ALL_ON.off(["no_such_rule"])
    assert any("visits_off" in p for p in config_mod._chronology_checks({"visits_off": ["no_such_rule"]}))
    assert not config_mod._chronology_checks({"visits_off": list(SW.NAMES)})


def test_relation_json_records_which_switches_were_on(tmp_path):
    c = cut("r5_unrelated", a=[visit("09/10/2025", "Chief complaint: influenza")])
    RL.write(tmp_path, c, CLAIM, RL.decide(c, CLAIM))
    got = json.loads((tmp_path / RL.NAME).read_text(encoding="utf-8"))
    assert got["switches_on"] == [n for n in SW.NAMES if n != "r5_unrelated"]


def test_the_measure_cli_refuses_an_unknown_switch(capsys):
    with pytest.raises(SystemExit):
        measure_main(["measure", "nowhere", "--off", "no_such_rule"])
    assert "unknown visit switch" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# One test per switch: off restores the safe behaviour
# ---------------------------------------------------------------------------


def test_history_split_off_makes_every_visit_treatment():
    page = visit("09/10/2025", "Chief complaint: influenza")
    assert rules(cut(a=[page]))["2025-09-10"] == (RL.HISTORY, RL.R5)
    assert rules(cut("history_split", a=[page]))["2025-09-10"] == (RL.TREATMENT, RL.SPLIT_OFF)


def test_r5_unrelated_off_leaves_the_visit_undecided_treatment():
    page = visit("09/10/2025", "Chief complaint: influenza")
    assert rules(cut("r5_unrelated", a=[page]))["2025-09-10"] == (RL.TREATMENT, RL.R6)


def test_r5p_primary_off_leaves_the_visit_undecided_treatment():
    pages = [visit("05/01/2025", "Chief complaint: neck pain"), visit("05/20/2025", "Chief complaint: influenza")]
    assert rules(cut(a=pages))["2025-05-20"] == (RL.HISTORY, RL.R5P)
    assert rules(cut("r5p_primary", a=pages))["2025-05-20"] == (RL.TREATMENT, RL.R6)


def test_listing_titled_kinds_off_keeps_a_titled_page_in_its_window():
    assert listed(cut(a=[FILING])) == [("Court or legal filing", [1])]
    assert ("Court or legal filing", [1]) not in listed(cut("listing_titled_kinds", a=[FILING]))
    assert listed(cut("listing_titled_kinds", "listing_no_care", "listing_blank", a=[FILING])) == []


def test_listing_signature_kinds_off_keeps_an_insurer_letter_in_its_window():
    assert listed(cut(a=[INSURER])) == [(PGK.INSURER, [1])]
    assert (PGK.INSURER, [1]) not in listed(cut("listing_signature_kinds", a=[INSURER]))
    assert listed(cut("listing_signature_kinds", "listing_no_care", a=[INSURER])) == []


def test_listing_no_care_off_keeps_an_untitled_page_in_its_window():
    assert listed(cut(a=[MISC])) == [(PGK.OTHER, [1])]
    assert listed(cut("listing_no_care", a=[MISC])) == []


def test_listing_blank_off_keeps_a_near_empty_page_in_its_window():
    assert listed(cut(a=[BLANK])) == [(LS.BLANK, [1])]
    assert listed(cut("listing_blank", a=[BLANK])) == []


def test_listing_run_continuation_off_lists_only_the_titled_page():
    assert listed(cut(a=[FILING, FILING_MORE])) == [("Court or legal filing", [1, 2])]
    got = listed(cut("listing_run_continuation", a=[FILING, FILING_MORE]))
    assert ("Court or legal filing", [1]) in got and ("Court or legal filing", [1, 2]) not in got


def test_window_copies_off_sets_no_residual_page_aside():
    page = f"{MISC}\n{MISC.replace('ten', 'twenty')}\n{MISC.replace('ten', 'thirty')}"
    assert cut(a=[page], b=[page + "\nA second copy went to counsel."]).files[1].aside
    assert not cut("window_copies", a=[page], b=[page + "\nA second copy went to counsel."]).files[1].aside


def test_nonvisit_demote_off_keeps_a_dated_eob_a_visit():
    later = visit("05/07/2025", "Chief complaint: neck pain")
    assert "2025-04-02" not in rules(cut(a=[EOB, later]))
    assert "2025-04-02" in rules(cut("nonvisit_demote", a=[EOB, later]))


def test_dated_care_attach_off_leaves_a_dated_care_page_residual():
    pages = [NOTE, visit("04/02/2025", "Chief complaint: neck pain"), visit("05/07/2025", "Chief complaint: neck pain")]
    assert 1 not in cut(a=pages).files[0].residual_pages
    assert cut("dated_care_attach", a=pages).files[0].residual_pages.get(1) == "undated"


def test_billing_left_out_off_writes_billing_pages_in_windows():
    later = visit("05/07/2025", "Chief complaint: neck pain")
    on = cut(a=[EOB, later])
    got = LY.left_out(on, LS.listing(on, None))
    assert got["billing"] == 1 and ["a.pdf", 1] in got["pages"]
    off = cut("billing_left_out", a=[EOB, later])
    got = LY.left_out(off, LS.listing(off, None))
    assert got["billing"] == 0 and ["a.pdf", 1] not in got["pages"]
