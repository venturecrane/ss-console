"""The short Python programs the seat driver runs ON the seat (seat_calls.py), each printing one JSON
document after the sentinel ``@@SEAT@@``. Kept apart from the calls that run them so each file stays
small; they are data to seat_calls, never imported on the seat.
"""

#: The library ledger's contracts a seat script lays out as Word files: the firm's bases (each a Word file the
#: draft is written in) and its finished examples (operator_connector_sdk.library.ledger ``CONTRACTS``, which
#: a test holds these to). An entry of any other contract is skipped, never laid out as a base or an example
#: (2026-12-13: "anything not an example" was laid out as a base, so a later contract, a court's PDF form,
#: would have reached a draft as its Word base).
BASE_CONTRACTS = ("styles", "marked", "prototypes")
EXAMPLE_CONTRACT = "example"
#: The firm's served copies of a court's form (a PDF laid down under its digest's ``.docx`` name): listed by the
#: library script apart from the bases and examples, for the discovery set's form interrogatories only
#: (workrunner_adapters/form_sets.py), never laid out as a Word file (2026-12-13).
COURT_FORM_CONTRACT = "court_form"

#: The one reading of the ledger every seat script shares: this kind's entries whose contract is known, and
#: one entry's Word file. None when there is no readable ledger.
LEDGER_HEAD = f"""
import base64, json, sys
BASES = {BASE_CONTRACTS!r}
EXAMPLE = {EXAMPLE_CONTRACT!r}
root = sys.argv[1] + "/library"
kind = sys.argv[2]
def ledger():
    try:
        doc = json.load(open(root + "/accepted.json"))
    except (OSError, ValueError):
        return []
    rows = doc.get("entries") if isinstance(doc, dict) else None
    return [e for e in rows or [] if isinstance(e, dict)]
def entries():
    return [e for e in ledger() if e.get("kind") == kind and e.get("contract") in BASES + (EXAMPLE,)]
def word(e):
    return base64.b64encode(open(root + "/files/" + e["sha256"] + ".docx", "rb").read()).decode()
"""

LIBRARY_SCRIPT = (
    LEDGER_HEAD
    + f"""
COURT_FORM = {COURT_FORM_CONTRACT!r}
"""
    + """
def blob(e):
    return {"data": word(e), "attorney": e.get("attorney"), "set_type": e.get("set_type"), "accepted_at": e.get("accepted_at")}
def court_forms():
    out = []
    for e in ledger():
        if e.get("kind") != kind or e.get("contract") != COURT_FORM:
            continue
        try:
            data = word(e)
        except (OSError, KeyError, TypeError):
            continue
        out.append({"data": data, "sha256": e.get("sha256"), "attorney": e.get("attorney"),
                    "court_form": e.get("court_form") if isinstance(e.get("court_form"), dict) else {}})
    return out
mine = entries()
kinds = sorted({str(e.get("kind")) for e in ledger() if e.get("contract") in BASES + (EXAMPLE,)})
attorneys = sorted({str(e["attorney"]) for e in ledger() if e.get("contract") in BASES + (EXAMPLE,) and e.get("attorney")})
base = [e for e in mine if e["contract"] in BASES]
examples = [e for e in mine if e["contract"] == EXAMPLE]
print("@@SEAT@@" + json.dumps({"ok": True, "base": [blob(e) for e in base], "examples": [blob(e) for e in examples],
                               "forms": court_forms(), "kinds": kinds, "attorneys": attorneys}))
"""
)

#: A new file's folder, made when there is none yet: the one head of FILE_SCRIPT and BEGIN_FILE_SCRIPT. Whether
#: this filing is already there is the workspace's read-back by id (seat_calls ``op_file``), uncapped.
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
from smokeball_connector.write_record import WriteNotRecorded
mid, folder_id, folder_name, name, sha = sys.argv[1:6]
if not hasattr(c, "begin_add_file"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "seat_older"}))
    raise SystemExit
folder_id = folder(mid, folder_id, folder_name)
try:
    p = c.begin_add_file(mid, name, sha, folder_id=folder_id)
except WriteNotRecorded:
    raise
except Exception as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": type(exc).__name__}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id, "file_id": p.file_id, "url": p.url, "write": p.write}))
"""
)

#: The matter's responsible attorney by name, the drafting lane's own read (form_letter_facts.responsible_attorney).
ATTORNEY_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
from smokeball_connector.form_letter_facts import responsible_attorney
c = build_client_from_env()
matter = c.get("/matters/" + sys.argv[1]) or {}
print("@@SEAT@@" + json.dumps({"ok": True, "responsible_attorney": responsible_attorney(c, matter)}))
"""

#: The matters whose number, title or parties match the words: the connector's own matter search (Smokeball's
#: plain full-text ``Search``, as ``list_matters`` sends it) and the matters of the contacts the words name
#: (matter_resolution's own contact search), merged, each with its composed caption and status; ``more`` when a
#: list was cut off. Reads only.
CASES_SCRIPT = """
import json, sys
from smokeball_connector import server, matter_resolution as mr
from smokeball_connector.client import build_client_from_env
c, words, cap = build_client_from_env(), sys.argv[1], 25
r = c.get("/matters", Search=words, Limit=cap) or {}
ms = [m for m in (r.get("value") if isinstance(r, dict) else None) or [] if isinstance(m, dict)]
more = len(ms) >= cap
try:  # by person too, the way the connector resolves a matter (matter_resolution): contacts, then their matters
    people = mr.contacts_by_name(c, words)
    more = more or len(people) >= mr.MAX_NAME_CONTACTS
    for p in people:
        got = mr._get(c, "/matters", ContactId=p["id"], Limit=cap)
        more = more or len(got) >= cap
        ms += got
except mr.SearchFailed:
    more = True  # the people search could not be read: the list is not all there is
seen, out = set(), []
for m in ms:
    if str(m.get("id") or "") not in seen:
        seen.add(str(m.get("id") or ""))
        out.append(m)
server._attach_captions_to_list(c, {"value": out})
keys = ("number", "id", "title", "caption", "status")
print("@@SEAT@@" + json.dumps({"ok": True, "more": more, "matters": [{k: str(m.get(k) or "") for k in keys} for m in out]}))
"""

#: One file's version id, folder, full name and whether it is deleted, read by id on the seat.
META_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, fid = sys.argv[1:3]
m = build_client_from_env().request("GET", "/matters/" + mid + "/documents/files/" + fid) or {}
print("@@SEAT@@" + json.dumps({"ok": True, "version": str(m.get("versionId") or ""),
    "folder_id": str((m.get("folder") or {}).get("id") or ""),
    "name": str(m.get("name") or "") + str(m.get("fileExtension") or ""), "deleted": m.get("isDeleted") is not False}))
"""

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
from smokeball_connector.write_record import WriteNotRecorded
mid, fid, version, folder, name, sha = sys.argv[1:7]
c = build_client_from_env()
if not hasattr(c, "begin_add_file_version"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "seat_older"}))
    raise SystemExit
try:
    p = c.begin_add_file_version(mid, fid, sha, expected_version=version, expected_folder=folder, expected_name=name)
except WriteNotRecorded:
    raise
except Exception as exc:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": type(exc).__name__}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "url": p.url, "write": p.write}))
"""

#: The second half: the upload's outcome row on its intent's own write id, named by this seat's own writer.
END_SCRIPT = """
import json, sys
from smokeball_connector.client import build_client_from_env
got = build_client_from_env().end_upload(json.loads(sys.argv[1]), error=json.loads(sys.argv[2]))
print("@@SEAT@@" + json.dumps(got))
"""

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
