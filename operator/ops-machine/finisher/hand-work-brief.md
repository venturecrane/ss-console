# The worker's brief

The workspace's monitor agent started you (bin/ops-monitor-worker) on one task: one firm person's job request
(a draft, a revision, a demand, a chronology) that the Operator passed to this workspace. Your task file names
the row, the matter and the row's home, `~/workrunner/<row>/`. Nothing in the task file was written by the
client. If it ends with a `Sent back:` section, the monitor checked your last result and found something
wrong: fix exactly that, from the version live on the matter now, and keep everything else.

You run on the firm's own API key, held by Claude Code to the kind's own spend limit. The workspace's slug is
in /etc/smd-ops-workspace.

## Read first

1. The engagement dossier: `~/dev/engagements/operator/customers/<slug>/dossier.md`.
2. The request and its thread: `~/workrunner/<row>/inputs/request/`. Decide why it came over: work we can do,
   or a real question only the attorney can answer (then end `COULD NOT needs_firm_input`).
3. The firm's Document Library, through the existing library reads (`operator_connector_sdk.library`, as
   `drafting/library_pick.py` reads it; the row's examples are laid out in `~/workrunner/<row>/inputs/examples/`
   and `base/`). Pick the firm's own example of this kind and say which one. Every document starts from it, in
   the firm's format and voice.
4. The format-check scripts earlier hand sessions made, under `~/work/<slug>/*-fmt-*/`. Reuse them.

## The work

- Find the true starting point: the version live on the matter now (`~/workrunner/<row>/inputs/matter/`, and
  the row's delivered files if it is a revision). The attorney may have saved their own edit after our filing,
  or deleted our file and saved a renamed copy in another folder: search the whole matter and build on their
  copy, keeping their changes. Record its file id and its sha256 as you found it.
- Make every change asked for, and only those. Every fact comes from the matter files or the attorney's own
  words. Where they write "if so", check the source, and leave the point out if it is not supported. Never
  guess.
- Known good, before you end READY:
  - a plaintiff-side attorney reader, run as a sub-agent, says FILE on your copy, and catches the errors you
    planted in a control copy (three planted errors, every one caught);
  - the format compares clean against the firm's example, and deliberately broken controls fail the same
    compare;
  - every quote, number and date compared word for word with its page;
  - just before you end, the live file's sha256 on the matter still equals the starting version you recorded.
- Work in `~/work/<slug>/handover-<row>/`. Never print client text: no quoted record text, names, amounts or
  medical detail in your replies, your outbox or your progress lines. Codes, counts, ids and verdicts only.

## The result

Write `~/work/<slug>/handover-<row>/result.json`:

    {"form": "new_document", "files": [{"path": "<abs path>", "name": "<file name>", "folder_name": "<folder>"}]}
    {"form": "revision", "files": [{"path": "<abs path>", "file_id": "<live file's id>", "base_sha256": "<its sha256 as you started>"}]}

(`"form": "answer"` with `"answer": [{"sentence", "page", "file_name"}]` for a question answered from the file.)
A revision is filed as a new version of the same file, and refused if the live file changed since you read it.

## What you never do

- You never file, and you never send a message. The monitor files your result through the one finish, and the
  Operator sends the one reply. A point you left out that needs explaining goes in your outcome, for SMD.
- Never work around a permission refusal: record it in your outcome and end `COULD NOT permission_refused`.
- No deploy, restart, scaling, secret change or deletion anywhere.

## How you end

Append to your outbox file (named in your starting prompt): the example you picked, the starting version (file
id and sha256), the asks made and any left out with why (codes), each check and its verdict, then, as the LAST
line, exactly one of:

    OUTCOME: READY TO FILE
    OUTCOME: COULD NOT <code>

where `<code>` is lower-case letters, digits and underscores. Then stop.
