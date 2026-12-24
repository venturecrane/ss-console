# Addendum: the lead session's decisions folded in

This supersedes the matching parts of my first report (file locations in section 5, row C4 in section 2, the answer forms in sections 2 and 3). Everything else stands. Nothing was edited; `operator/control/` does not exist yet.

I checked the measured cause for the cover sheet: `operator/runners/jobs/jobs/drafting/exhibits.py:585` `_cover` draws a fixed "EXHIBIT <mark>" page, and `row_tools exhibit` reuses that build ("page 1 is the cover", `workrunner_adapters/exhibit_tool.py:460`). So the cover never comes from the firm's example on either route.

## 1. Location: `operator/control/`

All new control code moves from `workrunner_adapters/control/` to `operator/control/`:

- `ports.py`: the Reasoner port (below).
- `checklist.toml`: the one property list (below).
- `checklist.py`: loads and validates `checklist.toml`; the only loader.
- `checklist_run.py`, `code_items.py`, `ask_items.py`, `profile_lines.py`, `plants_gate.py`, `acts.py`.
- `supervisor.py`, `supervisor_memory.py`.
- `flow.py`, `switch.py`.
- `reasoners/live.py`, `reasoners/scripted.py`.
- `tests/`.

The Supervisor's brief and settings stay under `operator/ops-machine/finisher/`. The existing checks are still reused by import from `workrunner_adapters`.

## 2. The Reasoner port (`operator/control/ports.py`)

Every reasoning step, whether a Checker question or a Supervisor read, is one call through this port. Nothing in `operator/control/` calls a model any other way; a test fails on any other model import there.

```
@dataclass(frozen=True)
class Ask:
    step: str            # "checker" | "supervisor"
    ask_id: str          # stable: sha256 of (step, form version, items, material shas)
    items: list[Item]    # Item(property: str, item: str, text: str): what must be answered
    material: list[Material]   # reuse check_questions.Material; for the Supervisor, a laid-out folder path
    form: str            # the answer form's name and version, e.g. "items/1", "verdict/1"
    limit: Limit         # Limit(usd: float, wall_s: float, rounds: int)
    model_key: str

@dataclass(frozen=True)
class Answered:
    ask_id: str
    status: str          # "answered" | "unreached" | "over_limit" | "malformed"
    answers: list[dict]  # exactly the form below; empty unless status == "answered"
    spent_usd: float

class Reasoner(Protocol):
    def start(self, ask: Ask) -> str: ...             # returns a handle; never blocks past limit.wall_s
    def result(self, handle: str) -> Answered | None: ...   # None while running
```

- `reasoners/live.py` has two adapters behind the one port:
  - Checker asks go through `check_call.ask` on the purse (one tool-less call, as today).
  - Supervisor asks go through `sudo workrunner-agent` (a walled `claude -p`, detached).
- `reasoners/scripted.py` returns saved `Answered` records by `ask_id`, for the Proof Bench at $0. It can also be pointed at a live session for the paid class.
- Only code maps `status` to what happens next. Anything but `answered` is retried, then held at the 40-minute bound.

## 3. The one property list: `operator/control/checklist.toml`

The Checklist runner, the Supervisor's `covered.txt`, the Lead's send-back words and the bench judge all read this file through `checklist.py`. A test fails if a property id appears as a string literal anywhere else under `operator/`.

```
version = 1

[[property]]
id = "attachment_statement_true"      # stable; never reused
says = "What a paper says about an attachment is true of the attachment"
check = "reasoning"                   # "code" | "reasoning"
runs = "control.ask_items:attachment_statements"   # module:callable, one per property
on_fail = "send_back"                 # "hold" | "send_back"; exactly one
not_verified_when = []                # closed list of codes, e.g. ["no_page_to_read", "empty_shelf"]; empty = never
plants = false
list = "document"                     # "document" | "act"
```

Loader rules: unique ids, one `runs`, one `on_fail`, no kind, firm or person name. User Profile lines are not rows here; one row `profile_line` expands at run time into one item per served line (`item` = the line's id).

## 4. Fixed-form answers code reads as property to outcome

**What a Reasoner returns per item (form `items/1`):**

```
{"property": "<id>", "item": "<item id or ''>", "answer": "met"|"broken"|"does_not_apply",
 "file": "...", "place": "P14", "quote": "<verbatim>", "why": "<one sentence>"}
```

**What the Supervisor returns (form `verdict/1`).** The earlier `findings` shape gains one field so the bench can read it:

```
{"accept": "yes"|"no",
 "findings": [{"property": "<a checklist id, or 'open'>", "kind": ..., "file", "place", "quote", "against": {...}, "why"}],
 "remember": [...]}
```

The Supervisor is given the property ids and `says` lines only so it can tag a finding. It is not asked to answer them. `open` is the normal case for what no property covers.

**What code writes (`<row home>/control/outcome.json`), the only thing the flow and the bench judge read:**

```
{"sha256": [...], "checklist_version": 1,
 "properties": [{"property": "<id>", "item": "", "outcome": "pass"|"send_back"|"hold"|"not_verified",
                 "by": "code"|"checker"|"supervisor", "round": 1, "evidence": "<path#line in the quote file>"}],
 "ending": "ready"|"send_back"|"hold"|"waiting"}
```

- Outcome is derived by code only: `broken` plus the row's `on_fail`; a third failure or a failed plant gives `hold`; a missing input in `not_verified_when` gives `not_verified`.
- A Supervisor finding is always `send_back` on read 1 and `hold` on read 2, under its tagged property or `open`.
- Quotes stay in the row's quote file, never in `outcome.json`.

## 5. The bench's paid "read" class

A saved known-bad result (finished files, thread, starter record, profile lines; no Lead, no Worker, no draft step) is run through `flow` from the Checklist's code items to the Supervisor with the live Reasoner.

A case file names what must come back:

```
{"case": "...", "expect": [{"property": "attachment_statement_true", "outcome_in": ["send_back", "hold"], "by_in": ["checker", "supervisor"]}]}
```

- The judge loads `checklist.toml` to validate the ids, then reads `outcome.json`. The case passes only if every expected property has an outcome in the set.
- The case states whether the Supervisor runs even when the Checklist already failed. In the live flow it would not; in the bench each reader is scored on the same bytes independently.
- Nothing is filed or sent. Cost is the two caps.

## 6. The exhibit cover sheet

- **Document Starter duty.** For a kind whose example carries exhibits, the Starter takes each exhibit's cover from the firm's example (the example's own cover page as the layout, with the new mark) and records it in the starter record as `covers: [{mark, sha256}]`. The fixed page at `exhibits.py:585` is not used on the new route.
- **One Checklist line, replacing row C4:**

| Property                                                                               | Check | Input                                                                                              | On fail   | Not verified when                        |
| -------------------------------------------------------------------------------------- | ----- | -------------------------------------------------------------------------------------------------- | --------- | ---------------------------------------- |
| `exhibit_cover_from_example`: each filed exhibit opens with the cover the Starter laid | Code  | Page 1 of each filed exhibit against the starter record's cover for that mark (same rendered page) | Send back | `empty_shelf` (no example with exhibits) |

- The structure question is not widened to exhibit first pages; this is exact in code. The Supervisor still sees each exhibit's first page as a picture in its inputs, so a cover that is present but wrong for this firm can come back as an `open` finding.
- B4 (`attachment_statement_true`) is unchanged and remains the line for the certified-copy defect.

## 7. Build order change

Round 0 (lead) now also lands `ports.py`, `checklist.toml` with every row, `checklist.py`, `reasoners/scripted.py` and the `outcome.json` writer, so the three builders and the bench share them and never edit them.

- **Builder A:** code items, including the cover line.
- **Builder B:** reasoning items and plants.
- **Builder C:** Supervisor, memory, `reasoners/live.py`.

## 8. Added risks

- **Supervisor tagging.** A bench case that expects a property "by supervisor" fails if the Supervisor reports the same defect as `open`. Let the case accept `open` with a matching file and place, or score the Supervisor by place rather than by tag.
- **`ask_id` stability.** It hashes material shas; a re-rendered page picture changes it and the scripted Reasoner misses. Hash the source bytes, not the render.
- **Not verified here:** how the Starter will render an example's cover with a new mark (the Starter is not built), and whether `covers` can be matched by rendered page when the firm's cover is a Word page rather than a PDF.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/control/ports.py (new)
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/control/checklist.toml (new)
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/check_call.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/handover_from_worker.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/runners/jobs/jobs/drafting/exhibits.py
