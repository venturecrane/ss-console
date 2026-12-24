"""R2 over the aws CLI: release artifacts, skills manifests, per-seat pointers.

Credentials are the operator-local R2_* set provision-customer.sh uses (run under
``infisical run --env=prod --path=/ss``); they reach the aws CLI as environment
on the child process only and are never printed.

Keys this module reads or writes (bucket R2_BUCKET_CONFIG, default
smd-customer-config):

  fleet/images/<digest-hex>/release.json            fleet build writes
  fleet/images/<digest-hex>/image-manifest.json     fleet build writes (from the image)
  fleet/images/<digest-hex>/image-capabilities.json fleet build writes (from the image)
  fleet/images/<digest-hex>/required-env.json       fleet build writes (from the image)
  fleet/images/<digest-hex>/lane-inputs.json        fleet build writes (same commit)
  fleet/skills/<version>.json                       CI writes (scripts/ci-publish-skills.sh)
  vaults/<slug>/skills-pointer.json                 ONLY `fleet release --skills` writes
  fleet/bundles/<name>/<version>.json               CI writes (scripts/ci-publish-bundle.sh)
  fleet/bundles/<name>/<version>.tar.zst            CI writes
  vaults/<slug>/bundles/<name>-pointer.json         ONLY the bundle step (bundles.py) writes

The pointer key is assembled from a validated slug and checked against a
whole-string pattern before every write, the same belt as the CI config
publisher's assert_config_key.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.request
from typing import Any, Callable, Mapping

from ..r2_env import aws_env
from . import ids
from .runner import Runner, ToolingError

#: The one Python home of the laptop/CI R2 names (scripts/lib/r2-creds.sh is the
#: shell twin). The seat reads the same names through its own contract,
#: operator/hermes-smd-overlay/contracts/consumes.yaml.
ACCESS_KEY_ENV = "R2_ACCESS_KEY_ID"
SECRET_KEY_ENV = "R2_SECRET_ACCESS_KEY"
ENDPOINT_ENV = "R2_ENDPOINT_URL"
CONFIG_BUCKET_ENV = "R2_BUCKET_CONFIG"
CONFIG_BUCKET_DEFAULT = "smd-customer-config"

#: The aws client's own error code for an object that is not there: ``An error occurred (404) when calling the
#: HeadObject operation`` from ``s3 cp``, ``(NoSuchKey)`` from a GetObject.
NOT_FOUND_RE = re.compile(r"An error occurred \((?:404|NoSuchKey)\) when calling")

POINTER_KEY_RE = re.compile(
    r"^vaults/[a-z0-9][a-z0-9-]{0,38}[a-z0-9]/(skills-pointer|bundles/[a-z][a-z0-9-]{0,31}-pointer)\.json$"
)
FLEET_KEY_RE = re.compile(r"^fleet/(images/[0-9a-f]{64}/[a-z-]+\.json|skills/[0-9]{12}-[0-9a-f]{8}\.json)$")


def image_key(digest: str, name: str) -> str:
    return f"fleet/images/{ids.digest_hex(digest)}/{name}"


def skills_manifest_key(version: str) -> str:
    return f"fleet/skills/{ids.skills_version(version)}.json"


def pointer_key(seat: str) -> str:
    return f"vaults/{ids.slug(seat)}/skills-pointer.json"


def bundle_manifest_key(name: str, version: str) -> str:
    return f"fleet/bundles/{ids.bundle_name(name)}/{ids.bundle_version(version)}.json"


def bundle_tarball_key(name: str, version: str) -> str:
    return f"fleet/bundles/{ids.bundle_name(name)}/{ids.bundle_version(version)}.tar.zst"


def bundle_pointer_key(seat: str, name: str) -> str:
    return f"vaults/{ids.slug(seat)}/bundles/{ids.bundle_name(name)}-pointer.json"


def creds_in_env(env: Mapping[str, str]) -> bool:
    """Whether the operator R2 set is in ``env`` (membership, not a value check)."""
    return ACCESS_KEY_ENV in env


def required_config_bucket(env: Mapping[str, str] | None = None) -> str:
    """The config bucket for a caller that insists it be named: a KeyError when it is not."""
    src = os.environ if env is None else env
    return src[CONFIG_BUCKET_ENV]


def boto3_client(env: Mapping[str, str] | None = None) -> Any:
    """A boto3 S3 client on R2 from the operator R2 set; a KeyError names a missing one.

    boto3 is imported here, late, so a caller's dry run works without it.
    """
    import boto3

    src = os.environ if env is None else env
    return boto3.client(
        "s3",
        endpoint_url=src[ENDPOINT_ENV],
        aws_access_key_id=src[ACCESS_KEY_ENV],
        aws_secret_access_key=src[SECRET_KEY_ENV],
        region_name="auto",
    )


def cloudflare_token_id(token: str) -> str:
    """The id of a Cloudflare API token (/user/tokens/verify): R2's S3 key id for it."""
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/user/tokens/verify",
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    # A constant https URL with no interpolation; no caller supplies a scheme.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - a constant https URL; no caller supplies a scheme
        payload = json.loads(resp.read().decode("utf-8"))
    token_id = (payload.get("result") or {}).get("id")
    if not payload.get("success") or not token_id:
        raise RuntimeError("/user/tokens/verify did not return a token id")
    return str(token_id)


def derived_credentials(
    env: Mapping[str, str] | None = None, token_id: Callable[[str], str] = cloudflare_token_id
) -> tuple[str, str, str]:
    """(key id, secret, endpoint): the R2 set if present, else derived from Cloudflare.

    The derivation scripts/lib/r2-creds.sh derive_r2_creds makes: the key id is
    the Cloudflare API token's own id, the secret the sha256 of its value, the
    endpoint the account's. Derive, never mint, and never print.
    """
    src = os.environ if env is None else env
    key_id = src.get(ACCESS_KEY_ENV)
    secret = src.get(SECRET_KEY_ENV)
    if not key_id or not secret:
        token = src.get("CLOUDFLARE_API_TOKEN")
        if not token:
            raise RuntimeError("no R2 credentials and no CLOUDFLARE_API_TOKEN to derive them from")
        key_id = token_id(token)
        secret = hashlib.sha256(token.encode("utf-8")).hexdigest()
    endpoint = src.get(ENDPOINT_ENV)
    if not endpoint:
        account = src.get("CLOUDFLARE_ACCOUNT_ID")
        if not account:
            raise RuntimeError(f"{ENDPOINT_ENV} unset and CLOUDFLARE_ACCOUNT_ID not available")
        endpoint = f"https://{account}.r2.cloudflarestorage.com"
    return key_id, secret, endpoint


class R2:
    def __init__(self, runner: Runner, env: dict[str, str] | None = None) -> None:
        self.runner = runner
        src = env if env is not None else dict(os.environ)
        self.bucket = src.get(CONFIG_BUCKET_ENV) or CONFIG_BUCKET_DEFAULT
        self.endpoint = src.get(ENDPOINT_ENV, "")
        # The region pin lives in bin/lib/r2_env.py (2026-10-31 and 2026-11-16).
        self._auth = aws_env(src.get(ACCESS_KEY_ENV, ""), src.get(SECRET_KEY_ENV, ""))

    def _require_creds(self) -> None:
        if not (self.endpoint and self._auth["AWS_ACCESS_KEY_ID"] and self._auth["AWS_SECRET_ACCESS_KEY"]):
            raise ToolingError(
                f"R2 credentials missing ({ENDPOINT_ENV} / {ACCESS_KEY_ENV} / {SECRET_KEY_ENV}). "
                "Run under: infisical run --env=prod --path=/ss --silent -- operator/bin/fleet ..."
            )

    def _aws(self, *args: str, input_text: str | None = None) -> Any:
        self._require_creds()
        return self.runner.run(
            ["aws", *args, "--endpoint-url", self.endpoint], env=self._auth, input_text=input_text, timeout=120
        )

    def get_bytes(self, key: str, strict: bool = False) -> bytes | None:
        """The object's bytes, or None on a 404. Any other failure is a ToolingError.

        ``strict``: None only when the client names the error code itself (:data:`NOT_FOUND_RE`), so an error
        that merely mentions a missing thing (an endpoint, a profile) is a failure, never "no object"."""
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "obj")
            res = self._aws("s3", "cp", f"s3://{self.bucket}/{key}", dest, "--only-show-errors")
            if not res.ok:
                if strict:
                    if NOT_FOUND_RE.search(res.text):
                        return None
                elif "404" in res.text or "does not exist" in res.text.lower() or "not found" in res.text.lower():
                    return None
                raise ToolingError(f"R2 read of {key} failed: {res.text.strip()[:300]}")
            with open(dest, "rb") as fh:
                return fh.read()

    def get_json(self, key: str) -> Any | None:
        raw = self.get_bytes(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ToolingError(f"R2 object {key} is not JSON") from exc

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/json") -> None:
        if not (POINTER_KEY_RE.match(key) or FLEET_KEY_RE.match(key)):
            raise ValueError(f"refusing to write R2 key outside the fleet key spaces: {key}")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "obj")
            with open(src, "wb") as fh:
                fh.write(data)
            res = self._aws(
                "s3", "cp", src, f"s3://{self.bucket}/{key}", "--only-show-errors", "--content-type", content_type
            )
            if not res.ok:
                raise ToolingError(f"R2 write of {key} failed: {res.text.strip()[:300]}")
        back = self.get_bytes(key)
        if back != data:
            raise ToolingError(f"R2 read-back of {key} does not match what was written")

    def put_json(self, key: str, value: Any) -> bytes:
        data = (json.dumps(value, indent=1, sort_keys=True) + "\n").encode()
        self.put_bytes(key, data)
        return data

    def delete(self, key: str) -> None:
        if not POINTER_KEY_RE.match(key):
            raise ValueError(f"refusing to delete R2 key outside the pointer key space: {key}")
        res = self._aws("s3", "rm", f"s3://{self.bucket}/{key}", "--only-show-errors")
        if not res.ok:
            raise ToolingError(f"R2 delete of {key} failed: {res.text.strip()[:300]}")

    def head(self, key: str) -> dict[str, Any] | None:
        res = self._aws("s3api", "head-object", "--bucket", self.bucket, "--key", key)
        if not res.ok:
            if "404" in res.text or "Not Found" in res.text:
                return None
            raise ToolingError(f"R2 head of {key} failed: {res.text.strip()[:300]}")
        try:
            return json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            return {}

    def exists_prefix(self, prefix: str) -> bool:
        res = self._aws("s3", "ls", f"s3://{self.bucket}/{prefix}")
        if res.ok:
            return bool(res.stdout.strip())
        if res.rc == 1 and not res.stderr.strip():
            return False  # `aws s3 ls` exits 1 with no output for an empty prefix
        raise ToolingError(f"R2 list of {prefix} failed: {res.text.strip()[:300]}")
