"""The program's own names: every variable, parameter, attribute, function, class and module that still says job, lane
or handover takes its new word (slice F1 of docs/plans/product-definition/code-names.md).

``code_words.py`` ran while half the tree was another piece's, so it kept a name that was also written as text, or used
by a folder not yet moved. Here every folder is ours: a name in code changes wherever it is, and the text beside it
does not. What is written as text and is stored or said to another program has its own rules (``SAID``, below).
"""

from __future__ import annotations

import ast
import difflib
import collections
import importlib.util
import io
import re
import subprocess
import tokenize
from pathlib import Path

import code_words as words

#: Names the word map would turn into nonsense, a clash, or a word that says something else.
SETTLED = {
    "lane_python": "tasks_python",
    "LanePython": "TasksPython",
    "hand_over": "hand_to_workspace",
    "_hand_over": "_hand_to_workspace",
    "hand_over_no_reply": "hand_to_workspace_no_reply",
    "no_reply_handover": "no_reply_handed",
    "LANE_OF_KIND": "WORK_KIND_OF",
    "lane_of_kind": "work_kind_of",
    "_lane_kinds": "_task_kinds",
    "work_kind_job": "work_kind_task",
}
#: Modules that take a word the map does not give, since the map's own is another file of the same package.
MODULES = {"operator/runners/tasks/tasks/lanes.py": "work_kind_modules"}
#: Said by the goldens' own files, which are pinned whole and run on the code before and the code now.
FROZEN_SAYS = {"_deliver_job_reply", "_is_job_reply", "_JOB_REPLIES", "make_job", "jobs_testkit", "reader_lanes"} | {
    "test_handover_row_matter", "test_job_reply_sent_by_seat",  # replayed by the overlay's pinned list of tests
}  # fmt: skip
#: A clash settled by reading: in this file the word on the left is another thing, and first takes the one on the right.
FIRST = {
    # A task's own saved file: its keys are too common to be heard so anywhere else (``both_names.FILE_FIELDS``).
    "operator/runners/tasks/tasks/drafting/exhibit_stage.py": [('CAP_FIELD = "job_cap_usd"', 'CAP_FIELD = "task_cap_usd"')],
    "operator/runners/tasks/tasks/negotiation/enter_record.py": [(r'rec\.get\("job"\)', 'rec.get("task")')],
    "operator/runners/tasks/tasks/negotiation/enter_by_workspace.py": [(r'\*\*rec, "job": name', '**rec, "task": name')],
    "operator/document_deliverables/runs/tests/test_kept_room.py": [(r"\bdef job\(task\b", "def run(task"), (r"StandinWorker\(job\)", "StandinWorker(run)")],
    "operator/document_deliverables/runs/tests/test_work.py": [(r"\bdef job\(task\b", "def run(task"), (r"StandinWorker\(job\)", "StandinWorker(run)")],
    "operator/document_deliverables/runs/tests/test_work_cleared.py": [(r"\bdef job\(task\b", "def run(task"), (r"StandinWorker\(job\)", "StandinWorker(run)")],
    "operator/document_deliverables/runs/tests/test_work_disk.py": [(r"\bdef job\(task\b", "def run(task"), (r"StandinWorker\(job\)", "StandinWorker(run)")],
    "operator/document_deliverables/support/hand_closed.py": [(r"for task in found:\n        task\.rename\(task\.with_name\(f\"closed-\{task\.name\}\"\)\)", "for left in found:\n        left.rename(left.with_name(f\"closed-{left.name}\"))")],
    "operator/bin/lib/work_health_sources.py": [(r"\bh\.job\b", "h.task")],
    # A key kept in the word before until slice F2 (code-names.md): the program would say today's once its codes do.
    "operator/runners/tasks/tasks/proof/watch.py": [
        (r"\n\n\ndef alert\(d: Any, job_id", "\n\n\ndef _kept_as(key: str) -> str:\n"
         "    \"\"\"An alert's key as the task's file keeps it: its code and its unit in the words before, which the release before\n"
         "    looks for, so neither a release nor a put-back alerts SMD twice. Read in either; today's are written in slice F2.\"\"\"\n"
         "    return \":\".join(both_names.spellings(part)[1] for part in key.split(\":\", 1))\n\n\ndef alert(d: Any, job_id"),
        (r"sent = dict\(st\.get\(\"proof_alerts\"\) or \{\}\)", "sent = {_kept_as(k): at for k, at in (st.get(\"proof_alerts\") or {}).items()}"),
        (r"key = f\"\{code\}:\{unit\}\" if unit else f\"\{code\}:\{attempt\}\"", "key = _kept_as(f\"{code}:{unit or attempt}\")"),
    ],
    "operator/bin/lib/work_health_proof.py": [
        (r"\{task_id\}:\{code\}", "{task_id}:{kept_code(code)}"),
        (r"(?<!import kept_code\n)from bin\.lib\.work_health import Config", "from bin.lib.seat_names import kept_code\nfrom bin.lib.work_health import Config"),
    ],
    "operator/bin/lib/miss_channel.py": [
        (r"\|\{m\.code\}", "|{kept_code(m.code)}"),
        (r"import miss_signature as ms\n(?!from bin\.lib\.seat_names)", "import miss_signature as ms\nfrom bin.lib.seat_names import kept_code\n"),
    ],
    "operator/bin/lib/miss_signature.py": [
        (r"import yaml\n\n(?!from bin)", "import yaml\n\nfrom bin.lib.seat_names import kept_code\n\n"),
        (r"its fix trailer\.\"\"\"\n        return \"--\"\.join\(self\.fields\)", "its fix trailer. Reports and commits already say\n"
         "        it, so its code is in the word they say (:func:`kept_code`).\"\"\"\n"
         "        return \"--\".join(kept_code(said) if name == \"code\" else said for name, said in zip(SIG_FIELDS, self.fields))"),
    ],
    # A stored word made from what follows it: no table of whole words finds these.
    "operator/workspace_broker/handover_settle.py": [(r"f\"handover_(?=\{form\}\")", "f\"handed_")],
    "operator/document_deliverables/support/rehearse_quiet.py": [(r"f\"handover_(?=\{NOTHING_ASKED\}\")", "f\"handed_")],
    "operator/workspace_broker/seat_note.py": [(r"(?<=        )handed = handover\.", "passed = handover."), (r"\"handed\": handed\}", "\"handed\": passed}")],
    "operator/runners/tasks/tests/test_workspace_cross_version.py": [(r"(pair\.ask\([^\n]*)\bjob=", r"\1task=")],
    "operator/runners/tasks/tests/test_saved_is_answered.py": [(r"\bjob\b", "task_id")],
    "operator/runners/tasks/tests/test_litigation_handed_build.py": [(r"test_litigation_handed as handed\b", "test_litigation_handed as lists"), (r"(?<![\w\"])handed\._", "lists._")],
}  # fmt: skip
#: Files that say both names on purpose, or that only say the old one because an older program does.
SPARED = ("scripts/rename/", "docs/", "operator/runners/jobs/", "operator/eight/", "operator/workrunner/",
          "operator/workrunner_adapters/")  # fmt: skip


DEFINES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def new_name(name: str) -> str:
    if name.startswith("test_") and name not in SETTLED:
        return f"test_{new_name(name[5:])}"
    if re.match(r"_?(op|dry|rh)_handover_", name):  # named by the op it answers, whose word a request's codes are made of
        return name
    return SETTLED.get(name) or words.renamed(name)


#: Text no path is followed in: history, and what is made from the source.
AS_WRITTEN = re.compile(
    r"^(docs/(?!handbook/|runbooks/|plans/document-deliverables/)|scripts/(rename|sprawl)/|operator/(customers|grading)/|"
    r"operator/(runners/jobs|eight|workrunner|workrunner_adapters)/|\.claude/|CLAUDE\.md|operator/CLAUDE\.md)"
    r"|(^|/)(migrations|archive|incidents|node_modules)/|package-lock|document_deliverables/settings\.json$"
)


def scope_names(node: ast.AST) -> set[str]:
    """Every bare name used in one function: what a changed name must not run into."""
    found: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            found.add(n.id)
        elif isinstance(n, ast.arg):
            found.add(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(n.name)
        elif isinstance(n, ast.alias):
            found.add((n.asname or n.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            found.add(n.name)
    return found


def _today(path: str) -> str:
    folder, _, leaf = path.replace("packs/general/handover/", "packs/general/handed/").rpartition("/")
    return f"{folder}/{MODULES.get(path, '').removesuffix('.py') or new_name(leaf.removesuffix('.py'))}.py"


class Tree:
    """Every Python file of ours, and what each of its old names becomes."""

    def __init__(self, root: Path) -> None:
        files, self.modules = words.python_files(root)
        self.files = {p: t for p, t in files.items() if not p.startswith(SPARED)}
        self.meanings, self.held = words.other_meanings(), words.frozen(root)
        for path in [p for p in self.files if p not in self.meanings]:  # the table says each file by today's name
            self.meanings |= {path: self.meanings[now] for now in [_today(path)] if now in self.meanings}
        self._changes: dict[str, dict[str, str]] = {}
        self.outside: dict[str, set[str]] = {}
        self.says: set[str] = set()  # every name some file of ours defines, whatever its word
        ours: set[str] = set()
        for path, text in self.files.items():
            self.outside[path], defined = words.outside_and_defined(text, self.modules)
            meaning = self.meanings.get(path, (set(), set()))
            self.says |= defined
            if path not in self.held:
                ours |= {name for name in defined if not words.means_other(name, meaning)}
        self.ours, self.says = ours | self.modules, self.says | self.modules
        #: What a call by keyword can mean: each function's own parameters, each class's fields, and which take any.
        self.left: dict[str, set[str]] = {}  # each parameter that every function of the name keeps
        self.given: dict[str, dict[str, str]] = {}  # each parameter that every function of the name changed
        self.takes: dict[str, list[tuple[set[str], bool]]] = collections.defaultdict(list)
        changed: dict[str, list[tuple[set[str], dict[str, str]]]] = collections.defaultdict(list)
        for text in self.files.values():
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, DEFINES):
                    self.takes[node.name].append(_fields(node) if isinstance(node, ast.ClassDef) else _parameters(node))
        for path, text in self.files.items():
            change = self.changes(path)
            kept = {n for n in words.WORD.findall(text) if words.HIT.search(n)} - set(change)
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, DEFINES):
                    named, _anything = _fields(node) if isinstance(node, ast.ClassDef) else _parameters(node)
                    changed[node.name].append((named, change))
                    self.left[node.name] = self.left.get(node.name, named & kept) & kept

        for name, found in changed.items():
            for word in {n for named, change in found for n in named & set(change)}:
                if all(word in change for named, change in found if word in named):
                    self.given.setdefault(name, {})[word] = new_name(word)

    def name(self, name: str) -> str:
        """A name of ours as it is said today; any other as it is."""
        stand_in = name in {Path(path).stem for path in STAND_INS}
        return new_name(name) if name in self.ours and not stand_in and name not in FROZEN_SAYS and words.HIT.search(name) else name

    def changes(self, path: str) -> dict[str, str]:
        """Old name to new for one file."""
        if path not in self._changes:
            self._changes[path] = self._read_changes(path)
        return self._changes[path]

    def _read_changes(self, path: str) -> dict[str, str]:
        text = self.files[path]
        if not words.HIT.search(text):
            return {}
        if path in self.held or words.GENERATED.search(text[:600]):
            return {}
        meaning = self.meanings.get(path, (set(), set()))
        out, tokens, ours = {}, words.tokens(text), self.ours | self.late(path)
        refers = words.references(text)  # ``setattr(x, "name")``: a file may say the name nowhere else
        said = [t.string for t in tokens if t.type == tokenize.NAME]
        said += [w for t in tokens if t.type == tokenize.STRING and t.start in refers for w in re.findall(r"\w+", t.string)]
        for name in dict.fromkeys(said):
            if not words.HIT.search(name):
                continue
            new = new_name(name)
            if new == name or name not in ours or name in self.outside[path] or name in FROZEN_SAYS:
                continue
            if not words.means_other(name, meaning):
                out[name] = new
        if "lanes" in out and re.search(r"\bimport .*\blanes\b|\bfrom (tasks)?\.lanes\b", text):
            out["lanes"] = MODULES["operator/runners/tasks/tasks/lanes.py"]
        return out

    def late(self, path: str) -> set[str]:
        """Old names in code merged after their definition took its new one (``item.job``, whose field is ``task`` now):
        no file defines them any more, and one defines what each would be called."""
        found = set()
        for node in ast.walk(ast.parse(self.files[path])):
            name = getattr(node, "id", "") or getattr(node, "attr", "")
            if isinstance(node, ast.Call):
                called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                takes = self.takes.get(called, [])
                found |= {k.arg for k in node.keywords if k.arg and takes and words.HIT.search(k.arg)
                          and any(new_name(k.arg) in named for named, _anything in takes)
                          and not any(k.arg in named or anything for named, anything in takes)}  # fmt: skip
            elif isinstance(node, (ast.Name, ast.Attribute)) and words.HIT.search(name) and new_name(name) in self.says:
                found.add(name)
        return found - self.ours

    def clashes(self) -> list[str]:
        """Where a new name is already used for something else in the same function: settled by hand first."""
        found = []
        for path, text in self.files.items():
            change = self.changes(path)
            if not change:
                continue
            tree = ast.parse(text)
            own = [top for top in tree.body if not isinstance(top, ast.ClassDef)]
            top = {n for one in own for node in words._outside_functions(one) for n in _own(node)}
            for scope in [*words._outermost_functions(tree), None]:
                here = scope_names(scope) if scope else top
                back: dict[str, set[str]] = collections.defaultdict(set)
                for name in here:
                    back[change.get(name, name)].add(name)
                for new, olds in back.items():
                    if len(olds) > 1:
                        found.append(f"{path}:{getattr(scope, 'lineno', 1)}: {sorted(olds)} would both be {new}")
        return found


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[set[str], bool]:
    a = node.args
    return {x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs)}, a.kwarg is not None


def _fields(node: ast.ClassDef) -> tuple[set[str], bool]:
    found, any_name = set(), False
    for line in node.body:
        if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name):
            found.add(line.target.id)
        elif isinstance(line, ast.FunctionDef) and line.name == "__init__":
            named, any_name = _parameters(line)
            found |= named
    return found, any_name


def is_keyed(node: ast.ClassDef) -> bool:
    """A TypedDict, whose fields are keys written as text elsewhere."""
    return any("TypedDict" in ast.unparse(base) for base in node.bases)


def given(tree: ast.AST, whole: Tree, change: dict[str, str]) -> dict[tuple[int, int], str]:
    """Names of a call's parameters that change with the function called, where the caller means another thing by the
    word: ``append_alert(lane=...)`` in a file whose lanes are send lanes."""
    found = {}
    for node in ast.walk(tree):
        called = getattr(node, "func", None)
        name = called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")
        for word in getattr(node, "keywords", ()) if name in whole.given else ():
            if word.arg and word.arg not in change and word.arg in whole.given[name]:
                found[(word.lineno, word.col_offset)] = whole.given[name][word.arg]
    return found


def keys(tree: ast.AST, whole: Tree, also: set[str]) -> set[tuple[int, int, str]]:
    """Names in code that are really the keys of a dict: ``dict(job_id=x)``, an entry's fields passed as ``**meta``,
    a TypedDict's. They change with the text that says them, never here; ``also`` are the ones whose text does."""
    found, takes = set(), whole.takes
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and is_keyed(node):
            for line in node.body:
                if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name) and line.target.id not in also:
                    found.add((line.lineno, line.target.col_offset, line.target.id))
        if not isinstance(node, ast.Call):
            continue
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for word in node.keywords:
            if not word.arg or word.arg in also or not words.HIT.search(word.arg):
                continue
            if called in ("dict", "update", "format", "substitute", "execute") or word.arg in whole.left.get(called, ()) or (
                any(anything for _named, anything in takes.get(called, ()))
                and not any(word.arg in named for named, _anything in takes[called])
            ):
                found.add((word.lineno, word.col_offset, word.arg))
    return found


def _own(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return {node.name}
    return {(a.asname or a.name).split(".")[0] for a in getattr(node, "names", ()) if isinstance(a, ast.alias)}


#: The workspace's own calls (``seat("envelope", {"task": ...})``), whose two ends are one program. What it says to a
#: seat goes through ``bin/lib/seat_names.said_to``, and its recipes' database (``runs/``) keeps its columns.
WORKSPACE = re.compile(r"^operator/document_deliverables/(?!runs/)|^operator/ops-machine/tests/")
#: Lines of it that say a key of a file it wrote or a program apart from it reads: a built package's manifest and a
#: staged one's, a kept miss, a sitting's unit (its state folder), a list's task folder, the negotiation pack's inputs.
KEPT_LINE = re.compile(
    r"manifest = \{|\.read_text\(\)\)\.get\(|if m\.get\(|^\s+miss = \{|\"unit\": |^(JOB|TASK) = |rec = \{|query\.get|payload\.get\(|"
    r"^    return \{\"job\": s\."
)
#: The tables of the recipes' own database, whose columns stay (``runs/core``), and a query that names one.
RECIPES = re.compile(r"\b(INSERT INTO|UPDATE|FROM|JOIN|CREATE TABLE) (waits|help_requests|step_results|calls|events|checkpoints|signals|effects)\b")


def recipes_say(tree: ast.AST) -> list[tuple[int, int]]:
    """The lines of each query of the recipes' database, and of what a dry run writes down for the finish."""
    out = []
    for node in ast.walk(tree):
        text = "".join(str(getattr(v, "value", "")) for v in getattr(node, "values", [node])) if isinstance(node, (ast.Constant, ast.JoinedStr)) else ""
        written = isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict) and ast.unparse(node.targets[0]) == "manifest"
        if RECIPES.search(text) or written:
            out.append((node.lineno, node.end_lineno or 0))
    return out


#: Functions that say a name both ways because hearing both is what they do or prove. Any other that did is settled:
#: it asked by one name and looked at what was stored by the other.
HEARS_BOTH = {
    "COLUMN", "LATER_COLUMNS", "_paused_entry", "_worker_init", "test_a_binding_that_says_more_than_its_task_is_refused",
    "test_a_paused_task_said_in_the_names_before_is_the_same_task",
    "test_a_request_the_seat_stored_under_the_names_before_is_billed_the_same",
    "test_a_task_anchor_is_heard_by_either_name", "test_a_wake_queued_before_the_restart_is_answered_once_whichever_way_it_was_worded",
    "test_a_part_the_release_before_named_is_said_in_this_ones_word_once",
    "test_a_state_file_the_release_before_wrote_still_knows_a_reported_item",
    # A key or an id the seat keeps in the word before until slice F2 (code-names.md), and what proves each.
    "test_a_request_that_asked_for_nothing_is_no_work_of_the_thread", "_failed_then_resumed_and_delivered",
    "test_an_alert_about_no_one_task_is_kept_as_the_release_before_reads_it", "test_an_alerts_kept_key_is_the_one_before_and_either_is_read",
    "test_a_known_stop_is_no_new_item_after_the_release_or_a_put_back", "test_a_miss_the_release_before_counted_is_not_counted_again",
    "test_an_alert_about_no_one_task_is_stored_by_the_name_before", "test_an_id_of_ours_stands_beside_another_or_an_empty_one",
    "test_how_a_quiet_ending_is_stored", "stored_otherwise", "test_a_stored_name_said_the_other_way_is_a_difference", "test_a_word_asked_for_by_either_name_is_looked_for_by_both",
    "test_a_watch_the_release_before_armed_asks_the_broker_in_this_ones_words", "test_an_index_says_the_name_its_table_has",
}  # fmt: skip
#: Files that say a name both ways because hearing both is their work: the pairs themselves, and what proves them.
PAIRS = re.compile(r"(both|older|seat|stored)_names|/test_task_tables|/(test_)?names_round_trip|participant-fence-replay|kind_proofs_two_names|stores_new_names|kind_proofs_publisher_validates|requests_digest|test_rename_code_words")
#: Folders whose text is what the seat's programs say: a key or a word of :func:`said_pairs` written there changes.
SPOKEN = re.compile(r"^operator/(?!document_deliverables/|ops-machine/|customers/|grading/|fixtures/|observability/)")


def said_pairs(root: Path) -> tuple[dict[str, str], ...]:
    """The stored fields, what else a request calls them, and the words, old to new, as ``records_contract/both_names.py`` pairs them."""
    spec = importlib.util.spec_from_file_location(
        "both_names", root / "operator/connectors/_contract/records_contract/both_names.py"
    )
    assert spec and spec.loader
    pairs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pairs)
    fields, asked, says, switches = (
        {was: name for name, was in table.items()} for table in (pairs.FIELDS, pairs.ASKED, pairs.WORDS, pairs.SWITCHES)
    )
    return fields, asked, says | switches


#: In a sentence or a query: ``lane`` or ``job`` alone is also an English word, so there it changes only where SQL names it.
_NOT_IN = r"(?<![\w-]){}(?![\w-])"


def speaks(path: str, tree: Tree) -> bool:
    return path in tree.files and path not in tree.held and bool(SPOKEN.match(path)) and not PAIRS.search(path)


def _strings(tree: ast.AST) -> list[ast.Constant]:
    """Every string that is not a docstring."""
    said = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in said]


def _said(token: str) -> str:
    return re.sub(r"^[rbfRBF]*[\"']+|[\"']+$", "", token)


def _said_otherwise(was: str, meaning: tuple[set[str], set[str]]) -> bool:
    """Whether a file means another thing by the text: every use of the word there, or the name listed in quotes. A
    name listed without them is one of its variables."""
    return words.means_other(was, (meaning[0], {name.strip('"') for name in meaning[1] if name.startswith('"')}))


def spoken(text: str, meaning: tuple[set[str], set[str]], fields: dict[str, str], says: dict[str, str], files: bool = False) -> tuple[str, list[int]]:
    """A field or a word written as text takes its name of today, and the lines of each function that said one both
    ways, to be read again. ``files`` leaves what is written out as JSON: a file says what it said."""
    names = {was: name for was, name in {**fields, **says, "_job": "_task"}.items() if not _said_otherwise(was, meaning)}
    names = {was: name for was, name in names.items() if was in text}
    if not names:
        return text, []
    tree, both, spans = ast.parse(text), [], []
    for top in tree.body:
        for part in top.body if isinstance(top, ast.ClassDef) else [top]:
            first = min([part.lineno, *(d.lineno for d in getattr(part, "decorator_list", ()))])
            if HEARS_BOTH & {getattr(part, "name", ""), *(getattr(t, "id", "") for t in getattr(part, "targets", ()))}:
                spans.append((first, part.end_lineno or 0))
            elif any(was in said and name in said for said in [{n.value for n in _strings(part)}] for was, name in names.items()):
                both.append(part.lineno)
    kept = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == "json.dumps"] if files else []
    lines = text.split("\n")
    for said in (d for call in kept for d in ast.walk(call) if isinstance(d, ast.Dict)):
        spans.append((said.lineno, said.end_lineno or 0))  # a file it wrote before is read by the key it was written with
    spans += [(n, n) for n, line in enumerate(lines, 1) if files and KEPT_LINE.search(line)]
    spans += recipes_say(tree)
    docs = {(n.value.lineno, n.value.end_lineno) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    whole = re.compile(_NOT_IN.format("(" + "|".join(sorted(names, key=len, reverse=True)) + ")"))
    for token in reversed(list(tokenize.generate_tokens(io.StringIO(text).readline))):
        if token.type not in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)):
            continue
        row, end = token.start[0], token.end[0]
        if (row, end) in docs or any(a <= row <= b for a, b in spans) or not whole.search(token.string):
            continue

        def new(found: re.Match[str], held: str = token.string) -> str:
            if found[0] == "_job":
                return "_task" if _said(held) == "_job" else found[0]
            alone = _said(held) == found[0] or f"{{{found[0]}}}" == held[found.start() - 1 : found.end() + 1]
            if found[0] not in ("lane", "job") or alone or re.search(r"(AS |\$\.)$", held[: found.start()]):
                return names[found[0]]
            return found[0]

        said = whole.sub(new, token.string)
        if said == token.string:
            continue
        part = lines[row - 1 : end]
        tail = part[-1][token.end[1] :]
        lines[row - 1 : end] = (part[0][: token.start[1]] + said + tail).split("\n")
    return "\n".join(lines), both


def rewrite(text: str, change: dict[str, str], whole: Tree, also: set[str]) -> str:
    """The names changed, and a string that is a name in code (``setattr(x, "name")``) with them."""
    lines, refers = text.split("\n"), words.references(text) | _annotations(text)
    left = {(row, _column(lines[row - 1], start)) for row, start, _name in keys(ast.parse(text), whole, also)}
    follows = {(row, _column(lines[row - 1], at)): said for (row, at), said in given(ast.parse(text), whole, change).items()}
    for token in reversed(list(tokenize.generate_tokens(io.StringIO(text).readline))):
        if token.start in left:
            continue
        if token.type == tokenize.NAME and token.string in change:
            said = change[token.string]
        elif token.start in follows:
            said = follows[token.start]
        elif token.type == tokenize.STRING and token.start in refers:
            said = re.sub(r"\w+", lambda word: change.get(word[0], word[0]), token.string)
        else:
            continue
        row, start = token.start[0] - 1, token.start[1]
        lines[row] = lines[row][:start] + said + lines[row][token.end[1] :]
    return "\n".join(lines)


#: A program one file keeps as text and another Python runs (``python -c``): its names are names, its own strings are not.
PROGRAM = re.compile(r"(^|\n|;)\s*(import \w|from [\w.]+ import )")

#: One written for the packages of the release before says that release's names.
OLDER_PACKAGE = re.compile(r"\b(from|import) (jobs|eight|workrunner_adapters)\b")
#: One word of it, less what stands in its comments, its quotes or after a backslash.
IN_PROGRAM = re.compile(r"""#[^"\n]*|\\.|(?<=.)"[^"\n]*"(?=.)|(?<=.)'[^'\n]*'(?=.)|(?<![\w-])[A-Za-z_]\w*(?![\w-])""")


def programs(text: str, whole: Tree) -> str:
    """The names changed in each program a file keeps as text."""
    lines = text.split("\n")
    for node in reversed(_strings(ast.parse(text))):
        if not PROGRAM.search(node.value) or not words.HIT.search(node.value) or OLDER_PACKAGE.search(node.value):
            continue
        for row in range(node.end_lineno - 1, node.lineno - 2, -1):
            line = lines[row]
            start = _column(line, node.col_offset) if row == node.lineno - 1 else 0
            end = _column(line, node.end_col_offset) if row == node.end_lineno - 1 else len(line)
            lines[row] = line[:start] + IN_PROGRAM.sub(lambda w: whole.name(w[0]), line[start:end]) + line[end:]
    return "\n".join(lines)


def _annotations(text: str) -> set[tuple[int, int]]:
    """Where a type is written as text: ``def f(task: "_Job")``."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        for said in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            for part in ast.walk(said) if said else ():
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    found.add((part.lineno, part.col_offset))
    return found


def _column(line: str, offset: int) -> int:
    """A column as the tokenizer counts it, from the one ``ast`` gives in bytes."""
    return len(line.encode()[:offset].decode())


#: A command's own flag: the new one is said first, so it names the attribute, and the old one is still taken.
FLAG = re.compile(r"""add_argument\(\s*(?P<q>["'])--(?P<flag>[a-z0-9-]+)(?P=q)""")
PLACE = re.compile(r"""(?<=add_argument\()(?P<q>["'])(?P<name>[a-z_]+)(?P=q)|(?<=dest=)(?P<p>["'])(?P<dest>[a-z_]+)(?P=p)""")


def flags(text: str, meaning: tuple[set[str], set[str]]) -> str:
    def both(found: re.Match[str]) -> str:
        if words.means_other(found["flag"], meaning):
            return found[0]
        new = new_name(found["flag"].replace("-", "_")).replace("_", "-")
        if new == found["flag"] or f'"--{new}"' in text:
            return found[0]
        return found[0].replace(f"{found['q']}--{found['flag']}", f'"--{new}", {found["q"]}--{found["flag"]}')

    def place(found: re.Match[str]) -> str:
        name = found["name"] or found["dest"]
        return found[0].replace(name, new_name(name))

    return PLACE.sub(place, FLAG.sub(both, text))


def moves(tree: Tree, paths: list[str]) -> dict[str, str]:
    """Each file whose own name, or its folder's, says an old word, and where it goes."""
    out = {}
    for path in paths:
        if not path.startswith(("operator/", "scripts/", "tests/")) or path.startswith(SPARED) or not path.endswith(".py"):
            continue
        folder, _, leaf = path.rpartition("/")
        stem, meaning = leaf.removesuffix(".py"), tree.meanings.get(path, (set(), set()))
        if (path in STAND_INS and STAND_INS[path] in paths) or path in tree.held or stem in FROZEN_SAYS or words.GENERATED.search(tree.files.get(path, "")[:600]):
            continue
        new = MODULES.get(path, "").removesuffix(".py") or stem
        if new == stem and words.HIT.search(stem) and not words.means_other(stem, meaning):
            new = new_name(stem)
            if f"{folder}/{new}.py" in paths:
                raise SystemExit(f"{path} would take the name of {folder}/{new}.py: settle it in SETTLED")
        to = f"{folder}/{new}.py".replace("packs/general/handover/", "packs/general/handed/")
        if to != path:
            out[path] = to
    return out


#: A module that is only another by the name before, for what still says that one.
STAND_INS = {"operator/runners/tasks/tasks/handover_seat.py": "operator/runners/tasks/tasks/handed_seat.py"}
#: What a program released later than the one it calls still says: the seat's stand-in answers it (slice F).
STILL_SAID = {"operator/document_deliverables/": ("tasks.handover_seat",)}


def follow(text: str, went: dict[str, str]) -> str:
    """Every place that names a moved file, by its path, its file name or its dotted name."""
    said = set(re.findall(r"\w+", text))
    for old, new in went.items():
        was, now = (Path(p).stem for p in (old, new))
        if was not in said:
            continue
        packages = Path(old).parent.name, Path(new).parent.name
        if was != now and "_" in was:
            text = re.sub(rf"(?<![\w-]){was}(?=\.py\b)", now, text)
            text = re.sub(rf"(?<=[a-z]\.){was}(?![\w(-])", now, text)
        text = re.sub(rf"\b{packages[0]}(?P<by>[./]){was}(?=\.py\b|(?![\w(.-])|\.[a-z_]\w*\b(?!/))",
                      lambda m, p=packages[1], n=now: f"{p}{m['by']}{n}", text)  # fmt: skip
    return re.sub(r"\bpacks(?P<by>[./])general(?P=by)handover\b", r"packs\g<by>general\g<by>handed", text)


def cases(text: str) -> str:
    """The arguments a table of cases names in words are the ones its test takes."""
    lines = text.split("\n")
    for test in (n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")):
        takes = {a.arg for a in [*test.args.args, *test.args.kwonlyargs]}
        said = {new_name(name): name for name in takes} | {name: name for name in takes}
        tables = [d.args[0] for d in test.decorator_list if isinstance(d, ast.Call) and d.args and ast.unparse(d.func).endswith(".parametrize")]
        for word in (n for table in tables for n in ast.walk(table) if isinstance(n, ast.Constant) and isinstance(n.value, str)):
            now = re.sub(r"\w+", lambda w: w[0] if w[0] in takes else said.get(new_name(w[0]), w[0]), word.value)
            if now != word.value and word.lineno == word.end_lineno:
                line = lines[word.lineno - 1]
                lines[word.lineno - 1] = line.replace(f'"{word.value}"', f'"{now}"', 1)
    return "\n".join(lines)


#: The files that pair the names of today with the ones before. A tree of the release before that is given the new names
#: (``bin/goldens/golden-integrity.py``) is given these with them, or it would hear neither.
HERE = Path(__file__).resolve().parents[2]
PAIR_FILES = ("operator/connectors/_contract/records_contract/both_names.py", "operator/bin/lib/seat_names.py")


def changed(was: str, now: str) -> list[tuple[int, str]]:
    """The first few lines the tool would write otherwise."""
    lines, others = was.splitlines(), now.splitlines()
    blocks = difflib.SequenceMatcher(None, lines, others, autojunk=False).get_opcodes()
    return [(at + 1, lines[at].strip()) for op, start, end, *_ in blocks if op != "equal" for at in range(start, max(end, start + 1)) if at < len(lines)][:20]


def run(root: Path, apply: bool) -> list[str]:
    """What is left to change, one line each; with ``apply`` it is changed."""
    for path, pairs in FIRST.items():
        text = (root / path).read_text() if (root / path).is_file() else ""
        done = text
        for was, now in pairs:
            done = re.sub(was, now, done)
        if apply and done != text:
            (root / path).write_text(done)
    for path in PAIR_FILES if apply and root.resolve() != HERE else ():
        if (root / path).is_file():
            (root / path).write_text((HERE / path).read_text())
    tree = Tree(root)
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    paths = [p for p in listed.split("\0") if p and (root / p).is_file() and not (root / p).is_symlink()]
    went = moves(tree, paths)
    out = [f"{old} -> {new}" for old, new in went.items()]
    clash = tree.clashes()
    if clash and apply:
        raise SystemExit("settle these in FIRST:\n" + "\n".join(clash))
    out += clash
    (fields, asks, says), both = said_pairs(root), []
    for path in paths:
        if path in tree.held:
            continue
        try:
            text = done = (root / path).read_text()
        except UnicodeDecodeError:
            continue
        if path in tree.files and ((change := tree.changes(path)) or words.HIT.search(text)):
            done = rewrite(done, change, tree, {*fields, *asks} if speaks(path, tree) else set())
            done = flags(done, tree.meanings.get(path, (set(), set())))
        if path in tree.files:
            done = programs(done, tree)
        if not AS_WRITTEN.search(path) and path not in tree.held:
            still = next((said for at, said in STILL_SAID.items() if path.startswith(at)), ())
            for n, said in enumerate(still):
                done = done.replace(said, f"\0{n}\0")
            done = follow(done, went)
            for n, said in enumerate(still):
                done = done.replace(f"\0{n}\0", said)
        if speaks(path, tree):
            done, left = spoken(done, tree.meanings.get(path, (set(), set())), {**fields, **asks}, says)
            both += [f"{path}:{line}: said a name both ways" for line in left]
        elif WORKSPACE.match(path) and path in tree.files and not PAIRS.search(path):
            done, _left = spoken(done, tree.meanings.get(path, (set(), set())), {**fields, "job": "task"}, says, files=True)
        if "parametrize(" in done and path in tree.files:
            done = cases(done)
        if done != text:
            out += [path] if apply else [f"{path}:{line}: {said}" for line, said in changed(text, done)]
            if apply:
                (root / path).write_text(done)
    if apply:
        table = Path(__file__).parent / "other_meanings.tsv"
        rows = [row.split("\t") for row in table.read_text().splitlines()]
        table.write_text("".join("\t".join([went.get(row[0], row[0]), *row[1:]]) + "\n" for row in rows))
        for old, new in went.items():
            (root / new).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "mv", old, new], cwd=root, check=True)
    return out + both
