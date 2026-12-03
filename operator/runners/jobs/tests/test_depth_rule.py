"""One depth rule: the writer and the reviewers carry the same text.

The writer used to be told to keep routine visits to two or three sentences
while the reviewer was told to report anything a page records that the entry
leaves out; on two real updates omitted content was 56 and 80 percent of the
must-fix findings. These tests fail if the two ever disagree again.

Two forms (``chronology.admin_pages``, 2026-12-02). `include` is the rule
as it stood, and every prompt in that form is byte-identical to before the
setting existed. `omit` is the same rule leaving administrative pages out
(consent, registration, insurance, privacy and release forms, signature
pages; never clinical content, the firm's ask of 2026-12-02). The writer and
the update reviewer carry it whole; the entry read, the update finisher and
the condenser, which keep their own length rules, carry only the
administrative-pages paragraph, so no reviewer adds back what the writer
left out (the 11-18 incident's shape).
"""

from __future__ import annotations

import copy
import re

import pytest
import yaml

from jobs import wording
from jobs.medchron import left_out as LO, prompts

# Wording that sets how much an entry carries. Outside the depth rule files it
# is a second rule, which is the defect.
OWN_DEPTH = re.compile(
    r"depth mirrors|routine repeat visits|one-sentence subsections|near-full fidelity|two to three",
    re.IGNORECASE,
)


def _cfg(firm_config_path, tmp_path=None, routine=None):
    from jobs.medchron import config as config_mod

    if tmp_path is None:
        return config_mod.load(str(firm_config_path))
    data = copy.deepcopy(yaml.safe_load(firm_config_path.read_text(encoding="utf-8")))
    if routine is None:
        data["chronology"].pop("admin_pages", None)
    else:
        data["chronology"]["admin_pages"] = routine
    p = tmp_path / "firm.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return config_mod.load(str(p))


@pytest.mark.parametrize("name", prompts.DEPTH_PROMPTS)
def test_the_prompt_carries_the_rule_whole(name, firm_config_path):
    assert prompts.raw(name).count(prompts.DEPTH_TOKEN) == 1
    cfg = _cfg(firm_config_path)
    for detail in ("include", "omit"):
        loaded = prompts.load(name, cfg, admin_pages=detail)
        assert prompts.DEPTH_TOKEN not in loaded
        assert prompts.LEFT_OUT_TOKEN not in loaded
        if name in prompts.INCLUDE_SILENT:
            assert prompts.depth_rule("include") not in loaded
        else:
            assert prompts.depth_rule(detail) in loaded


@pytest.mark.parametrize("name", prompts.DEPTH_PROMPTS)
def test_the_omit_form_tells_every_depth_prompt_administrative_pages_are_left_out(name, firm_config_path):
    loaded = prompts.load(name, _cfg(firm_config_path), admin_pages="omit")
    assert prompts.admin_paragraph() in loaded
    for cls in LO.CLASSES:  # every left-out class is named to every reader
        assert f"`{cls}`" in loaded


@pytest.mark.parametrize("name", prompts.INCLUDE_SILENT)
def test_the_reviewers_that_never_carried_the_depth_rule_get_only_the_paragraph(name, firm_config_path):
    """The bug review of PR 4314: the condenser's 30-60 word budget and the
    entry read's "never report routine fields" are their own length rules.
    In the omit form they gain the administrative-pages paragraph and
    nothing else: the omit prompt is the include prompt plus that paragraph."""
    cfg = _cfg(firm_config_path)
    omit, include = prompts.load(name, cfg, admin_pages="omit"), prompts.load(name, cfg, admin_pages="include")
    assert prompts.depth_rule("include") not in omit
    at = omit.index(prompts.admin_paragraph())
    assert omit[: at - 1] + omit[at + len(prompts.admin_paragraph()) :] == include


def _before(name: str, cfg) -> str:
    """The prompt as ``prompts.load`` built it before ``admin_pages``
    existed: the authored file without the lines this change added, the
    include rule in the old token, every other token filled the old way."""
    text = prompts.raw(name).replace("\n" + prompts.DEPTH_TOKEN, "") if name in prompts.INCLUDE_SILENT else None
    text = (text if text is not None else prompts.raw(name)).replace(prompts.LEFT_OUT_TOKEN, "")
    text = text.replace(prompts.DEPTH_TOKEN, prompts.raw("depth-rule").strip())
    menu = " / ".join(str(h) for h in (cfg.get("format", "subsections") or []))
    for token, value in prompts.entry_grain(cfg.entry_detail).items():
        text = text.replace(token, value)
    return wording.fill(text.replace("{{HEADING_MENU}}", menu))


@pytest.mark.parametrize("name", prompts.DEPTH_PROMPTS)
def test_the_include_form_is_byte_identical_to_before(name, firm_config_path, tmp_path):
    absent = _cfg(firm_config_path, tmp_path, None)
    assert absent.admin_pages == "include"
    got = prompts.load(name, absent)
    assert got == prompts.load(name, absent, admin_pages="include")
    assert got == _before(name, absent)
    assert "LEFT-OUT" not in got


def test_the_omit_map_prompt_asks_for_the_left_out_block(firm_config_path):
    text = prompts.load("map-system", _cfg(firm_config_path), admin_pages="omit")
    assert LO.BLOCK in text
    # Its position: right after the FILES-SEEN block's description, before the style line.
    assert text.index("## FILES-SEEN") < text.index(LO.BLOCK) < text.index("Style: no em dashes")


@pytest.mark.parametrize("name", prompts.DEPTH_PROMPTS)
def test_the_prompt_has_no_depth_wording_of_its_own(name):
    assert OWN_DEPTH.findall(prompts.raw(name)) == []


def test_the_check_can_fail():
    # The instrument: the line this build removed from the writer prompt.
    old = "Routine repeat visits (serial PT) get two to three one-sentence subsections."
    assert OWN_DEPTH.findall(old)


def test_the_reviewer_defers_to_the_rule_on_omissions(firm_config_path):
    text = prompts.load("update-review-system", _cfg(firm_config_path))
    assert "Content that rule lets an entry leave out or state briefly is never a finding" in text


def test_the_omit_rule_changes_nothing_clinical():
    """The firm's ask (2026-12-02): "any admin pages can be left out. I don't
    mind medication lists or after care instructions." Every clinical line of
    the include rule stands word for word in the omit rule; the only addition
    is the administrative-pages bullet, which names clinical content as never
    administrative."""
    include, omit = prompts.depth_rule("include"), prompts.depth_rule("omit")
    assert omit == include + "\n- " + prompts.admin_paragraph()
    for kept in ("nursing notes and flowsheets", "vitals", "medication lists", "after-care and discharge instructions"):
        assert kept in omit, kept
    assert "a reviewer never reports as missing or adds back" in omit
    # The closed list is administrative only: no clinical class can be left out.
    assert set(LO.CLASSES) == {
        "consent",
        "registration",
        "insurance_financial",
        "privacy_release",
        "signature_attestation",
        "patient_rights",
    }


def test_the_setting_is_validated(firm_config_path, tmp_path):
    from jobs.medchron import config as config_mod

    assert _cfg(firm_config_path, tmp_path, "omit").admin_pages == "omit"
    assert _cfg(firm_config_path, tmp_path, "include").admin_pages == "include"
    data = yaml.safe_load(firm_config_path.read_text(encoding="utf-8"))
    data["chronology"]["admin_pages"] = "short"
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(Exception) as err:
        config_mod.load(str(p))
    assert "admin_pages" in str(err.value)
