"""The programs run on the client's seat, by ``seat.py`` and ``reads.py`` here and by the older client
(workrunner_adapters): their texts, each here alone, and no logic of this side's.

From ``make_folder`` on they write; ``working_notes`` can too, and is only ever told "read" from here.
"""

#: The library's ledger as every program that reads it does (workrunner_adapters/voice_inputs.py too): this kind's
#: entries whose contract is known, and one entry's Word file. None when there is no readable ledger.
LEDGER_HEAD = """
import base64, json, sys
BASES = ('styles', 'marked', 'prototypes')
EXAMPLE = 'example'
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

PROGRAMS = {
    "cases": """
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
""",
    "responsible_attorney": """
import json, sys
from smokeball_connector.client import build_client_from_env
from smokeball_connector.form_letter_facts import responsible_attorney
c = build_client_from_env()
matter = c.get("/matters/" + sys.argv[1]) or {}
print("@@SEAT@@" + json.dumps({"ok": True, "responsible_attorney": responsible_attorney(c, matter)}))
""",
    "files_meta": """
import json, sys, time
from smokeball_connector.client import build_client_from_env
mid, fids = sys.argv[1:3]
KEYS = ("name", "fileName", "sizeBytes", "size", "fileExtension", "folder", "dateCreated", "dateModified", "isDeleted")
c, out = build_client_from_env(), []
for fid in fids.split(","):
    try:
        m = c.request("GET", "/matters/" + mid + "/documents/files/" + fid) or {}
        out.append({"id": fid, "file": {k: m.get(k) for k in KEYS} if m else None})
    except Exception as exc:
        out.append({"id": fid, "status": getattr(exc, "status", None)})
    time.sleep(0.25)
print("@@SEAT@@" + json.dumps({"ok": True, "files": out}))
""",
    "page_readings": """
import json, sys
from jobs.matter.store import PageStore
root, sha = sys.argv[1], sys.argv[2]
pages = [int(p) for p in sys.argv[3].split(",") if p]
held = PageStore(root, lane="drafting", read_only=True, log=lambda _m: None)
if not hasattr(held, "any_reading"):
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "no_reader"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "pages": {str(n): held.any_reading(sha, n) for n in pages}}))
""",
    "library": LEDGER_HEAD
    + """
COURT_FORM = 'court_form'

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
""",
    "working_notes": """
import base64, hashlib, json, os, stat, sys
verb, root, cap, names = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]
def look(path, flags, kind, at=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | flags, dir_fd=at)
    st = os.fstat(fd)
    if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise PermissionError
    return fd
def folder(make):
    at = None
    for part in os.path.split(root):
        try:
            at = look(part, os.O_DIRECTORY, stat.S_ISDIR, at)
        except FileNotFoundError:
            if not make:
                raise
            os.mkdir(part, 0o700, dir_fd=at)
            at = look(part, os.O_DIRECTORY, stat.S_ISDIR, at)
    return at
def note(name, make=False):
    try:
        data = os.read(look(name + ".txt", 0, stat.S_ISREG, folder(make)), cap + 1)
    except FileNotFoundError:
        return ["none", ""]
    except OSError:
        return ["not root's own", ""]
    if len(data) > cap:
        return ["over %d bytes" % cap, ""]
    return [hashlib.sha256(data).hexdigest(), base64.b64encode(data).decode()]
def gone(name, at):
    try:
        os.unlink(name, dir_fd=at)
    except FileNotFoundError:
        pass
if verb != "read":
    (name, was, new), data = names, sys.stdin.buffer.read() if verb == "put" else b""
    names = [name]
    whole = verb == "remove" or hashlib.sha256(data).hexdigest() == new
    if whole and was != "not root's own" and note(name, verb == "put")[0] == was:
        at = folder(False)
        if verb == "remove":
            gone(name + ".txt", at)
        else:
            gone(".new", at)
            fd = os.open(".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=at)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(".new", name + ".txt", src_dir_fd=at, dst_dir_fd=at)
print("@@SEAT@@" + json.dumps({"working_notes": {n: note(n) for n in names}}))
""",
    # no database or no table: nobody has notes. One that cannot be read is said so, never answered as none
    "person_ways": """
import json, os, sqlite3, sys
path, who, out = sys.argv[1], sys.argv[2], {"ok": True, "ways": []}
try:
    os.stat(path)
    db = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'peer_preferences'").fetchone():
        out["ways"] = db.execute("SELECT source, recorded_at, preference, how_to_apply FROM peer_preferences"
            " WHERE peer_id = ? AND superseded_by IS NULL AND kind = 'preference' AND space = '' AND from_web = 0"
            " ORDER BY recorded_at DESC, rowid DESC LIMIT 12", (who,)).fetchall()
except FileNotFoundError:
    pass
except (OSError, sqlite3.Error):
    out = {"ok": False, "error": "ways_unread"}
print("@@SEAT@@" + json.dumps(out))
""",
    "file_meta": """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, fid = sys.argv[1:3]
m = build_client_from_env().request("GET", "/matters/" + mid + "/documents/files/" + fid) or {}
print("@@SEAT@@" + json.dumps({"ok": True, "version": str(m.get("versionId") or ""),
    "folder_id": str((m.get("folder") or {}).get("id") or ""),
    "name": str(m.get("name") or "") + str(m.get("fileExtension") or ""), "deleted": m.get("isDeleted") is not False}))
""",
    "make_folder": """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, name, parent = sys.argv[1:4]
made = build_client_from_env().create_folder(mid, name, parent or None) or {}
fid = str(made.get("id") or made.get("folderId") or "")
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": fid} if fid else {"ok": False, "error": "no_folder"}))
""",
    "send_file": FOLDER_HEAD
    + """
mid, folder_id, folder_name, path, name = sys.argv[1:6]
data = open(path, "rb").read()
os.remove(path)  # first: whatever fails below, the draft's bytes do not stay in /tmp
folder_id = folder(mid, folder_id, folder_name)
c.add_file(mid, name, data, folder_id=folder_id)
print("@@SEAT@@" + json.dumps({"ok": True, "folder_id": folder_id}))
""",
    # the older client's own (seat_scripts.VERSION_SCRIPT) does not say a refusal made before anything was sent as one
    "send_version": """
import json, os, sys
from smokeball_connector.client import build_client_from_env
mid, fid, version, folder, name, path = sys.argv[1:7]
data = open(path, "rb").read()
os.remove(path)
c = build_client_from_env()
try:
    c.add_file_version(mid, fid, data, expected_version=version, expected_folder=folder, expected_name=name)
except RuntimeError as exc:
    if not str(exc).endswith("nothing sent"):
        raise  # it may have gone: no answer
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "version_refused"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True}))
""",
    # The two halves of a large file (seat.py ``_large``). A begin that broke may have left an empty file: no answer
    "begin_send_file": """
import json, sys
from smokeball_connector.client import build_client_from_env
mid, folder, _name, name, sha = sys.argv[1:6]
p = build_client_from_env().begin_add_file(mid, name, sha, folder_id=folder)
print("@@SEAT@@" + json.dumps({"ok": True, "url": p.url, "write": p.write}))
""",
    # a version's begin only compares and asks for an address: when it breaks, nothing was sent
    "begin_send_version": """
import json, sys
from smokeball_connector.client import build_client_from_env
from smokeball_connector.write_record import WriteNotRecorded
mid, fid, version, folder, name, sha = sys.argv[1:7]
c = build_client_from_env()
try:
    p = c.begin_add_file_version(mid, fid, sha, expected_version=version, expected_folder=folder, expected_name=name)
except WriteNotRecorded:
    raise
except Exception:
    print("@@SEAT@@" + json.dumps({"ok": False, "error": "version_refused"}))
    raise SystemExit
print("@@SEAT@@" + json.dumps({"ok": True, "url": p.url, "write": p.write}))
""",
    "end_upload": """
import json, sys
from smokeball_connector.client import build_client_from_env
got = build_client_from_env().end_upload(json.loads(sys.argv[1]), error=json.loads(sys.argv[2]))
print("@@SEAT@@" + json.dumps(got))
""",
}
