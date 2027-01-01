"""The per-firm config: every firm-specific fact the pipeline used to carry as a
constant, loaded from a YAML file that lives in the private engagements repo and
reaches the seat as config-as-data (slice 5 delivers it beside customer.yaml).

Closed key set. An unknown key is an error, not a warning: a misspelled key that
silently falls back to a default is how a firm's alias table stops applying
without anyone noticing. The same rule the console validator applies to
`customer.yaml` blocks (customer-yaml-blocks.yaml).

Resolution order: `MEDCHRON_FIRM_CONFIG` env, else the fixed root-owned path the
seat's other config-as-data uses. A missing file is a refusal; there is no
built-in firm.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .. import seat_layout
from ..deadline import NETWORK_RETRY_S
from ..firm_inputs import pin
from .visit_classes import HOLD_CLASSES, REPAIR_CLASSES

ENV_PATH = "MEDCHRON_FIRM_CONFIG"
DEFAULT_PATH = seat_layout.MEDCHRON_FIRM_YAML


class ConfigError(ValueError):
    """The firm config is missing, malformed, or carries a key this runner
    does not know. Every message names the key path."""


# ---- schema: section -> {key: (type, required)} -----------------------------
# Types: "str", "int", "float", "bool", "list[str]", "list[map]", "map".
SCHEMA: dict[str, dict[str, tuple[str, bool]]] = {
    "firm": {
        "slug": ("str", True),
        "display_name": ("str", True),
    },
    "selection": {
        # Every top-level folder is pulled unless its name matches one of these
        # classes (vendor chronologies, correspondence, photos, ...). The
        # sixteen delivered matters had sixteen folder vocabularies, so an
        # allowlist of "medical" folder names is the wrong shape; exclusion by
        # class plus disclosure is what generalises.
        "exclude_folder_classes": ("list[str]", True),
        "root_pdfs": ("bool", True),
        "doc_extensions": ("list[str]", True),
        # Names of shared folders on a joint matter (records for every client
        # arrive here besides the per-client folders).
        "shared_folder_classes": ("list[str]", False),
    },
    "folders": {
        # The firm's records-chase vocabulary carried in subfolder names
        # ("- received", "- need bill"); stripped from provider names.
        "status_suffix_regex": ("str", True),
    },
    "providers": {
        "aliases": ("list[map]", True),  # [{match, label}]
        "department_policy": ("map", False),  # {label: merge|split}
        "unresolved_label": ("str", True),
    },
    "coverage": {
        "exclusions": ("list[map]", True),  # [{match, reason}]
    },
    "billing": {
        "name_patterns": ("list[str]", True),
        "provider_match": ("map", False),  # {label: [regex]}
        "suspect_amount_cents": ("int", True),
    },
    "nonrecord": {
        "page_classes": ("list[map]", True),  # [{name, patterns}]
    },
    "units": {
        "exclude_name_patterns": ("list[str]", True),
    },
    "format": {
        "subsections": ("list[str]", True),
        "font": ("str", True),
        "citation_pattern": ("str", False),
    },
    "delivery": {
        "folder_template": ("str", True),
        "chronology_name_template": ("str", True),
        "worksheet_glob": ("str", True),
    },
    "models": {
        "tiers": ("map", True),  # {transcription, mechanical, composition, audit, judgment[, review, identity]}
    },
    "levers": {
        # `audit` is never a legal member: its cache design needs live calls
        # (RUNBOOK). Enforced below, not by default value.
        "batch_stages": ("list[str]", True),
        "audit_mode": ("str", True),
        "cache": ("bool", True),
        "compose_max_tokens": ("int", True),
        # Date-of-service check (stages/dos_check.py): `report` measures and
        # logs every run; `hold` also refuses to ship when a billed visit has a
        # record page and no chronology entry. Absent means report.
        "dos_check": ("str", False),
        # The firm's workspace chronology route (document_deliverables/support/direct_model.py ``route``): `direct`, one
        # model call per single-file step, or `sessions`, an agent session each, as before 2026-12-11. Read when
        # a task is planned; a planned task keeps its route. Absent means direct.
        "chron_route": ("str", False),
        # Seconds the doorway keeps retrying a model call through connection
        # errors, 429s and 5xx (llm.Doorway.retry_budget_s). Absent means
        # deadline.NETWORK_RETRY_S; never less than that floor.
        "network_retry_s": ("float", False),
        # Claims the audit checks at once (audit/run.Round.workers). Absent
        # means 4. The audit waits on the model far more than on the seat, so
        # a large matter's audit time is close to claims / workers; one large
        # (2026-10-22) had 4,902 claims and a client waiting.
        "audit_workers": ("int", False),
        # Kept-page values (a number, a drug, a negated finding) a visit's one
        # entry may leave out after visit_check's repair before the task holds
        # (stages/visit_check.py). Absent means 0.
        "visit_check_max_misses": ("int", False),
        # Which visit_check classes hold the task (stages/visit_check.py
        # HOLD_CLASSES); every other class is reported in visit_check.json and
        # the task goes on. Absent means citation, number, repeats.
        "visit_check_hold": ("list[str]", False),
        # Which visit_check flags ask the model for a paid repair (stages/
        # visit_check.py REPAIR_CLASSES); the rest are recorded, never asked.
        # Absent means citation, number, length.
        "visit_repair_on": ("list[str]", False),
        # New paid requests a resume of a held map may make (stages/
        # map_resume.py); over it the task holds before paying. Absent means 5.
        "resume_new_paid_max": ("int", False),
        # Each visit's word ceiling (medchron/visits/words.py): the lesser of
        # kept pages x visit_words_per_page and visit_words_cap by the visit's
        # kind (own, discharge, study, session), never under visit_words_floor.
        # Absent means 60 a page, caps 2600/3200/1200/600, floor 500: a guard,
        # never a target (the writer keeps every finding and stops when stated).
        "visit_words_per_page": ("int", False),
        # The fact-list writer (stages/compose_facts): words an entry may run
        # to a row (absent 9.5), the pages an extract request reads at most
        # (absent 12; 0 reads a packet whole), and the gap pass that reads each
        # chunk again for what its rows missed (absent means on).
        "visit_words_per_row": ("float", False),
        "visit_extract_pages": ("int", False),
        "visit_gap_pass": ("bool", False),
        "visit_words_cap": ("map", False),
        "visit_words_floor": ("int", False),
    },
    "chronology": {
        "treatment_gap_days": ("int", True),
        # include | summarize_only | itemize_all.
        # `itemize_all`: the firm wants every pre-incident encounter in the
        # chronology. `filter` (stages/scope.py) makes no triage call and keeps
        # every pre-incident entry; `summarize` still writes the cited Prior
        # Medical History block and then itemizes every entry, pre- and
        # post-incident, in date order. `include` and `summarize_only` both run
        # the triage + summary path (neither is read by any stage today).
        "pre_incident_history": ("str", True),
        # standard | full. How many entries a record makes: `standard` is one
        # entry per facility per date of service (the firm's chosen form,
        # 2026-11-21); `full` is one per signing clinician per date, the form
        # every chronology before then was written in. Absent means full.
        "entry_detail": ("str", False),
        # omit | include. Whether entries state what administrative pages
        # record: consent, registration and intake, insurance and financial
        # responsibility, privacy and release forms, signature and attestation
        # pages, patient-rights notices. Clinical content stays either way.
        # `omit` leaves them out (``prompts/admin-pages-left-out.md``) and
        # the map lists what it left out (``medchron/left_out``); absent means
        # `include`, the form every chronology before 2026-12-02 was written in.
        "admin_pages": ("str", False),
        # visit_first | each_writeup. How the writer reads the records:
        # `visit_first` cuts every visit out of the pages before the writer
        # runs and writes each visit once from every print of it
        # (``visit_cut``, ``visit_check``; plan chron-visit-first);
        # `each_writeup` writes each window of pages as it comes, the form
        # every chronology before 2026-12-03 was written in. `once` (the
        # retired recompose's value) is read as `visit_first`. Absent means
        # `each_writeup`. Recorded per unit at ``visit_cut`` (``medchron/form``).
        "visits": ("str", False),
        # The visit-first shortening rules turned off (``VISITS_OFF_SWITCHES``):
        # each one off restores the safe form (a visit written as treatment,
        # a page kept in its window). Absent means every rule on.
        "visits_off": ("list[str]", False),
        # fact_list | prose. How a visit-first visit's entry is written:
        # `fact_list` lists each packet's facts as rows, joins them by code and
        # writes the entry once from the list (``stages/compose_facts``);
        # `prose` writes it from the pages, the form before 2026-12-04.
        # Absent means `fact_list`. Recorded per unit at its first map
        # (``medchron/form.visit_writer``), so a resumed task keeps its writer.
        "visit_writer": ("str", False),
    },
    "budget": {
        "per_job_cap_usd": ("float", True),
        "usd_per_million_chars": ("float", True),
        # The routine-11 cost controls (2026-09-09). REQUIRED, not defaulted: a
        # stale firm.yaml that predates them must refuse to run rather than run
        # unmetered, which is exactly the state a 3,312-page package ran in when
        # it crossed no limit anything enforced.
        #
        # `single_matter_page_threshold` was removed 2026-09-10 (Captain): the
        # firm buys a CYCLE allowance and spends it as it likes, so a per-matter
        # page line only rationed the firm's own pool back to it. The key stays
        # OUT of this closed set on purpose -- a firm.yaml still carrying it
        # refuses to load, which is louder than silently ignoring a number a
        # human believes is enforcing something.
        "monthly_budget_usd": ("float", True),
        # The measured rates the pre-stage projections are built from: the
        # transcription cost of one scanned page, and the audit cost of one
        # claim. Firm posture, so they live here and never on the seat.
        "usd_per_scanned_page": ("float", True),
        "usd_per_audit_claim": ("float", True),
    },
    "pipeline": {
        "python": ("str", False),
    },
}

# ``facts`` and ``write``: the firm's workspace chronology's fact reading and entry writing (its transcription is
# ``vision`` here too), batched at half price there when named (document_deliverables/support/direct_model.py). ``labels``,
# ``revise``, ``measure``, ``sort`` and ``cite``: the workspace chronology's other single-file steps, by step id.
BATCHABLE_STAGES = {"vision", "billing", "compose", "facts", "write", "labels", "revise", "measure", "sort", "cite"}
AUDIT_MODES = {"image", "text"}
DEFAULT_AUDIT_WORKERS = 4
MAX_AUDIT_WORKERS = 12
DOS_CHECK_MODES = {"report", "hold"}
CHRON_ROUTES = {"direct", "sessions"}
# Models that return HTTP 400 on tool_choice {"type": "any"|"tool"} (Anthropic
# migration notes: Claude Fable 5.1 and 5.2, the Mythos counterparts, Claude
# Opus 5.5 and Claude Sonnet 5.5). Prefix-matched. Fable and Mythos match by
# family from 5.1 on ("claude-fable-5-"), so a new point release is covered
# without an edit; bare "claude-fable-5" (5.0) accepts a forced call and does
# not match. The 5.1-only list missed Fable 5.2 (released 2026-11-10).
#: The model that looks at a flagged page's picture (stages/whose_page.py) when
#: models.tiers.identity is absent: the one the 2026-11-23 proof ran on.
#: Moved to Opus 5.6 on 2026-12-22 with every other Opus 5.5 selection (same price).
IDENTITY_MODEL = "claude-opus-5-6"
#: Opus 5.6 and Sonnet 5.6 are listed with their 5.5 predecessors: a point release in the family is taken to
#: keep the rule until measured otherwise, so a firm file naming one is refused here, not answered with a 400.
NO_FORCED_TOOL_MODELS = (
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-opus-5-6",
    "claude-sonnet-5-6",
    "claude-fable-5-",
    "claude-mythos-5-",
)
PRE_INCIDENT_ITEMIZE_ALL = "itemize_all"
PRE_INCIDENT_POLICIES = {"include", "summarize_only", PRE_INCIDENT_ITEMIZE_ALL}
ENTRY_DETAILS = {"standard", "full"}
#: `chronology.admin_pages`: `include` is the depth rule chronologies were
#: written to before it existed, `omit` the one that leaves administrative pages out (``prompts.depth_rule``).
ADMIN_INCLUDE, ADMIN_OMIT = "include", "omit"
ADMIN_PAGES_FORMS = {ADMIN_INCLUDE, ADMIN_OMIT}
#: `chronology.visits`: `each_writeup` is how visits read before it existed,
#: `visit_first` the form ``visit_cut`` cuts and ``visit_check`` checks.
#: `once` is the retired recompose's value (``visit_once``, removed
#: 2026-12-03): a firm file still saying it reads as `visit_first`.
VISITS_FIRST, VISITS_EACH, VISITS_ONCE = "visit_first", "each_writeup", "once"
VISITS_FORMS = {VISITS_FIRST, VISITS_EACH}
#: What a firm file may say: the two forms, and the retired value.
VISITS_SETTINGS = VISITS_FORMS | {VISITS_ONCE}
#: The visit-first shortening rules a firm may list in ``chronology.visits_off``.
VISITS_OFF_SWITCHES: tuple[str, ...] = (
    "history_split",
    "r5_unrelated",
    "r5p_primary",
    "listing_titled_kinds",
    "listing_signature_kinds",
    "listing_no_care",
    "listing_blank",
    "listing_run_continuation",
    "window_copies",
    "nonvisit_demote",
    "dated_care_attach",
    "billing_left_out",
)
#: `chronology.visit_writer`: the visit-first writer (``stages/compose_facts``).
WRITER_FACTS, WRITER_PROSE = "fact_list", "prose"
VISIT_WRITERS = {WRITER_FACTS, WRITER_PROSE}


def visits_setting(value: Any) -> str:
    """A `chronology.visits` value as a form: `once` is `visit_first`,
    absent or anything unknown is `each_writeup`."""
    if value == VISITS_ONCE:
        return VISITS_FIRST
    return str(value) if value in VISITS_FORMS else VISITS_EACH


@dataclass(frozen=True)
class FirmConfig:
    path: Path
    data: dict[str, Any] = field(default_factory=dict)

    def section(self, name: str) -> dict[str, Any]:
        return dict(self.data.get(name) or {})

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return (self.data.get(section) or {}).get(key, default)

    # Convenience accessors used by the driver and decisions.
    @property
    def slug(self) -> str:
        return str(self.get("firm", "slug"))

    @property
    def batch_stages(self) -> list[str]:
        return list(self.get("levers", "batch_stages") or [])

    @property
    def per_task_cap_usd(self) -> float:
        return float(self.get("budget", "per_job_cap_usd"))

    @property
    def monthly_budget_usd(self) -> float:
        return float(self.get("budget", "monthly_budget_usd"))

    @property
    def usd_per_scanned_page(self) -> float:
        return float(self.get("budget", "usd_per_scanned_page"))

    @property
    def usd_per_audit_claim(self) -> float:
        return float(self.get("budget", "usd_per_audit_claim"))

    @property
    def entry_detail(self) -> str:
        """`chronology.entry_detail`, absent meaning `full` (the form written
        before the setting existed)."""
        return str(self.get("chronology", "entry_detail") or "full")

    @property
    def admin_pages(self) -> str:
        """`chronology.admin_pages`, absent meaning `include` (the form
        written before the setting existed)."""
        return str(self.get("chronology", "admin_pages") or ADMIN_INCLUDE)

    @property
    def visits(self) -> str:
        """`chronology.visits` as a form (``visits_setting``): absent meaning
        `each_writeup` (the form written before the setting existed), the
        retired `once` meaning `visit_first`."""
        return visits_setting(self.get("chronology", "visits"))

    @property
    def visit_writer(self) -> str:
        """`chronology.visit_writer`, absent meaning `fact_list`."""
        got = self.get("chronology", "visit_writer")
        return str(got) if got in VISIT_WRITERS else WRITER_FACTS

    @property
    def itemize_all_pre_incident(self) -> bool:
        """True when the firm wants every pre-incident encounter itemized, never
        triaged out (`chronology.pre_incident_history: itemize_all`)."""
        return self.get("chronology", "pre_incident_history") == PRE_INCIDENT_ITEMIZE_ALL

    def compiled(self, section: str, key: str) -> list[tuple[re.Pattern[str], str]]:
        """Compile a [{match, label|reason}] list once; the second field is
        whichever of label/reason the entry carries."""
        out: list[tuple[re.Pattern[str], str]] = []
        for entry in self.get(section, key) or []:
            out.append((re.compile(entry["match"], re.I), entry.get("label") or entry.get("reason") or ""))
        return out


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "str":
        return isinstance(value, str)
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "list[str]":
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if kind == "list[map]":
        return isinstance(value, list) and all(isinstance(x, dict) for x in value)
    if kind == "map":
        return isinstance(value, dict)
    return False


def validate(data: Any, *, path: str = "<memory>") -> list[str]:
    """Return every problem as `section.key: message`. Empty means valid."""
    problems: list[str] = []
    if not isinstance(data, dict):
        return [f"{path}: top level must be a map"]
    for section in data:
        if section not in SCHEMA:
            problems.append(f"{section}: unknown section (closed key set)")
    for section, keys in SCHEMA.items():
        body = data.get(section)
        if body is None:
            if any(req for _, req in keys.values()):
                problems.append(f"{section}: required section missing")
            continue
        if not isinstance(body, dict):
            problems.append(f"{section}: must be a map")
            continue
        for key in body:
            if key not in keys:
                problems.append(f"{section}.{key}: unknown key (closed key set)")
        for key, (kind, required) in keys.items():
            if key not in body:
                if required:
                    problems.append(f"{section}.{key}: required")
                continue
            if not _type_ok(body[key], kind):
                problems.append(f"{section}.{key}: expected {kind}")
    problems.extend(_semantic_checks(data))
    return problems


def _model_tier_checks(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    tiers = (data.get("models") or {}).get("tiers") or {}
    for tier in ("transcription", "mechanical", "composition", "audit", "judgment"):
        if tiers and tier not in tiers:
            out.append(f"models.tiers.{tier}: required")
    # `review` is OPTIONAL (2026-10-13): the pre-delivery review's model
    # (stages/review.py). Absent, the review runs on the `audit` tier; present,
    # it must name a model, since an empty row would silently mean the default.
    if "review" in tiers and not (isinstance(tiers["review"], str) and tiers["review"].strip()):
        out.append("models.tiers.review: when present, must name a model")
    # `identity` is OPTIONAL (2026-11-22): the model that looks at a flagged
    # page's picture and says whose record it is (stages/whose_page.py);
    # absent, IDENTITY_MODEL (claude-opus-5-6 since 2026-12-22; the proof ran on 5.5).
    if "identity" in tiers and not (isinstance(tiers["identity"], str) and tiers["identity"].strip()):
        out.append("models.tiers.identity: when present, must name a model")
    # The audit forces its verdict tool (audit/verify.py TOOL_CHOICE); these
    # models answer a forced tool_choice with HTTP 400, so the audit - the gate
    # every chronology passes - would fail on every claim.
    # `verify` is OPTIONAL: the grader of the update finish step's own sentences
    # (stages/update_review.py); absent, the audit tier. It is an audit verdict
    # call, so it carries the audit tier's forced-tool rule.
    for tier in ("audit", "verify"):
        model = str(tiers.get(tier) or "")
        if any(model.startswith(m) for m in NO_FORCED_TOOL_MODELS):
            out.append(
                f"models.tiers.{tier}: {model} rejects a forced tool_choice, which the audit's "
                f"verdict call requires; keep the {tier} tier on a model that accepts it"
            )
    return out


def _audit_lever_checks(levers: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if levers.get("audit_mode") not in (None, *AUDIT_MODES):
        out.append(f"levers.audit_mode: expected one of {sorted(AUDIT_MODES)}")
    workers = levers.get("audit_workers")
    if workers is not None and not 1 <= int(workers) <= MAX_AUDIT_WORKERS:
        out.append(f"levers.audit_workers: between 1 and {MAX_AUDIT_WORKERS}")
    for lever, known in (("visit_check_hold", HOLD_CLASSES), ("visit_repair_on", REPAIR_CLASSES)):
        bad = sorted({str(c) for c in levers.get(lever) or ()} - set(known))
        if bad:
            out.append(f"levers.{lever}: unknown class(es) {bad}; expected among {list(known)}")
    return out


def _chronology_checks(chron: dict[str, Any]) -> list[str]:
    """Each ``chronology`` setting that names one of a closed set of values."""
    out: list[str] = []
    for key, allowed in (
        ("pre_incident_history", PRE_INCIDENT_POLICIES),
        ("entry_detail", ENTRY_DETAILS),
        ("admin_pages", ADMIN_PAGES_FORMS),
        ("visits", VISITS_SETTINGS),
        ("visit_writer", VISIT_WRITERS),
    ):
        if chron.get(key) not in (None, *allowed):
            out.append(f"chronology.{key}: expected one of {sorted(allowed)}")
    names = VISITS_OFF_SWITCHES
    bad = sorted(set(chron.get("visits_off") or []) - set(names)) if isinstance(chron.get("visits_off"), list) else []
    if bad:
        out.append(f"chronology.visits_off: unknown switch(es) {bad}; expected among {list(names)}")
    return out


def _semantic_checks(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    levers = data.get("levers") or {}
    out += _audit_lever_checks(levers)
    for stage in levers.get("batch_stages") or []:
        if stage == "audit":
            out.append("levers.batch_stages: `audit` is never batchable (its cache design needs live calls)")
        elif stage not in BATCHABLE_STAGES:
            out.append(f"levers.batch_stages: `{stage}` is not a batchable stage {sorted(BATCHABLE_STAGES)}")
    if levers.get("chron_route") not in (None, *CHRON_ROUTES):
        out.append(f"levers.chron_route: expected one of {sorted(CHRON_ROUTES)}")
    if levers.get("dos_check") not in (None, *DOS_CHECK_MODES):
        out.append(f"levers.dos_check: expected one of {sorted(DOS_CHECK_MODES)}")
    retry = levers.get("network_retry_s")
    if isinstance(retry, (int, float)) and not isinstance(retry, bool) and retry < NETWORK_RETRY_S:
        out.append(f"levers.network_retry_s: at least {NETWORK_RETRY_S:.0f} (a network blip must not end a task)")
    out += _chronology_checks(data.get("chronology") or {})
    out.extend(_model_tier_checks(data))
    for section, key in (("providers", "aliases"), ("coverage", "exclusions")):
        for i, entry in enumerate((data.get(section) or {}).get(key) or []):
            if "match" not in entry:
                out.append(f"{section}.{key}[{i}]: `match` required")
                continue
            try:
                re.compile(entry["match"])
            except re.error as exc:
                out.append(f"{section}.{key}[{i}].match: invalid regex ({exc})")
    budget = data.get("budget") or {}
    if budget and float(budget.get("per_job_cap_usd", 0)) <= 0:
        out.append("budget.per_job_cap_usd: must be > 0 (a zero cap refuses every paid stage)")
    # A zero or negative control is not a control: it either refuses every task
    # or meters nothing. Each is named separately so the validator's message
    # points at the key the firm has to fix.
    for key, what in (
        ("monthly_budget_usd", "a zero budget refuses every task"),
        ("usd_per_scanned_page", "a zero rate projects every page at no cost"),
        ("usd_per_audit_claim", "a zero rate projects every claim at no cost"),
    ):
        if key in budget and float(budget.get(key) or 0) <= 0:
            out.append(f"budget.{key}: must be > 0 ({what})")
    return out


def resolve_path(explicit: str | None = None) -> Path:
    # Resolved once: the live path is a symlink the applier swaps (tasks/firm_inputs.py).
    return pin(explicit or os.environ.get(ENV_PATH) or DEFAULT_PATH)


def load(explicit: str | None = None) -> FirmConfig:
    path = resolve_path(explicit)
    if not path.is_file():
        raise ConfigError(
            f"firm config not found at {path} (set {ENV_PATH} or deliver it to {DEFAULT_PATH}); "
            "there is no built-in firm"
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from exc
    problems = validate(data, path=str(path))
    if problems:
        raise ConfigError(f"{path}: " + "; ".join(problems))
    return FirmConfig(path=path, data=data)
