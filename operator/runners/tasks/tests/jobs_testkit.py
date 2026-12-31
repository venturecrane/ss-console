"""Synthetic test data and helpers for the task runner tests.

Nothing here names a firm, a client, a provider, or a matter; every value is
obviously invented (and shaped so gitleaks has nothing to see: no DOB-like or
SSN-like strings beyond the schema's own MM/DD/YYYY).

This is a plain module, not conftest.py, because the CI step runs pytest from
`operator/`, where the name `tests` resolves to `operator/tests/` (a package)
and `from tests.conftest import ...` shadows. pytest puts this directory on
sys.path (no __init__.py, prepend import mode), so `import jobs_testkit`
resolves the same way in CI and on a laptop.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

#: An invented firm config (it lived in tasks/medchron/probes.py, removed 2026-12-12 with the seat's chronology run).
SYNTHETIC_FIRM: dict[str, Any] = {
    "firm": {"slug": "example-firm", "display_name": "Example Firm"},
    "selection": {
        "exclude_folder_classes": [r"(?i)vendor chron", r"(?i)client correspondence", r"(?i)^photos$"],
        "shared_folder_classes": [r"(?i)^emails"],
        "root_pdfs": True,
        "doc_extensions": [".pdf", ".docx", ".doc", ".tif", ".tiff", ".jpg", ".jpeg", ".png"],
    },
    "folders": {"status_suffix_regex": r"(?i)\s*[-]\s*(have|need)\b.*$"},
    "providers": {
        "aliases": [{"match": r"example clinic|ex clinic", "label": "Example Clinic"}],
        "unresolved_label": "(unattributed)",
    },
    "coverage": {
        "exclusions": [
            {"match": r"(?i)retainer|fee agreement", "reason": "engagement document, not a chronology source"},
            {"match": r"(?i)pay stub|salary", "reason": "wage-loss documentation, not a treatment record"},
        ]
    },
    "billing": {"name_patterns": [r"(?i)\bbill", r"(?i)ledger", r"(?i)invoice"], "suspect_amount_cents": 50000000},
    "nonrecord": {"page_classes": [{"name": "INDEX", "patterns": [r"this list is computer generated"]}]},
    "units": {"exclude_name_patterns": [r"(?i)retainer"]},
    "format": {"subsections": ["Medical Diagnoses", "All Other Information"], "font": "Calibri"},
    "delivery": {
        "folder_template": "MEDICAL CHRONOLOGY - {CLIENT} {MM-DD-YY} by Example Operator",
        "chronology_name_template": "{CLIENT} - Medical Chronology {MM-DD-YY}.docx",
        "worksheet_glob": "* - Medical Billing Worksheet *.docx",
    },
    "models": {
        "tiers": {
            "transcription": "claude-sonnet-5",
            "mechanical": "claude-sonnet-5",
            "composition": "claude-opus-5-5",
            "audit": "claude-sonnet-5",
            "judgment": "claude-opus-5-5",
        }
    },
    "levers": {"batch_stages": [], "audit_mode": "image", "cache": True, "compose_max_tokens": 128000},
    "chronology": {"treatment_gap_days": 45, "pre_incident_history": "include"},
    # Invented posture, not any firm's: the cost controls exist here so the seat
    # probes and the tests have a config that satisfies the closed key set.
    "budget": {
        "per_job_cap_usd": 150.0,
        "usd_per_million_chars": 10.0,
        "monthly_budget_usd": 500.0,
        "usd_per_scanned_page": 0.03,
        "usd_per_audit_claim": 0.06,
    },
    "pipeline": {},
}
FIRM_CONFIG = SYNTHETIC_FIRM

PRICING = {
    "_meta": {
        "version": "3",
        "units": "cents per million tokens",
        "multipliers": {"batch": 0.5, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.10},
    },
    "models": {
        "claude-opus-5": {"input_per_million_cents": 500, "output_per_million_cents": 2500},
        "claude-sonnet-5": {"input_per_million_cents": 200, "output_per_million_cents": 1000},
        "claude-haiku-4-5-20251001": {"input_per_million_cents": 80, "output_per_million_cents": 400},
    },
}


def task_yaml(
    data_root: Path, *, joint: bool = False, cap: float | None = None, install_root: Path | None = None
) -> str:
    units = [
        {
            "unit": "alpha",
            "client_name": "Alpha Example",
            "name_token": "Alpha",
            "surname": "Example",
            "dob": "01/01/1970",
            **({"folder_prefix": "/Alpha_Example"} if joint else {}),
        }
    ]
    if joint:
        units.append(
            {
                "unit": "beta",
                "client_name": "Beta Example",
                "name_token": "Beta",
                "surname": "Example",
                "dob": "02/02/1980",
                "folder_prefix": "/Beta_Example",
            }
        )
    body = {
        "slug": "example-matter",
        "matter": {
            "number": "2099-EX-0001",
            "id": "00000000-0000-4000-8000-000000000001",
            "title": "Example v. Example",
        },
        "units": units,
        "incident": {"date": "2026-01-15", "source": "matter_layout"},
        "injuries": "example injury",
        "data_root": str(data_root),
    }
    if cap is not None:
        body["cap_usd"] = cap
    if install_root is not None:
        # The seat shape: controls and ICD tables live in an install-level tree
        # the daemon names, never under the per-task data_root.
        body["install_root"] = str(install_root)
    import yaml

    return yaml.safe_dump(body, sort_keys=False)


def seed_folders(data_root: Path, tops: list[str]) -> None:
    folders = [{"id": f"id-{i}", "name": t, "parentId": None, "path": f"/{t}"} for i, t in enumerate(tops)]
    (data_root / "example-matter" / "folders.json").write_text(json.dumps(folders), encoding="utf-8")


def seed_raw_manifest(data_root: Path, rows: list[dict]) -> None:
    p = data_root / "example-matter" / "raw_manifest.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def calls(data_root: Path) -> list[dict]:
    p = data_root / "calls.jsonl"
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def write_ledger(data_root: Path, unit: str, rows: list[dict]) -> Path:
    p = data_root / "example-matter" / "runs" / unit / "usage-ledger.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    return p


# ---- a seat that never touches a tenant ----------------------------------------
class FakeSeat:
    """Implements tasks.seat.Seat over dicts. `docs` are manifest rows
    (id, name, size, ext, folderId, deleted), `folders` are tree rows
    (id, name, parentId, path), `blobs` map id -> bytes. Mint hands back an
    https URL that encodes the id; fetch writes the blob and honours the
    advertised size, exactly as the real backends do."""

    def __init__(
        self, docs: list[dict], folders: list[dict], blobs: dict[str, bytes], fail_mint: set[str] | None = None
    ) -> None:
        self.docs, self.folders, self.blobs = docs, folders, blobs
        self.fail_mint = fail_mint or set()
        # Ids whose mint succeeds and whose GET 404s: the vendor's index still
        # carries the file row, its storage no longer carries the object. Two
        # of one firm's 196 were in exactly this state on 2026-09-14.
        self.gone: set[str] = set()
        self.mints: list[list[str]] = []
        # ss#2614 upload: folders created and files sent by the runner; a
        # sent file shows in list_files only after `lag` further list calls
        # (the vendor's index lag), and `crash_after` sends raise once the
        # count is reached (a kill mid-upload).
        self.created: list[dict] = []
        self.sent: list[dict] = []
        self.lag = 0
        self.crash_after: int | None = None
        # Review 2026-10-06 (N12): add_file is a POST (the folder record) then
        # a presigned PUT. A name in `post_then_fail` has its POST land -- the
        # row appears in the listing at the mapped size, 0 for the placeholder
        # a failed PUT leaves, the full size when only the response was lost --
        # and then the call raises, so the caller never learns the outcome.
        self.post_then_fail: dict[str, int] = {}
        self._pending: list[tuple[int, dict]] = []
        self._lists = 0
        self.deleted: list[str] = []

    def create_folder(self, matter_id: str, name: str) -> dict:
        fid = f"folder-{len(self.created) + 1}"
        row = {"id": fid, "name": name, "parentId": None, "path": name}
        self.created.append(row)
        self.folders.append(row)
        return {"id": fid}

    def add_file(self, matter_id: str, folder_id: str, name: str, data: bytes) -> dict:
        if self.crash_after is not None and len(self.sent) >= self.crash_after:
            raise RuntimeError("connection dropped mid-upload")
        self.sent.append({"folderId": folder_id, "name": name, "size": len(data)})
        landed = self.post_then_fail.pop(name, None)
        # The vendor splits a filename: `name` carries NO extension and `ext`
        # carries it WITH its leading dot (`seat.normalize_file`; measured on
        # all 356 rows of a live matter 2026-09-24). This fake used to echo the
        # name back whole and put a dotless `ext` beside it, so `present` and
        # `expected` were derived from one string and could not disagree on the
        # axis the real vendor breaks -- ss#2914 held a real delivery for 15
        # hours with every file on the matter, past a suite of 303 green tests.
        stem, dot, tail = name.rpartition(".")
        self._pending.append(
            (
                self._lists + self.lag,
                {
                    "id": f"up-{len(self.sent)}",
                    "name": stem if dot else name,
                    "size": len(data) if landed is None else landed,
                    "ext": f".{tail}" if dot else "",
                    "folderId": folder_id,
                },
            )
        )
        # The bytes as stored (when the whole file landed), so the read-back by
        # hash (proof/readback.py) downloads what was sent; a test plants other
        # bytes here to prove the mismatch is caught.
        if landed is None or landed == len(data):
            self.blobs[f"up-{len(self.sent)}"] = data
        if landed is not None:
            raise RuntimeError("the response was lost after the POST")
        return {"fileId": None}

    def delete_file(self, matter_id: str, file_id: str) -> dict:
        """The update's one delete. Recorded; the row reads deleted next list."""
        self.deleted.append(file_id)
        for d in self.docs:
            if str(d.get("id")) == str(file_id):
                d["deleted"] = True
        return {"href": f"https://fake.invalid/status/{file_id}"}

    def _materialize(self) -> None:
        self._lists += 1
        keep = []
        for due, row in self._pending:
            (self.docs.append(row) if due <= self._lists else keep.append((due, row)))
        self._pending = keep

    def list_files(self, matter_id: str) -> list[dict]:
        self._materialize()
        return [dict(d) for d in self.docs]

    def folder_tree(self, matter_id: str) -> list[dict]:
        return [dict(f) for f in self.folders]

    def mint(self, matter_id: str, file_ids: list[str]) -> list[dict]:
        self.mints.append(list(file_ids))
        out = []
        for fid in file_ids:
            if fid in self.fail_mint or fid not in self.blobs:
                out.append({"id": fid, "error": "not found"})
            else:
                out.append({"id": fid, "url": f"https://fake.invalid/{fid}", "size": len(self.blobs[fid])})
        return out

    def fetch(self, url: str, dest: Path, expected_size: int | None) -> int:
        fid = url.rsplit("/", 1)[1]
        if fid in self.gone:
            # A real httpx error, so the code under test reads the same
            # attribute production hands it rather than a stand-in shape.
            import httpx

            req = httpx.Request("GET", url)
            raise httpx.HTTPStatusError(
                f"Client error '404 Not Found' for url '{url}'", request=req, response=httpx.Response(404, request=req)
            )
        data = self.blobs[fid]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if expected_size and len(data) != expected_size:
            dest.unlink()
            raise RuntimeError(f"size mismatch: got {len(data)}, expected {expected_size}")
        return len(data)


#: Numbers the trailer /ID of each ``make_pdf`` file. MuPDF otherwise writes a
#: fresh random ID on each save, UTF-8 encoded, so its length varied and the
#: same page came out at 881, 884 or 885 bytes. The litigation read lists each
#: file's size in its prompt, so the paid-call golden failed at random (#4041,
#: #4045). Each file still gets its own ID, so two files with the same pages are
#: still different files (the corpus tests dedupe by sha256), but every ID is
#: 32 hex places per half, the length MuPDF's common case writes, so the sizes
#: the goldens pinned do not move.
_PDF_IDS = itertools.count(1)


def make_pdf(pages: list[str]) -> bytes:
    """A real PDF with one text page per string (empty string = no text layer).
    The same pages always give the same SIZE; each call's bytes are its own."""
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    n = next(_PDF_IDS)
    doc.xref_set_key(-1, "ID", f"[<{n:032X}><{n:032X}>]")
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def make_locked_pdf(pages: list[str] | int = 1) -> bytes:
    """A real PDF locked with a user password (AES-256): pymupdf opens it and
    reports needs_pass, an empty password does not authenticate, and touching
    a page raises "document closed or encrypted"; pypdf raises "File has not
    been decrypted". The one locked-file fixture every kind's test uses."""
    import pymupdf

    texts = [""] * pages if isinstance(pages, int) else pages
    doc = pymupdf.open()
    for text in texts:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="not-on-file", owner_pw="owner-only")
    doc.close()
    return data


def doc_row(fid: str, name: str, folder_id: str | None, size: int, ext: str | None = None) -> dict:
    """A listing row as the seat returns it: the NAME carries no extension,
    the extension is its own field (every stage joins them back as name+ext)."""
    if ext is None and "." in name:
        name, suffix = name.rsplit(".", 1)
        ext = "." + suffix
    return {
        "id": fid,
        "name": name,
        "size": size,
        "ext": ext or "",
        "folderId": folder_id,
        "created": None,
        "modified": None,
        "deleted": False,
    }


def seed_seat_files(data_root: Path, seat: "FakeSeat") -> None:
    """What list_matter would write, for tests that start after it."""
    sd = data_root / "example-matter"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "manifest.json").write_text(json.dumps({"documents": seat.docs}), encoding="utf-8")
    (sd / "folders.json").write_text(json.dumps(seat.folders), encoding="utf-8")
