"""The one way the Caretaker reads the vault, and the one check of what it read.

Every installer reads through :func:`get`, :func:`head_etag`, :func:`listing` or
:func:`stream`, and proves the bytes with :func:`problem` before anything on the
Operator changes. What the installers do about a missing object, a fault or a
refusal differs, and that is theirs: each names the error classes it catches
(``fault``, ``missing``) and the cap it reads under. Nothing here decides an
outcome, writes to the volume, or retries.

Three endings, and never a fourth:

* ``missing``: the vault answered, and there is no such object.
* ``fault``: the vault could not be read, at any point up to the last byte.
  Trying again later is right.
* :class:`Refused`: the bytes arrived and are not what was promised. Trying the
  same bytes again is pointless.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, NamedTuple

_MISSING_CODES = frozenset({"NoSuchKey", "404", "NotFound"})
_MISSING_NAMES = frozenset({"NoSuchKey", "NoSuchKeyError"})
_CHUNK_BYTES = 1024 * 1024

#: A pointer is three short fields.
MAX_POINTER_BYTES = 64 * 1024

_VERSION = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
SHA256_HEX = re.compile(r"\A[0-9a-f]{64}\Z")


class Fault(RuntimeError):
    """The vault, or the disk, could not be used. The installed version stands."""


class Missing(Fault):
    """The vault has no such object."""


class Refused(ValueError):
    """What was fetched is not what was promised. ``reasons`` lists every defect."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = tuple(reasons)


class Pointer(NamedTuple):
    """The small file the fleet tool moves to release a version: which version,
    where its manifest is, and the digest that manifest must have."""

    version: str
    manifest_key: str
    manifest_sha256: str


class Listed(NamedTuple):
    key: str
    etag: str


def is_missing(exc: BaseException) -> bool:
    """Whether the vault answered "no such object" (rather than not answering)."""
    response = getattr(exc, "response", None)
    error = response.get("Error") if isinstance(response, dict) else None
    code = error.get("Code") if isinstance(error, dict) else None
    return str(code) in _MISSING_CODES or type(exc).__name__ in _MISSING_NAMES


def _field(answer: Any, name: str) -> Any:
    return answer.get(name) if isinstance(answer, dict) else getattr(answer, name, None)


def _open(s3: Any, bucket: str, key: str, fault: type[Exception], missing: type[Exception]) -> Any:
    try:
        answer = s3.get_object(Bucket=bucket, Key=key)
    except Exception as exc:
        if is_missing(exc):
            raise missing(f"no object at s3://{bucket}/{key}: {exc}") from exc
        raise fault(f"could not read s3://{bucket}/{key}: {exc}") from exc
    body = _field(answer, "Body")
    if body is None:
        raise fault(f"response for {key} has no Body")
    return body


def head_etag(
    s3: Any,
    bucket: str,
    key: str,
    *,
    fault: type[Exception] = Fault,
    missing: type[Exception] = Missing,
) -> str | None:
    """The object's ETag; None when the vault answered without one."""
    try:
        answer = s3.head_object(Bucket=bucket, Key=key)
    except Exception as exc:
        if is_missing(exc):
            raise missing(f"no object at s3://{bucket}/{key}: {exc}") from exc
        raise fault(f"HEAD s3://{bucket}/{key} failed: {exc}") from exc
    etag = _field(answer, "ETag")
    return etag if isinstance(etag, str) else None


def get(
    s3: Any,
    bucket: str,
    key: str,
    *,
    cap: int | None,
    fault: type[Exception] = Fault,
    missing: type[Exception] = Missing,
) -> bytes:
    """The object's bytes. Over ``cap`` is :class:`Refused`, without reading past it.

    ``cap=None`` reads whatever is there: the callers that pass it say why.
    """
    body = _open(s3, bucket, key, fault, missing)
    try:
        data = body.read() if cap is None else body.read(cap + 1)
    except Exception as exc:
        raise fault(f"reading {key} failed: {exc}") from exc
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not isinstance(data, (bytes, bytearray)):
        raise fault(f"body of {key} is not bytes (got {type(data).__name__})")
    if cap is not None and len(data) > cap:
        raise Refused([f"{key} exceeds its {cap}-byte cap"])
    return bytes(data)


def listing(s3: Any, bucket: str, prefix: str, *, fault: type[Exception] = Fault) -> list[Listed]:
    """Every object under ``prefix``, all pages. A page that fails fails the whole
    list: half a list read as the whole would take away files still in the vault."""
    found: list[Listed] = []
    more: dict[str, str] = {}
    while True:
        try:
            page = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, **more)
        except Exception as exc:
            raise fault(f"could not list s3://{bucket}/{prefix}: {exc}") from exc
        if not isinstance(page, dict):
            raise fault(f"list of s3://{bucket}/{prefix} is not a page")
        for entry in page.get("Contents") or []:
            if isinstance(entry, dict) and isinstance(entry.get("Key"), str):
                found.append(Listed(entry["Key"], str(entry.get("ETag"))))
        token = page.get("NextContinuationToken") if page.get("IsTruncated") else None
        if not token:
            return found
        more = {"ContinuationToken": token}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signed_by(public_key: Any, signature: str, data: bytes) -> bool:
    """Whether ``signature`` (base64) is ``public_key``'s over exactly these bytes."""
    import base64
    import binascii

    from cryptography.exceptions import InvalidSignature

    try:
        public_key.verify(base64.b64decode(signature, validate=True), data)
    except (InvalidSignature, binascii.Error, ValueError):
        return False
    return True


def problem(
    data: bytes,
    *,
    sha256_hex: str,
    size: int | None = None,
    signature: tuple[Any, str] | None = None,
) -> str | None:
    """The first way ``data`` is not what was promised, or None when it is.

    In this order, and the order is part of the answer: ``"size"``, ``"digest"``,
    ``"signature"``. The digest is never optional. ``signature`` is the public
    key and the base64 signature, for the one file that carries one.
    """
    if size is not None and len(data) != size:
        return "size"
    if sha256(data) != sha256_hex:
        return "digest"
    if signature is not None and not signed_by(*signature, data):
        return "signature"
    return None


def valid_version(value: object) -> bool:
    return isinstance(value, str) and bool(_VERSION.match(value))


def json_object(data: bytes, what: str, cap: int) -> dict[str, Any]:
    if len(data) > cap:
        raise Refused([f"{what} is {len(data)} bytes, over the {cap}-byte cap"])
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Refused([f"{what} is not valid UTF-8 JSON: {exc}"]) from exc
    if not isinstance(doc, dict):
        raise Refused([f"{what} must be a JSON object"])
    return doc


def parse_pointer(data: bytes, *, under: str, not_under: str | None = None, what: str) -> Pointer:
    """The pointer, once it names a manifest directly ``under`` its own prefix.

    ``not_under`` is the part of that prefix that holds file bodies, which no
    pointer may name as a manifest.
    """
    doc = json_object(data, what, MAX_POINTER_BYTES)
    version, key, sha = doc.get("version"), doc.get("manifest_key"), doc.get("manifest_sha256")
    reasons: list[str] = []
    if not valid_version(version):
        reasons.append(f"pointer.version {version!r} is not a valid version")
    if (
        not isinstance(key, str)
        or not (key.startswith(under) and key.endswith(".json"))
        or (not_under is not None and key.startswith(not_under))
        or ".." in key
        or "//" in key
    ):
        reasons.append(f"pointer.manifest_key {key!r} is not a {under}<v>.json key")
    if not isinstance(sha, str) or not SHA256_HEX.match(sha):
        reasons.append("pointer.manifest_sha256 must be 64 lowercase hex characters")
    if reasons:
        raise Refused(reasons)
    return Pointer(str(version), str(key), str(sha))


def get_manifest(s3: Any, bucket: str, pointer: Pointer, *, cap: int) -> bytes:
    """The manifest a pointer names, proven to be the bytes the pointer names."""
    data = get(s3, bucket, pointer.manifest_key, cap=cap)
    if problem(data, sha256_hex=pointer.manifest_sha256):
        raise Refused(["manifest bytes do not match pointer.manifest_sha256"])
    return data


def stream(s3: Any, bucket: str, key: str, dest: Path, *, sha256_hex: str, size: int) -> None:
    """Write ``key`` to ``dest`` (which must not exist), proving size and digest.

    For the one object too big to hold in memory. ``dest`` is left behind when
    this raises: it sits in a staging folder its caller removes whole.
    """
    body = _open(s3, bucket, key, Fault, Missing)
    digest, got = hashlib.sha256(), 0
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        while True:
            try:
                chunk = body.read(_CHUNK_BYTES)
            except Exception as exc:
                raise Fault(f"reading {key} failed: {exc}") from exc
            if not chunk:
                break
            got += len(chunk)
            if got > size:
                raise Refused([f"{key} is larger than the {size} bytes its manifest says"])
            digest.update(chunk)
            handle.write(chunk)
    if got != size:
        raise Refused([f"{key} is {got} bytes, its manifest says {size}"])
    if digest.hexdigest() != sha256_hex:
        raise Refused([f"{key} does not match the manifest's sha256"])
