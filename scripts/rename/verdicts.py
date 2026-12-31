"""What happens to each old name that is written as text (``census.py`` lists them; the lead decided the table).

a  changed at every end in slice B: nothing outside one release of the seat says it.
b  slice B says the new name and hears both. The reason ends with who stops saying the old one, and so which slice
   drops the reader.
c  left as written, for a fixed reason.

"Together" means the image and the bundle, which are released apart. They change as one only when the bundle's
layout number goes up (``bundle_installer/manifest.py``): an image takes no bundle of another layout.
"""

from __future__ import annotations

import re
from pathlib import Path

#: Slice D's folders. They keep the old names until D, and call into the seat.
WORKSPACE = (
    "operator/document_deliverables/",
    "operator/eight/",
    "operator/workrunner/",
    "operator/workrunner_adapters/",
    "operator/ops-machine/",
)
WORD = {
    "job": "task",
    "jobs": "tasks",
    "lane": "work_kind",
    "lanes": "work_kinds",
    "handover": "handed",
    "handovers": "handed",
}
#: The kinds of work, from their one list, and one that has no row there.
_LIST = (
    Path(__file__).resolve().parents[2] / "operator/contracts/work-kinds.yaml"
).read_text(encoding="utf-8")
KINDS = re.findall(
    r"^  ([a-z_]+):$", re.split(r"^(?:lanes|work_kinds):$", _LIST, flags=re.M)[1], re.M
)
KIND = "|".join([*KINDS, "library_setup"])
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+|[^A-Za-z0-9]+")

TOGETHER = "the image and the bundle say it to each other: together, at layout 4"
ONE_RELEASE = "only programs of one release say it"
WORKSPACE_SAYS = "the workspace says the old one until D; F"
#: Read by name outside the seat, by programs that hear both spellings
#: (operator/bin/tests/test_seat_stores_new_names.py holds the seat to the new one).
E_FIRST = (
    "the readers outside the seat hear both (operator/bin/lib/seat_names.py, src/lib/operator/request-card-wire-names.ts); "
    "E writes the new one (code-names.md, slice E); past entries hold the old one"
)
STORED = "written in rows and files on the seat's volume; E moves them at boot, F"
CARDS = "the console hears both first; past cards keep it; F"
RECORD = (
    "past Record entries hold it: the generated reader of past names keeps hearing it"
)
AUTHORED = "the clients' settings files and their published copies; E changed them, F"
D_FOLDER = "slice D's folder: D changes this line when it moves the folder"
OLDER_IMAGE = "read from images and bundles already published; F, once none of them can be put back"

#: (names, seams, verdict, new name or "" for the word map, reason). The first that fits decides.
RULES: tuple[tuple[str, str, str, str, str], ...] = (
    # Left as written.
    (
        r"JOB_LANES|HANDOVER_REASONS|LANE",
        "record action|value",
        "a",
        "",
        "a constant's name; its value is its own row",
    ),
    (
        r"([A-Z]+_)*_?JOB_[A-Z_]*|LANE_HELD|([A-Z]+_)+JOB_LANE_HELD",
        "record action",
        "c",
        "",
        "past Record entries and the reader of past names; nothing writes one",
    ),
    (
        r"idx_negotiation_notices_job|smd_owed_handover_email",
        "",
        "c",
        "",
        "an index's name, which nothing reads",
    ),
    (
        r"job|jobs|lane|lanes|LANE",
        "code|environment or shell variable",
        "a",
        "",
        "a script's own variable, or a property inside one program",
    ),
    (
        rf"job_lanes|job_lock|job_measures|job_notes|lane_(fingerprint|memory|proof|proof_cli|takers)|({KIND})_lane|workspace_job",
        "key",
        "b",
        "",
        "the stand-in package's list of old module names (runners/jobs); the workspace imports by them until D; F",
    ),
    (r"no_job|no_lane", "value", "b", "", "a refusal's code; " + WORKSPACE_SAYS),
    (
        r"owed_jobs",
        "",
        "b",
        "",
        "the hourly watch on smd-ops, which runs main, reads it from each seat; F",
    ),
    (
        r"mid-job|work-runner",
        "word in a message or pattern",
        "a",
        "",
        "a sentence's word",
    ),
    (
        r"lane.proofs.publish",
        "",
        "a",
        "kind-proofs-publish",
        "a script in scripts/lib, called by operator/bin and .github: all in this commit",
    ),
    (r"LANE_KINDS", "value", "a", "TASK_KINDS", ONE_RELEASE),
    (r"job_class", "sql", "a", "", "a query's own column alias"),
    (
        r"Job|Lane|job-scheduler|job-confirmation|job_ledger_client|job_worker_runtime|_Job|records-lane-fixes-2|evidence-first-drafting-lane|with_every_lane|proven-lane|chronology_job",
        "",
        "c",
        "",
        "another meaning, or a past session's or note's own words",
    ),
    (
        r"(raises-JobsBrokerError.*)",
        "",
        "a",
        "",
        "made by gen-seat-config-callers from the class name",
    ),
    (
        r"hand_over|hand-over|hand_over_no_reply",
        "",
        "c",
        "",
        "the plain verb; the noun goes with the messages",
    ),
    (r"smd-jobs", "path", "b", "smd-tasks", OLDER_IMAGE),
    (
        r"jobs-volume-old-path-allowlist|test_\w+|medchron-jobs-read|lane_proofs_cases",
        "path",
        "a",
        "",
        "a file's name, quoted in a note; the file may be gone already",
    ),
    (
        r"finisher|workrunner|workrunner_adapters|finisher-tick",
        "path|module|key|word in a message or pattern",
        "c",
        "",
        D_FOLDER,
    ),
    # What the seat's own settings and the console hold.
    (
        r"seat\.product",
        "",
        "b",
        "(removed)",
        "A2 gives how it was bought its own field; then B reads a file with or without this one, E takes it out of the files, F",
    ),
    (
        r"hosted-agent",
        "",
        "b",
        "operator",
        "A2 holds it: the value goes with seat.product, the rest is comment",
    ),
    (
        r"by <firm> Operator Agent",
        "",
        "b",
        "by <firm> Operator",
        "papers already in the firm's file carry it, so the reader hears both for good; no code of ours writes it",
    ),
    (
        r"per_job_cap_usd",
        "",
        "b",
        "per_task_cap_usd",
        "both are heard already (contracts/client-settings-names.yaml); " + AUTHORED,
    ),
    (
        r"lane_memory_mb",
        "",
        "b",
        "work_memory_mb",
        "both are heard already (contracts/client-settings-names.yaml); " + AUTHORED,
    ),
    (r"handover_reasons", "", "b", "", AUTHORED),
    (r"handover_options", "", "b", "", AUTHORED),
    (r"lane-proofs?|lane_proofs", "", "b", "", AUTHORED),
    (r"lane_schema_digests|lane-inputs", "", "b", "", OLDER_IMAGE),
    (r"lane_fingerprints", "key", "b", "", OLDER_IMAGE),
    (
        r"lane-input",
        "word in a message or pattern",
        "b",
        "",
        "the installer's refusal, which every image says; " + OLDER_IMAGE,
    ),
    (r"job_note|lane_key", "value", "b", "", STORED),
    (r"no_job_created", "value", "c", "", RECORD),
    (
        r"skill_to_lanes|ended_job_hours|page_store_cold_jobs|jobs_dir|chronology_job",
        "",
        "a",
        "",
        "a contract's own key, read by its generator and tools of the same commit",
    ),
    # Cards, heartbeat, reads.
    (
        r"job_done|job_done_key",
        "",
        "b",
        "",
        "the table's CHECK must allow task_done first (a migration); " + CARDS,
    ),
    (
        r"lane_unproven",
        "",
        "b",
        "task_for_workspace",
        "the CHECK must allow the new kind first (a migration); it is also the note in a waiting task's row that finisher/candidates.py looks for, so the workspace must hear both BEFORE a seat says it; F",
    ),
    (r"held_job|job_lane", "", "b", "", CARDS),
    (
        r"jobs_queued|jobs_running",
        "",
        "b",
        "",
        "the console hears both already (heartbeat-wire-names.ts); F",
    ),
    (
        r"scheduler_job_count",
        "",
        "b",
        "scheduler_routine_count",
        "the console must hear both first; F",
    ),
    (
        r"medchron_jobs",
        "",
        "b",
        "medchron_tasks",
        "the console and finisher/candidates.py ask for the page by name; F",
    ),
    (
        rf"({KIND})_jobs|medchron_job_(units|work)",
        "",
        "c",
        "",
        "the table's old name in the list that moves tables; F takes the list out",
    ),
    (
        r"_jobs",
        "value",
        "c",
        "",
        "the ending of an older table's or argument's name, where both are heard; F takes it out",
    ),
    # The Linux account and the shell's and processes' own names.
    (
        r"jobs",
        "Linux account",
        "a",
        "tasks",
        "uid 10002 and gid 995 stay, so no file on the volume changes owner; "
        + TOGETHER,
    ),
    (
        r"JOBS_LITIGATION_TEXTCACHE_DIR",
        "",
        "a",
        "(removed)",
        "the older name of JOBS_TEXTCACHE_DIR, kept for one release",
    ),
    (
        r"WORKRUNNER_(BY|EVENT|PREFIX)|FINISHER_PARTIAL|WORKRUNNER",
        "",
        "a",
        "",
        "a constant's name; its value is its own row",
    ),
    # The workspace's words to the seat.
    (
        r"handover_(answered|correct|deliver|end|mail|matter|row|stage|stop_open)",
        "",
        "b",
        "",
        "a broker verb; "
        + WORKSPACE_SAYS
        + ". Its two deny rules (eight/settings.json) must name both",
    ),
    (
        r"handover_job",
        "",
        "b",
        "handed_task",
        "a kind stored with a reply's binding and sent to job_note_send; " + STORED,
    ),
    (
        rf"handover_sweep|help_job_signals|job_measures_record|({KIND})_job_(list|record|resume|close|rerun|queued)",
        "",
        "a",
        "",
        "a broker verb no workspace program says; " + TOGETHER,
    ),
    (r"handover-(attach|readback)", "", "a", "", ONE_RELEASE),
    (
        r"handover_not_started|handover_staged_waiting",
        "",
        "b",
        "",
        "an alert's kind, part of the key that stops a second alert; F",
    ),
    (
        r"handover_(delivered|already_answered|nothing_asked|covered)",
        "",
        "b",
        "",
        "why a handed row closed; " + STORED,
    ),
    (r"handover_deliveries", "", "b", "handed_deliveries", STORED),
    (
        r"handover_record|handover_correct",
        "path",
        "a",
        "",
        "a file's name in a contract",
    ),
    (
        r"handover_seat|handover",
        "module|path",
        "b",
        "",
        "python -m tasks.handover_seat; " + WORKSPACE_SAYS,
    ),
    (
        r"job_note_send|medchron_job_resume|medchron_job_status|drafting_job_record",
        "",
        "b",
        "",
        "a broker verb; "
        + WORKSPACE_SAYS
        + ". job_note_send has a deny rule in eight/settings.json",
    ),
    (
        r"handover_?|workrunner_waiting|finisher_partial|finisher_unfiled|finisher_|workrunner_|workrunner_delivery|workrunner|finisher",
        "",
        "b",
        "",
        "an ending, a taker or an event the workspace writes and rows keep; " + STORED,
    ),
    (r"workspace-handover", "", "b", "workspace-handed", STORED),
    (r"exclude_job_id|prior_job_id|for_job|job_files", "", "b", "", WORKSPACE_SAYS),
    # The tools the agent calls.
    (
        rf"_job_submit|({KIND})_job_(submit|status|add_to_request|allowance)",
        "",
        "b",
        "",
        "the agent's tool, and the broker's verb: the skills' words change with it, and the console reads kinds from past tool names; "
        + RECORD,
    ),
    (
        rf"_job|({KIND})_job",
        "",
        "b",
        "",
        "the kind of a wake, a card key and a reply binding (<kind>_job:<id>); "
        + STORED,
    ),
    (
        r"job_id|lane|lanes|job|jobs|job_ids|after_job_id|wake_job_id|prior_job|job_kind",
        "key|value|sql|word in a message or pattern|flag",
        "b",
        "",
        "in Record entries, queued files, saved task files, card and wire bodies, and what the workspace sends; "
        + E_FIRST,
    ),
    (
        r"job|jobs|lane|lanes",
        "module|path",
        "b",
        "",
        "the stand-in package, the workspace's venv (runners/jobs/.venv, requirements/jobs.txt: slice C) and saved job.json files; F, except job.json, which stays",
    ),
    (r"jobs-dir|job-id", "flag", "a", "", ONE_RELEASE),
    (
        rf"({KIND})-jobs",
        "",
        "b",
        "",
        "a folder on the volume that seat_calls.py opens by path; the constant changes now, its value in E; "
        + E_FIRST,
    ),
    (r"note-jobs", "", "b", "", STORED),
    (r"lane-holds?|lane_held|lane_hold", "", "b", "", STORED),
    # The seat's codes, kept in rows, issues and alert keys.
    (
        r"addition_job_ended|bad_job|no_such_job|unknown_job|job_ended|job_failed|job_held|_job_failed|_job_held|lane_not_enabled|unknown-lane|job_reply_\w+",
        "",
        "b",
        "",
        "a reason code: rows, Record entries and miss signatures (GitHub issues) hold it; F",
    ),
    (
        r"job_stopped|\w+_job_stopped",
        "",
        "b",
        "",
        "an ending, or an owed item's kind, in rows and Record entries; " + E_FIRST,
    ),
    (
        r"job_stuck|job_hand_step|job_hand_helped|\w+_job_failed",
        "",
        "b",
        "",
        "an alert's kind, part of the key that stops a second alert; F",
    ),
    (r"page_store_cold_jobs", "", "a", "", ONE_RELEASE),
    (
        r"seat_delivered_job|job_state|by_lane|lanes_read|job_reason|job_measures|job_cap_usd|job_pages_credited|job_clients",
        "",
        "b",
        "",
        "in Record entries or saved task files; " + STORED,
    ),
    # Files the image and the bundle carry.
    (
        r"jobs-bundle-paths|jobs-runtime|lane-fingerprints|jobs-bundle-commit-probe",
        "",
        "a",
        "",
        "scripts/ and .github/ name it too: all in this commit; " + TOGETHER,
    ),
    (
        r"hermes-smd-lanes",
        "",
        "a",
        "hermes-smd-tasks",
        "the plugin's folder and name; the boot writes the list of plugins from the image each time",
    ),
    (
        r"JOBS_DAEMON_JOB_ID|JOBS_PROOF_RUN",
        "",
        "a",
        "",
        "the runner tells the Smokeball connector, both in the bundle; " + TOGETHER,
    ),
    (
        r"(JOBS|SMD_JOBS|SMD_JOB|SMD_LANE|SMD_AUTHORED|SMD_\w*LANE)\w*",
        "",
        "a",
        "",
        TOGETHER,
    ),
)


def renamed(name: str) -> str:
    """The word map over one name, in the case and with the joins it is written in."""
    if name.startswith(("SMD_", "JOBS_", "_")) and name.isupper():
        words = {**WORD, "lane": "kind", "lanes": "kinds"}
    elif "-" in name:
        words = {**WORD, "lane": "kind", "lanes": "kinds"}
    else:
        words = WORD
    out = []
    for part in PART.findall(name):
        new = words.get(part.lower())
        if new is None:
            out.append(part)
        elif part.isupper():
            out.append(new.upper())
        elif part[0].isupper():
            out.append("".join(word.capitalize() for word in new.split("_")))
        else:
            out.append(new)
    return "".join(out)


def of(name: str, seam: str, paths: list[str]) -> tuple[str, str, str]:
    """The verdict, the new name and the reason for one name at one seam."""
    for names, seams, verdict, new, reason in RULES:
        if re.fullmatch(names, name) and (not seams or seam in seams.split("|")):
            return verdict, "" if verdict == "c" else new or renamed(name), reason
    if any(path.startswith(WORKSPACE) for path in paths):
        return "?", renamed(name), "the workspace says it too"
    if any(
        path.startswith(("src/", "scripts/", ".github/", ".claude/")) for path in paths
    ):
        return "?", renamed(name), "a program outside the seat says it too"
    if renamed(name) == name:
        return "?", "", "no new word"
    return "a", renamed(name), ONE_RELEASE
