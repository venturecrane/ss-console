"""Real papers into the neutral case shape, the key template, the image check, and a run over a directory of cases.

The PDF tests build tiny papers with pymupdf itself (a pleading-style page with
a line-number column, and a page that is only an image with a stamp on it) and
skip where pymupdf is not installed; everything else runs on the standard
library.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import margins
from workrunner.ports.model import ModelReply
from workrunner_adapters import real_case, rehearse
from workrunner_adapters.case_folder import CaseFolderDoorway

CASES = Path(__file__).resolve().parents[2] / "packs" / "law_ca" / "tests" / "cases"
REQUEST = "State the name of each person who saw the INCIDENT, and the address and telephone number of each."
CAPTION = [
    "SUPERIOR COURT OF THE STATE OF CALIFORNIA",
    "COUNTY OF ALDER",
    "ROWAN PELL, Plaintiff, v. TESSALY FREIGHT, INC.",
]


def _pleading_pdf(path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for n in range(1, 29):
        page.insert_text((40, 60 + n * 24), str(n), fontsize=10)
    split = REQUEST.split()
    words = [*CAPTION, "", "SPECIAL INTERROGATORY NO. 1:", " ".join(split[:9]), " ".join(split[9:])]
    for i, line in enumerate(words):
        if line:
            page.insert_text((100, 60 + (i + 1) * 24), line, fontsize=11)
    page.insert_text((150, 770), "DEFENDANT'S SPECIAL INTERROGATORIES, SET ONE - 1", fontsize=9)
    scan = doc.new_page(width=612, height=792)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 100, 130), False)
    pix.clear_with(230)
    scan.insert_image(scan.rect, pixmap=pix)
    scan.insert_text((400, 40), "FILED BY THE CLERK", fontsize=8)  # a stamp over a picture: still a scan
    doc.save(path)
    doc.close()


def _build(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "Discovery"
    src.mkdir(parents=True)
    _pleading_pdf(src / "Special Interrogatories Set One.pdf")
    (src / "notes.txt").write_text("not a paper")
    out = tmp_path / "case"
    line = real_case.build(
        tmp_path / "src",
        out,
        matter="M-1",
        ask="responses please",
        client="Rowan Pell",
        parties=["plaintiff=Rowan Pell", "defendant=Tessaly Freight, Inc."],
    )
    assert line == {
        "built": "case",
        "files": 1,
        "pages": 2,
        "text_pages": 1,
        "scan_pages": 1,
        "unreadable": 0,
        "attachments": 0,
        "skipped": 1,
        "skipped_by_type": {".txt": 1},
        "msg_skipped": 0,
    }
    return out


def test_a_pleading_page_keeps_its_text_and_an_image_page_is_rendered(tmp_path: Path) -> None:
    case = _build(tmp_path)
    pages = case / "files" / "f01" / "pages"
    assert sorted(p.name for p in pages.iterdir()) == ["1.txt", "2.scan"]
    assert (case / "files" / "f01" / "source.pdf").is_file()
    meta = json.loads((case / "files" / "f01" / "meta.json").read_text())
    assert meta["folder"] == "Discovery" and meta["pages"] == 2
    text = margins.page_text((pages / "1.txt").read_text())
    assert f"SPECIAL INTERROGATORY NO. 1: {REQUEST}" in text  # the line-number column and the footer are gone
    assert not any(f" {n} " in f" {text} " for n in range(2, 29))


def test_the_doorway_serves_a_rendered_page_as_its_image_and_no_text(tmp_path: Path) -> None:
    case = _build(tmp_path)
    doorway = CaseFolderDoorway(case)
    assert doorway.read("page_text", {"matter": "M-1", "file": "f01", "page": 2}) == {"text": None}
    image = doorway.read("page_image", {"matter": "M-1", "file": "f01", "page": 2})
    assert image["extension"] == "png"
    # A page WITH a text layer is rendered too: a form's checked boxes show only on the image (R2).
    text_page = doorway.read("page_image", {"matter": "M-1", "file": "f01", "page": 1})
    assert text_page["extension"] == "png" and base64.b64decode(text_page["data_b64"]).startswith(b"\x89PNG")
    assert doorway.read("files", {"matter": "M-1"})[0]["pages"] == 2


def test_the_key_template_names_the_scan_pages_and_what_to_fill(tmp_path: Path) -> None:
    case = _build(tmp_path)
    assert real_case.key_template(case) == {"key_template": "case", "files": 1}
    todo = json.loads((case / "key.todo.json").read_text())
    assert todo["files"][0]["scan_pages"] == [2]
    assert set(todo["owed_sets"][0]["requests"][0]) == {"number", "page", "first_words", "read_from_scan"}
    assert {p["name"] for p in todo["record_parties"] if p["client"]} == {"Rowan Pell"}


def test_a_word_file_is_one_page_whose_last_line_survives_the_footer_rule(tmp_path: Path) -> None:
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("SPECIAL INTERROGATORY NO. 1:")
    document.add_paragraph("State the date of the INCIDENT, which was October 12, 2025")  # ends in a number
    document.save(str(tmp_path / "set.docx"))
    pages = tmp_path / "pages"
    pages.mkdir()
    assert real_case.extract_docx(tmp_path / "set.docx", pages) == (1, 0)
    assert margins.page_text((pages / "1.txt").read_text()).endswith("October 12, 2025")


def test_the_text_layer_rule() -> None:
    assert not real_case.usable_text_layer("FILED " * 20, 0.0)  # a stamp or a header alone
    assert real_case.usable_text_layer("word " * 60, 0.0)
    assert not real_case.usable_text_layer("word " * 60, 0.9)  # a picture with a little text over it
    assert real_case.usable_text_layer("word " * 200, 0.9)


class _Answers:
    """A model that answers the image check, with what it was shown."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.unusable = ""

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        return ModelReply(content={"finish": self.answer}, cost_micros=0, usage={"input_tokens": 1})


def test_the_image_check_passes_only_on_the_exact_code() -> None:
    assert real_case.check_image(_Answers("AB CD 1234"), b"png", "ABCD1234")["ok"]
    wrong = real_case.check_image(_Answers("ABCD1235"), b"png", "ABCD1234")
    assert not wrong["ok"] and wrong["code"] == "wrong_answer"


def test_the_image_check_sends_its_page_as_an_image_block(tmp_path: Path) -> None:
    pytest.importorskip("pymupdf")
    image = real_case._code_image("ABCD1234")
    assert image.startswith(b"\x89PNG")
    fake = tmp_path / "fake.py"
    fake.write_text(
        "import json, sys\n"
        f"open({str(tmp_path / 'stdin.json')!r}, 'w').write(sys.stdin.read())\n"
        "print(json.dumps({'type': 'result', 'result': json.dumps({'finish': 'WXYZ9999'})}))\n"
    )
    from workrunner_adapters.model_cli import CliModel

    model = CliModel(command=f"{sys.executable} {fake}", kept=lambda idem_key, ref: image)
    assert real_case.check_image(model, image, "ABCD1234")["code"] == "wrong_answer"
    sent = json.loads((tmp_path / "stdin.json").read_text())["message"]["content"]
    assert [b["type"] for b in sent].count("image") == 1


def test_cases_mode_runs_every_case_writes_the_result_file_and_reports_no_key(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    for name in ("01_special_interrogatories_22", "08_nothing_served"):
        shutil.copytree(CASES / name, cases / name)
    out = tmp_path / "result.jsonl"
    argv = [
        "--cases",
        str(cases),
        "--step",
        "read_served",
        "--compare-key",
        "--result-out",
        str(out),
        "--timeout-s",
        "60",
    ]
    # Every case ends as its key expects: the command exits 0.
    assert rehearse.main([*argv, "--state", str(tmp_path / "state-1")]) == 0
    # A case with no key: the scripted model cannot answer it, so it ends could-not-run, the run goes on,
    # and the command exits non-zero.
    shutil.copytree(CASES / "06_party_spelled_differently", cases / "99_no_key")
    (cases / "99_no_key" / "key.json").unlink()
    assert rehearse.main([*argv, "--state", str(tmp_path / "state-2")]) == 1
    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert [line.get("case") for line in lines[:3]] == [
        "01_special_interrogatories_22",
        "08_nothing_served",
        "99_no_key",
    ]
    assert lines[0]["compare"]["failing"] == [] and lines[0]["requests"] == 22
    assert lines[1]["outcome"] == {"kind": "question", "code": "served_missing"}
    assert lines[2]["compare"] == "no_key" and lines[2]["outcome"]["kind"] == "could_not_run"
    summary = lines[3]["summary"]
    assert (summary["cases"], summary["read"], summary["question"], summary["could_not_run"]) == (3, 1, 1, 1)
    assert all(isinstance(line["wall_s"], float) for line in lines[:3])
    assert set(summary["wall_s_per_case"]) == {line["case"] for line in lines[:3]}


def test_the_module_imports_with_the_standard_library_alone() -> None:
    # Import it in a fresh interpreter where pymupdf and python-docx cannot be imported at all.
    probe = (
        "import sys; sys.modules['pymupdf'] = None; sys.modules['docx'] = None; "
        "import workrunner_adapters.real_case as m; print(callable(m.build))"
    )
    operator = Path(__file__).resolve().parents[2]
    done = subprocess.run(  # noqa: S603 - argv is this interpreter and a fixed probe; no shell
        [sys.executable, "-c", probe], cwd=operator, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0 and done.stdout.strip() == "True", done.stderr


def _email_with(tmp: Path, attachment: tuple[str, bytes] | None) -> bytes:
    from email.message import EmailMessage

    message = EmailMessage()
    message["Subject"], message["Date"] = "served papers", "Mon, 05 Oct 2026 09:00:00 -0700"
    message.set_content("attached")
    if attachment is not None:
        message.add_attachment(attachment[1], maintype="application", subtype="pdf", filename=attachment[0])
    message.add_attachment(b"picture", maintype="image", subtype="jpeg", filename="photo.jpg")
    return message.as_bytes()


def test_papers_attached_to_saved_emails_become_files_and_skips_are_counted_by_type(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    pdf = tmp_path / "made.pdf"
    _pleading_pdf(pdf)
    src = tmp_path / "src" / "Mail"
    src.mkdir(parents=True)
    (src / "From opposing counsel.eml").write_bytes(
        _email_with(tmp_path, ("Special Interrogatories.pdf", pdf.read_bytes()))
    )
    (src / "Saved.msg").write_bytes(b"not opened here")
    (src / "scan.jpg").write_bytes(b"x")
    line = real_case.build(tmp_path / "src", tmp_path / "case", matter="M-1", ask="a", client="Rowan Pell", parties=[])
    meta = json.loads((tmp_path / "case" / "files" / "f01" / "meta.json").read_text())
    assert (meta["name"], meta["folder"], meta["date"]) == (
        "Special Interrogatories.pdf",
        "Mail/From opposing counsel.eml",
        "2026-10-05",
    )
    assert line["files"] == 1 and line["attachments"] == 1 and pymupdf is not None
    assert line["skipped_by_type"][".jpg"] == 1 and line["skipped_by_type"]["attachment .jpg"] == 1
    if importlib.util.find_spec("extract_msg") is None:
        assert line["msg_skipped"] == 1  # never silently: the summary and the command's stderr both say so
