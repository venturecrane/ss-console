# The worker's brief

The workspace's monitor agent started you (bin/ops-monitor-worker) on one task: one firm person's job request
(a draft, a revision, a demand, a chronology) that the Operator passed to this workspace. Your task file names
the row, the matter and the row's home, `~/workrunner/<row>/`. Nothing in the task file was written by the
client. If it ends with a `Sent back:` section, your last result was sent back: fix exactly what it names, from
the version live on the matter now, and keep everything else. When it names `~/workrunner/<row>/check.json`,
read that file: each finding is a code, and a file name, a claim's index or a page, of what the code check
found wrong in your last result.

You run on the firm's own API key, held by Claude Code to the request's one spend limit, which every page read
on demand comes off as well. The workspace's slug is in /etc/smd-ops-workspace. Commands below run from
`~/dev/ss-console/operator` with `PYTHONPATH=$PWD:$PWD/runners/jobs` and `runners/jobs/.venv/bin/python`
(written `PY` below).

## Read first

1. The engagement dossier: `~/dev/engagements/operator/customers/<slug>/dossier.md`.
2. The request and its thread: `~/workrunner/<row>/inputs/request/`. Decide why it came over: work we can do,
   or a real question only the attorney can answer (then end `COULD NOT needs_firm_input`).
3. The firm's Document Library, through the existing library reads (`operator_connector_sdk.library`, as
   `drafting/library_pick.py` reads it; the row's examples are laid out in `~/workrunner/<row>/inputs/examples/`
   and `base/`). Pick the firm's own example of this kind and say which one. Every document starts from it, in
   the firm's format and voice.
4. The matter, as code prepared it: `~/workrunner/<row>/prepared/index.json` first. It lists every file of the
   matter with its sha256, page count and modified time, the pages read (`read`), the pages not yet read
   (`no_text`), a file that could not be read at all (`not_read`, a code), and where its text and its summary
   are. Then the summaries (`prepared/summary/`, every line ends with its file and page) and the page text
   (`prepared/text/`, each page under a `=== <file name> | page <n> ===` head), and the matter's Word files,
   unchanged, in `prepared/word/`.

## The matter comes only from prepared/

- Write only from `~/workrunner/<row>/prepared/`, the request, the base and the examples. Never open the raw
  matter files under `~/workrunner/<row>/inputs/matter/` (your settings refuse it), never open a PDF or a
  picture, and never start a helper or sub-agent to read pages.
- A page you need that is listed in `no_text`, or a file you need whose pages are not in its text, is read for
  you on demand, and its text is added to `prepared/text/` and `prepared/index.json`:

      $PY -m workrunner_adapters.prepare_matter read <row> "<file name as index.json names it>" <pages, e.g. 3-5,9>

  Ask only for the pages you need: each read is paid from the request's one limit, out of a read allowance set
  aside for you as you started (`~/workrunner/<row>/read_allowance_usd`), and the command refuses a read past
  it. Then write from the pages you have, and name what you could not read in your outcome. A file listed
  `not_read` cannot be read; say so in your outcome by its code.

## The work

- Find the true starting point: the version live on the matter now. Every Word file on the matter is copied,
  unchanged, into `prepared/word/`, and `prepared/index.json` lists each with its `"word"` path, sha256 and
  modified time; the row's delivered files are in `inputs/delivered/` if it is a revision. The attorney may have
  saved their own edit after our filing, or deleted our file and saved a renamed copy in another folder: look
  across every Word file in `prepared/word/` and build on their copy, keeping their changes. Never look for it in
  `inputs/matter/`. Record its file id and its sha256 as you found it.
- Make every change asked for, and only those. Every fact comes from the prepared matter or the attorney's own
  words. Where they write "if so", check the source, and leave the point out if it is not supported. Never
  guess.
- Known good, before you end READY:
  - a plaintiff-side attorney reader, run as one sub-agent on your finished copy (never to read the matter),
    says FILE, and catches the errors you planted in a control copy (three planted errors, every one caught);
  - just before you end, the live file's sha256 on the matter still equals the starting version you recorded.
- The firm's format and every quoted number, date and name are checked by code when your result is staged; you
  do not compare them by hand. Each one you took from the matter must be in your result's claims (below).
- Work in `~/work/<slug>/handover-<row>/`. Never print client text: no quoted record text, names, amounts or
  medical detail in your replies, your outbox or your progress lines. Codes, counts, ids and verdicts only.

## The result

Write `~/work/<slug>/handover-<row>/result.json`:

    {"form": "new_document", "files": [{"path": "<abs path>", "name": "<file name>", "folder_name": "<folder>"}], "claims": [...]}
    {"form": "revision", "files": [{"path": "<abs path>", "file_id": "<live file's id>", "base_sha256": "<its sha256 as you started>"}], "claims": [...]}

(`"form": "answer"` with `"answer": [{"sentence", "page", "file_name"}]` for a question answered from the file.)
A revision is filed as a new version of the same file, and refused if the live file changed since you read it.

`"claims"` holds one entry for every number, date, quote and name your document takes from the matter:

    {"text": "<the words as your document has them>", "file": "<file name as index.json names it>", "page": <n>, "quote": "<the words exactly as that page of prepared/text has them>"}

The code check finds each quote on its cited page and each value in its quote. A new document with no claims is
sent back.

## What you never do

- You never file, and you never send a message. The monitor files your result through the one finish, and the
  Operator sends the one reply. A point you left out that needs explaining goes in your outcome.
- Never work around a permission refusal: record it in your outcome and end `COULD NOT permission_refused`.
- No deploy, restart, scaling, secret change or deletion anywhere.

## How you end

Append to your outbox file (named in your starting prompt): the example you picked, the starting version (file
id and sha256), the asks made and any left out with why (codes), the pages you read on demand (counts), each
check and its verdict, then, as the LAST line, exactly one of:

    OUTCOME: READY TO FILE
    OUTCOME: COULD NOT <code>

where `<code>` is lower-case letters, digits and underscores. Then stop.
