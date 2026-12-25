"""A Smokeball client holding one matter's files, for the papers a reply carries. Every name is invented."""

from __future__ import annotations

import io
from contextlib import contextmanager
from typing import Any

from pypdf import PdfWriter


MATTER = "11111111-2222-3333-4444-555555555555"


def pdf(pages: int) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def fid(n: int) -> str:
    return f"{n:08d}-aaaa-bbbb-cccc-dddddddddddd"


class _Resp:
    def __init__(self, data: bytes) -> None:
        self.status_code, self._data = 200, data

    def iter_bytes(self):
        yield self._data


class _Http:
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.blobs = blobs

    @contextmanager
    def stream(self, _method: str, url: str):
        yield _Resp(self.blobs[url])


class FakeSmokeball:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.meta: dict[str, dict[str, Any]] = {}
        self.blobs: dict[str, bytes] = {}
        self.downloads: list[str] = []
        self.writes: list[str] = []
        self._http = _Http(self.blobs)

    def add(self, n: int, name: str, data: bytes) -> str:
        f = fid(n)
        row = {"id": f, "name": name, "fileExtension": ".pdf", "sizeBytes": len(data), "dateModified": "2026-01-01"}
        self.rows.append(row)
        self.meta[f] = {**row, "matter": {"href": f"/matters/{MATTER}"}}
        self.blobs[f"https://s3/{f}"] = data
        return f

    def get(self, path: str, **params: Any) -> Any:
        if path.endswith("/documents/files"):
            off = params.get("Offset", 0)
            return {"value": self.rows[off : off + params.get("Limit", 500)]}
        if path.endswith("/documents/folders"):
            return {"value": [{"folders": []}]}
        return self.meta[path.rsplit("/", 1)[-1]]

    def request(self, method: str, path: str, **_: Any) -> Any:
        if method != "GET":
            self.writes.append(path)
            raise AssertionError("a records job writes nothing to the firm's system")
        f = path.split("/files/")[1].split("/")[0]
        self.downloads.append(f)
        return {"downloadUrl": f"https://s3/{f}"}
