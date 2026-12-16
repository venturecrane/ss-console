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
def entries():
    try:
        doc = json.load(open(root + "/accepted.json"))
    except (OSError, ValueError):
        return []
    rows = doc.get("entries") if isinstance(doc, dict) else None
    return [e for e in rows or [] if isinstance(e, dict) and e.get("kind") == kind
            and e.get("contract") in BASES + (EXAMPLE,)]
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
    try:
        doc = json.load(open(root + "/accepted.json"))
    except (OSError, ValueError):
        return []
    rows = doc.get("entries") if isinstance(doc, dict) else None
    out = []
    for e in rows or []:
        if not isinstance(e, dict) or e.get("kind") != kind or e.get("contract") != COURT_FORM:
            continue
        try:
            data = word(e)
        except (OSError, KeyError, TypeError):
            continue
        out.append({"data": data, "sha256": e.get("sha256"), "attorney": e.get("attorney"),
                    "court_form": e.get("court_form") if isinstance(e.get("court_form"), dict) else {}})
    return out
mine = entries()
base = [e for e in mine if e["contract"] in BASES]
examples = [e for e in mine if e["contract"] == EXAMPLE]
print("@@SEAT@@" + json.dumps({"ok": True, "base": [blob(e) for e in base], "examples": [blob(e) for e in examples],
                               "forms": court_forms()}))
"""
)

FILE_SCRIPT = """
import hashlib, json, os, sys
from smokeball_connector.client import build_client_from_env
mid, folder_id, folder_name, path, name = sys.argv[1:6]
data = open(path, "rb").read()
os.remove(path)  # first: whatever fails below, the draft's bytes do not stay in /tmp
c = build_client_from_env()
def items(r):
    if isinstance(r, dict):
        for k in ("value", "items", "data", "results"):
            if isinstance(r.get(k), list):
                return r[k]
        return []
    return r if isinstance(r, list) else []
def already(sha):
    # The same name with the same bytes already in this folder is this filing, done (a repeat after a lost
    # answer): never a second copy. Any failure to tell is no answer, and the file is added as before.
    try:
        off = 0
        while True:
            batch = items(c.get("/matters/" + mid + "/documents/files", Limit=500, Offset=off))
            for f in batch:
                same = str(f.get("name") or "") + str(f.get("fileExtension") or "") == name
                here = str((f.get("folder") or {}).get("id") or f.get("folderId") or "") == folder_id
                if same and here and f.get("isDeleted") is not True:
                    if hashlib.sha256(c.download_file(mid, str(f.get("id")))[1]).hexdigest() == sha:
                        return True
            if len(batch) < 500:
                return False
            off += 500
    except Exception:
        return False
if not folder_id:
    made = c.create_folder(mid, folder_name) or {}
    folder_id = str(made.get("id") or made.get("folderId") or "")
elif already(hashlib.sha256(data).hexdigest()):
    print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id, "already": True}))
    raise SystemExit
if not folder_id:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_folder"}))
    raise SystemExit
c.add_file(mid, name, data, folder_id=folder_id)
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id}))
"""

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
#: plain full-text ``Search``, as ``list_matters`` sends it), each with its composed caption. Reads only.
CASES_SCRIPT = """
import json, sys
from smokeball_connector import server
from smokeball_connector.client import build_client_from_env
c = build_client_from_env()
r = c.get("/matters", Search=sys.argv[1], Limit=25) or {}
server._attach_captions_to_list(c, r)
ms = [m for m in (r.get("value") if isinstance(r, dict) else None) or [] if isinstance(m, dict)]
keys = ("number", "id", "title", "caption", "status")
print("@@SEAT@@" + json.dumps({"ok": True, "matters": [{k: str(m.get(k) or "") for k in keys} for m in ms]}))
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
VERSION_SCRIPT = """
import hashlib, json, os, sys
from smokeball_connector.client import build_client_from_env
mid, fid, version, folder, name, path = sys.argv[1:7]
data = open(path, "rb").read()
os.remove(path)
c = build_client_from_env()
try:  # the file already at these bytes is this version, done: never a second upload of it
    same = hashlib.sha256(c.download_file(mid, fid)[1]).hexdigest() == hashlib.sha256(data).hexdigest()
except Exception:
    same = False
if same:
    print("@@SEAT@@" + json.dumps({"ok": True, "already": True}))
    raise SystemExit
c.add_file_version(mid, fid, data, expected_version=version, expected_folder=folder, expected_name=name)
print("@@SEAT@@" + json.dumps({"ok": True}))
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
