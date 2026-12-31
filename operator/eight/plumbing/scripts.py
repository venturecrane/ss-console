"""The programs run on the client's seat, by ``seat.py`` and ``reads.py`` here and by the older client
(workrunner_adapters): their texts, each here alone. From ``make_folder`` on they write."""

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
    return base64.b64encode(open(root + "/files/" + e["sha256"] + ".docx", "rb").read()).decode()"""

#: SMD's working notes as every program that reads or writes them does (workrunner_adapters/working_notes.py too): each
#: part of the path opened from the one above it, no link followed, nothing taken that another than root can write.
NOTES_HEAD = """
import base64, hashlib, json, os, stat, sys
verb, root, cap, names = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4:]
def look(path, flags, kind, at=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | flags, dir_fd=at)
    st = os.fstat(fd)
    if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022:
        raise PermissionError
    return fd
def folder():
    top, last = os.path.split(root)
    return look(last, os.O_DIRECTORY, stat.S_ISDIR, look(top, os.O_DIRECTORY, stat.S_ISDIR))
def note(name):
    try:
        data = os.read(look(name + ".txt", 0, stat.S_ISREG, folder()), cap + 1)
    except FileNotFoundError:
        return ["none", ""]
    except OSError:
        return ["not root's own", ""]
    if len(data) > cap:
        return ["over %d bytes" % cap, ""]
    return [hashlib.sha256(data).hexdigest(), base64.b64encode(data).decode()]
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
from tasks.matter.store import PageStore
root, sha = sys.argv[1], sys.argv[2]
pages = [int(p) for p in sys.argv[3].split(",") if p]
held = PageStore(root, lane="drafting", read_only=True, log=lambda _m: None)
print("@@SEAT@@" + json.dumps({"ok": True, "pages": {str(n): held.any_reading(sha, n) for n in pages}}))
""",
    "library": LEDGER_HEAD
    + """
def blob(e):
    return {"data": word(e), "attorney": e.get("attorney"), "set_type": e.get("set_type"), "accepted_at": e.get("accepted_at")}
mine = entries()
kinds = sorted({str(e.get("kind")) for e in ledger() if e.get("contract") in BASES + (EXAMPLE,)})
attorneys = sorted({str(e["attorney"]) for e in ledger() if e.get("contract") in BASES + (EXAMPLE,) and e.get("attorney")})
base = [e for e in mine if e["contract"] in BASES]
examples = [e for e in mine if e["contract"] == EXAMPLE]
print("@@SEAT@@" + json.dumps({"ok": True, "base": [blob(e) for e in base], "examples": [blob(e) for e in examples],
                               "kinds": kinds, "attorneys": attorneys}))
""",
    "working_notes": NOTES_HEAD
    + """
print("@@SEAT@@" + json.dumps({"working_notes": {n: note(n) for n in names}}))
""",
    # no database, table or rules: there are none. One that cannot be read is said so, never answered as none
    "person_ways": """
import json, os, sqlite3, subprocess, sys
path, who, store, emails, hermes = sys.argv[1:]
out, all_ = {"ok": True, "ways": []}, "the client's rule for every email, never a document; a later listed one wins, the person's own over all"
try:
    rules = [r for r in json.load(open(store))["rules"] if emails in r["doc_kinds"]]
    out["ways"] = [[all_, r.get("stated_on") or "on no date", r["text"], None] for r in rules]
except FileNotFoundError:
    pass
except (OSError, ValueError, KeyError, TypeError):
    out["ways"] = [[all_, "NOT READ", "Such rules could not be read, not known to be none.", None]]
try:
    ran = subprocess.run([hermes, "-I", "-m", "shared.person_notes", who], capture_output=True, text=True, timeout=60)
    if "No module named" in ran.stderr and "Traceback" not in ran.stderr:  # a seat one version behind: its table, read here
        os.stat(path)
        db = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'peer_preferences'").fetchone():
            out["ways"] += db.execute("SELECT source, recorded_at, preference, how_to_apply FROM peer_preferences"
                " WHERE peer_id = ? AND superseded_by IS NULL AND kind = 'preference' AND space = '' AND from_web = 0"
                " ORDER BY recorded_at DESC, rowid DESC LIMIT 12", (who,)).fetchall()
    else:
        out["ways"] += json.loads(ran.stdout.split("@@SEAT@@", 1)[1])["ways"]
except FileNotFoundError as gone:
    out = out if gone.filename == path else {"ok": False, "error": "ways_unread"}
except (OSError, subprocess.SubprocessError, sqlite3.Error, ValueError, LookupError):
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
    # The two halves of a file's send (seat.py ``_write``). A begin that broke may have left an empty file: no answer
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
