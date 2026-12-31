"""What the laptop's scripts ask of customer.yaml (bin/customer-setting), asked the way each script asks it.

One rule for them all: a file that cannot be read stops the script with the file and the reason. Before 2026-12-27 a
broken file made the Smokeball connect script print a staging link for the firm, the Microsoft re-consent script use
an address its awk had scraped from it, and the boot smoke call the seat's skill "not enabled".
"""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from bin.lib.customer_setting import administrator, authored_guest, channels, connector

REPO = Path(__file__).resolve().parents[3]
OPERATOR = REPO / "operator"
BROKEN = "users:\n  - email: a@example.com\n    role: administrator\nconnectors: [unclosed\n"
SEAT = """
customer_id: a-seat
fly_region: phx
machine: {size: %s, memory_mb: 4096}
connectors:
  Off: null
  Email:
    adapter: msgraph
    backend: mcp:msgraph-mail
    msgraph_auth: {tenant_id: ' T-1 ', client_id: C-1}
  PracticeManagement: {adapter: smokeball, backend: 'mcp:smokeball', environment: Production, region: ''}
personas:
  - skills: [{name: on-skill}, {name: off-skill, enabled: false}]
users:
  - {email: staff@example.com, role: staff}
  - {role: administrator}
  - {email: boss@example.com, role: %s}
"""


@pytest.fixture
def seat(tmp_path: Path) -> Path:
    """A checkout whose only client is ``a-seat``; everything but the two scripts in bin/ is this one's own."""
    (tmp_path / "bin").mkdir()
    for name in ("connect-smokeball.sh", "reauth-connector.sh"):
        (tmp_path / "bin" / name).write_text((REPO / "bin" / name).read_text())
    home = tmp_path / "operator/customers/a-seat"
    home.mkdir(parents=True)
    for part in ("templates", "hermes-smd-overlay"):
        (tmp_path / "operator" / part).symlink_to(OPERATOR / part)
    # Real folders: a script finds its checkout by the path it was run at, `..` from a link's target is not here.
    (tmp_path / "operator/bin/lib").mkdir(parents=True)
    for path in (*(OPERATOR / "bin").glob("*"), *(OPERATOR / "bin/lib").glob("*")):
        if path.name != "lib":
            (tmp_path / path.relative_to(REPO)).symlink_to(path)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    ref = "a" * 40
    uv = f'#!/usr/bin/env bash\nwhile [ "$1" != python3 ]; do shift; done; shift\nexec "{sys.executable}" "$@"\n'
    fleet = f'#!/usr/bin/env bash\necho \'[{{"seat": "a-seat", "overlay": "{ref}", "drift": []}}]\'\n'
    for name, body in (("uv", uv), ("fly", f"#!/usr/bin/env bash\necho {ref}\n"), ("fleet", fleet)):
        (stubs / name).write_text(body)
        (stubs / name).chmod(0o755)
    return home / "customer.yaml"


def _bash(seat: Path, *words: str, **env: str) -> subprocess.CompletedProcess[str]:
    root = seat.parents[3]
    path = f"{root / 'stubs'}:{os.environ['PATH']}"
    return subprocess.run(  # noqa: S603 - this repository's own scripts, on a synthetic seat
        ["bash", *words],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": path, "SMD_FLEET_BIN": str(root / "stubs/fleet"), **env},
        cwd=root,
        timeout=120,
    )


def _render(seat: Path) -> subprocess.CompletedProcess[str]:
    out = seat.parents[3] / "fly.toml"
    return _bash(seat, str(seat.parents[3] / "operator/bin/lib/render-fly-toml.sh"), "a-seat", str(out))


@pytest.mark.parametrize(
    ("size", "kind", "cpus"),
    [("shared-cpu-1x", "shared", 1), ("shared-cpu-4x", "shared", 4), ("performance-2x", "performance", 2)],
)
def test_a_seat_renders_the_cpus_its_size_names(seat: Path, size: str, kind: str, cpus: int) -> None:
    seat.write_text(SEAT % (size, "principal"))
    done = _render(seat)
    assert done.returncode == 0, done.stderr
    (vm,) = tomllib.loads((seat.parents[3] / "fly.toml").read_text())["vm"]
    assert (vm["size"], vm["cpu_kind"], vm["cpus"], vm["memory"]) == (size, kind, cpus, "4096")
    assert authored_guest(seat) == (kind, cpus, 4096)


@pytest.mark.parametrize("size", ["shared-cpu-3x", "medium", "performance-cpu-2x", "null"])
def test_a_size_fly_does_not_sell_renders_nothing(seat: Path, size: str) -> None:
    seat.write_text(SEAT % (size, "principal"))
    done = _render(seat)
    assert done.returncode == 1 and "is not a Fly guest" in done.stderr
    with pytest.raises(ValueError, match="not a Fly guest"):
        authored_guest(seat)


def test_an_unsaid_size_renders_the_default_and_is_never_held_against_the_guest(seat: Path) -> None:
    seat.write_text("customer_id: a-seat\nfly_region: phx\n")
    assert _render(seat).returncode == 0
    (vm,) = tomllib.loads((seat.parents[3] / "fly.toml").read_text())["vm"]
    assert (vm["size"], vm["cpus"], vm["memory"]) == ("shared-cpu-2x", 2, "2048")
    with pytest.raises(ValueError, match="not a Fly guest"):
        authored_guest(seat)


def test_a_connector_answers_by_field(seat: Path) -> None:
    seat.write_text(SEAT % ("shared-cpu-2x", "principal"))
    fields = ("environment=staging", "auth_mode=client_credentials", "account_id", "region=us")
    assert connector(seat, "backend=mcp:smokeball", *fields) == ["production", "client_credentials", "", "us"]
    auth = ("msgraph_auth.tenant_id", "msgraph_auth.client_id", "msgraph_auth.mailbox")
    assert connector(seat, "adapter=msgraph", *auth) == ["T-1", "C-1", ""]
    assert connector(seat, "backend=mcp:ga4", "property_id", "msgraph_auth.mailbox") == ["", ""]
    assert channels(seat)[:2] == ["adapter=msgraph", "backend=mcp:msgraph-mail"]
    seat.write_text("")
    assert channels(seat) == [] and connector(seat, "backend=mcp:smokeball", "region=us") == ["us"]


@pytest.mark.parametrize("role", ["principal", "administrator"])
def test_the_administrator_by_either_word_and_nobody_else(seat: Path, role: str) -> None:
    seat.write_text(SEAT % ("shared-cpu-2x", role))
    assert administrator(seat) == ["boss@example.com"]
    seat.write_text(SEAT % ("shared-cpu-2x", "staff"))
    assert administrator(seat) == []


def _connect(seat: Path) -> subprocess.CompletedProcess[str]:
    env = {"OPERATOR_OAUTH_STATE_MASTER": "m", "SMOKEBALL_STAGING_CLIENT_ID": "s", "SMOKEBALL_PROD_CLIENT_ID": "p"}
    return _bash(seat, "bin/connect-smokeball.sh", "a-seat", **env)


def _reauth(seat: Path) -> subprocess.CompletedProcess[str]:
    words = "ADMIN_BASE_URL PORTAL_BASE_URL OAUTH_STATE_SIGNING_KEY MICROSOFT_GRAPH_CLIENT_ID REAUTH_REVIEWER_ID"
    env = {**dict.fromkeys(words.split(), "x"), "REAUTH_CUSTOMER_EMAIL": "", "DRY_RUN": "1"}
    return _bash(seat, "bin/reauth-connector.sh", "a-seat", "microsoft-graph", **env)


@pytest.mark.parametrize("roles", [["principal"], ["principal", "staff"], ["staff", "administrator", "principal"]])
def test_the_re_consent_email_goes_to_exactly_one_address(seat: Path, roles: list[str]) -> None:
    """Until 2026-12-27 the script's awk gave the address on two lines when another user came after."""
    people = [f"  - email: person{n}@example.com\n    role: {role}\n" for n, role in enumerate(roles)]
    seat.write_text("users:\n" + "".join(people))
    said = _reauth(seat).stdout
    to = said.partition("Principal email:")[2].partition("Authorize URL:")[0].split()
    assert to == [f"person{next(n for n, r in enumerate(roles) if r != 'staff')}@example.com"]


def _work_kind(seat: Path, work_kind: str = "marketing") -> subprocess.CompletedProcess[str]:
    """The boot smoke's own function, with the smoke's own way of stopping."""
    script = f"""set -euo pipefail
fail() {{ echo "FATAL: $*" >&2; exit 9; }}
SMD_FIRM_INPUT_KINDS="on off"; smd_kind_skill() {{ echo "$1-skill"; }}
OVERLAY_DIR={OPERATOR / "hermes-smd-overlay"}; CUSTOMER_YAML={seat}
eval "$(sed -n '/^kind_skill_enabled() {{/,/^}}/p' {OPERATOR / "bin/boot-smoke-test.sh"})"
if kind_skill_enabled {work_kind}; then echo enabled; else echo not-enabled; fi"""
    return _bash(seat, "-c", script)


def test_a_file_that_cannot_be_read_stops_every_script_with_the_file_and_the_reason(seat: Path) -> None:
    seat.write_text(SEAT % ("shared-cpu-2x", "administrator"))
    assert "auth.smokeball.com/" in _connect(seat).stdout
    assert "boss@example.com" in _reauth(seat).stdout
    assert [_work_kind(seat, name).stdout.strip() for name in ("on", "off")] == ["enabled", "not-enabled"]
    seat.write_text(BROKEN)
    for script in (_connect, _reauth, _work_kind, _render):
        done = script(seat)
        assert done.returncode, script.__name__
        assert str(seat) in done.stderr and "while parsing" in done.stderr, (script.__name__, done.stderr)
        assert not done.stdout.strip(), (script.__name__, done.stdout)
