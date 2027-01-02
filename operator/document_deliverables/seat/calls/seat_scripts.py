"""The short Python programs the seat driver runs ON the seat (seat_calls.py), each printing one JSON
document after the sentinel ``@@SEAT@@``. Kept apart from the calls that run them so each file stays
small; they are data to seat_calls, never imported on the seat.
"""

from __future__ import annotations

from document_deliverables.coordinator.scripts import PROGRAMS

#: A new file's folder, made when there is none yet.
FOLDER_HEAD = """
import json, os, sys
from smokeball_connector.client import build_client_from_env
c = build_client_from_env()
def folder(mid, folder_id, folder_name):
    if not folder_id:
        made = c.create_folder(mid, folder_name) or {}
        folder_id = str(made.get("id") or made.get("folderId") or "")
    if not folder_id:
        print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_folder"}))
        raise SystemExit
    return folder_id
"""

#: The firm's bases, finished examples and served court forms of one kind. A ledger entry of any contract the program
#: does not know is skipped, never laid out as a base or an example (2026-12-13: "anything not an example" was laid out
#: as a base, so a later contract, a court's PDF form, would have reached a draft as its Word base).
LIBRARY_SCRIPT = PROGRAMS["library"]

#: One new file. Whether this filing is already there is the workspace's read-back by id (seat_calls ``op_file``),
#: uncapped.
FILE_SCRIPT = (
    FOLDER_HEAD
    + """
mid, folder_id, folder_name, path, name = sys.argv[1:6]
data = open(path, "rb").read()
os.remove(path)  # first: whatever fails below, the draft's bytes do not stay in /tmp
folder_id = folder(mid, folder_id, folder_name)
c.add_file(mid, name, data, folder_id=folder_id)
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id}))
"""
)

#: The first half of a file sent from the workspace's disk (seat_upload.py): the folder, the presign and the
#: upload's intent row. The URL leaves only on this answer, to the workspace's memory.
BEGIN_FILE_SCRIPT = (
    FOLDER_HEAD
    + """
mid, folder_id, folder_name, name, sha = sys.argv[1:6]
if not hasattr(c, "begin_add_file"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "seat_older"}))
    raise SystemExit
folder_id = folder(mid, folder_id, folder_name)
try:
    p = c.begin_add_file(mid, name, sha, folder_id=folder_id)
except Exception as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": type(exc).__name__}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id, "file_id": p.file_id, "url": p.url, "write": p.write}))
"""
)

#: The matter's responsible attorney by name, the drafting kind's own read (form_letter_facts.responsible_attorney).
ATTORNEY_SCRIPT = PROGRAMS["responsible_attorney"]

#: The matters whose number, title or parties match the words: the connector's own matter search (Smokeball's
#: plain full-text ``Search``, as ``list_matters`` sends it) and the matters of the contacts the words name
#: (matter_resolution's own contact search), merged, each with its composed caption and status; ``more`` when a
#: list was cut off. Reads only.
CASES_SCRIPT = PROGRAMS["cases"]

#: One file's version id, folder, full name and whether it is deleted, read by id on the seat.
META_SCRIPT = PROGRAMS["file_meta"]

#: A new version of one file, in place, handed the version, folder and name just read (compare and stop).
#: Whether the file already holds these bytes is the workspace's read-back by id, before this runs (seat_calls
#: ``op_file_version``), uncapped.
VERSION_SCRIPT = """
import json, os, sys
from smokeball_connector.client import build_client_from_env
mid, fid, version, folder, name, path = sys.argv[1:7]
data = open(path, "rb").read()
os.remove(path)
build_client_from_env().add_file_version(
    mid, fid, data, expected_version=version, expected_folder=folder, expected_name=name)
print("@@SEAT@@" + json.dumps({"ok": True}))
"""

#: The first half of a new version sent from the workspace's disk: the compare and stop, the presign, the intent.
BEGIN_VERSION_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, fid, version, folder, name, sha = sys.argv[1:7]
c = build_client_from_env()
if not hasattr(c, "begin_add_file_version"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "seat_older"}))
    raise SystemExit
try:
    p = c.begin_add_file_version(mid, fid, sha, expected_version=version, expected_folder=folder, expected_name=name)
except Exception as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": type(exc).__name__}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "url": p.url, "write": p.write}))
"""

#: The second half: the upload's outcome row on its intent's own write id, named by this seat's own writer.
END_SCRIPT = PROGRAMS["end_upload"]

#: The request email's Graph id by its internetMessageId, read only. The index keeps the Graph id as
#: ``vendor_message_id``.
GRAPH_ID_SCRIPT = """
import json, sqlite3, sys
db, ref = sys.argv[1:3]
try:
    c = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=5.0)
    row = c.execute(
        "SELECT vendor_message_id FROM requests WHERE internet_message_id = ? AND internet_message_id != '' "
        "ORDER BY received_at DESC LIMIT 1", (ref,)).fetchone()
except sqlite3.Error:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "index_unreadable"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "graph_id": str(row[0] or "") if row else ""}))
"""
