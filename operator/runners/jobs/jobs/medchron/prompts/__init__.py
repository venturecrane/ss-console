"""The system prompts, as package data, with the firm's heading menu filled
from its config so the prompt and the falsifier agree on what a heading is,
and the firm's required wording filled from ``jobs.wording`` so the
writer prompts that mandate a phrase and the checker prompts that exempt it
read one constant (2026-10-23: the review held on wording the map prompt
ordered). ``{{DEPTH_RULE}}`` is filled the same way, from ``depth-rule.md``:
the writer and the reviewers carry one text for how much of a record an entry
states (2026-11-18: the writer was told to keep routine visits brief and the
reviewer to report anything left out, and omitted content was 56 and 80
percent of the must-fix findings on two real updates).

The rule has two forms (``chronology.admin_pages``, recorded per job by
``medchron/form``): `include` is ``depth-rule.md``; `omit` is that rule plus
the paragraph in ``admin-pages-left-out.md``, which leaves administrative
pages out (2026-12-02). The writer and the update reviewer carry the whole
omit rule, and the map prompt asks for the LEFT-OUT block
(``medchron/left_out``). The entry read, the update finisher and the
condenser (INCLUDE_SILENT) never carried the depth rule, and their own
instructions on length stand (the condenser's word budget, the entry read's
routine fields): in the omit form they carry only the paragraph, so none adds
an administrative page back; in the include form they carry nothing. Every
prompt in the include form is byte-identical to before the setting existed."""

from __future__ import annotations

from importlib import resources

from ... import wording
from ..config import ADMIN_INCLUDE, ADMIN_OMIT, FirmConfig
from ..left_out import INSTRUCTION as LEFT_OUT_INSTRUCTION


def raw(name: str) -> str:
    """The prompt file as authored, tokens unfilled (the wording contract test reads it)."""
    return resources.files(__name__).joinpath(f"{name}.md").read_text(encoding="utf-8")


DEPTH_TOKEN = "{{DEPTH_RULE}}"
LEFT_OUT_TOKEN = "{{LEFT_OUT_BLOCK}}"
# The prompts that carry the rule: the writer, the reviewers that can report
# content as missing, the finisher that can add it, the condenser, and the
# visit_once fact reader (silent in the include form, like the condenser).
# ``tests/test_depth_rule.py`` holds them to it.
DEPTH_PROMPTS = (
    "map-system",
    "update-review-system",
    "entry-read-system",
    "update-finish-system",
    "condense-system",
    "visit-facts-system",
)
#: The prompts that carry the rule in the omit form only: before the setting
#: they carried none, and the include form leaves them byte-identical.
INCLUDE_SILENT = ("entry-read-system", "update-finish-system", "condense-system", "visit-facts-system")
#: The ``chronology.admin_pages`` forms.
FORMS = (ADMIN_INCLUDE, ADMIN_OMIT)


def admin_paragraph() -> str:
    """The omit form's one addition: administrative pages are left out."""
    return raw("admin-pages-left-out").strip()


def depth_rule(detail: str = ADMIN_INCLUDE) -> str:
    """The depth rule for one admin-pages form (`include` or `omit`)."""
    rule = raw("depth-rule").strip()
    return rule + "\n- " + admin_paragraph() if detail == ADMIN_OMIT else rule


def entry_grain(detail: str) -> dict[str, str]:
    """The writer's rule for how many entries a record makes and whom the
    provider line names, for one ``chronology.entry_detail`` value. ``full``
    reproduces the prompt as it stood before the setting existed, byte for
    byte; ``standard`` is one entry per facility per date of service, the density the
    firm asked for (2026-08-19) and the vendor chronologies it holds show."""
    out: dict[str, str] = {}
    for line in raw(f"entry-grain-{detail}").splitlines():
        key, sep, value = line.partition(": ")
        if sep:
            out["{{" + key + "}}"] = value
    return out


def _depth(name: str, text: str, detail: str) -> str:
    if name in INCLUDE_SILENT:
        if detail == ADMIN_INCLUDE:
            return text.replace("\n" + DEPTH_TOKEN, "")
        return text.replace(DEPTH_TOKEN, admin_paragraph())
    return text.replace(DEPTH_TOKEN, depth_rule(detail))


def load(name: str, cfg: FirmConfig, *, entry_detail: str | None = None, admin_pages: str | None = None) -> str:
    """The prompt `name` filled for this firm. `admin_pages` is the job's
    recorded form (``medchron/form``); None reads the firm's setting, which a
    stage carrying the rule never relies on (a job keeps the form it began in)."""
    detail = admin_pages or cfg.admin_pages
    if detail not in FORMS:
        raise ValueError(f"unknown admin_pages form {detail!r}")
    menu = " / ".join(str(h) for h in (cfg.get("format", "subsections") or []))
    text = _depth(name, raw(name), detail)
    text = text.replace(LEFT_OUT_TOKEN, LEFT_OUT_INSTRUCTION if detail == ADMIN_OMIT else "")
    for token, value in entry_grain(entry_detail or cfg.entry_detail).items():
        text = text.replace(token, value)
    return wording.fill(text.replace("{{HEADING_MENU}}", menu))
