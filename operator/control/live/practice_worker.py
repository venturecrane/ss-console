"""The one program that talks to the firm's practice system for the control. It runs in the connector's own Python,
named by path, and imports nothing of the control's: one JSON object a line in, one a line out.

    {"do": "folders", "matter": id}        ->  {"ok": true, "value": [...]}  or  {"ok": false, "code": code}

``add_file`` first says ``{"begun": file id}`` and moves no bytes until it is answered ``{"go": true}``. An upload's
address is a credential: it is never said, and no failure carries more than a code.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, Any

PAGE = 500
CHUNK = 1 << 20


class Failed(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _sha(path: Path) -> str:
    got = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            got.update(chunk)
    return got.hexdigest()


def _chunks(f: IO[bytes]) -> Iterator[bytes]:
    while chunk := f.read(CHUNK):
        yield chunk


def _rows(answer: Any) -> list[dict[str, Any]]:
    found = answer.get("value") if isinstance(answer, dict) else answer
    if not isinstance(found, list):
        raise Failed("odd_answer")
    return [r for r in found if isinstance(r, dict)]


class Worker:
    def __init__(self, client: Any, ask: IO[str], say: IO[str]) -> None:
        self._client, self._ask, self._say = client, ask, say

    # -- the reads --

    def folders(self, matter: str) -> list[dict[str, str]]:
        """Each folder is asked for its own: the matter's tree nests only one level."""
        out: list[dict[str, str]] = []

        def walk(above: str, path: str) -> None:
            got = self._client.request("GET", f"/matters/{matter}/documents/folders" + (f"/{above}" if above else ""))
            for f in (_rows(got) or [{}])[0].get("folders") or []:
                if f.get("isDeleted") is True:
                    continue
                folder_id, name = str(f["id"]), str(f.get("name") or "")
                here = f"{path}/{name}" if path else name
                out.append({"folder_id": folder_id, "name": name, "parent_id": above, "path": here})
                walk(folder_id, here)

        walk("", "")
        return out

    def files(self, matter: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            said = {"Limit": PAGE, "Offset": len(out)}
            batch = _rows(self._client.request("GET", f"/matters/{matter}/documents/files", params=said))
            out += batch
            if len(batch) < PAGE:
                return [_file(f) for f in out if f.get("isDeleted") is not True]

    def read_back(self, matter: str, file_id: str) -> dict[str, Any]:
        """What is there now. A file whose bytes never came has none to hash, and says so with a length of 0."""
        meta = self._meta(matter, file_id)
        folder_id = str((meta.get("folder") or {}).get("id") or "")
        if not meta.get("sizeBytes"):
            return {"sha256": hashlib.sha256(b"").hexdigest(), "bytes": 0, "folder_id": folder_id}
        got, size = hashlib.sha256(), 0

        def count(chunk: bytes) -> None:
            nonlocal size
            got.update(chunk)
            size += len(chunk)

        self._stream(matter, file_id, count)
        return {"sha256": got.hexdigest(), "bytes": size, "folder_id": folder_id}

    def holds(self, matter: str, file_id: str) -> bool:
        return bool(self._meta(matter, file_id))

    def _meta(self, matter: str, file_id: str) -> dict[str, Any]:
        meta = self._client.request("GET", f"/matters/{matter}/documents/files/{file_id}")
        if not isinstance(meta, dict) or meta.get("isDeleted") is True:
            raise Failed("no_such_file")
        return meta

    def fetch(self, matter: str, file_id: str, path: str) -> None:
        with Path(path).open("wb") as to:
            self._stream(matter, file_id, to.write)

    def _stream(self, matter: str, file_id: str, to: Callable[[bytes], Any]) -> None:
        info = self._client.request("GET", f"/matters/{matter}/documents/files/{file_id}/download")
        with self._client._http.stream("GET", info["downloadUrl"]) as answer:
            if answer.status_code != 200:
                raise Failed(f"download_{answer.status_code}")
            for chunk in answer.iter_bytes(CHUNK):
                to(chunk)

    # -- the writes --

    def move_file(self, matter: str, file_id: str, folder_id: str) -> None:
        """The system takes a folder that is not there, so the caller proves it is; the name goes back unchanged."""
        name = _file(self._meta(matter, file_id))["name"]
        self._client.move_file(matter, file_id, folder_id, file_name=name)

    def make_folder(self, matter: str, name: str, parent_id: str) -> str:
        made = self._client.create_folder(matter, name, parent_id or None)
        if not isinstance(made, dict) or not made.get("id"):
            raise Failed("odd_answer")
        return str(made["id"])

    def add_file(self, matter: str, folder_id: str, name: str, path: str) -> str:
        source = Path(path)
        new = self._client.begin_add_file(matter, name, _sha(source), folder_id=folder_id or None)
        if not new.file_id:
            self._client.end_upload(new.write, error="no_file_id")
            raise Failed("odd_answer")
        self._tell({"begun": str(new.file_id)})
        heard = json.loads(self._ask.readline() or "{}")
        if heard.get("go") is not True:
            self._client.end_upload(new.write, error="not_kept")
            raise Failed("not_kept")
        self._put(new, source)
        return str(new.file_id)

    def add_version(self, matter: str, file_id: str, base_version: str, path: str) -> None:
        source = Path(path)
        try:
            new = self._client.begin_add_file_version(matter, file_id, _sha(source), expected_version=base_version)
        except Exception as exc:
            if "its version changed" in str(exc):
                raise Failed("changed") from None
            raise
        self._put(new, source)

    def _put(self, new: Any, source: Path) -> None:
        """The bytes, streamed. The outcome is recorded either way, never with the address."""
        said: dict[str, str] = {"Content-Type": "", "Content-Length": str(source.stat().st_size)}
        try:
            with source.open("rb") as f:
                answer = self._client._http.put(new.url, content=_chunks(f), headers=said)
            failed = "" if 200 <= answer.status_code < 300 else f"upload_{answer.status_code}"
        except Exception as exc:  # noqa: BLE001 - its words may hold the address
            failed = f"upload_{type(exc).__name__}"
        self._client.end_upload(new.write, error=failed or None)
        if failed:
            raise Failed(failed)

    # -- the line --

    def _tell(self, said: dict[str, Any]) -> None:
        self._say.write(json.dumps(said) + "\n")
        self._say.flush()

    def serve(self) -> None:
        calls = {n: getattr(self, n) for n in CALLS}
        while line := self._ask.readline():
            asked = json.loads(line)
            try:
                self._tell({"ok": True, "value": calls[asked.pop("do")](**asked)})
            except Failed as exc:
                self._tell({"ok": False, "code": exc.code})
            except Exception as exc:  # noqa: BLE001 - every failure is one code
                self._tell({"ok": False, "code": _code(exc)})


CALLS = ("folders", "files", "read_back", "holds", "make_folder", "add_file", "add_version", "move_file", "fetch")


def _code(exc: Exception) -> str:
    """A safe name for what went wrong; its status, where the API answered at all."""
    found = getattr(exc, "status", None)
    status = found if isinstance(found, int) else 0
    if status == 404:
        path = str(getattr(exc, "path", ""))
        return "no_such_file" if re.search(r"/documents/files/[^/]+", path) else "no_such_matter"
    return f"practice_{status}" if status else f"practice_{type(exc).__name__}"


def _file(f: dict[str, Any]) -> dict[str, Any]:
    return {
        "file_id": str(f.get("id") or ""),
        "folder_id": str((f.get("folder") or {}).get("id") or ""),
        "name": f"{f.get('name') or ''}{f.get('fileExtension') or ''}",
        "size": int(f.get("sizeBytes") or 0),
        "version": str(f.get("versionId") or ""),
        "created": str(f.get("dateCreated") or ""),
        "updated": str(f.get("dateModified") or ""),
    }


def main() -> int:
    from smokeball_connector.client import build_client_from_env

    Worker(build_client_from_env(), sys.stdin, sys.stdout).serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
