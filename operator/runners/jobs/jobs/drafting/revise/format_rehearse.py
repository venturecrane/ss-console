"""The $0 rehearsal of a format-only revision, on real inputs, against an answer key.

Law 18: nothing runs first on a client seat. This runs the seat's own code
(``format_ask.validate`` and ``format_only``, ``format_run.upfront``,
``unsupported``, ``make_one``, ``pages_held``) with an answer key standing in
for the model, as ``rehearse.py`` does for a wording revision, and no write::

    python -m jobs.drafting.revise.format_rehearse \\
        --request request.txt      # the attorney's email
        --base filed.docx          # the document as filed
        --key answer-key.json      # {"items": [...]} in format_ask's shape
        [--hand hand.docx]         # the change as a person made it: must meet the same keys
        [--out DIR]

In the same pass it plants three controls, each of which must be refused: the
change with one word altered (the word proof), the base with a tracked
insertion, and a PDF in place of the base. It exits 0 only when the case
passes and every control is refused.

    python -m jobs.drafting.revise.format_rehearse --replay DIR

The recognition replay: ``DIR/<case>/request.txt``, ``ask.json`` (the model's
answer as recorded) and ``label`` (``format`` or ``wording``, by hand). It
passes only when no request labelled ``wording`` is called formatting-only.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from ..outcome import DraftingFailed, DraftingHold
from . import checks, format_ask as fa, format_keys as fk, format_run as fr, words

PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _rewrite(blob: bytes, part: str, fn: Any) -> bytes:
    """``blob`` with one part's text passed through ``fn``."""
    src = zipfile.ZipFile(io.BytesIO(blob))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            data = src.read(info.filename)
            out.writestr(info, fn(data.decode("utf-8")).encode("utf-8") if info.filename == part else data)
    return buf.getvalue()


def plant_word(blob: bytes) -> bytes:
    """One letter of the first word in the body changed."""

    def one(xml: str) -> str:
        return re.sub(r"(<w:t(?: [^>]*)?>)(\s*)(\w)", lambda m: m.group(1) + m.group(2) + ("Q" if m.group(3) != "Q" else "Z"),
                      xml, count=1)  # fmt: skip

    return _rewrite(blob, "word/document.xml", one)


def plant_tracked(blob: bytes) -> bytes:
    """A tracked insertion of one word in the first paragraph."""
    ins = '<w:ins w:id="9001" w:author="control" w:date="2026-01-01T00:00:00Z"><w:r><w:t>planted</w:t></w:r></w:ins>'
    return _rewrite(blob, "word/document.xml", lambda xml: re.sub(r"(<w:p[ >][^>]*>|<w:p>)", r"\1" + ins, xml, count=1))


def _case(request: str, base: Path, key: dict[str, Any], out: Path, how: tuple[str, float, str]) -> dict[str, Any]:
    """The seat's own path on the base; the outcome and, when filed, the record. ``how``: (class, size, body)."""
    cls, size, body = how
    try:
        ask = fa.validate(key, request)
    except fa.FormatAskError as exc:
        return {"outcome": "key_refused", "why": str(exc)}
    if not fa.format_only(ask, request):
        return {"outcome": "not_format_only", "residue": fa.residue_problems(fa.residue(request, ask.items))}
    try:
        fr.upfront(ask)
        why = fr.unsupported(base.read_bytes(), ask.layout())
        if why:
            return {"outcome": "held", "why": f"{fr.UNSUPPORTED}: {why}"}
        rec = fr.make_one(base, out / "out" / base.name, ask, cls, size, body)
        fr.pages_held(base.name, ask.layout().get(fk.PAGE_LIMIT), rec)
    except DraftingHold as exc:
        return {"outcome": "held", "why": str(exc)}
    except DraftingFailed as exc:
        return {"outcome": "failed", "why": str(exc)}
    return {"outcome": "filed" if rec["out"] else "unchanged", **rec}


def _controls(request: str, base: Path, key: dict[str, Any], made: Path | None, work: Path) -> dict[str, bool]:
    """Each planted control and whether it was refused."""
    blob = base.read_bytes()
    ask = fa.validate(key, request)
    got: dict[str, bool] = {}
    if made is not None:
        got["one_word_changed"] = bool(words.same_words(blob, plant_word(made.read_bytes())))
    tracked = work / "tracked.docx"
    tracked.write_bytes(plant_tracked(blob))
    got["tracked_insertion"] = fr.unsupported(tracked.read_bytes(), ask.layout()) is not None
    got["pdf_base"] = fr.unsupported(PDF, ask.layout()) is not None
    return got


def rehearse(
    request: str, base: Path, key: dict[str, Any], *, hand: Path | None = None, out: Path | None = None,
    cls: str = "mediation_brief", size: float = 12.0, body: str = "auto",
) -> dict[str, Any]:  # fmt: skip
    work = out or Path(tempfile.mkdtemp(prefix="format-rehearse-"))
    work.mkdir(parents=True, exist_ok=True)
    case = _case(request, base, key, work, (cls, size, body))
    made = Path(case["out"]) if case.get("out") else None
    controls = _controls(request, base, key, made, work) if case["outcome"] not in ("key_refused",) else {}
    report: dict[str, Any] = {"case": case, "controls": controls}
    if hand is not None and case["outcome"] == "filed":
        keys = {k: v for k, v in fk.edits(fa.validate(key, request).layout()).items() if k in case["made"]}
        report["hand"] = checks.check_docx(hand, keys, size, 0, cls, letter=case.get("letter", False), base=base)
    report["ok"] = (
        case["outcome"] == "filed" and all(controls.values()) and len(controls) == 3 and not report.get("hand")
    )
    (work / "format-rehearsal.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def replay(folder: Path) -> dict[str, Any]:
    """Every saved request's recorded answer through ``format_only``, against its hand label."""
    rows = []
    for case in sorted(p for p in folder.iterdir() if p.is_dir()):
        request = (case / "request.txt").read_text(encoding="utf-8")
        label = (case / "label").read_text(encoding="utf-8").strip()
        try:
            only = fa.format_only(fa.validate(json.loads((case / "ask.json").read_text(encoding="utf-8")), request),
                                  request)  # fmt: skip
        except fa.FormatAskError:
            only = False  # a refused answer walks as a wording revision
        rows.append({"case": case.name, "label": label, "format_only": only})
    wrong = [r["case"] for r in rows if r["label"] == "wording" and r["format_only"]]
    missed = [r["case"] for r in rows if r["label"] == "format" and not r["format_only"]]
    return {"rows": rows, "wording_called_format": wrong, "format_missed": missed, "ok": not wrong}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="jobs.drafting.revise.format_rehearse", description=(__doc__ or "").split("\n\n")[0]
    )
    ap.add_argument("--request", type=Path)
    ap.add_argument("--base", type=Path)
    ap.add_argument("--key", type=Path)
    ap.add_argument("--hand", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--class", dest="cls", default="mediation_brief")
    ap.add_argument("--body", choices=fr.BODIES, default="auto", help="letter: salutation to closing")
    ap.add_argument("--replay", type=Path, help="a folder of saved requests with hand labels")
    a = ap.parse_args(argv)
    if a.replay is not None:
        rep = replay(a.replay)
        n = len(rep["rows"])
        print(f"{n} request(s); wording called formatting-only: {len(rep['wording_called_format'])}; "
              f"formatting missed: {len(rep['format_missed'])}")  # fmt: skip
        for c in rep["wording_called_format"]:
            print(f"  WRONG {c}")
        print("REPLAY OK" if rep["ok"] else "REPLAY REFUSED")
        return 0 if rep["ok"] else 1
    if not (a.request and a.base and a.key):
        ap.error("--request, --base and --key are required without --replay")
    rep = rehearse(a.request.read_text(encoding="utf-8"), a.base, json.loads(a.key.read_text(encoding="utf-8")),
                   hand=a.hand, out=a.out, cls=a.cls, body=a.body)  # fmt: skip
    case = rep["case"]
    print(f"case: {case['outcome']} {case.get('why') or ', '.join(case.get('made') or [])}")
    if case.get("out"):
        print(f"  pages before {case.get('pages_before')}, after {case.get('pages_after')}")
    for name, refused in rep["controls"].items():
        print(f"  control {name}: {'refused' if refused else 'NOT REFUSED'}")
    for p in rep.get("hand") or []:
        print(f"  hand file: {p}")
    print("REHEARSAL OK" if rep["ok"] else "REHEARSAL REFUSED")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
