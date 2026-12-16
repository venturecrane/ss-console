"""SmokeballClient — the REST/OAuth engine the tool layer wraps.

Auth contract (confirmed against docs.smokeball.com, 2026-06-23, not assumed):

Two grants, selected by ``auth_mode`` (both mint a Bearer at the same Cognito
endpoint ``{auth_host}/oauth2/token`` with ``Authorization: Basic
base64(client_id:client_secret)`` and ``Content-Type:
application/x-www-form-urlencoded``):

- ``client_credentials`` (default) — body ``grant_type=client_credentials`` (+
  ``client_id``). Server-to-server; no user consent. The path proven live against
  our own staging tenant.
- ``authorization_code`` — the firm-delegated grant. The user-consent round-trip
  (authorize → code → first token) happens OUTSIDE this client (the connect flow);
  this client receives the resulting ``refresh_token`` and mints access tokens with
  body ``grant_type=refresh_token`` (+ ``client_id`` + ``refresh_token``). If the
  refresh response rotates the refresh token, we hold the new one in memory.

Both responses carry ``access_token`` / ``expires_in`` / ``token_type: Bearer``.

- EVERY API request carries TWO headers: ``x-api-key`` (the Smokeball-issued
  client key, identifies the app) and ``Authorization: Bearer <token>``.
- Region+environment select the host pair; the two MUST match (never cross
  US/AU/UK or prod/staging hosts).
- ``account_id`` (optional) — when set, every API path is prefixed ``/{account_id}``
  (the documented multi-account server-to-server shape; a single-firm seat usually
  leaves it unset).

This client is a FAITHFUL passthrough: read tools pass params straight through
and return the raw JSON. It deliberately does NOT bake the still-unverified
response/pagination shape or the ``updatedSince`` .NET-ticks conversion — those
are confirmed at the connect step against a live tenant (see smokeball-surface.md
ASSUMED list), and encoding a guess here would be the wrong kind of certainty.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import draft_budget
from .write_record import WriteRecord, refuse_proof_run_write

# /matters/{id} paths take the matter's UUID, never its human matter number.
# Guarded in request() - see the docstring there for the 2026-09-01 incident.
# Deliberately narrow (#2673 doctrine): refuse only a segment that CANNOT be an
# id - all digits, or the register-anchored matter-number formats - and stay
# silent on everything else.
_MATTER_ID_SEG = re.compile(r"^/matters/([^/?]+)")
_MATTER_NUMBERISH = re.compile(r"\d+|\d{4}-[A-Z]{2}-\d{3,4}|[A-Z]{2}-\d{4}-\d{4}")

# region -> environment -> (auth_host, api_host). Confirmed from the base-URLs doc.
_HOSTS: dict[tuple[str, str], tuple[str, str]] = {
    ("us", "production"): ("https://auth.smokeball.com", "https://api.smokeball.com"),
    ("us", "staging"): (
        "https://datastaging-auth.smokeball.com",
        "https://stagingapi.smokeball.com",
    ),
    ("au", "production"): (
        "https://auth.smokeball.com.au",
        "https://api.smokeball.com.au",
    ),
    ("au", "staging"): (
        "https://datastaging-auth.smokeball.com.au",
        "https://stagingapi.smokeball.com.au",
    ),
    ("uk", "production"): (
        "https://auth.smokeball.co.uk",
        "https://api.smokeball.co.uk",
    ),
    ("uk", "staging"): (
        "https://datastaging-auth.smokeball.co.uk",
        "https://stagingapi.smokeball.co.uk",
    ),
}

_TOKEN_SKEW_SECONDS = 60
_MAX_ATTEMPTS = 4
#: A 429 is a rate limit, and a rate limit clears with time, not with haste.
#: 2026-10-14: the A&P litigation proof listed 26,000 files, Smokeball
#: answered 429, and four attempts over 15 s (1+2+4+8) were not enough; the
#: run failed. The server's Retry-After is honored when it sends one (capped),
#: else the backoff grows to the cap; the attempts are bounded so a gateway
#: turn never hangs on a limit that will not clear.
_RATE_LIMIT_ATTEMPTS = 6
_RATE_LIMIT_MAX_SLEEP = 30.0
#: Every 429 this process slept out, and the seconds it slept: a long seat read prints them in its progress
#: lines (jobs/negotiation/plan_budget.py), so time spent waiting on the vendor's limit is seen; and ``cut``,
#: the calls stopped because a rate limit would outlast the deadline (a step that met one is not kept, even
#: where its caller swallowed the error). Counts only.
RATE_LIMITED: dict[str, float] = {"sleeps": 0, "seconds": 0.0, "cut": 0}


def _timeout(http: Any) -> Any:
    """The client's own timeout, shortened to the time left when a render stage
    deadline is set (``draft_budget``); unchanged outside one."""
    default = getattr(http, "timeout", None)
    if not isinstance(default, httpx.Timeout):
        return httpx.USE_CLIENT_DEFAULT
    if draft_budget.remaining() is None:
        return default
    return httpx.Timeout(draft_budget.request_timeout(default.read or 30.0))


def _rate_limit_sleep(resp: Any, attempt: int) -> float:
    """Seconds to wait after a 429: the server's Retry-After when it is a
    number of seconds, else exponential from 1 s; never above the cap."""
    raw = (getattr(resp, "headers", None) or {}).get("retry-after")
    try:
        wanted = float(raw) if raw is not None else float(2**attempt)
    except ValueError:
        wanted = float(2**attempt)
    return max(0.0, min(wanted, _RATE_LIMIT_MAX_SLEEP))


_AUTH_MODES = ("client_credentials", "authorization_code")


def _clean(params: dict[str, Any] | None) -> dict[str, Any] | None:
    """Drop None-valued query params so optional tool args don't send ``None``."""
    if not params:
        return None
    return {k: v for k, v in params.items() if v is not None}


class SmokeballAuthError(RuntimeError):
    """Token mint failed — bad client creds, wrong region/env host, or the auth
    server rejected the grant. Surfaced (without the secret) so the agent gets a
    clear refusal rather than a raw 4xx."""


class SmokeballWriteError(RuntimeError):
    """A document write (upload/delete) failed — the metadata POST returned no
    upload URL, or the presigned PUT was rejected. Surfaced as a clear refusal."""


class DownloadTooLarge(SmokeballWriteError):
    """A download refused because the file is over ``_MAX_DOWNLOAD_BYTES``: the
    file is there, it is only too large to read into this process. A
    subclass, so every caller that catches ``SmokeballWriteError`` still does,
    and one that must tell "too large" from "failed" (``file_placement.py``)
    can."""


_MAX_ERROR_BODY = 600
# read_document ceiling: a matter PDF/DOCX is KBs to low MBs; anything past this
# is a scan bundle or media file that text extraction shouldn't slurp into RAM.
_MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class PendingUpload:
    """An upload begun and not yet ended (:meth:`SmokeballClient.begin_add_file`): the file it writes, the presigned
    URL its bytes go to, and the audit intent :meth:`SmokeballClient.end_upload` finishes. The URL is a credential:
    it is kept out of ``repr`` and never logged, printed to a log or recorded; a caller passes it on in memory or
    over a pipe only."""

    file_id: str
    url: str = field(repr=False)
    write: dict[str, Any] = field(repr=False)
    version_before: str = ""


# file_attachment_to_matter: hosts an attachment download URL may point at.
# AgentMail mints time-limited URLs on these hosts (docs.agentmail.to/attachments).
# cdn.agentmail.to observed live 2026-07-07: get_attachment returned a CDN-host
# URL and the transfer fail-closed on the allowlist (post-reprovision
# verification of overlay#140/ss#1744) — the allowlist was right in posture,
# just missing the vendor's real serving host.
_DEFAULT_ATTACHMENT_HOSTS = "download.agentmail.to,cdn.agentmail.to"


def _truncate_body(text: str | None) -> str:
    """Trim an API error body to a log-safe length (no credentials are ever in a
    Smokeball error body, but request headers are never included regardless)."""
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= _MAX_ERROR_BODY else text[:_MAX_ERROR_BODY] + "...(truncated)"


class SmokeballApiError(RuntimeError):
    """An API request returned a 4xx/5xx after retries. Carries the HTTP status and
    the literal (truncated) response body so the agent, and our logs, see WHY a
    call failed (e.g. an insufficient-scope vs matter-permission 403) instead of a
    bare status code. The previous bare ``raise_for_status()`` discarded the body,
    which is exactly what made write failures undiagnosable."""

    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        self.method = method
        self.path = path
        self.status = status
        self.body = body
        super().__init__(f"Smokeball {method} {path} -> HTTP {status}: {body or '(empty body)'}")


class SmokeballClient:
    def __init__(
        self,
        *,
        region: str,
        environment: str,
        client_id: str,
        client_secret: str,
        api_key: str,
        auth_mode: str = "client_credentials",
        refresh_token: str | None = None,
        refresh_token_file: str | None = None,
        account_id: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        key = (region.lower(), environment.lower())
        if key not in _HOSTS:
            raise ValueError(f"unknown region/environment {region!r}/{environment!r}; valid: {sorted(_HOSTS)}")
        if auth_mode not in _AUTH_MODES:
            raise ValueError(f"unknown auth_mode {auth_mode!r}; valid: {_AUTH_MODES}")
        if auth_mode == "authorization_code" and not refresh_token:
            raise ValueError("auth_mode='authorization_code' requires a refresh_token")
        self.region = region.lower()
        self.environment = environment.lower()
        self.auth_host, self.api_host = _HOSTS[key]
        self.auth_mode = auth_mode
        self._client_id = client_id
        self._client_secret = client_secret
        self._api_key = api_key
        self._refresh_token = refresh_token
        # The firm-delegated refresh token's durable home (ADR 0054): the
        # Machine-hosted OAuth callback writes it here, and we rewrite it in place
        # when Smokeball rotates it on a refresh — so a rotated token survives a
        # restart (the Clio token-file pattern).
        self._refresh_token_file = refresh_token_file
        # Normalize the optional account prefix to a bare segment ("abc", not
        # "/abc/") so request() can build "{api_host}/{account_id}{path}" cleanly.
        self._account_id = account_id.strip("/") if account_id else None
        self._token: str | None = None
        self._token_deadline = 0.0
        self._scopes_logged = False
        self._http = httpx.Client(timeout=timeout)

    # ---- auth -------------------------------------------------------------
    def _token_request_body(self) -> dict[str, str]:
        """The grant-specific form body. client_credentials mints from the app's
        own creds; authorization_code mints from the firm-delegated refresh token."""
        if self.auth_mode == "authorization_code":
            # _refresh_token is guaranteed non-None for this mode (ctor enforces it).
            return {
                "grant_type": "refresh_token",
                "client_id": self._client_id,
                "refresh_token": self._refresh_token or "",
            }
        return {"grant_type": "client_credentials", "client_id": self._client_id}

    def _post_token_request(self) -> httpx.Response:
        basic = base64.b64encode(f"{self._client_id}:{self._client_secret}".encode()).decode()
        try:
            return self._http.post(
                f"{self.auth_host}/oauth2/token",
                headers={
                    "Authorization": f"Basic {basic}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data=self._token_request_body(),
            )
        except httpx.HTTPError as exc:
            raise SmokeballAuthError(f"token request to {self.auth_host} failed: {exc}") from exc

    def _reload_refresh_token_from_file(self) -> bool:
        """Re-read the durable refresh-token file and adopt its token when it
        differs from the one in memory. Returns True only when a different token
        was adopted. The file is the canonical seam the Machine-hosted OAuth
        callback writes on (re-)connect, so it can be newer than this process."""
        if not (self.auth_mode == "authorization_code" and self._refresh_token_file):
            return False
        try:
            val = open(self._refresh_token_file, encoding="utf-8").read().strip()
        except OSError:
            return False
        if val and val != self._refresh_token:
            self._refresh_token = val
            return True
        return False

    def _mint_token(self) -> int:
        resp = self._post_token_request()
        if resp.status_code != 200 and self._reload_refresh_token_from_file():
            # Self-heal: a rejected refresh grant in a long-running process usually
            # means a re-connect (OAuth callback) wrote a NEW refresh token to the
            # durable file while this process still holds the old one in memory —
            # the MCP server's client is built once and outlives consents. Retry
            # the mint once with the file's token before failing.
            resp = self._post_token_request()
        if resp.status_code != 200:
            # Never include the response body verbatim — it can echo the grant.
            raise SmokeballAuthError(
                f"token mint ({self.auth_mode}) rejected with HTTP {resp.status_code} at {self.auth_host}/oauth2/token"
            )
        body = resp.json()
        token = body.get("access_token")
        if not token:
            raise SmokeballAuthError("token response had no access_token")
        # Smokeball may rotate the refresh token on a refresh_token grant; if it
        # returns a new one, hold it in memory AND rewrite the durable token file
        # so the rotated token survives a restart (ADR 0054, Clio pattern).
        rotated = body.get("refresh_token")
        if self.auth_mode == "authorization_code" and rotated and rotated != self._refresh_token:
            self._refresh_token = rotated
            self._persist_refresh_token(rotated)
        expires_in = int(body.get("expires_in", 3600))
        self._token = token
        self._token_deadline = time.monotonic() + max(expires_in - _TOKEN_SKEW_SECONDS, 0)
        # Operability: log the granted scopes once per process on first successful
        # auth. The connector mints on the first tool call of any agent turn (e.g.
        # the inbox router's get_contacts/list_matters), so this surfaces the live
        # token's actual grant without an agent ever calling auth_status — the only
        # reliable readout, since no env flag reaches the broker-curated connector
        # env and no enabled skill writes. Scopes are not secret; the token never is.
        if not self._scopes_logged:
            self._scopes_logged = True
            try:
                import sys

                print(
                    f"[smokeball] authenticated mode={self.auth_mode} granted_scopes={self._decode_token_scopes()}",
                    file=sys.stderr,
                    flush=True,
                )
            except Exception:  # noqa: BLE001 - logging must never break auth
                pass
        return expires_in

    def _persist_refresh_token(self, token: str) -> None:
        """Atomically rewrite the durable refresh-token file (0600). Best-effort —
        a write failure must not break minting (the in-memory token still works for
        this process); it only means the next restart falls back to the prior file."""
        if not self._refresh_token_file:
            return
        try:
            # ss#2614: the file's mode bits survive rotation. Two principals
            # share this token on a seat that runs the chronology runner (the
            # connector as hermes, the runner as jobs, through a setgid
            # group dir), and ``os.replace`` creates a NEW inode owned by
            # whoever rotated. A fixed 0600 here would lock the other one out
            # at the first rotation; keeping the prior mode (0660 when it was
            # group-shared, 0600 as before otherwise) keeps both reading.
            mode = 0o600
            try:
                mode = os.stat(self._refresh_token_file).st_mode & 0o777 or 0o600
            except OSError:
                pass
            tmp = f"{self._refresh_token_file}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, token.encode())
                os.fchmod(fd, mode)
            finally:
                os.close(fd)
            os.replace(tmp, self._refresh_token_file)
        except OSError:
            pass

    def _bearer(self) -> str:
        if self._token is None or time.monotonic() >= self._token_deadline:
            self._mint_token()
        assert self._token is not None
        return self._token

    # ---- requests ---------------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
    ) -> Any:
        """Issue an authenticated request. Returns parsed JSON (or None for an
        empty body). Retries 429 with backoff and refreshes once on a 401.

        Refuses a ``/matters/{id}`` path whose id segment is not a UUID before
        any HTTP is sent. 2026-09-01: the agent passed matter NUMBERS (10006,
        202248) where the API wants ids; the resulting 404 burst manufactured
        Hermes' derivative "MCP server unreachable" circuit (three business
        errors open it - overlay test_connector_signatures.py pins this), every
        later Smokeball call failed instantly, and the sticky ladder HARD_STOPped
        the seat. One instructive refusal here lets the agent self-correct on
        the next call instead of feeding the circuit."""
        seg = _MATTER_ID_SEG.match(path)
        if seg and _MATTER_NUMBERISH.fullmatch(seg.group(1)):
            raise ValueError(
                f"'{seg.group(1)}' is not a matter id (Smokeball matter ids are "
                "UUIDs). It looks like a matter number - resolve the id first "
                "(list_matters / get_matter return both), then call again with "
                "the id."
            )
        prefix = f"/{self._account_id}" if self._account_id else ""
        url = f"{self.api_host}{prefix}{path}"
        # A write is recorded in the seat's audit ledger before it is sent, or it
        # is not sent (write_record.py). Reads pass straight through. A proof
        # run sends no write at all.
        refuse_proof_run_write(method, path)
        record = WriteRecord(method, path, seg.group(1) if seg else None, json)
        record.begin()
        refreshed = False
        last: httpx.Response | None = None
        for attempt in range(max(_MAX_ATTEMPTS, _RATE_LIMIT_ATTEMPTS)):
            headers = {
                "x-api-key": self._api_key,
                "Authorization": f"Bearer {self._bearer()}",
                "Accept": "application/json",
            }
            try:
                last = self._http.request(
                    method, url, params=_clean(params), json=json, headers=headers, timeout=_timeout(self._http)
                )
            except httpx.HTTPError as exc:
                record.finish(None, error=f"{type(exc).__name__}: {exc}")
                raise
            if last.status_code == 429:
                pause = _rate_limit_sleep(last, attempt)
                # Inside a render's stage deadline (draft_budget), a rate limit
                # that would outlast it is surfaced now instead of slept out.
                if attempt + 1 >= _RATE_LIMIT_ATTEMPTS:
                    break
                if draft_budget.would_pass(pause):
                    # The stage's clock ran out, not the vendor's patience: a
                    # stopped stage (out_of_time), never an unreadable document.
                    record.finish(last.status_code, error="rate limit outlasts the render's deadline")
                    RATE_LIMITED["cut"] = RATE_LIMITED.get("cut", 0) + 1
                    raise draft_budget.OutOfTime("rate limit", pause)
                RATE_LIMITED["sleeps"] += 1
                RATE_LIMITED["seconds"] += pause
                time.sleep(pause)
                continue
            if last.status_code == 401 and not refreshed:
                self._token = None  # force a fresh mint, then retry once
                refreshed = True
                continue
            if last.status_code >= 400:
                record.finish(last.status_code, error=_truncate_body(last.text))
                raise SmokeballApiError(method, path, last.status_code, _truncate_body(last.text))
            if last.status_code == 204 or not last.content:
                record.finish(last.status_code)
                return None
            try:
                result = last.json()
            except ValueError:
                # The write happened; its result row must still say so.
                record.finish(last.status_code, error="response body was not JSON")
                raise
            record.finish(last.status_code, result)
            return result
        assert last is not None
        # Attempts exhausted (e.g. a persistent 429) — surface the last status+body.
        record.finish(last.status_code, error=_truncate_body(last.text))
        raise SmokeballApiError(method, path, last.status_code, _truncate_body(last.text))

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params)

    # ---- document writes --------------------------------------------------
    def add_file(
        self,
        matter_id: str,
        file_name: str,
        data: bytes,
        *,
        folder_id: str | None = None,
    ) -> dict[str, Any]:
        """Upload a file to a matter via Smokeball's documented two-stage flow:

        1. ``POST /matters/{id}/documents/files`` with the metadata returns a
           presigned ``uploadUrl`` + ``fileId`` (HTTP 202).
        2. ``PUT`` the raw bytes to that URL with an **empty** ``Content-Type``
           (an S3 presigned-PUT requirement Smokeball calls out explicitly — a
           non-empty value breaks the signature → 403).

        Materialization is asynchronous: the file becomes readable once the
        firm's document worker ingests it, so callers that need to confirm should
        poll ``get_file``. Returns the ``fileId`` (and echoes the request).

        The same two halves a caller that holds the bytes elsewhere uses
        (:meth:`begin_add_file`, then the PUT, then :meth:`end_upload`): one path."""
        pending = self.begin_add_file(matter_id, file_name, hashlib.sha256(data).hexdigest(), folder_id=folder_id)
        try:
            self._put_presigned(pending.url, data)
        except Exception as exc:
            self.end_upload(pending.write, pending.file_id, error=f"{type(exc).__name__}: {exc}")
            raise
        self.end_upload(pending.write, pending.file_id)
        return {
            "fileId": pending.file_id,
            "matterId": matter_id,
            "fileName": file_name,
            "uploaded": True,
        }

    def begin_add_file(
        self, matter_id: str, file_name: str, sha256: str, *, folder_id: str | None = None
    ) -> PendingUpload:
        """The first half of :meth:`add_file`: the metadata POST, then the upload's intent row (``WriteRecord``),
        keyed by the ``fileId`` the POST returned and carrying ``sha256``, the digest of the bytes to be sent. The
        PUT of those bytes to ``url`` (empty ``Content-Type``, no auth) and :meth:`end_upload` are the caller's.

        The bytes are the filing itself, and they go to a presigned URL rather than through request(), so they get
        their own recorded pair: intent before the PUT, the outcome after. A begin with no end (the uploader died)
        reads as any write whose outcome is unknown: the intent row alone."""
        refuse_proof_run_write("PUT", "presigned upload")
        body: dict[str, Any] = {"fileName": file_name}
        if folder_id is not None:
            body["folderId"] = folder_id
        info = self.request("POST", f"/matters/{matter_id}/documents/files", json=body)
        if not isinstance(info, dict) or not info.get("uploadUrl"):
            raise SmokeballWriteError(
                f"add_file: metadata POST did not return an uploadUrl (matter {matter_id!r}, file {file_name!r})"
            )
        return self._begin_upload(matter_id, str(info.get("fileId") or ""), str(info["uploadUrl"]), sha256)

    def add_file_version(
        self,
        matter_id: str,
        file_id: str,
        data: bytes,
        *,
        expected_version: str,
        expected_folder: str | None = None,
        expected_name: str | None = None,
    ) -> dict[str, Any]:
        """A NEW VERSION of an existing matter file, in place, by id (revise
        mode, ss-console ``drafting/revise/versions.py``).

        The method the A&P ops workspace proved on 2026-11-04 (04:53 and
        13:56, four files, four new versions):

        1. ``GET /matters/{m}/documents/files/{f}``, the COMPARE AND STOP read:
           nothing is sent unless ``versionId == expected_version``, the file
           is not deleted, and (when given) ``folder.id == expected_folder``
           and ``name + fileExtension == expected_name``. A mismatch means
           someone saved over, moved, deleted or renamed the file since the
           caller read it.
        2. ``GET .../files/{f}/upload`` mints a presigned PUT for a new version
           of THIS file; its ``fileId`` must be ``f``.
        3. The write's intent row (``WriteRecord``), then the bytes PUT to the
           presigned URL, empty ``Content-Type``, no auth headers. There is no
           separate commit: the vendor versions the file on the PUT. A failed
           PUT records its error and raises; it is never retried blind.

        Steps 1 and 2 and the intent row are :meth:`begin_add_file_version`, the
        outcome row :meth:`end_upload`: the same halves a caller holding the
        bytes elsewhere uses. The read-back (the version id moved, the size, the
        downloaded bytes' sha256) is the caller's, by id."""
        sha = hashlib.sha256(data).hexdigest()
        pending = self.begin_add_file_version(
            matter_id, file_id, sha, expected_version=expected_version, expected_folder=expected_folder,
            expected_name=expected_name,
        )  # fmt: skip
        try:
            self._put_presigned(pending.url, data)
        except Exception as exc:
            self.end_upload(pending.write, pending.file_id, error=type(exc).__name__)
            raise
        self.end_upload(pending.write, pending.file_id)
        return {"fileId": file_id, "matterId": matter_id, "versionBefore": pending.version_before, "uploaded": True}

    def begin_add_file_version(
        self,
        matter_id: str,
        file_id: str,
        sha256: str,
        *,
        expected_version: str,
        expected_folder: str | None = None,
        expected_name: str | None = None,
    ) -> PendingUpload:
        """The first half of :meth:`add_file_version`: the compare-and-stop read, the presign for THIS file, then
        the upload's intent row carrying ``sha256``. Nothing is minted when the compare stops."""
        refuse_proof_run_write("PUT", "presigned upload")
        meta = self.request("GET", f"/matters/{matter_id}/documents/files/{file_id}")
        meta = meta if isinstance(meta, dict) else {}
        current = str(meta.get("versionId") or "")
        why = []
        if not expected_version or current != expected_version:
            why.append("its version changed")
        if meta.get("isDeleted") is not False:
            why.append("it reads deleted (or its state is unknown)")
        if expected_folder is not None and str((meta.get("folder") or {}).get("id") or "") != expected_folder:
            why.append("it is in another folder")
        if expected_name is not None and f"{meta.get('name') or ''}{meta.get('fileExtension') or ''}" != expected_name:
            why.append("it has another name")
        if why:
            raise SmokeballWriteError(f"add_file_version: file {file_id!r}: {'; '.join(why)}; nothing sent")
        info = self.request("GET", f"/matters/{matter_id}/documents/files/{file_id}/upload")
        if not isinstance(info, dict) or info.get("fileId") != file_id or not info.get("uploadUrl"):
            raise SmokeballWriteError(
                f"add_file_version: the upload answer for file {file_id!r} names another file or no URL; nothing sent"
            )
        return self._begin_upload(matter_id, file_id, str(info["uploadUrl"]), sha256, version_before=current)

    def _begin_upload(
        self, matter_id: str, file_id: str, url: str, sha256: str, *, version_before: str = ""
    ) -> PendingUpload:
        upload = WriteRecord(
            "PUT", f"/matters/{matter_id}/documents/files/{file_id}/content", matter_id, None, body_sha256=sha256
        )
        upload.begin()
        return PendingUpload(file_id, url, upload.state(), version_before)

    def end_upload(self, write: dict[str, Any], file_id: str, *, error: str | None = None) -> None:
        """The second half: the upload's outcome row, on the intent's own ``write_id`` (``write`` is
        :attr:`PendingUpload.write`, from this process or the one that began it). ``error`` is the failure, without
        the URL; none means the PUT succeeded. Never raises: the PUT has already happened, or not."""
        WriteRecord.resume(write).finish(None if error else 200, None if error else {"fileId": file_id}, error=error)

    # ---- document reads -----------------------------------------------------
    def download_file(self, matter_id: str, file_id: str) -> tuple[dict[str, Any], bytes]:
        """Fetch a matter document's bytes via the documented download flow:
        ``GET /matters/{id}/documents/files/{fileId}/download`` returns
        ``{downloadUrl, expiry, fileExtension, fileId, name, sizeBytes}`` (contract
        observed live 2026-07-05); the presigned ``downloadUrl`` is then fetched with
        NO auth headers (same S3-presign rule as the upload leg). Returns
        ``(download_info, blob)``. Size-guarded: refuses anything over
        ``_MAX_DOWNLOAD_BYTES`` up front (from the advertised sizeBytes) and again on
        the actual body, so a mislabeled giant can't flood the process."""
        info = self.request("GET", f"/matters/{matter_id}/documents/files/{file_id}/download")
        if not isinstance(info, dict) or not info.get("downloadUrl"):
            raise SmokeballWriteError(f"download: no downloadUrl for file {file_id!r} on matter {matter_id!r}")
        advertised = info.get("sizeBytes")
        if isinstance(advertised, int) and advertised > _MAX_DOWNLOAD_BYTES:
            raise DownloadTooLarge(
                f"download: file {file_id!r} is {advertised} bytes, over the {_MAX_DOWNLOAD_BYTES}-byte read limit"
            )
        try:
            resp = self._http.get(info["downloadUrl"], timeout=_timeout(self._http))
        except httpx.HTTPError as exc:
            raise SmokeballWriteError(f"presigned download GET failed: {exc}") from exc
        if resp.status_code >= 400:
            raise SmokeballWriteError(f"presigned download GET rejected with HTTP {resp.status_code}")
        blob = resp.content
        if len(blob) > _MAX_DOWNLOAD_BYTES:
            raise DownloadTooLarge(
                f"download: file {file_id!r} body is {len(blob)} bytes, over the {_MAX_DOWNLOAD_BYTES}-byte read limit"
            )
        return info, blob

    def fetch_attachment_url(self, url: str) -> bytes:
        """Fetch attachment bytes from a TIME-LIMITED vendor download URL (the
        AgentMail attachment ``download_url`` contract) for filing to a matter.

        Guardrails, because the URL argument ultimately comes from the agent
        loop on a tainted turn: https only; host must be on the allowlist
        (default: AgentMail's download hosts; override via
        ``SMOKEBALL_ATTACHMENT_URL_HOSTS``, comma-separated) so injected
        content cannot direct arbitrary web content into a matter file; no
        redirects are followed (httpx default); no auth headers are sent (the
        URL's token IS the credential); body capped at ``_MAX_DOWNLOAD_BYTES``."""
        parsed = urllib.parse.urlparse(url)
        allowed = {
            h.strip().lower()
            for h in os.environ.get("SMOKEBALL_ATTACHMENT_URL_HOSTS", _DEFAULT_ATTACHMENT_HOSTS).split(",")
            if h.strip()
        }
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed:
            raise SmokeballWriteError(
                f"attachment fetch refused: URL host {parsed.hostname!r} is not an "
                f"allowed attachment source (allowed: {sorted(allowed)})"
            )
        try:
            resp = self._http.get(url)
        except httpx.HTTPError as exc:
            raise SmokeballWriteError(f"attachment fetch failed: {exc}") from exc
        if resp.status_code >= 400:
            raise SmokeballWriteError(f"attachment fetch rejected with HTTP {resp.status_code}")
        blob = resp.content
        if len(blob) > _MAX_DOWNLOAD_BYTES:
            raise SmokeballWriteError(
                f"attachment fetch: body is {len(blob)} bytes, over the {_MAX_DOWNLOAD_BYTES}-byte limit"
            )
        return blob

    def _put_presigned(self, url: str, data: bytes) -> None:
        """PUT raw bytes to a presigned S3 upload URL. The URL is pre-authenticated
        by its signature, so we send NO ``x-api-key``/``Authorization`` and an
        EMPTY ``Content-Type`` (the header is not part of the signed request)."""
        refuse_proof_run_write("PUT", "presigned upload")
        try:
            resp = self._http.put(url, content=data, headers={"Content-Type": ""}, timeout=_timeout(self._http))
        except httpx.HTTPError as exc:
            raise SmokeballWriteError(f"presigned upload PUT failed: {exc}") from exc
        if resp.status_code >= 400:
            raise SmokeballWriteError(f"presigned upload PUT rejected with HTTP {resp.status_code}")

    def create_folder(self, matter_id: str, name: str, parent_folder_id: str | None = None) -> Any:
        """``POST /matters/{id}/documents/folders``: a document folder on a matter,
        nested under ``parent_folder_id`` or at the matter root. The MCP tool of
        the same name and the chronology runner's delivery step both call this,
        so the wire shape lives in one place."""
        body: dict[str, Any] = {"name": name}
        if parent_folder_id is not None:
            body["parentFolderId"] = parent_folder_id
        return self.request("POST", f"/matters/{matter_id}/documents/folders", json=body)

    def move_file(self, matter_id: str, file_id: str, folder_id: str, *, file_name: str) -> Any:
        """Move a matter file into another folder of the SAME matter:
        ``PATCH /matters/{id}/documents/files/{fileId}`` with ``folderId``.

        Vendor contract (docs.smokeball.com, "Patch a file", read 2026-11-24):
        a partial update of the file's metadata; "the file moves only when
        /folderId is present in the request", and the destination "is not
        validated for existence", so the caller proves the folder is on the
        matter first (``file_placement.py``). ``fileName`` is listed as
        required, so the file's own current name is sent back unchanged; the
        extension cannot change through this call. Answers 202 with an
        ``uploadUrl`` for an optional new version, which is never used here:
        a move sends no bytes. The read-back (folder, name, sha256) is the
        caller's."""
        body = {"fileName": file_name, "folderId": folder_id}
        return self.request("PATCH", f"/matters/{matter_id}/documents/files/{file_id}", json=body)

    def delete_file(self, matter_id: str, file_id: str) -> Any:
        """Delete a file from a matter (``DELETE /matters/{id}/documents/files/{fileId}``,
        async — returns the tracking Link). DESTRUCTIVE at the overlay."""
        return self.request("DELETE", f"/matters/{matter_id}/documents/files/{file_id}")

    # ---- webhook subscription management ----------------------------------
    def delete_webhook_subscription(self, subscription_id: str) -> Any:
        """Unsubscribe — ``DELETE /webhooks/{id}`` (Smokeball webhook CRUD). Used by
        the egress reconciler to remove a stale/duplicate op-managed subscription;
        a plain client method (not an MCP tool), so it carries no manifest class."""
        return self.request("DELETE", f"/webhooks/{subscription_id}")

    # ---- health -----------------------------------------------------------
    def _decode_token_scopes(self) -> list[str]:
        """Decode the current access token's granted scopes from its JWT ``scope``
        (Cognito) claim. Returns [] for an opaque/non-JWT token. Decodes only the
        payload segment and never returns the token itself — the granted scope list
        is the decisive signal for whether a 403 is a scope vs a permission denial."""
        tok = self._token
        if not tok or tok.count(".") != 2:
            return []
        payload_b64 = tok.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)  # restore base64url padding
        try:
            payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        except (ValueError, TypeError):
            return []
        raw = payload.get("scope", payload.get("scp", ""))
        if isinstance(raw, list):
            return sorted(str(s) for s in raw)
        return sorted(str(raw).split())

    def _refresh_token_persisted(self) -> bool | None:
        """Does the durable token file hold the CURRENT refresh token?

        The persist path is best-effort by design (a write failure must not
        break minting), which makes its failure silent: the in-memory token
        works until restart, then the process falls back to a dead prior file
        and the connector bricks. This check turns that silent state into an
        observable one (ss#2148) — the scheduled auth probe treats False as a
        failure so the persist race pages the same day, not at the restart.

        Compares content, never exposes it. None = not applicable
        (client_credentials mode, or no file configured).
        """
        if self.auth_mode != "authorization_code" or not self._refresh_token_file:
            return None
        try:
            on_disk = open(self._refresh_token_file, encoding="utf-8").read().strip()
        except OSError:
            return False
        return bool(self._refresh_token) and on_disk == self._refresh_token

    def auth_status(self) -> dict[str, Any]:
        """Mint a token and report connectivity — never the token/refresh value.
        ``granted_scopes`` is the decoded JWT scope claim (the live grant), so an
        operator can see exactly what the firm-delegated token is authorized for.

        NOTE (ss#2148, ADR 0080 amendment): this call performs a REAL refresh
        grant. If the vendor rotates refresh tokens on refresh, a scheduled
        auth_status probe is a KEEPALIVE — it renews the credential rather than
        watching it approach expiry. The console's token-age horizon alert is
        the backstop for the probe itself dying."""
        expires_in = self._mint_token()
        return {
            "authenticated": True,
            "auth_mode": self.auth_mode,
            "granted_scopes": self._decode_token_scopes(),
            "account_scoped": self._account_id is not None,
            "region": self.region,
            "environment": self.environment,
            "api_host": self.api_host,
            "token_expires_in": expires_in,
            "refresh_token_persisted": self._refresh_token_persisted(),
        }


# ---- env-driven construction (single source of truth) ---------------------
# The firm-delegated refresh token's durable home (ADR 0054): the Machine-hosted
# OAuth callback writes it here, and the client rewrites it in place on rotation.
_DEFAULT_REFRESH_TOKEN_FILE = "/opt/data/.smokeball-mcp/refresh_token"


def read_refresh_token(token_file: str) -> str | None:
    """Prefer the volume file (survives rotation); fall back to the
    ``SMOKEBALL_REFRESH_TOKEN`` env (cold-start seed); else None (client_credentials
    needs no token; authorization_code raises in the ctor when None)."""
    try:
        val = open(token_file, encoding="utf-8").read().strip()
        if val:
            return val
    except OSError:
        pass
    return os.environ.get("SMOKEBALL_REFRESH_TOKEN") or None


def build_client_from_env() -> SmokeballClient:
    """Construct a SmokeballClient from the connector's runtime env.

    The SINGLE source of truth for the tenant-selecting construction
    (region / environment / auth_mode / account / token file), reused by BOTH
    the MCP server's cached ``_get_client`` and the boot/connect webhook
    reconciler — so the security-sensitive mapping can never drift between the
    two (it was previously a comment-enforced "mirror"). Always passes
    ``refresh_token_file`` so a rotation during use is persisted to the canonical
    path the gateway reads, never desyncing the Machine's token."""
    token_file = os.environ.get("SMOKEBALL_REFRESH_TOKEN_FILE") or _DEFAULT_REFRESH_TOKEN_FILE
    return SmokeballClient(
        region=os.environ.get("SMOKEBALL_REGION", "us"),
        environment=os.environ.get("SMOKEBALL_ENVIRONMENT", "staging"),
        client_id=os.environ["SMOKEBALL_CLIENT_ID"],
        client_secret=os.environ["SMOKEBALL_CLIENT_SECRET"],
        api_key=os.environ["SMOKEBALL_API_KEY"],
        auth_mode=os.environ.get("SMOKEBALL_AUTH_MODE", "client_credentials"),
        refresh_token=read_refresh_token(token_file),
        refresh_token_file=token_file,
        account_id=os.environ.get("SMOKEBALL_ACCOUNT_ID") or None,
    )
