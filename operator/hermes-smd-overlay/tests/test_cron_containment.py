"""Sentinel helpers for the durable cron containment lever (ss-console#2276)."""

from __future__ import annotations

from pathlib import Path

from core.scheduler import off_switch


def test_sentinel_path_prefers_arg_then_env_then_default(monkeypatch):
    assert str(off_switch.path("/x")) == "/x/CRON_CONTAINMENT"
    monkeypatch.setenv("HERMES_HOME", "/y")
    assert str(off_switch.path()) == "/y/CRON_CONTAINMENT"
    monkeypatch.delenv("HERMES_HOME", raising=False)
    assert str(off_switch.path()) == "/opt/data/CRON_CONTAINMENT"


def test_active_and_reason_roundtrip(tmp_path):
    assert off_switch.state(str(tmp_path)) is False
    assert off_switch.reason(str(tmp_path)) == ""
    f = tmp_path / "CRON_CONTAINMENT"
    f.write_text("ss#2258: fabricated sends, seat contained\nsecond line ignored\n")
    assert off_switch.state(str(tmp_path)) is True
    assert off_switch.reason(str(tmp_path)) == "ss#2258: fabricated sends, seat contained"


def test_empty_sentinel_is_active_with_blank_reason(tmp_path):
    (tmp_path / "CRON_CONTAINMENT").write_text("")
    assert off_switch.state(str(tmp_path)) is True
    assert off_switch.reason(str(tmp_path)) == ""


def test_directory_named_like_sentinel_is_not_active(tmp_path):
    (tmp_path / "CRON_CONTAINMENT").mkdir()
    assert off_switch.state(str(tmp_path)) is False


# ---------------------------------------------------------------------------
# tri-state read (ss-console#2291)
# ---------------------------------------------------------------------------


def test_state_is_a_real_bool_when_the_volume_is_readable(tmp_path):
    assert off_switch.state(str(tmp_path)) is False
    (tmp_path / "CRON_CONTAINMENT").write_text("contained\n")
    assert off_switch.state(str(tmp_path)) is True


def test_state_is_unknown_when_the_sentinel_cannot_be_read(tmp_path, monkeypatch):
    """A permission error is not evidence of absence. Reporting it as False
    would publish a contained seat as a normal one (ss-console#2276)."""

    def _denied(self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "is_file", _denied)
    assert off_switch.state(str(tmp_path)) is None


def test_state_is_unknown_when_the_home_is_absent(tmp_path):
    assert off_switch.state(str(tmp_path / "not-mounted")) is None


def test_a_boot_that_cannot_read_the_switch_starts_the_routines(tmp_path, monkeypatch):
    """Unknown is not thrown: the boot's own volume checks stop it long before this is asked."""
    from bootstrap.translate import _start_routines

    created: list[str] = []

    class Store:
        def list_jobs(self, include_disabled=False):
            return []

        def create_job(self, **entry):
            created.append(entry["name"])
            return entry

        def remove_job(self, job_id):
            return True

    settings = {
        "personas": [
            {
                "slug": "crane",
                "skills": [{"name": "digest", "enabled": True, "initiation": {"scheduled": True}}],
                "cron": [{"skill": "digest", "schedule": "0 7 * * *"}],
            }
        ]
    }

    def boot():
        created.clear()
        _start_routines(settings, tmp_path, tmp_path / "profiles", lambda _slug: Store())
        return list(created)

    (tmp_path / "CRON_CONTAINMENT").write_text("")
    assert boot() == []
    monkeypatch.setattr(off_switch, "state", lambda _home=None: None)
    assert boot() == ["op-managed:crane:digest"]
