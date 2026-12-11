"""`render` and `file`: the deliverables as the firm's files, checked, then onto
the matter in a dated folder of their own, read back by name and size.

The demand is rendered into the firm's own house file and ``format_check``
must pass before anything is written to the matter (the laptop's filing script
refused the same way, engagements #159). The upload is the one filing into a
new dated folder (``jobs/filing.file_into_new_folder``, the chronology's upload
stage's own), so the demand job inherits every lesson it paid for: the folder
id recorded before the first file, a send recorded as it happens so a lagging
vendor list can never cause a second copy, a folder of the same name that this
job did not create left untouched and the delivery numbered past it, and the
read-back that composes the vendor's name and extension (ss#2914).
Then ``prove``: every filed file downloaded by its id and its sha256 compared
with the bytes built, before the job may say delivered (2026-10-13).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from records_contract import file_marks

from .. import filing
from ..proof.readback import READBACK_PAUSE_SECONDS
from . import format_check, house, house_crabtree, house_numbered, plain_docx

UNIT = "demand"


class FormatRefused(RuntimeError):
    def __init__(self, fails: list[str]) -> None:
        self.fails = fails
        super().__init__("; ".join(fails))


def names(firm: Any, job: Any, date_stamp: str) -> dict[str, str]:
    ctx = {"date": date_stamp, "matter_number": job.matter_number, "job": job.job_id[-6:]}
    d = firm.data["delivery"]
    return {
        "folder": d["folder_template"].format(**ctx),
        "gap_audit": d["gap_audit_name_template"].format(**ctx),
        "coverage": d["coverage_report_name_template"].format(**ctx),
    }


def front_keys(firm: Any) -> tuple[str, ...]:
    """The selected format's front-matter keys (the firm's house format when
    no variant is selected)."""
    if "_variant" not in firm.data:
        return house.FRONT_KEYS
    if firm.variant.get("layout") == "numbered":
        return house_numbered.FRONT_KEYS
    if firm.variant.get("layout") == "crabtree":
        return house_crabtree.FRONT_KEYS
    return house.front_keys(bool(firm.variant.get("re_vs")))


def render_demand(
    firm: Any,
    draft_md: str,
    out_dir: Path,
    client_label: str,
    reference: Path | None = None,
    *,
    example: Path | None = None,
) -> tuple[Path, str, list[str]]:
    """The house file, its attorney notes, and the format check's notes.
    Raises FormatRefused when the file is off-format: nothing is filed.

    ``reference`` is the file the job's resolver answer names
    (``library_pick.pick_reference``); None is the pinned reference, as before.

    ``example`` is the firm's own finished demand (``library_pick.pick_example``):
    the letter takes its format from it (tables, cell alignment, spacing, the
    signature block, the initials, the exhibit heading), and a letter that
    still differs from it is refused. There is no letter without one: our
    house template is never the format on its own (2026-12-09).

    The layout is the responsible attorney's format (``firm.variant``). The
    title may name the client (``Attorney for {client}``): it is filled from
    ``client_label``, the matter record's own client name, never the model's."""
    fmt, v, who = firm.data["format"], firm.variant, firm.attorney
    ref = reference if reference is not None else firm.input_path("house_reference")
    author = firm.get("firm", "display_name")
    title = who["title"].replace("{client}", client_label)
    # The expiry on a business day, in the banner and the closing sentence
    # alike (house.business_day_expiry); the move is told to the attorney.
    if v.get("layout") == "crabtree":
        # The deadline is code's: thirty days after the letter, on a business day.
        draft_md, expiry_notes = house_crabtree.settle_expiry(draft_md, int(v.get("response_days") or 30))
    else:
        draft_md, expiry_notes = house.business_day_expiry(draft_md)
    if v.get("layout") == "crabtree":
        path, notes = house_crabtree.render(
            draft_md,
            ref,
            out_dir,
            variant=v,
            signature=fmt["firm_signature"],
            signer=who["signer"],
            signer_title=title,
            author=author,
            client_label=client_label,
            initials=who["initials"],
            bar_number=str(who.get("bar_number") or ""),
            script=str(who.get("script") or ""),
            figure=firm.figure,
        )
    elif v.get("layout") == "numbered":
        path, notes = house_numbered.render(
            draft_md,
            ref,
            out_dir,
            variant=v,
            signature=fmt["firm_signature"],
            signer=who["signer"],
            signer_title=title,
            author=author,
            client_label=client_label,
            initials=who["initials"],
        )
    else:
        path, notes = house.render(
            draft_md,
            ref,
            out_dir,
            signature=fmt["firm_signature"],
            signer_title=title,
            author=author,
            client_label=client_label,
            signer=who["signer"],
            initials=who["initials"],
            mail_line=v["mail_line"],
            litigation=bool(v.get("re_vs")),
        )
    res = format_check.check(
        path,
        signature=fmt["firm_signature"],
        signer_title=title,
        footer_markers=list(v.get("footer_markers") or fmt["footer_markers"]),
        variant=format_check.Variant.from_config(v),
        signer=who["signer"],
        initials=who["initials"],
    )
    if not res.ok:
        raise FormatRefused(res.fails)
    follow_example(path, example)
    return path, notes, [*expiry_notes, *res.notes]


def follow_example(path: Path, example: Path | None) -> None:
    """The letter rewritten in the format of the firm's own finished demand, or
    FormatRefused naming each place it still differs. Raises without one."""
    from ..firmbase import example_apply
    from ..firmbase.example_format import FormatUnreadable

    if example is None:
        raise FormatRefused(["no finished demand of the firm's was chosen to take the format from"])
    try:
        made, left = example_apply.follow(path.read_bytes(), example.read_bytes())
    except FormatUnreadable as exc:
        raise FormatRefused([f"the firm's finished demand cannot be read: {exc}"]) from None
    if left:
        raise FormatRefused([f"differs from the firm's own demand: {d}" for d in left])
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(made)
    tmp.replace(path)


def render_plain(md: str, out_dir: Path, name: str, author: str) -> Path:
    return plain_docx.render(md, out_dir / name, title=name.rsplit(".", 1)[0], author=author)


def write_manifest(out_dir: Path, folder: str, files: list[tuple[str, Path]]) -> list[dict[str, Any]]:
    """``files`` are (role, path). The role (demand, gap_audit, attorney_notes,
    coverage_report) is the code-authored label the wake carries instead of a
    file name."""
    manifest = []
    for role, p in files:
        data = filing.ready_file(p)  # a Word file with no mark of ours (filing.ready_file)
        manifest.append(
            {
                "name": p.name,
                "role": role,
                "folder": folder,
                "local_path": str(p),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        )
    (out_dir / "upload_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def file_to_matter(
    data: Path,
    seat: Any,
    matter_id: str,
    log: Callable[[str], None],
    *,
    pause: float = READBACK_PAUSE_SECONDS,
) -> dict[str, Any]:
    """File ``data/out/demand`` into a new dated folder. Returns the delivery
    record; ``exit`` 0 is read back complete, 2 is short after the retries (the
    files may still be materializing), 1 is a refusal."""
    said: list[str] = []

    def _log(line: str) -> None:
        said.append(line)
        log(line)

    code = filing.file_into_new_folder(lambda: seat, matter_id, data, UNIT, _log, pause=pause)
    delivery_path = data / "runs" / UNIT / "delivery.json"
    delivery = json.loads(delivery_path.read_text(encoding="utf-8")) if delivery_path.is_file() else {}
    # The upload stage's own last sentence is the reason (every numbered
    # folder name already taken, local bytes changed, no folder id, an empty
    # manifest; a same-name folder it did not create is no longer one, the
    # stage numbers past it): one exit code covers all four, so the caller
    # must not guess which.
    return {"exit": code, "said": said[-1] if said else "", **delivery}


def marked_reason(rec: dict[str, Any], coded: bool = True) -> str:
    """The reason for a filing that stopped on a mark of ours (``filing.EXIT_MARKED``): the filing's own
    ``internal_mark_in_file:`` line, naming the file and where the mark sits; without its code when the
    caller writes it (``coded=False``)."""
    said = str(rec.get("said") or "").removeprefix(f"{file_marks.CODE}: ")
    said = said or "a Word file carries a mark of ours"
    return f"{file_marks.CODE}: {said}" if coded else said


#: The filing's exits a wait never resolves: a send whose outcome is unknown,
#: and a record older than the ``sent`` flag. The upload never sends either
#: name again, so a person reads the folder (review 2026-12-04: both were
#: reported as a short read-back).
UNRESOLVED = frozenset({filing.EXIT_SEND_UNKNOWN, filing.EXIT_PRE_FLAG})


def unresolved(code: int) -> str:
    """The upload stage's own sentence for an exit in :data:`UNRESOLVED`
    (``stages/upload.EXITS``), else "" (filed, refused, or short)."""
    from ..stages.upload import EXITS

    return EXITS[code][1] if code in UNRESOLVED else ""


def prove(
    data: Path,
    seat: Any,
    matter_id: str,
    rec: dict[str, Any],
    manifest: list[dict[str, Any]],
    log: Callable[[str], None],
    *,
    pause: float | None = None,
) -> dict[str, Any]:
    """The read-back half of the proof block, by file id, size and sha256
    (2026-10-13: name and size alone read a same-length wrong file as
    delivered). The upload stage is being taught to prove each row itself
    (``proven``, ``file_id``, ``sha256`` on ``delivery.json``); when every
    manifest row already carries that, it is used as it stands. Otherwise this
    downloads and hashes each file here, so the demand and drafting jobs never
    depend on which side landed first. Raises ``ReadbackShort`` (a lag;
    resumable) or ``ReadbackMismatch`` (the bytes there are not ours)."""
    from ..proof import readback

    rows = {str(f.get("name")): f for f in (rec.get("files") or [])}
    folder_id = str(rec.get("folder_id") or "")
    files = []
    for m in manifest:
        r = rows.get(str(m["name"])) or {}
        if not (r.get("proven") is True and r.get("file_id") and r.get("sha256") == m["sha256"]):
            files = []
            break
        files.append({"name": m["name"], "file_id": str(r["file_id"]), "size": int(m["bytes"]), "sha256": m["sha256"]})
    if files:
        log(f"read-back proven by the upload stage: {len(files)} file(s) by id, size and sha256")
        return {"readback": "confirmed", "folder_id": folder_id, "files": files}
    expected = [{"name": m["name"], "sha256": m["sha256"], "bytes": m["bytes"]} for m in manifest]
    kw: dict[str, Any] = {} if pause is None else {"pause": pause}
    return readback.confirm_files(seat, matter_id, folder_id, expected, data / "readback", log=log, **kw)


def out_dir(data: Path) -> Path:
    d = data / "out" / UNIT
    d.mkdir(parents=True, exist_ok=True)
    return d
