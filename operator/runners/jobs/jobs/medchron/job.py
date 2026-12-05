"""The job envelope: everything about ONE requested chronology package that is
not firm posture. Authored by the requesting skill (slice 7) or the Captain-side
skill today, read by the driver, never inferred.

The envelope is where the incident date lives. The pipeline used to take it
three ways (required env, optional env with a silent pre-incident defect, and
argv); the driver supplies it uniformly from here, with its source recorded so
the limitations section can say where the date came from.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DOB_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
# The full `_iso_utc` shape, so a bound can never be a bare date that would
# sort before every timestamp on its own day.
CYCLE_BOUND_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
INCIDENT_SOURCES = {"matter_layout", "intake_document", "administrator_request", "record_citation"}
#: The one update kind (2026-10-13): the new records go INTO the delivered
#: chronology, which comes back as one complete document, every delivered entry
#: carried byte-identical. The older append grain (a standalone package of only
#: the named documents) is what a job WITHOUT this block still means.
UPDATE_INTO = "delivered_chronology"
FILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class JobError(ValueError):
    """The envelope is missing something the run needs. Never filled in."""


@dataclass(frozen=True)
class Unit:
    unit: str  # the slug the pipeline uses for this client
    client_name: str  # rendered into the document title and folder name
    name_token: str  # matches folder/file names
    surname: str
    dob: str  # MM/DD/YYYY, the identity check's anchor
    folder_prefix: str | None = None  # joint matters: this client's folder


@dataclass(frozen=True)
class UpdateSpec:
    """An update into the delivered chronology. `chronology_file_id` names the
    delivered document when the requester's skill read it off the matter;
    absent, the runner finds the newest one by the firm's own file name."""

    into: str
    chronology_file_id: str | None = None


@dataclass(frozen=True)
class Job:
    path: Path
    slug: str
    matter_number: str
    matter_id: str
    matter_title: str
    units: list[Unit]
    incident_date: str  # YYYY-MM-DD
    incident_source: str  # one of INCIDENT_SOURCES
    injuries: str  # the plain-words injury list the filter stage reads
    cap_usd: float | None  # None -> firm default
    data_root: Path
    # Where the install-level artifacts live: the scanned-page classifier's
    # authored control pages (`controls/controls.json` + PDFs) and the vendored
    # ICD tables (`controls/icd/`). On a laptop it IS data_root (one tree per
    # firm, controls beside the matters) and the icd_tables stage fetches the
    # tables into it once. On a seat every job gets a fresh data_root under
    # jobs/<id>/, so the controls would never be there: the daemon points this
    # at the run dir, which the entrypoint pre-seeds from the firm's vault on
    # every boot as a root-owned, read-only tree (provision-customer.sh stages
    # the controls AND the console-vendored ICD tables into that vault). A run
    # never writes here on a seat, and never a matter's bytes anywhere.
    install_root: Path
    allowance_remaining_documents: int | None = None
    # The period's state as the broker read it, stamped fresh before every run
    # and every resume (the daemon re-fetches; the envelope's own copy goes
    # stale the moment another job records cents), so a run that spans a period
    # boundary can say which period it metered against.
    #
    # `allowance_month` stays `YYYY-MM` and is present only when NO billing
    # cycle is authored. When one is, `allowance_cycle_label` carries PROSE for
    # the sentence the agent relays verbatim ("the cycle ending Oct 14") and
    # `allowance_cycle_start`/`_end` carry the machine range. Deliberately three
    # fields and not one overloaded string: a value that is sometimes a parseable
    # month and sometimes a phrase is the shape that makes both readers wrong.
    allowance_pages: int | None = None
    allowance_remaining_pages: int | None = None
    month_pages_used: int | None = None
    month_cents_used: int | None = None
    allowance_month: str | None = None
    allowance_cycle_label: str | None = None
    allowance_cycle_start: str | None = None
    allowance_cycle_end: str | None = None
    selection_overrides: dict[str, Any] = field(default_factory=dict)
    requested_by: str | None = None
    request_ref: str | None = None
    update: UpdateSpec | None = None
    # 2026-10-25: the delivered jobs on this matter still on the volume,
    # newest first, as the daemon (root) found them when it staged an update.
    # The child's uid cannot list the jobs dir (0710), only enter a job dir it
    # is named; ``vision_seed`` and ``email_parents`` read these by path.
    prior_delivered: list[str] = field(default_factory=list)
    # 2026-11-06: ``{unit: {file id: sha256}}``, the source files the delivered
    # chronologies on this matter cite, from their ledger rows (the broker
    # stamps them on an update's envelope). A delivered job dir is wiped 72
    # hours after delivery; this record is not (``prior_reading.cited_sources``).
    delivered_cited: dict[str, dict[str, str]] = field(default_factory=dict)
    # 2026-11-17: ``{file id: sha256}``, every file a delivered job on this
    # matter filed and proved (the broker stamps it on an update's envelope).
    # An update retires a delivered worksheet, records review or review notes
    # only while its bytes still hash to this (``stages/update_supersede``).
    delivered_files: dict[str, str] = field(default_factory=dict)
    # 2026-11-17: every client a delivered chronology on this matter was for
    # (``client_name``, ``surname``, ``folder_prefix``), stamped by the broker on
    # an update: a one-unit update on a joint matter scopes its billing refresh
    # by them (``stages/billing_update``). Never a date of birth.
    matter_clients: list[dict[str, str]] = field(default_factory=list)
    # 2026-12-02: ``{unit: "omit" | "include"}``, the admin-pages form each
    # delivered chronology on this matter was written in, from its ledger row
    # (the broker stamps it on an update). An update writes its new entries in
    # the delivered form (``medchron/form``); a unit absent here is `include`.
    delivered_forms: dict[str, str] = field(default_factory=dict)
    # 2026-12-02: SMD's redo of the delivered job named here, in the current
    # form (``redo_form``, root only; the broker checked it names a delivered
    # row for this matter and client). The one RUN ``list_matter`` lets onto a
    # matter that holds a delivered chronology; it files to a new dated folder.
    redo_of: str | None = None
    # A redo only: the broker's answer, read by the lane at every run start,
    # to "has a newer chronology been delivered on this matter since?":
    # ``none``, a job id, or ``unknown`` (``redo.newer``; render holds on
    # anything but ``none``).
    redo_newer: str = "unknown"
    # A redo only: the delivered document's pages, measured by ``redo_form``
    # before the submit. ``render`` holds a redo whose new document runs over
    # ``redo.PAGES_SHARE`` of them, or when this is not on record.
    redo_pages_before: int | None = None
    # A redo only (``redo_form --hold-before-file``): rendered and reviewed,
    # then held before ``upload`` until SMD releases it (``redo_release``).
    redo_hold_before_file: bool = False
    # A request covering more than one accident (two matters, two dates of
    # loss): every other incident date, YYYY-MM-DD (``incident.dates``).
    # ``incident_date`` stays the one the rest of the pipeline reads.
    other_incident_dates: list[str] = field(default_factory=list)

    @property
    def incident_dates(self) -> list[str]:
        """Every incident date of the request, sorted, ``incident_date`` among them."""
        return sorted({self.incident_date, *self.other_incident_dates} - {""})

    @property
    def joint(self) -> bool:
        return len(self.units) > 1

    def unit(self, name: str) -> Unit:
        for u in self.units:
            if u.unit == name:
                return u
        raise JobError(f"unit {name!r} is not on this job ({[u.unit for u in self.units]})")


def _req(d: dict[str, Any], key: str, where: str) -> Any:
    if key not in d or d[key] in (None, ""):
        raise JobError(f"{where}.{key}: required")
    return d[key]


def _opt_nonneg_int(d: dict[str, Any], key: str) -> int | None:
    """An optional count the broker stamped. Absent is None (a laptop run);
    present and malformed is a refusal, never a coerced zero, because a zero
    remainder and an unknown remainder mean opposite things to the limits."""
    value = d.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise JobError(f"job.{key}: must be a non-negative integer")
    return value


def _period_fields(data: dict[str, Any]) -> dict[str, str | None]:
    """Validate the four period fields and return them as `Job` kwargs.

    Split out of `parse` so the function-size ratchet keeps tightening: the
    ratchet only ever moves down, and a validator is the easiest place for a
    function to quietly sprawl.

    `MONTH_RE` is deliberately UNCHANGED and still rejects `2026-9`. The cycle
    label is a SEPARATE field rather than a widened month, so this validator
    never has to decide whether a string is a date or a phrase -- which is the
    ambiguity that makes both readers wrong.
    """
    month = data.get("allowance_month")
    if month is not None and not (isinstance(month, str) and MONTH_RE.match(month)):
        raise JobError("job.allowance_month: expected YYYY-MM")
    label = data.get("allowance_cycle_label")
    if label is not None and not (isinstance(label, str) and 0 < len(label) <= 60):
        raise JobError("job.allowance_cycle_label: expected a short phrase")
    for key in ("allowance_cycle_start", "allowance_cycle_end"):
        bound = data.get(key)
        if bound is not None and not (isinstance(bound, str) and CYCLE_BOUND_RE.match(bound)):
            raise JobError(f"job.{key}: expected YYYY-MM-DDTHH:MM:SS.mmmZ")
    start, end = data.get("allowance_cycle_start"), data.get("allowance_cycle_end")
    if start is not None and end is not None and not start < end:
        raise JobError("job.allowance_cycle_start: must be before allowance_cycle_end")
    return {
        "allowance_month": str(month) if month is not None else None,
        "allowance_cycle_label": str(label) if label is not None else None,
        "allowance_cycle_start": str(start) if start is not None else None,
        "allowance_cycle_end": str(end) if end is not None else None,
    }


def stamp_period(doc: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Write the broker's period state into a job.yaml document.

    The inverse of what `parse` reads back, and kept beside it so the two cannot
    drift. `month` carries PROSE once a billing cycle is authored, so it is
    stamped as a LABEL and never as `allowance_month` -- which stays `YYYY-MM`
    and is present only in the unanchored case, where it always was. A field that
    is sometimes a parseable month and sometimes a phrase is the shape that makes
    both readers wrong.
    """
    doc["allowance_pages"] = int(state.get("allowance") or 0)
    doc["allowance_remaining_pages"] = int(state.get("remaining") or 0)
    doc["month_pages_used"] = int(state.get("pages_used") or 0)
    doc["month_cents_used"] = int(state.get("cents_used") or 0)
    if state.get("cycle_anchored"):
        doc["allowance_cycle_label"] = str(state.get("month") or "")
        doc.pop("allowance_month", None)
    elif state.get("month"):
        doc["allowance_month"] = str(state["month"])
    for src, dst in (("cycle_start", "allowance_cycle_start"), ("cycle_end", "allowance_cycle_end")):
        if state.get(src):
            doc[dst] = str(state[src])
    return doc


def parse_update(data: dict[str, Any], units: list[Unit]) -> UpdateSpec | None:
    """The `update` block, or None. Refused, never repaired: an update the
    runner cannot place would either re-read the whole file or file a second
    chronology beside the first, and both are worse than a refusal."""
    raw = data.get("update")
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.get("into") != UPDATE_INTO:
        raise JobError(f"job.update.into: expected {UPDATE_INTO!r}")
    fid = raw.get("chronology_file_id")
    if fid is not None and not (isinstance(fid, str) and FILE_ID_RE.match(fid)):
        raise JobError("job.update.chronology_file_id: expected a document id")
    if len(units) != 1:
        raise JobError("job.update: an update into a delivered chronology names exactly one client")
    named = (data.get("selection") or {}).get("include_file_ids") if isinstance(data.get("selection"), dict) else None
    if not isinstance(named, list) or not named:
        raise JobError("job.update: selection.include_file_ids must name the documents to read")
    return UpdateSpec(into=UPDATE_INTO, chronology_file_id=fid)


def _parse_units(data: dict[str, Any]) -> list[Unit]:
    raw_units = _req(data, "units", "job")
    if not isinstance(raw_units, list) or not raw_units:
        raise JobError("job.units: at least one unit is required")
    units: list[Unit] = []
    for i, u in enumerate(raw_units):
        where = f"job.units[{i}]"
        if not isinstance(u, dict):
            raise JobError(f"{where}: must be a map")
        dob = str(_req(u, "dob", where))
        if not DOB_RE.match(dob):
            raise JobError(f"{where}.dob: expected MM/DD/YYYY")
        units.append(
            Unit(
                unit=str(_req(u, "unit", where)),
                client_name=str(_req(u, "client_name", where)),
                name_token=str(_req(u, "name_token", where)),
                surname=str(_req(u, "surname", where)),
                dob=dob,
                folder_prefix=u.get("folder_prefix"),
            )
        )
    if len({u.unit for u in units}) != len(units):
        raise JobError("job.units: unit slugs must be unique")
    return units


def parse(data: Any, *, path: Path) -> Job:
    if not isinstance(data, dict):
        raise JobError(f"{path}: top level must be a map")
    matter = _req(data, "matter", "job")
    if not isinstance(matter, dict):
        raise JobError("job.matter: must be a map")
    incident = _req(data, "incident", "job")
    if not isinstance(incident, dict):
        raise JobError("job.incident: must be a map")
    date = str(_req(incident, "date", "job.incident"))
    if not DATE_RE.match(date):
        raise JobError("job.incident.date: expected YYYY-MM-DD")
    source = str(_req(incident, "source", "job.incident"))
    if source not in INCIDENT_SOURCES:
        raise JobError(f"job.incident.source: expected one of {sorted(INCIDENT_SOURCES)}")
    others = incident.get("dates") or []
    if not isinstance(others, list) or not all(DATE_RE.match(str(d)) for d in others):
        raise JobError("job.incident.dates: expected a list of YYYY-MM-DD")
    units = _parse_units(data)
    if len(units) > 1 and any(not u.folder_prefix for u in units):
        raise JobError("job.units: a joint matter needs folder_prefix on every unit")
    cap = data.get("cap_usd")
    if cap is not None and (not isinstance(cap, (int, float)) or cap <= 0):
        raise JobError("job.cap_usd: must be a positive number when present")
    allowance = _opt_nonneg_int(data, "allowance_remaining_documents")
    period = _period_fields(data)
    data_root = data.get("data_root")
    if not data_root:
        raise JobError("job.data_root: required (the durable data root outside any repo)")
    install_root = data.get("install_root") or str(data_root)
    if not isinstance(install_root, str):
        raise JobError("job.install_root: must be a path when present")
    return Job(
        path=path,
        slug=str(_req(data, "slug", "job")),
        matter_number=str(_req(matter, "number", "job.matter")),
        matter_id=str(_req(matter, "id", "job.matter")),
        matter_title=str(matter.get("title") or ""),
        units=units,
        incident_date=date,
        incident_source=source,
        injuries=str(data.get("injuries") or ""),
        cap_usd=float(cap) if cap is not None else None,
        data_root=Path(str(data_root)).expanduser(),
        install_root=Path(install_root).expanduser(),
        allowance_remaining_documents=allowance,
        allowance_pages=_opt_nonneg_int(data, "allowance_pages"),
        allowance_remaining_pages=_opt_nonneg_int(data, "allowance_remaining_pages"),
        month_pages_used=_opt_nonneg_int(data, "month_pages_used"),
        month_cents_used=_opt_nonneg_int(data, "month_cents_used"),
        **period,
        selection_overrides=dict(data.get("selection") or {}),
        requested_by=data.get("requested_by"),
        request_ref=data.get("request_ref"),
        update=parse_update(data, units),
        prior_delivered=[str(x) for x in data.get("prior_delivered") or [] if _JOB_ID.match(str(x))],
        delivered_cited=_delivered_cited(data.get("delivered_cited")),
        delivered_files=_delivered_cited({"_": data.get("delivered_files")}).get("_", {}),
        delivered_forms=_delivered_forms(data.get("delivered_forms")),
        matter_clients=[
            {k: str(c[k]) for k in ("client_name", "surname", "folder_prefix") if c.get(k)}
            for c in data.get("matter_clients") or []
            if isinstance(c, dict) and c.get("client_name")
        ],
        redo_of=str(data["redo_of"]) if _JOB_ID.match(str(data.get("redo_of") or "")) else None,
        redo_newer=_redo_newer(data.get("redo_newer")),
        redo_pages_before=_opt_nonneg_int(data, "redo_pages_before") or None,
        redo_hold_before_file=data.get("redo_hold_before_file") is True,
        other_incident_dates=sorted({str(d) for d in others} - {date}),
    )


def _redo_newer(raw: Any) -> str:
    """``none``, a job id, else ``unknown`` (``Job.redo_newer``)."""
    got = str(raw or "")
    return got if got == "none" or _JOB_ID.match(got) else "unknown"


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _delivered_cited(raw: Any) -> dict[str, dict[str, str]]:
    """``delivered_cited`` as the broker wrote it; anything not a
    ``{unit: {id: sha256}}`` pair is dropped (a source not proven the same is
    read, never assumed)."""
    out: dict[str, dict[str, str]] = {}
    for unit, files in (raw if isinstance(raw, dict) else {}).items():
        kept = {str(k): str(v) for k, v in (files if isinstance(files, dict) else {}).items() if _SHA256.match(str(v))}
        if kept:
            out[str(unit)] = kept
    return out


#: The admin-pages forms a delivered chronology can be in (``config.ADMIN_PAGES_FORMS``).
DELIVERED_FORMS = ("include", "omit")


def _delivered_forms(raw: Any) -> dict[str, str]:
    """``delivered_forms`` as the broker wrote it: ``{unit: form}``; a value
    that is not a known form is dropped, so that unit reads as `include`."""
    return {str(u): str(f) for u, f in (raw if isinstance(raw, dict) else {}).items() if f in DELIVERED_FORMS}


#: A unit's usage ledger, under ``<data_root>/<slug>/runs/<unit>/``.
USAGE_LEDGER = "usage-ledger.jsonl"
#: The job-wide ledger for paid calls made before a unit is known.
ORPHAN_LEDGER = "usage-ledger-orphan.jsonl"


def usage_ledgers(job: Job) -> list[Path]:
    """The usage ledgers this job's budget counts, and nothing else: one per
    unit of the job plus the orphan ledger, under the job's own data_root. The
    driver's cap and the spend a lane records (``jobs/spend.py``) both read
    this list, so a copy of a ledger elsewhere under the job dir (a rehearsal's
    ``rehearsal/<stamp>/data/``) is never the job's spend."""
    slug_dir = job.data_root / job.slug
    return [slug_dir / "runs" / u.unit / USAGE_LEDGER for u in job.units] + [job.data_root / ORPHAN_LEDGER]


_JOB_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def load(job_dir: Path) -> Job:
    path = Path(job_dir) / "job.yaml"
    if not path.is_file():
        raise JobError(f"{path}: not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise JobError(f"{path}: not valid YAML ({exc})") from exc
    return parse(data, path=path)
