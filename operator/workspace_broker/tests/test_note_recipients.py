"""Who a new-message SMD note may reach, read from either home (critique fix 1):
the seat-level ``scope.note_recipients`` first, else the smd-note skill's
``settings.scheduled_recipients``. All three readers decide through
``note_recipients.authored``: the note's preview, the bound send's recipient
check and the participant fence's ``skill:smd-note`` lane.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_note_verbs as nv
import test_reply_binding as rb
from workspace_broker import note_recipients, participant_fence, reply_scheduled

SECOND = "second@firm.example"
#: Two admins; the skill authors only the first.
TWO_ADMINS = rb.NOTE_YAML.replace(f"    - {rb.ADMIN}\n", f"    - {rb.ADMIN}\n    - {SECOND}\n", 1)


def _with_seat_key(yaml_text: str, *addresses: str) -> str:
    listed = "".join(f"    - {a}\n" for a in addresses)
    return (
        yaml_text.replace("  admins:\n", f"  note_recipients:\n{listed}  admins:\n", 1)
        if addresses
        else (yaml_text.replace("  admins:\n", "  note_recipients: []\n  admins:\n", 1))
    )


def test_the_seat_key_when_authored_is_the_list() -> None:
    doc = {"scope": {"note_recipients": ["Second@Firm.Example"]}, "personas": []}
    assert note_recipients.authored(doc) == [SECOND]


def test_absent_the_seat_key_the_skill_entry_is_read_as_before(tmp_path: Path) -> None:
    import yaml

    doc = yaml.safe_load(rb.NOTE_YAML)
    assert note_recipients.seat_level(doc) is None and note_recipients.authored(doc) == [rb.ADMIN]


def test_an_authored_empty_seat_key_authors_nobody() -> None:
    """FALSIFIER: fall back to the skill whenever the list is empty, and this fails."""
    doc = {
        "scope": {"note_recipients": []},
        "personas": [
            {"skills": [{"name": "smd-note", "enabled": True, "settings": {"scheduled_recipients": rb.ADMIN}}]}
        ],
    }
    assert note_recipients.authored(doc) == []


def test_the_preview_reaches_an_admin_the_seat_key_authors(tmp_path: Path) -> None:
    broker, _ = nv._new_seat(tmp_path, _with_seat_key(TWO_ADMINS, SECOND))
    out = nv._call(broker, "note_preview", **nv._new_req(to=SECOND))
    assert out["accepted"] is True and out["sender"] == SECOND


def test_the_preview_refuses_the_skills_admin_once_the_seat_key_leaves_her_out(tmp_path: Path) -> None:
    broker, _ = nv._new_seat(tmp_path, _with_seat_key(TWO_ADMINS, SECOND))
    out = nv._call(broker, "note_preview", **nv._new_req())
    assert out["accepted"] is False and "note_recipients" in out["reason"]


def test_the_bound_send_reads_the_seat_key(tmp_path: Path) -> None:
    broker, _ = nv._new_seat(tmp_path, _with_seat_key(TWO_ADMINS, SECOND))
    assert reply_scheduled.scheduled_recipient_ok(broker, "note_job", SECOND) is True
    assert reply_scheduled.scheduled_recipient_ok(broker, "note_job", rb.ADMIN) is False


def test_the_fence_work_kind_reads_the_seat_key(tmp_path: Path) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(_with_seat_key(TWO_ADMINS, SECOND))
    assert participant_fence.seat_facts(path).lanes["skill:smd-note"] == frozenset({SECOND})
    path.write_text(TWO_ADMINS)
    assert participant_fence.seat_facts(path).lanes["skill:smd-note"] == frozenset({rb.ADMIN})
    path.write_text(_with_seat_key(TWO_ADMINS))
    assert participant_fence.seat_facts(path).lanes["skill:smd-note"] == frozenset()


def test_a_new_message_note_sent_by_note_send_reaches_the_seat_keys_admin(tmp_path: Path) -> None:
    broker, box = nv._new_seat(tmp_path, _with_seat_key(TWO_ADMINS, SECOND))
    req = nv._new_req(to=SECOND)
    confirm = nv._call(broker, "note_preview", **req, send=True)["digest"]
    assert nv._call(broker, "note_send", **req, confirm=confirm)["outcome"] == "sent"
    assert [r["emailAddress"]["address"] for r in box.bodies[-1]["message"]["toRecipients"]] == [SECOND]


def test_a_seat_key_of_another_shape_authors_nobody_and_null_is_absent() -> None:
    """FALSIFIER: read a scalar as a comma string, as the skill entry is read, and a malformed key
    authors whoever it names; read null as authored, and the validators' "absent" disagrees."""
    skill = {"skills": [{"name": "smd-note", "enabled": True, "settings": {"scheduled_recipients": rb.ADMIN}}]}
    assert note_recipients.authored({"scope": {"note_recipients": rb.ADMIN}, "personas": [skill]}) == []
    assert note_recipients.authored({"scope": {"note_recipients": ["@firm.example", SECOND]}}) == [SECOND]
    assert note_recipients.authored({"scope": {"note_recipients": None}, "personas": [skill]}) == [rb.ADMIN]


def test_the_firms_real_config_authors_one_recipient_at_its_own_mail_domain() -> None:
    """The client seat's own customer.yaml, read as the broker reads it (``authored``): exactly one person may
    receive a new-message note, at the firm's own mail domain (its ``@domain`` roster entry in the same file).
    No address is written here: the check reads both from the file the seat is published from."""
    import yaml

    path = Path(__file__).resolve().parents[2] / "customers" / "ashton-price" / "customer.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    domains = {str(e)[1:].lower() for e in doc["scope"]["inbound_allow_from"] if str(e).startswith("@")}
    got = note_recipients.authored(doc)
    assert len(got) == 1 and domains and got[0].rsplit("@", 1)[1] in domains
