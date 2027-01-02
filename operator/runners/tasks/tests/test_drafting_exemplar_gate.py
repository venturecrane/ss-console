"""No drafted document is laid out on SMD's starter Word file (the Captain's
rule, 2026-12-03; ``tasks/drafting/exemplar_gate.py``).

A class runs only on the firm's own file, pinned in its drafting file
(``format.firm_bases``) or accepted in its document library. A class with
neither stops before anything is paid: ``no_firm_exemplar``, failed, SMD's,
resumable, the firm told nothing. Where the file is chosen
(``library_pick.pick_base``) the starter is unreachable: reaching it raises
rather than renders. A revision is made in the filed document and never meets
the gate. A closed tuple in code (``EXEMPLARS_REQUIRED``, empty today) adds
the firm's finished documents to what a listed class needs.

Every name, number and sentence is invented.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from bin.lib import work_health_drafting as triage
from tasks import task_notes
from tasks.drafting import exemplar_gate, firm_rules

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
CLS = "mediation_brief"
REASON = "no_firm_exemplar"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))


@pytest.fixture
def spec(tmp_path) -> Path:
    return tmp_path / "specs"


@pytest.fixture
def opened(monkeypatch) -> list[bytes | None]:
    """Every base the renderer opened (None: SMD's starter)."""
    from smokeball_connector import docx_format

    seen: list[bytes | None] = []
    real = docx_format.render_document

    def spy(md, cls, base, *a, **k):
        seen.append(base)
        return real(md, cls, base, *a, **k)

    monkeypatch.setattr(docx_format, "render_document", spy)
    return seen


# ---- the firm's own file: the gate passes ----------------------------------------------------


def _styles_file(header: str) -> bytes:
    import io

    import docx

    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = header
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _fake(tmp_path: Path, cls: str = CLS, *, exemplars: tuple[str, ...] = ()) -> SimpleNamespace:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    firm = SimpleNamespace(
        firm_base=lambda _c: None,
        styles_base=lambda _c: None,
        exemplar_paths=lambda _c: [tmp_path / e for e in exemplars],
    )
    return SimpleNamespace(cls=cls, data=data, seat=None, firm=firm)


# ---- the voice list: closed, in code, empty today ----------------------------------------------


def test_no_class_requires_exemplars_today():
    """Four of the firm's five classes pin no finished document yet; listing one
    would stop every request of it. The lead adds classes once they are pinned."""
    assert exemplar_gate.EXEMPLARS_REQUIRED == ()


# ---- the tables the new code joins ---------------------------------------------------------------


def test_the_reason_is_smds_failed_resumable_and_the_firm_is_told_nothing():
    assert triage.TRIAGE.get(REASON) == "smd_resume"
    line = task_notes.DRAFTING_NEXT.get(REASON, "")
    assert line and len(line) <= 100


# ---- the seat check: a firm file, class names and counts only ----------------------------------


def test_the_check_prints_each_class_pinned_or_not_with_counts_and_no_value(tmp_path, capsys):
    import yaml

    from drafting_testkit import firm_data, pin_own_files

    data = firm_data()
    pin_own_files(data, tmp_path)
    del data["format"]["firm_bases"]["memo"]
    data["classes"][CLS]["exemplars"] = ["final-one.md", "final-two.md"]
    (tmp_path / "firm.yaml").write_text(yaml.safe_dump(data))
    assert exemplar_gate.main([str(tmp_path / "firm.yaml")]) == 1  # memo has no file of the firm's
    out = capsys.readouterr().out.splitlines()
    assert f"{CLS}: base pinned yes (styles), exemplars 2, passes yes" in out
    assert "memo: base pinned no, exemplars 0, passes no" in out
    assert len(out) == 5 and not [x for x in out if "own-" in x or ".md" in x or "f-own" in x]
    pin_own_files(data, tmp_path)
    (tmp_path / "firm.yaml").write_text(yaml.safe_dump(data))
    assert exemplar_gate.main([str(tmp_path / "firm.yaml")]) == 0
