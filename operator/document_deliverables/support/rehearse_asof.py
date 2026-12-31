"""The live seat a rehearsal reads through, its Library, voice and rules cut at the case's as-of time (moved out of
rehearse_seat.py, 2026-12-21, when the voice joined the library under the cut)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def live(case: dict[str, Any], repo: Path, log: Any) -> Any:
    """The live seat for the allowlisted reads, its Library and rules cut at the case's as-of time."""
    from document_deliverables.support.rehearse_seat import DATED, when
    from document_deliverables.support.seat_calls import RealSeat

    def _after(entry: Any) -> bool:
        """Recorded after the case's as-of time: left out. An undated entry is kept (the cut is by date)."""
        stamp = next((entry.get(k) for k in DATED if isinstance(entry, dict) and entry.get(k)), None)
        at = when(stamp) if stamp else None
        return stamp is not None and (at is None or at > when(case["as_of"]))  # type: ignore[operator]

    class AsOfReads(RealSeat):
        cutting = False

        def _cut(self, read: Any, *a: Any, **k: Any) -> dict[str, Any]:
            self.cutting = True
            try:
                return read(*a, **k)
            finally:
                self.cutting = False

        def op_library(self, *a: Any, **k: Any) -> dict[str, Any]:
            return self._cut(super().op_library, *a, **k)

        def op_voice(self, *a: Any, **k: Any) -> dict[str, Any]:  # the voice's finals, cut as the library's are
            return self._cut(super().op_voice, *a, **k)

        def _payload(self, stdout: bytes) -> dict[str, Any]:  # type: ignore[override]
            got = RealSeat._payload(stdout)
            for key in ("base", "examples", "forms") if self.cutting else ():
                got[key] = [e for e in got.get(key) or [] if not _after(e)]
            return got

        def _read_file(self, path: str) -> bytes | None:
            data = super()._read_file(path)
            if data and path.endswith(("/wording.json", "/layout.json")):
                doc = json.loads(data.decode("utf-8"))
                doc["rules"] = [r for r in doc.get("rules") or [] if not _after(r)]
                data = json.dumps(doc).encode()
            return data

    seat = object.__new__(AsOfReads)
    seat.__init__(str(case["seat_app"]), repo, log=log)
    return seat
