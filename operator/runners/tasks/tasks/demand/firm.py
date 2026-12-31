"""The demand firm inputs: ``demand-firm.yaml`` and the files it pins.

A separate config from the chronology's ``medchron-firm.yaml`` (review of the
plan, 2026-10-06): a schema miss here defers DEMAND tasks only, and a chronology
seat whose demand inputs are absent keeps running chronologies.

The directory is delivered whole from the firm's vault (``vaults/<slug>/demand/``)
by the entrypoint, root-owned and read-only to the task's uid. Every file the
task reads is named in ``inputs`` with its sha256, so a transport-mangled or
hand-edited copy refuses instead of drafting from something nobody reviewed
(the laptop's ``SMD_VOICE_SHA256`` pin, applied to every input). Closed key set,
as the chronology config: a misspelled key is an error, not a default.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import seat_layout
from ..firm_config import FirmConfigError, FirmFile

ENV_DIR = "TASKS_DEMAND_INPUTS"
DEFAULT_DIR = seat_layout.DEMAND_INPUTS
CONFIG_NAME = "demand-firm.yaml"

#: The files every demand task reads. Every one is required; a firm without a
#: voice profile does not get a plain-register demand (the 2026-09-24 lesson).
#: The skeleton and the house reference are NOT here: they belong to the
#: demand VARIANT (``variants``: pre-suit to a carrier, or litigation to
#: defense counsel), which the task reads off the file, never guesses.
INPUT_KEYS = (
    "voice_profile",
    "voice_fixed_strings",
    "voice_adjustments",
    "drafting_discipline",
    "prompt_digest",
    "prompt_condense",
    "prompt_gap_audit",
    "prompt_compose",
    "prompt_audit",
    "prompt_repair",
)
MODEL_KEYS = ("transcription", "digest", "gap_audit", "compose", "audit", "repair")
#: Optional: the independent pre-delivery review's model (``review.py``).
#: Absent, the review uses ``audit``, never ``compose`` (the drafter grading
#: its own letter).
OPTIONAL_MODEL_KEYS = ("review",)

# section -> {key: (type, required)}
SCHEMA: dict[str, dict[str, tuple[str, bool]] | None] = {
    "firm": {"slug": ("str", True), "display_name": ("str", True)},
    "models": {**{k: ("str", True) for k in MODEL_KEYS}, **{k: ("str", False) for k in OPTIONAL_MODEL_KEYS}},
    "budget": {
        "per_job_cap_usd": ("float", True),
        "monthly_budget_usd": ("float", True),
        # The estimate's measured rates (2026-09-01..24 drafting ledger): the
        # record's characters through digest, the scanned pages through
        # transcription, and the fixed drafting tail (compose, audit, repair,
        # reaudit), which does not scale with the record once it is digested.
        "usd_per_million_chars": ("float", True),
        "usd_per_scanned_page": ("float", True),
        "usd_drafting_fixed": ("float", True),
        # Condense, when the digests outgrow the compose budget (measured
        # $3.30 per million characters on the 09-24 matters).
        "usd_per_million_condense_chars": ("float", True),
    },
    "privilege": {
        # The firm's own mail domains. Mail between two of them is internal;
        # mail between one of them and the client is privileged. Both are
        # walled off structurally, before any model sees the record.
        "firm_domains": ("list[str]", True),
        # Consumer mailboxes (the client's likely address when the matter's
        # contact carries none). Used only when the client address is unknown.
        "consumer_domains": ("list[str]", True),
    },
    "selection": {
        "doc_extensions": ("list[str]", True),
        "exclude_folder_patterns": ("list[str]", True),
        "exclude_name_patterns": ("list[str]", False),
        # One exact file name each, as the sha256 of the name in lower case
        # (UTF-8): a name that holds a client's is excluded without writing it.
        "exclude_name_sha256": ("list[str]", False),
    },
    "premise": {
        # {class: [regex]} scanned against document names and email subjects.
        "scan": ("map", True),
        # The classes whose hit fails the gate (the demand is not written).
        "fail_on": ("list[str]", True),
        # Text phrases that, inside a carrier's document, state a denial.
        "denial_phrases": ("list[str]", True),
        # Text phrases that, in any document, say the claim is already settled
        # (an acceptance of a demand, a signed release): G4 fails on them.
        "settled_phrases": ("list[str]", True),
        # A court document's own words (a complaint, a case number): the file
        # is in litigation, and the demand is the litigation variant.
        "litigation_phrases": ("list[str]", True),
        # Text phrases that identify a carrier claim (G1).
        "carrier_phrases": ("list[str]", True),
    },
    "format": {
        "firm_signature": ("str", True),
        "footer_markers": ("list[str]", True),
    },
    # {pre_suit: {...}, litigation: {...}}: each variant's skeleton and house
    # reference (input keys) and its shape (format_check.Variant). pre_suit is
    # required; a litigation file with no authored litigation variant holds.
    "variants": None,  # a map of maps, checked in _variants
    # {responsible attorney, as the firm's authored signer map writes the
    # name: {signer, title, initials}}: how the responsible attorney signs a
    # demand ("Jane Q. Attorney", "Attorney at Law", "JQA/dm"). Keyed by the
    # attorney's staff name as Smokeball holds it. An attorney with no row gets
    # no demand: the task holds and names them, rather than signing for them.
    "attorneys": None,
    "delivery": {
        "folder_template": ("str", True),
        "gap_audit_name_template": ("str", True),
        "coverage_report_name_template": ("str", True),
        # The ONLY matter numbers a task may file to when they are not the
        # matter it read (a rehearsal files a real file's work into the firm's
        # Operator library matter). Anything else is refused: a demand filed
        # on the wrong client's matter is the costliest misfiling there is.
        "rehearsal_matters": ("list[str]", True),
    },
    "levers": {
        "chunk_chars": ("int", True),
        "concurrency": ("int", True),
        "digest_max_tokens": ("int", True),
        "compose_max_tokens": ("int", True),
        "digest_budget_chars": ("int", True),
        # Records-vendor directory lookups for the gap audit's missing
        # providers: about 23 s each, run one at a time, at most this many.
        "vendor_lookup_cap": ("int", True),
        # Optional, each off when absent (2026-11-06). A page the file holds
        # more than once is summarized once (repeats.py).
        "fold_repeated_pages": ("bool", False),
        # The stages sent through the provider's batch queue: half the price,
        # and each round takes as long as the queue takes (usually under an
        # hour, at most a day). From BATCHABLE_STAGES.
        "batch_stages": ("list[str]", False),
        # The queue is used only for a task whose pre-paid estimate is at least
        # this many dollars, so an ordinary demand stays as fast as it was and
        # a very large file costs half. Absent: every task of the firm's.
        "batch_over_usd": ("float", False),
    },
    "inputs": None,  # {key: {path, sha256}}: INPUT_KEYS plus each variant's files
    # Optional. {format name: {pre_suit: {...}, litigation: {...}}}: an
    # attorney's own demand format, chosen by the attorney row's ``format``
    # key. Each variant has the ``variants`` shape.
    "formats": None,
}
VARIANT_KEYS = {
    "skeleton": "str",
    "house_reference": "str",
    "headings": "list[str]",
    "re_required": "list[str]",
    "re_one_of": "list[str]",
    "mail_line": "str?",
    "banner": "bool",
    "forbidden": "list[str]",
    "re_vs": "bool",
}
#: Optional variant keys (absent = the firm's house layout, Doug's format). A
#: ``numbered`` layout is an attorney's own format (Craig Ashton's, 2026-10-14):
#: a RE table, centered banner lines, a lead heading, roman-numbered sections,
#: its own footer. ``footer_markers`` overrides ``format.footer_markers`` for
#: the variant; ``required_leads`` are the bold-lead terms the letter must carry.
OPTIONAL_VARIANT_KEYS = {
    "layout": "str",
    "banner_lines": "list[str]",
    "lead_heading": "str",
    "footer_markers": "list[str]",
    "required_leads": "list[str]",
    # The boxed layout (house_boxed.py, the firm's best-practice letter of
    # 2026-11-10): its sign-off, the banner box's policy-limits title and
    # statute line, the C.C.P. 999.1 box (title, label lines and the deadline
    # line, each with {date} / {expires} / {days} slots), the letterhead's San
    # Francisco office (one authored value), the line under the title
    # ("Attorneys for Claimant {client}"), and the days to respond.
    "valediction": "str",
    "banner_title": "str",
    "banner_statute": "str",
    "box_title": "str",
    "box_lines": "list[str]",
    "box_deadline": "str",
    "sf_office": "str",
    "sign_for": "str",
    "response_days": "int",
}
#: What each non-house layout must author.
LAYOUT_REQUIRED = {
    "numbered": ("lead_heading", "footer_markers"),
    "boxed": (
        "lead_heading",
        "footer_markers",
        "valediction",
        "banner_title",
        "banner_statute",
        "box_title",
        "box_deadline",
        "sf_office",
    ),
}
#: The stages a firm may batch. Transcription and the two summary stages are
#: one independent call per page or chunk; the drafting stages read each
#: other's output and the audit's cache design needs live calls.
BATCHABLE_STAGES = ("vision", "digest", "condense")
LAYOUTS = ("house", "numbered", "boxed")
#: THE ONE PLACE a layout's former name is still accepted: ``boxed`` had another
#: until 2026-12-30, held here as its sha256. Only a firm's saved
#: ``demand-firm.yaml`` may still say it, and only for one release: once every
#: firm's file says ``boxed``, delete this map and ``layout_name``.
FORMER_LAYOUTS = {"cbecfdcdcafed9d48ca44a465cb9b7ae563eade3808a66fc004f32dfc9d99146": "boxed"}
VARIANTS = ("pre_suit", "litigation")
ATTORNEY_KEYS = ("signer", "title", "initials")
#: ``format``: the name of an entry in the optional ``formats`` section. Absent,
#: the attorney's demands take the firm's default format (``variants``).
#: ``bar_number``: printed after the name in the boxed signature block when
#: no attorney roster is installed (an installed roster's bar number wins).
#: ``script``: the name the boxed script signature line prints, when it is
#: not the signer (the roster's letters name wins when one is installed).
OPTIONAL_ATTORNEY_KEYS = ("format", "bar_number", "script")
#: Optional top-level sections: present or absent, never misspelled.
OPTIONAL_SECTIONS = ("formats",)


class DemandConfigError(FirmConfigError):
    """The demand inputs are missing, malformed, or do not match their pins."""


def layout_name(saved: Any) -> Any:
    """The present name of a layout a settings file names; anything else as it is."""
    if not isinstance(saved, str):
        return saved
    return FORMER_LAYOUTS.get(hashlib.sha256(saved.encode("utf-8")).hexdigest(), saved)


def _present_layouts(data: dict[str, Any]) -> dict[str, Any]:
    """A valid file's settings with every variant's layout under its present
    name, so no reader of a loaded firm ever meets a former one."""

    def variants(body: dict[str, Any]) -> dict[str, Any]:
        return {n: {**v, "layout": layout_name(v["layout"])} if "layout" in v else v for n, v in body.items()}

    out = {**data, "variants": variants(data["variants"])}
    if "formats" in data:
        out["formats"] = {name: variants(body) for name, body in data["formats"].items()}
    return out


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "str":
        return isinstance(value, str) and bool(value.strip())
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "list[str]":
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if kind == "map":
        return isinstance(value, dict)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "str?":
        return isinstance(value, str)
    return False


def _shape(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return ["top level must be a map"]
    out = [f"{s}: unknown section (closed key set)" for s in data if s not in SCHEMA]
    for section, keys in SCHEMA.items():
        body = data.get(section)
        if section in OPTIONAL_SECTIONS and section not in data:
            continue
        if not isinstance(body, dict):
            out.append(f"{section}: required section missing or not a map")
            continue
        if keys is None:  # a free-keyed map, checked by its own rules
            continue
        out += [f"{section}.{k}: unknown key (closed key set)" for k in body if k not in keys]
        for key, (kind, required) in keys.items():
            if key not in body:
                if required:
                    out.append(f"{section}.{key}: required")
            elif not _type_ok(body[key], kind):
                out.append(f"{section}.{key}: expected {kind}")
    return out


def _batch_levers(levers: dict[str, Any]) -> list[str]:
    """The batch-queue levers: only batchable stages, and a line only where a
    stage is named for it to apply to."""
    out = [
        f"levers.batch_stages: `{stage}` is not a batchable stage {list(BATCHABLE_STAGES)}"
        for stage in levers.get("batch_stages") or []
        if stage not in BATCHABLE_STAGES
    ]
    if float(levers.get("batch_over_usd") or 0) < 0:
        out.append("levers.batch_over_usd: must be >= 0")
    if "batch_over_usd" in levers and not levers.get("batch_stages"):
        out.append("levers.batch_over_usd: names a line for the batch queue, but levers.batch_stages names no stage")
    return out


def _semantics(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("per_job_cap_usd", "monthly_budget_usd", "usd_per_million_chars", "usd_per_scanned_page"):
        if float(data["budget"][key]) <= 0:
            out.append(f"budget.{key}: must be > 0")
    if float(data["budget"]["usd_drafting_fixed"]) < 0:
        out.append("budget.usd_drafting_fixed: must be >= 0")
    levers = data["levers"]
    if not 20_000 <= levers["chunk_chars"] <= 200_000:
        out.append("levers.chunk_chars: expected 20000..200000 (dense records truncate above about 120K)")
    if not 1 <= levers["concurrency"] <= 8:
        out.append("levers.concurrency: expected 1..8")
    out += _batch_levers(levers)
    scan = data["premise"]["scan"]
    for cls, pats in scan.items():
        if not (isinstance(pats, list) and pats and all(isinstance(p, str) for p in pats)):
            out.append(f"premise.scan.{cls}: expected a non-empty list of regex")
            continue
        for p in pats:
            try:
                re.compile(p)
            except re.error as exc:
                out.append(f"premise.scan.{cls}: invalid regex {p!r} ({exc})")
    out += [f"premise.fail_on: {c!r} is not a premise.scan class" for c in data["premise"]["fail_on"] if c not in scan]
    for p in data["selection"]["exclude_folder_patterns"] + list(data["selection"].get("exclude_name_patterns") or []):
        try:
            re.compile(p)
        except re.error as exc:
            out.append(f"selection: invalid regex {p!r} ({exc})")
    out += [
        f"selection.exclude_name_sha256: {h!r} is not a 64-hex sha256"
        for h in data["selection"].get("exclude_name_sha256") or []
        if not re.fullmatch(r"[0-9a-f]{64}", h)
    ]
    out += _variants(data)
    out += [f"inputs.{k}: required" for k in INPUT_KEYS if k not in data["inputs"]]
    for key, entry in data["inputs"].items():
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "sha256"}
            or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256")))
        ):
            out.append(f"inputs.{key}: expected {{path, sha256}} with a 64-hex sha256")
        elif Path(str(entry["path"])).is_absolute() or ".." in Path(str(entry["path"])).parts:
            out.append(f"inputs.{key}.path: must be relative to the inputs directory")
    return out


def _variant_problems(where: str, v: Any, inputs: dict[str, Any]) -> list[str]:
    if not isinstance(v, dict):
        return [f"{where}: expected a map"]
    out = [f"{where}.{k}: required" for k in VARIANT_KEYS if k not in v]
    out += [
        f"{where}.{k}: unknown key (closed key set)"
        for k in v
        if k not in VARIANT_KEYS and k not in OPTIONAL_VARIANT_KEYS
    ]
    if out:
        return out
    kinds = {**VARIANT_KEYS, **OPTIONAL_VARIANT_KEYS}
    out += [f"{where}.{k}: expected {kinds[k]}" for k in v if not _type_ok(v[k], kinds[k])]
    out += [f"{where}.{k}: names no entry in inputs" for k in ("skeleton", "house_reference") if v[k] not in inputs]
    layout = layout_name(v.get("layout", "house"))
    if layout not in LAYOUTS:
        out.append(f"{where}.layout: expected one of {list(LAYOUTS)}")
    else:
        out += [f"{where}.{k}: required for the {layout} layout" for k in LAYOUT_REQUIRED.get(layout, ()) if k not in v]
    return out


def _variant_set(where: str, body: Any, inputs: dict[str, Any]) -> list[str]:
    if not isinstance(body, dict):
        return [f"{where}: expected a map of variants"]
    out = [] if "pre_suit" in body else [f"{where}.pre_suit: required"]
    for name, v in body.items():
        if name not in VARIANTS:
            out.append(f"{where}.{name}: unknown variant (expected {list(VARIANTS)})")
        else:
            out += _variant_problems(f"{where}.{name}", v, inputs)
    return out


def _attorney_problems(who: str, a: Any, formats: dict[str, Any]) -> list[str]:
    keys = set(ATTORNEY_KEYS) | set(OPTIONAL_ATTORNEY_KEYS)
    if not isinstance(a, dict) or not set(ATTORNEY_KEYS) <= set(a) <= keys:
        return [
            f"attorneys.{who}: expected {{signer, title, initials}} and optionally format, bar_number, each a string"
        ]
    out = [
        f"attorneys.{who}.{k}: expected a non-empty string" for k in ("signer", "title") if not _type_ok(a[k], "str")
    ]
    # Initials may be empty: an attorney whose demands carry no typist line.
    if not isinstance(a["initials"], str):
        out.append(f"attorneys.{who}.initials: expected a string (empty for no initials line)")
    if isinstance(a["title"], str) and re.sub(r"\{client\}", "", a["title"]).count("{"):
        out.append(f"attorneys.{who}.title: the only placeholder a title may carry is {{client}}")
    if "bar_number" in a and not re.fullmatch(r"[A-Za-z0-9-]+", str(a["bar_number"])):
        out.append(f"attorneys.{who}.bar_number: expected letters, digits or dashes")
    if "format" in a and a["format"] not in formats:
        out.append(f"attorneys.{who}.format: {a['format']!r} names no entry in formats")
    return out


def _variants(data: dict[str, Any]) -> list[str]:
    inputs = data["inputs"]
    out = _variant_set("variants", data["variants"], inputs)
    formats = data.get("formats") or {}
    for name, body in formats.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", str(name)):
            out.append(f"formats.{name}: a format name is lowercase letters, digits and underscores")
        out += _variant_set(f"formats.{name}", body, inputs)
    for who, a in data["attorneys"].items():
        out += _attorney_problems(who, a, formats)
    return out


def validate(data: Any) -> list[str]:
    """Every problem as ``section.key: message``; empty means valid. Shape
    first: the semantic checks assume the shape."""
    problems = _shape(data)
    return problems or _semantics(data)


@dataclass(frozen=True)
class DemandFirm:
    root: Path
    data: dict[str, Any] = field(default_factory=dict)

    def get(self, section: str, key: str) -> Any:
        return self.data[section][key]

    def model(self, stage: str) -> str:
        return str(self.data["models"][stage])

    def input_path(self, key: str) -> Path:
        if key in ("skeleton", "house_reference"):
            key = self.variant[key]
        return self.root / str(self.data["inputs"][key]["path"])

    def text(self, key: str) -> str:
        return self.input_path(key).read_text(encoding="utf-8")

    @property
    def variant_name(self) -> str:
        if "_variant" not in self.data:
            raise DemandConfigError("no demand variant selected for this job")
        return str(self.data["_variant"])

    @property
    def variant(self) -> dict[str, Any]:
        return self.variants_for(self.attorney)[self.variant_name]

    def variants_for(self, attorney: dict[str, str] | None) -> dict[str, Any]:
        """The variants an attorney's demands are written in: their own format
        when the attorney row names one, else the firm's default."""
        fmt = (attorney or {}).get("format")
        return self.data["formats"][fmt] if fmt else self.data["variants"]

    @property
    def attorney(self) -> dict[str, str]:
        return dict(self.data.get("_attorney") or {})

    def attorney_for(self, name: str | None) -> dict[str, str] | None:
        key = " ".join(str(name or "").split()).casefold()
        rows = {" ".join(k.split()).casefold(): v for k, v in self.data["attorneys"].items()}
        return rows.get(key) if key else None

    @property
    def figure(self) -> int | None:
        """The request's demand figure in cents (``terms.demand_figure``);
        None is a policy-limits demand."""
        got = self.data.get("_figure")
        return int(got) if got is not None else None

    def select(self, variant: str, attorney: dict[str, str], figure: int | None = None) -> "DemandFirm":
        data = {**self.data, "_variant": variant, "_attorney": attorney, "_figure": figure}
        return DemandFirm(root=self.root, data=data)

    @property
    def firm_domains(self) -> tuple[str, ...]:
        return tuple(d.lower().lstrip("@") for d in self.data["privilege"]["firm_domains"])

    @property
    def consumer_domains(self) -> tuple[str, ...]:
        return tuple(d.lower().lstrip("@") for d in self.data["privilege"]["consumer_domains"])


def check_pins(root: Path, data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key, entry in data["inputs"].items():
        p = root / str(entry["path"])
        if not p.is_file():
            out.append(f"inputs.{key}: {entry['path']} is not in {root}")
            continue
        got = hashlib.sha256(p.read_bytes()).hexdigest()
        if got != entry["sha256"]:
            out.append(f"inputs.{key}: {entry['path']} sha256 {got[:12]} does not match the pin {entry['sha256'][:12]}")
    return out


FIRM_FILE: FirmFile[DemandFirm] = FirmFile(
    env=ENV_DIR,
    default=DEFAULT_DIR,
    name=CONFIG_NAME,
    error=DemandConfigError,
    validate=lambda data, _path: validate(data),
    build=lambda root, data: DemandFirm(root=root, data=_present_layouts(data)),
    missing="{path} not found (set {env} or deliver vaults/<slug>/demand/); no built-in firm",
    check=lambda root, data: check_pins(root, data),
)
resolve_dir = FIRM_FILE.resolve
load = FIRM_FILE.load


def main(argv: list[str] | None = None) -> int:
    """``python -m tasks.demand.firm <dir>``: the provisioning validator."""
    return FIRM_FILE.main(
        argv,
        usage="usage: python -m tasks.demand.firm <demand inputs dir>",
        ok=lambda firm: (
            f"{firm.root / CONFIG_NAME}: OK ({firm.get('firm', 'slug')}, {len(firm.data['inputs'])} inputs pinned, {len(firm.data['variants'])} variant(s), {len(firm.data.get('formats') or {})} attorney format(s), {len(firm.data['attorneys'])} attorney(s) mapped)"
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
