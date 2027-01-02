"""An offer-named file Smokeball will not serve: its own three tries and the notice, and no other matter's offer
waits on it. An answer that is about the connection, not the file, is never counted against the file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from negotiation_ws_kit import M1, WR, Seat, both, carrier_email, event

from smokeball_connector.client import SmokeballAuthError, SmokeballApiError
from tasks import arrivals
from document_deliverables.matter_file.papers import pull
from tasks.negotiation import doc_text, plan_by_workspace as pbw, state as state_mod
from tasks.workspace_plan import RETRY

FETCH = doc_text.fetch  # before the kit points it at its own bytes
M2 = "22222222-2222-4222-8222-222222222222"
OFFER = "We are authorized to offer $15,000 to resolve all claims."


def _minted(status: int) -> Exception:
    return SmokeballApiError("GET", "/matters/m/documents/files/f/download", status, "")


def _stored(status: int) -> Exception:
    """The file's own link answering ``status``, as the seat's download raises it."""
    ask = httpx.Request("GET", "https://files.example.test/f")
    return httpx.HTTPStatusError(f"answered {status}", request=ask, response=httpx.Response(status, request=ask))


def _signed_in(status: int) -> Exception:
    return SmokeballAuthError(f"token mint (authorization_code) rejected with HTTP {status} at auth.example.test")


def _seat(tmp_path: Path, monkeypatch: Any, fault: Exception) -> Seat:
    """Two matters with a new offer each; every ask for the first one's file ends in ``fault``."""
    seat = Seat(tmp_path, monkeypatch)
    for mid, number in ((M1, "915260"), (M2, "935993")):
        seat.sb.matter(mid, number)
        arrivals.commit("negotiation", mid, [], data=seat.state)
    seat.sb.add_file("bad", "Offer", b"", "2026-10-05T17:00:00Z")
    seat.sb.add_file("good", "Offer", carrier_email(OFFER, 5), "2026-10-05T18:00:00Z", mid=M2)

    def mint(_mid: str, ids: list[str]) -> list[dict[str, Any]]:
        if ids == ["bad"] and not isinstance(fault, httpx.HTTPStatusError):
            return [{"id": "bad", "error": str(fault)[:200]}]  # as ``seat/wire/seat.py`` gives one id's failure
        return [{"id": i, "url": f"https://files.example.test/{i}"} for i in ids]

    def fetch(url: str, dest: Path, _size: Any) -> int:
        fid = url.rsplit("/", 1)[1]
        if fid == "bad":
            raise fault
        return dest.write_bytes(seat.sb.blobs[fid])

    monkeypatch.setattr(seat.sb, "mint", mint, raising=False)
    monkeypatch.setattr(seat.sb, "fetch", fetch, raising=False)
    monkeypatch.setattr(doc_text, "fetch", FETCH)
    monkeypatch.setattr(pull.time, "sleep", lambda _s: None)
    return seat


@pytest.mark.parametrize("fault", [_minted(403), _minted(404), _stored(403), _stored(404)])
def test_a_file_never_served_has_its_three_tries_and_the_other_matters_offer_is_entered(
    tmp_path, monkeypatch, capsys, fault
):
    """FALSIFIER: take the final answer for one that passes, and no matter's offers are read, slot after slot."""
    seat = _seat(tmp_path, monkeypatch, fault)
    offer = event([("good", 0)], OFFER, "offer", 15000, "2026-10-05")
    told, tries = [], []
    for n in range(4):
        task = seat.submit()
        seat.take(task)
        plan = seat.plan(task, capsys)
        docs = {d["file_id"]: d for d in plan["documents"]}
        assert ("bad" in docs) == (n < 3)
        failed = ("bad",) if "bad" in docs else ()
        assert all(docs[f]["unreadable"] == "not_available" for f in failed)
        rec = seat.record(task, plan, {M2: both(*([offer] if n == 0 else []))}, failed)
        assert seat.enter(task, rec, capsys)[0] == 0
        told.append([n["matter_number"] for n in seat.notices(task)])
        tries.append(state_mod.load(seat.state / state_mod.ATTEMPTS, {}).get("bad"))
    assert [r["offer_amount"] for r in seat.sb.tabs[M2][0]["rows"].values()] == ["15000"]
    assert (told, tries) == ([["935993"], [], ["915260"], []], [1, 2, None, None])


@pytest.mark.parametrize(
    "fault", [_minted(401), _minted(429), _minted(503), _stored(401), _stored(429), _stored(500),
              _signed_in(400), _signed_in(403), _signed_in(404)]
)  # fmt: skip
def test_a_sign_in_or_a_busy_vendor_is_asked_again_and_counts_no_try(tmp_path, monkeypatch, capsys, fault):
    seat = _seat(tmp_path, monkeypatch, fault)
    task = seat.submit()
    seat.take(task)
    assert pbw.workspace_plan.run(seat.work_kind, task, pbw.READER, by=WR) == RETRY
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["retry"] is True
    assert state_mod.load(seat.state / state_mod.ATTEMPTS, {}) == {}
