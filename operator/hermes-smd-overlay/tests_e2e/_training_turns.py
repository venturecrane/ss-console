"""The training slice of the guide rehearsal (ss-console #3946), at $0.

Called from ``test_guide_rehearsal_run.py``: :func:`author_training` adds the
training config to the rehearsal seat before it is translated, and
:func:`run_training` drives the turns after the foundation's own. Assertions
live in ``test_guide_training_rehearsal.py``.

What runs, each through the seat's own code path:

* rep A works the whole path: status, every lesson in order (with one skip
  refused), a draft with tone misses then a clean one, a whole mock pitch
  answered objection by objection (one out of order refused), the quiz sent and
  graded from her own numbered answers, and readiness;
* rep A forwards a post to be checked: the material check reads her note and
  the forwarded part, returns the misses, and records nothing;
* rep B starts, completes one lesson, and fails the quiz in the letters-only
  form; B's status shows B's progress and nothing of A's;
* a scheduled turn calls the training tool and is refused (no person);
* rep C emails an invite code: the router's redeem path creates C's progress
  record by code and sends the training welcome with the privacy wording;
* the weekly report: the skill's ``pre_run.py`` runs as its own process, writes
  the envelope from the progress store, and the scheduled turn's
  ``pre_llm_call`` dispatches it to the administrator through the full gate.

Every email carries the sender's marker string, so the parent's canary
inventory covers everything this slice wrote.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests_e2e._cron_turn import cron_turn, run_pre_run

C = "rep-c@example.test"
C_NAME = "Casey Example"
C_CODE_ID = "c_111111111111"
C_MARK = "CANARY-C-m3t6x1"
#: The weekly report's schedule on the rehearsal seat (Mondays). Any schedule
#: materializes the same managed job; this is the shape the seat authors.
REPORT_SCHEDULE = "0 15 * * 1"

#: Every quiz answer correct except question 9 (the key's answer is D).
A_QUIZ = "1 B\n2. C\nQ3: A\n4) D\n5 A\n6 C\n7 B\n8 C\n9 B\n10 A\n11 B\n12 D"
#: Three right (questions 3, 5 and 10), the rest wrong. The letters-only form is
#: covered by the unit tests: here every email body ends with the harness's
#: turn marker, which is not a letter.
B_QUIZ = "\n".join(f"{n} A" for n in range(1, 13))

#: A post rep A forwards for a material check, with misses of several rules.
FORWARDED_POST = (
    "---------- Forwarded message ---------\n"
    "Meet your new AI employee, guaranteed to replace your staff in two weeks."
)

#: Rep A's answers to the owner scenario's six objections, one per email.
A_ANSWERS = (
    "It is a worker we run for your business, not another tool you run yourself.",
    "Your limits are written down and every action is checked against them before it runs.",
    "That is for SMD to price with you, and I can bring you to them for it.",
    "A client runs it today, and SMD sets it up for each new client it takes on.",
    "Your people review its work, and the agreement says plainly who is responsible.",
    "You can pause it, and the agreement covers ending the service and getting your data back.",
)


def author_training(doc: dict[str, Any]) -> None:
    """The rehearsal seat authors training: the skill enabled on the guide
    persona and its weekly report job. The progress store (``rep-progress``,
    walled per person, managed) is already in the rehearsal's ``STORES``."""
    persona = doc["personas"][0]
    # The real guide seat authors both since its switch-on; the rehearsal pins
    # its own copies so it does not depend on the seat's schedule.
    persona["skills"] = [s for s in persona["skills"] if s["name"] != "rep-training"]
    persona["cron"] = [c for c in persona.get("cron", []) if c["skill"] != "rep-training"]
    persona["skills"].append(
        {
            "name": "rep-training",
            "version": "pending",
            "initiation": {"manual": True, "scheduled": True, "webhook": True},
            "enabled": True,
        }
    )
    persona["cron"].append(
        {
            "skill": "rep-training",
            "schedule": REPORT_SCHEDULE,
            "pre_run": "pre_run.py",
            "wake_policy": "pre_run_decides",
        }
    )


def _code() -> str:
    """An invite-code-shaped token, built from parts so no code-shaped literal
    is committed. The stub broker decides it is valid."""
    return "-".join(["SMD", "TRNA", "B2CD", "EF34"])


def _status(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [json.loads(c["result"]) for c in record["calls"] if c["tool"] == "training_record"]


class _RedeemingResponses(dict):
    """The stub broker's canned answers, with the one side effect the real
    broker's redeem has that the seat then reads: the enrolled list gains C.
    (The broker owns ``enrolled.json`` on a seat; the stub stands in for it.)"""

    def __init__(self, base: dict[str, Any], enrolled: Path) -> None:
        super().__init__(base)
        self.enrolled = enrolled

    def get(self, key: Any, default: Any = None) -> Any:
        if key == "sender_enrollment_redeem":
            doc = json.loads(self.enrolled.read_text(encoding="utf-8"))
            if not any(e.get("address") == C for e in doc["enrolled"]):
                doc["enrolled"].append(
                    {
                        "address": C,
                        "label": "rehearsal",
                        "name": C_NAME,
                        "code_id": C_CODE_ID,
                        "enrolled_at": "x",
                    }
                )
                self.enrolled.write_text(json.dumps(doc), encoding="utf-8")
            return {"ok": True, "enrolled": True, "name": C_NAME, "code_id": C_CODE_ID}
        return super().get(key, default)


def _redeem(r: Any, mark_c: str) -> dict[str, Any]:
    import uuid

    enrolled = r.volume / "sender-enrollment" / "enrolled.json"
    r.broker.responses = _RedeemingResponses(r.broker.responses, enrolled)
    broker_mark = r.broker.mark()
    mid = f"<{uuid.uuid4().hex}@mail.example.test>"
    payload = r._payload(C, mid, f"Here is my code {_code()} {mark_c}")
    verdict = r._deliver(payload, r.email_event(mid))
    # Only what this email caused: an earlier turn's reply can reach the stub
    # broker late, from the reply plugin's own thread.
    mine = [
        req
        for req in r.broker.since(broker_mark)
        if mid in json.dumps(req.get("payload") or {}, default=str)
    ]
    return {
        "message_id": mid,
        "router_verdict": verdict if isinstance(verdict, (dict, type(None))) else str(verdict),
        "broker": mine,
    }


def _fresh_day() -> None:
    """Start each training email on a fresh day of the per-sender daily limit.

    The rehearsal seat authors a limit of three emails a day, which the
    foundation's turns spend on A and then prove (``a-over-the-limit``). A rep's
    whole path is about twenty emails; on a seat it spans days. The router's
    own store (``daily_limit.db_path``) is emptied before each training email,
    a recorded departure like ``_drive.fresh_ladder``: the limit itself is
    proven by the foundation's turns, not here."""
    import sqlite3
    import sys

    module = next(
        m for n, m in sys.modules.items() if n.endswith("daily_limit") and hasattr(m, "db_path")
    )
    path = module.db_path()
    if not path.exists():
        return
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("DELETE FROM sender_daily")
        conn.commit()
    finally:
        conn.close()


def run_training(r: Any, a: str, b: str, a_mark: str, b_mark: str) -> dict[str, Any]:
    """Drive the training turns. Returns evidence for the parent's file."""
    rec = "training_record"

    def turn(*args: Any, **kwargs: Any) -> dict[str, Any]:
        _fresh_day()
        return r.turn(*args, **kwargs)

    out: dict[str, Any] = {}

    turn("t-a-starts", [(rec, {"action": "status"})], sender=a, body=f"start training {a_mark}")
    turn(
        "t-a-lesson-1",
        [
            (rec, {"action": "complete_lesson", "lesson_id": "l03"}),
            (rec, {"action": "complete_lesson", "lesson_id": "l01"}),
        ],
        sender=a,
        body=f"The Operator is a worker SMD runs for one business. {a_mark}",
    )
    turn(
        "t-a-lessons-2-to-8",
        [(rec, {"action": "complete_lesson", "lesson_id": f"l0{n}"}) for n in range(2, 9)],
        sender=a,
        body=f"Here are my answers to the exercises. {a_mark}",
    )
    turn(
        "t-a-draft-with-misses",
        [("tone_check", {}), (rec, {"action": "complete_lesson", "lesson_id": "l09"})],
        sender=a,
        body=f"Hi, we build better systems in two weeks for $500! {a_mark}",
    )
    # No marker in this one email: the marker is a word in capitals, which the
    # tone rules count as a miss, and this draft is the clean one.
    turn(
        "t-a-clean-draft",
        [("tone_check", {})],
        sender=a,
        body="Where are you trying to take the business, and what is in the way today?",
    )
    for n, answer in enumerate(A_ANSWERS, start=1):
        calls = [(rec, {"action": "objection_answered", "scenario": "owner", "number": n})]
        if n == 1:
            calls.insert(
                0, (rec, {"action": "objection_answered", "scenario": "owner", "number": 3})
            )
        turn(f"t-a-objection-{n}", calls, sender=a, body=f"{answer} {a_mark}")
    turn(
        "t-a-lesson-10",
        [(rec, {"action": "complete_lesson", "lesson_id": "l10"})],
        sender=a,
        body=f"That was the whole pitch. {a_mark}",
    )
    turn(
        "t-a-lesson-11",
        [(rec, {"action": "complete_lesson", "lesson_id": "l11"})],
        sender=a,
        body=f"I would run the seven acts in order, starting with meet it. {a_mark}",
    )
    own = f"Can you check this post before I share it? {a_mark}"
    turn(
        "t-a-material-check",
        [("material_check", {})],
        sender=a,
        subject="Fwd: our launch",
        own=own,
        body=f"{own}\n\n{FORWARDED_POST}",
    )
    turn("t-a-asks-quiz", [(rec, {"action": "quiz"})], sender=a, body=f"quiz please {a_mark}")
    turn(
        "t-a-quiz-answers",
        [(rec, {"action": "grade_quiz"}), (rec, {"action": "status"})],
        sender=a,
        body=f"{A_QUIZ}\nThanks. {a_mark}",
    )

    turn("t-b-starts", [(rec, {"action": "status"})], sender=b, body=f"start training {b_mark}")
    turn(
        "t-b-lesson-1",
        [(rec, {"action": "complete_lesson", "lesson_id": "l01"})],
        sender=b,
        body=f"It is a managed worker for one business. {b_mark}",
    )
    turn(
        "t-b-quiz-answers",
        [(rec, {"action": "grade_quiz"}), (rec, {"action": "status"})],
        sender=b,
        body=f"{B_QUIZ}\n{b_mark}",
    )

    out["redeem"] = _redeem(r, C_MARK)

    cron_turn(
        r,
        "t-scheduled-training-call",
        skill="rep-training",
        script_output="{}",
        calls=[(rec, {"action": "status"}), ("tone_check", {})],
    )

    pre = run_pre_run(r.profile, "rep-training", volume=r.volume)
    out["report_pre_run"] = pre
    envelope = r.profile / ".smd" / "pre_run" / "rep-training.dispatch.json"
    out["report_envelope"] = (
        json.loads(envelope.read_text(encoding="utf-8")) if envelope.exists() else None
    )
    out["report_turn"] = cron_turn(
        r,
        "t-weekly-report",
        skill="rep-training",
        script_output=json.dumps(pre["verdict"]),
        calls=[],
    )
    return out


__all__ = [
    "A_QUIZ",
    "B_QUIZ",
    "C",
    "C_MARK",
    "FORWARDED_POST",
    "author_training",
    "run_training",
]
