"""The held-file report (``workrunner_adapters.stock_hidden``): what hidden data each Word file the library
already holds still carries, read only, codes and counts only. Its seat script runs here as the seat runs it (the
jobs python, ``-I``, the definition's sources on standard input), on a library built in the test."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from test_library_clean import HIDDEN, dirty

from jobs.firmbase import library_clean
from workrunner_adapters import stock_hidden as H


def _installed(spec: Path, entries: list[dict], copies: dict[str, bytes]) -> None:
    raw = json.dumps({"schema_version": 1, "entries": entries, "superseded": []}).encode()
    (spec / "library" / "files").mkdir(parents=True)
    (spec / "library" / "accepted.json").write_bytes(raw)
    for sha, data in copies.items():
        (spec / "library" / "files" / f"{sha}.docx").write_bytes(data)
    manifest = {"library_ledger": {"library/accepted.json": {"sha256": hashlib.sha256(raw).hexdigest()}}}
    (spec / "manifest.json").write_text(json.dumps(manifest))


def _entry(file_id: str, sha: str, contract: str = "example") -> dict:
    return {"kind": "memo", "attorney": None, "file_id": file_id, "version": "filed", "sha256": sha,
            "contract": contract, "accepted_by": f"smd:from-firm-filing:{file_id}",
            "accepted_at": "2026-12-20T10:00:00Z", "replaces": None}  # fmt: skip


class _Seat:
    """The seat's root call, run here: the script under ``python -I -c``, its payload on standard input."""

    def __init__(self, spec: Path) -> None:
        self.layout = {"SPECS": str(spec), "JOBS_PYTHON": sys.executable}

    def _root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(argv, input=stdin, capture_output=True, check=False)  # noqa: S603 - the test seat


def test_the_report_names_each_held_file_with_hidden_data_by_codes_and_counts_only(tmp_path: Path) -> None:
    bad, good = dirty(), library_clean(dirty("header"))
    a, b = hashlib.sha256(bad).hexdigest(), hashlib.sha256(good).hexdigest()
    _installed(tmp_path, [_entry("f-1", a), _entry("f-base", b, "styles"), _entry("f-3", "e" * 64)], {a: bad, b: good})
    got = H.read(_Seat(tmp_path), H.sources())
    assert (got["ok"], got["held"], got["missing"]) == (True, 2, 1), got
    lines = H.lines(got)
    assert lines[-1] == "STOCKHIDDENCHECKED 2 1 1"
    (line,) = [x for x in lines if x.startswith("STOCKHIDDEN ")]
    props = {x.split()[1]: x.split()[2] for x in lines if x.startswith("STOCKHIDDENPROPS ")}
    assert {"title": "1", "creator": "1", "keywords": "1", "description": "1"}.items() <= props.items(), props
    assert "STOCKHIDDENPROPS_IN_BODY 0 NOT_IN_BODY 1" in lines
    kind, fid, codes, changes, comments = line.split()[1:]
    assert (kind, fid) == ("memo", "f-1") and changes.startswith("changes=") and comments == "comments=1"
    assert {"comments", "document_variables_template_or_mail_merge"} <= set(codes.split(","))
    assert int(changes.split("=")[1]) >= 2
    assert HIDDEN not in "\n".join(lines) and "Ivy" not in "\n".join(lines)


def test_a_property_value_the_words_also_hold_is_counted_in_body(tmp_path: Path) -> None:
    import io
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(dirty()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in src.infolist():
            raw = src.read(info.filename)
            if info.filename == "word/document.xml":  # the title's value, also in the words (split across runs)
                raw = raw.replace(
                    b"</w:body>",
                    b'<w:p><w:r><w:t>quillon  VARROW</w:t></w:r><w:r><w:t xml:space="preserve"> 4417</w:t></w:r></w:p></w:body>',
                )
            out.writestr(info, raw)
    data = buf.getvalue()
    sha = hashlib.sha256(data).hexdigest()
    _installed(tmp_path, [_entry("f-1", sha)], {sha: data})
    lines = H.lines(H.read(_Seat(tmp_path), H.sources()))
    assert "STOCKHIDDENPROPS_IN_BODY 1 NOT_IN_BODY 0" in lines
    assert HIDDEN not in "\n".join(lines) and "quillon" not in "\n".join(lines).casefold()


def test_the_report_counts_a_base_whose_field_shows_a_matter_value(tmp_path: Path) -> None:
    from test_library_clean import _footer_showing

    shows, plain = _footer_showing(dirty(), HIDDEN), _footer_showing(dirty(), "Firm words")
    a, b = hashlib.sha256(shows).hexdigest(), hashlib.sha256(plain).hexdigest()
    _installed(tmp_path, [_entry("f-1", a, "styles"), _entry("f-2", b)], {a: shows, b: plain})
    lines = H.lines(H.read(_Seat(tmp_path), H.sources()))
    assert "STOCKHIDDENSHOWS base field_text 1 shows_removed_data 1" in lines
    assert "STOCKHIDDENSHOWS example field_text 1 shows_removed_data 0" in lines
    assert HIDDEN not in "\n".join(lines)


def test_the_report_reads_its_definition_from_a_git_ref_and_says_when_it_cannot_read(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[4]
    assert H.sources("HEAD", repo) == H.sources()  # the committed definition is the one this python imports
    assert H.lines({"ok": False, "error": "ledger_unreadable"}) == ["STOCKHIDDEN unread ledger_unreadable"]
    empty = H.read(_Seat(tmp_path / "none"), H.sources())
    assert H.lines(empty) == [
        "STOCKHIDDENPROPS_IN_BODY 0 NOT_IN_BODY 0",
        "STOCKHIDDENSHOWS base field_text 0 shows_removed_data 0",
        "STOCKHIDDENSHOWS example field_text 0 shows_removed_data 0",
        "STOCKHIDDENCHECKED 0 0 0",
    ]
