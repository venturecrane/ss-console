"""The Lead's own commands on a request's folder, through the workspace's older functions. All invented."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from control.reasoners import REHEARSAL_ENV, InRehearsal
from control.tests.workspace_world import KIND, Workspace, lay
from control.workspace import home, lead, tools

pymupdf = pytest.importorskip("pymupdf", reason="the PDF library is the jobs venv's")
pytest.importorskip("jobs.drafting.exhibits", reason="the jobs runner is the jobs venv's")

MINE = (
    "HARBOR CLINIC - OFFICE VISIT\nPatient: Avery Testerman   DOB: 03/14/1981\nDate of service: 0{n}/1{n}/2025\n"
    "Chief complaint: neck pain and low back pain after a fall from a ladder at the boat shed.\n"
    "Plan: physical therapy twice a week, follow up in six weeks. Visit note {n}.\n"
)


class Seat:
    """The seat's reads, by name."""

    def __init__(self, **says: Any) -> None:
        self.says, self.asked = says, list[tuple[str, dict[str, Any]]]()

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append((op, args))
        got = self.says.get(op, {"ok": False, "error": "unknown_op"})
        return got(args) if callable(got) else got


def pulls(files: dict[str, bytes]) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def pull(args: dict[str, Any]) -> dict[str, Any]:
        shas = {}
        for fid, name in args["files"].items():
            (Path(args["dest"]) / name).write_bytes(files[fid])
            shas[fid] = hashlib.sha256(files[fid]).hexdigest()
        return {"ok": True, "sha256": shas}

    return pull


def paper(*pages: str) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((50, 72), text, fontsize=10)
    return doc.tobytes()


class Desk:
    """A request in the Lead's hands, on a workspace of its own."""

    def __init__(self, tmp: Path, **says: Any) -> None:
        self.w = Workspace(tmp, lay())
        self.w.root = tmp / "workrunner" / "control"
        self.one = "R-1"
        self.p = home.Pass(self.w.root, self.one)
        self.p.save(step=home.LEAD, matter_id="mx-1", signer="pat", signer_name="Pat Quill", token="t")
        self.home = self.p.home
        listed = [{"id": "f-1", "name": "chart.pdf", "ext": ".pdf"}]
        home.write_json(self.home / "case-files" / "listing.json", listed)
        self.seat = Seat(**says)
        self.at = tools.Desk(self.w.root, self.seat, 4.0)

    def run(self, verb: str, *rest: str) -> int:
        return tools.main([verb, self.one, *rest], self.at)

    def shelve(self, name: str, data: bytes) -> None:
        path = self.home / "library" / KIND / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    people = {"ok": True, "clients": [{"name": "Avery Testerman", "birth_date": "1981-03-14", "other_names": []}]}
    files = {"f-1": paper(MINE.format(n=1), MINE.format(n=2))}
    return Desk(tmp_path, client_names=people, pull_files=pulls(files))


def last(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out.strip().splitlines()[-1]


def test_a_verb_runs_only_while_the_request_is_the_leads(desk: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    for step in (home.HELD, home.CHECK, home.IDLE):
        desk.p.save(step=step)
        assert desk.run("fetch", "f-1") == 1
        assert last(capsys) == f"FETCH {desk.one} {tools.NOT_THE_LEADS}"
    assert not desk.seat.asked


def _text_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The jobs venv's own reader of a page's text, where this venv has none."""
    try:
        import pypdf  # noqa: F401 - only whether it is there  # pyright: ignore[reportMissingImports]
    except ImportError:

        class Reader:
            def __init__(self, path: str) -> None:
                self.pages = [type("P", (), {"extract_text": p.get_text})() for p in pymupdf.open(path)]

        monkeypatch.setitem(sys.modules, "pypdf", type("pypdf", (), {"PdfReader": Reader}))


def test_a_file_is_fetched_and_its_pages_saved_and_read(
    desk: Desk, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _text_layer(monkeypatch)
    assert desk.run("fetch", "f-1") == 0
    said = tmp_path / "mine.txt"
    said.write_text("Two grey oars.")
    assert desk.run("save", "f-1", "2", str(said)) == 0
    assert "Two grey oars." in (desk.home / "pages" / "f-1" / "2.txt").read_text()
    assert desk.run("read", "f-1", "1") == 0
    assert "Visit note 1" in (desk.home / "pages" / "f-1" / "1.txt").read_text()
    assert desk.run("read", "f-1") == 1
    assert last(capsys) == f"READ {desk.one} usage"


def test_what_is_kept_once_for_the_workspace_is_reached_from_the_controls_folders(desk: Desk) -> None:
    desk.run("cases", "lamp")
    homes = desk.w.root / "homes"
    for name in tools.SHARED:
        assert (homes / name).resolve() == (desk.w.root.parent / name).resolve()
    assert not (homes / tools.KEEPER).exists()  # none is made where the workspace has none
    (desk.w.root.parent / tools.KEEPER).mkdir()
    desk.run("cases", "lamp")
    assert (homes / tools.KEEPER).is_dir()


def test_a_library_that_cannot_be_read_leaves_the_shelf_as_it_was(desk: Desk) -> None:
    desk.shelve("examples/one.docx", b"an example")
    assert desk.run("library", KIND) == 1
    assert (desk.home / "library" / KIND / "examples" / "one.docx").read_bytes() == b"an example"
    assert not (desk.home / "library.was").exists()


def test_with_no_kind_it_says_what_is_laid(desk: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    desk.shelve("examples/one.docx", b"an example")
    assert desk.run("library") == 0
    assert "one.docx" in capsys.readouterr().out


def test_the_rules_of_a_kind_are_those_of_whoever_signs(desk: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    def rules(args: dict[str, Any]) -> dict[str, Any]:
        Path(args["dest"]).write_text("Dates in full.")
        return {"ok": True}

    desk.seat.says["rules"] = rules
    assert desk.run("rules", KIND) == 0
    assert desk.seat.asked[-1][1]["whose"] == {"key": "pat", "name": "Pat Quill"}
    assert "rules.txt" in capsys.readouterr().out
    assert desk.run("rules", "../..") == 1


# -- exhibits --------------------------------------------------------------------------------------------------


def cover(mark: str, font: str = "Times-Bold", at: float = 300) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    text = f'Exhibit "{mark}"'
    page.insert_text((306 - pymupdf.Font(font).text_length(text, 40) / 2, at), text, fontname=font, fontsize=40)
    page.draw_line((72, 700), (540, 700))
    return doc.tobytes()


def exhibits(desk: Desk) -> dict[str, Any]:
    return json.loads((desk.home / lead.EXHIBITS).read_text())


def words(desk: Desk, mark: str) -> list[str]:
    with pymupdf.open(str(desk.home / "exhibits" / mark / f"Exhibit {mark}.pdf")) as doc:
        return [" ".join(p.get_text().split()) for p in doc]


def test_with_no_cover_on_the_shelf_none_is_drawn(desk: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    desk.run("fetch", "f-1")
    assert desk.run("exhibit", "records", "C", "f-1") == 0
    assert tools.NO_COVER in capsys.readouterr().out
    got = exhibits(desk)
    assert "cover" not in got and [(e["mark"], e["pages"]) for e in got["files"]] == [("C", 2)]
    assert ["Visit note" in w for w in words(desk, "C")] == [True, True]


def test_the_firms_own_cover_opens_it_with_its_mark(desk: Desk) -> None:
    desk.shelve("base/slip.pdf", cover("A"))
    desk.run("fetch", "f-1")
    assert desk.run("exhibit", "records", "C", "f-1") == 0
    assert desk.run("exhibit", "other", "12", "f-1") == 0
    got = exhibits(desk)
    assert got["cover"] == {"path": f"library/{KIND}/base/slip.pdf", "page": 1, "mark": "A"}
    assert [(e["mark"], e["pages"]) for e in got["files"]] == [("C", 3), ("12", 3)]
    assert words(desk, "C")[0] == 'Exhibit "C"' and words(desk, "12")[0] == 'Exhibit "12"'
    path = desk.home / "exhibits" / "C" / "Exhibit C.pdf"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert got["files"][0]["sha256"] == sha
    from workrunner_adapters.result_cites import filed_key

    kept = desk.home / "pages" / filed_key(sha)
    assert sorted(p.stem for p in kept.glob("*.txt")) == ["2", "3"]
    assert "page 2" in (kept / "2.txt").read_text() and "Visit note 1" in (kept / "2.txt").read_text()


def test_the_same_exhibit_built_again_is_recorded_once(desk: Desk) -> None:
    desk.run("fetch", "f-1")
    desk.run("exhibit", "records", "C", "f-1")
    desk.run("exhibit", "records", "C", "f-1:without=2")
    assert [(e["mark"], e["pages"]) for e in exhibits(desk)["files"]] == [("C", 1)]


def test_a_cover_whose_letters_cannot_be_had_is_not_imitated(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    desk.shelve("base/slip.pdf", cover("A"))
    desk.run("fetch", "f-1")
    monkeypatch.setattr(tools, "_letters", lambda *_a: None)
    assert desk.run("exhibit", "records", "C", "f-1") == 1
    assert last(capsys) == f"EXHIBIT {desk.one} {tools.NOT_DRAWN}"
    assert not (desk.home / lead.EXHIBITS).exists()
    assert not (desk.home / "exhibits" / "C" / "Exhibit C.pdf").exists()


def test_a_page_that_only_speaks_of_an_exhibit_is_no_cover(desk: Desk) -> None:
    desk.shelve("base/letter.pdf", paper("See Exhibit A.\n" + "The lamps are grey.\n" * 20))
    assert tools.cover_on_shelf(desk.home) is None


# -- the paid reading ------------------------------------------------------------------------------------------


def test_the_reading_is_begun_once_and_says_how_it_stands(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    begun: list[list[str]] = []

    def start(run: Path, argv: list[str], *_a: Any) -> None:
        run.mkdir(parents=True, exist_ok=True)
        (run / "pid.json").write_text("{}")
        begun.append(argv)

    code: list[int | None] = [None]
    monkeypatch.setattr(tools.runs, "start", start)
    monkeypatch.setattr(tools.runs, "ended", lambda _run: code[0])
    ends = []
    for _ in range(2):
        desk.run("prepare")
        ends.append(last(capsys).split()[-1])
    code[0] = 0
    run = tools.prepare_run_of(desk.p)
    for how in ("continue:prepare.1.2", "failed:no_key"):
        (run / "pid.json").write_text("{}")
        home.write_json(run / "how.json", {"end": how})
        desk.run("prepare")
        ends.append(last(capsys).split()[-1])
    assert ends == ["started", "running", "started", "failed:no_key"]
    assert [a[-2:] for a in begun] == [[tools.IN_ITS_OWN_TIME, desk.one]] * 2


def test_the_matter_is_read_for_the_figure_authored_and_only_while_it_is_in_hand(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters import prepare_matter, still_ours

    seen: dict[str, Any] = {}

    def prepare(row_home: Path, matter_dir: Path, seat: Any, row: dict[str, Any], cap: float, **_more: Any) -> Any:
        gate = still_ours.Gate(seat, row["id"], still_ours.ops_home(row_home), every_s=0)
        gate()
        seen.update(cap=cap, row=row, pulled=[p.name for p in matter_dir.glob("*")])
        desk.p.save(step=home.IDLE)
        with pytest.raises(still_ours.RowClosed):
            gate()
        return {"state": "ready", "marker": "", "code": None}

    def pull(args: dict[str, Any]) -> dict[str, Any]:
        (Path(args["dest"]) / "a.pdf").write_bytes(b"a")
        return {"ok": True}

    desk.seat.says["pull_matter"] = pull
    monkeypatch.setattr(prepare_matter, "prepare", prepare)
    (desk.home / "cap_usd").write_text("900")  # what the folder says of it is not the figure
    assert desk.run(tools.IN_ITS_OWN_TIME) == 0
    assert seen["cap"] == 4.0 and seen["row"]["matter_id"] == "mx-1" and seen["pulled"] == ["a.pdf"]
    assert (desk.home / "cap_usd").read_text().strip() == "4.0"
    assert home.read_json(tools.prepare_run_of(desk.p) / "how.json") == {"end": "ready"}


def test_nothing_is_paid_in_a_rehearsal(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REHEARSAL_ENV, "case-1")
    for verb, rest in (("prepare", []), ("prepare-run", []), ("read", ["f-1", "1"])):
        with pytest.raises(InRehearsal):
            tools.run(desk.at, verb, desk.one, rest)


def test_a_matter_found_to_be_another_leaves_none_of_the_first(desk: Desk) -> None:
    desk.p.save(emails=[], matter_id="mx-1")
    (desk.home / "matter").write_text("mx-1")
    for held in ("prepared", "pages/f-1", "inputs/matter"):
        (desk.home / held).mkdir(parents=True)
    home.side(desk.p).mkdir(parents=True)
    desk.p.save(matter_id="")
    home.lay_matter(desk.w.setup, desk.p)
    assert not any((desk.home / h).exists() for h in ("prepared", "pages", "inputs/matter", "case-files"))
    assert not home.side(desk.p).exists()


def test_the_lead_is_told_its_commands_as_they_are_run(tmp_path: Path) -> None:
    w = Workspace(tmp_path, lay())
    one = w.firm.email("m-1")
    w.tick()
    told = w.lead.told[0]
    assert f"control.workspace.tools <verb> {one}" in told
    assert tools.IN_ITS_OWN_TIME not in told
    assert all(f"`{verb}" in told for verb in tools.VERBS if verb != tools.IN_ITS_OWN_TIME)


def test_a_workspace_with_no_control_says_so(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "live", lambda: None)
    assert tools.main(["cases", "R-1", "lamp"]) == 1
    assert last(capsys) == f"CASES R-1 {tools.NOT_SET_UP}"
