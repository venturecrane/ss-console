"""The table's words for the two frame additions of piece 2, step 1b: the agent loop and kept files.

schema.py holds the vocabulary of piece 1 and stays as it was; this module adds
to it, and scenarios/__init__.py checks every row against the union of the two.
Standard library only and nothing from the rest of workrunner, like schema.py.

THE TWO ADDITIONS (plan, docs/plans/document-deliverables/piece-2-discovery-responses.md, step 1b)

``run_agent(ctx, *, brief, tools, max_turns)``: one shared loop. Each turn is
one ``ctx.model("t<N>", request)``; the reply is a tool call or a finish; a tool
is a plug-in function; ``ctx.should_pause()`` is asked before every turn.
``Ctx.keep(name, data)`` returns a kept-file reference with a sha256;
``Ctx.kept(ref)`` returns the bytes. Tools return references, never large data.

DECISIONS THE TABLE MAKES (the plan was silent; the lead reviews these)

D25 Turn calls are keyed "t1", "t2", ... counted from 1 on every attempt. Turn N's
    request is {"brief", "tools", "messages"}: the brief, the tool definitions
    (name and argument names only, in the order given), and every earlier turn's
    reply and tool result, in order. A retry or a resume with the same history
    asks the same requests, so its settled turns replay at no cost (spend.py's
    replay is keyed on the step's input hash, the call key and the request hash).
D26 A kept-file reference is {"name", "sha256", "size"}. The request carries only
    the reference; a model adapter that needs the bytes for its provider reads
    them through the reference outside the loop. So a reference whose bytes
    changed is a different request and is paid for again, and one whose bytes
    did not is replayed.
D27 Kept files belong to the task: stored under the state directory as
    kept/<task id>/<sha256>, written whole (temporary file, then rename) before
    ``keep`` returns. Keeping the same bytes twice stores one file; the two
    references differ only by name. ``kept(ref)`` refuses a reference this task
    never kept, and one whose bytes no longer hash to its sha256. A kill after a
    keep and before the commit leaves a file that the resumed step keeps again
    to the same path: harmless, never a second copy.
D28 Reading a kept file is not a source read: it adds nothing to the step's
    fingerprints, because the bytes are fixed by the sha256 that already rides
    in the result hash of the step that kept them. What a tool read through
    ``ctx.read`` IS fingerprinted, as any step's read, so a re-run whose outside
    source changed runs the reading step again (row e_lookup_source_changed).
D29 A reply naming a tool the step did not offer, or a reply that is neither a
    tool call nor a finish, is answered with the tool result
    {"error": "unknown_tool", "tool": <name>, "offered": [<names>]} (or
    {"error": "malformed_reply"}) and the loop goes on. The turn counts toward
    max_turns. It is not a crash and records no event.
D30 Every tool result is {"ref": <kept-file reference>} or {"error": <code>}.
    A tool that raises is a fault of the step's own code: the loop does not
    catch it, and the runner treats it as any step that raised.
D31 A finish returns the step's result: run_agent returns Done(<finish value>)
    and the plug-in's check decides whether it counts. Turns used up with no
    finish return Retry(): the attempt is counted (``step_retry``) and, with
    max_attempts 2, the second attempt replays every turn free (D25), fails the
    same way, and help opens with ``attempts_exhausted``. No new event or code.
D32 ``should_pause()`` True before a turn returns Retry() at once, so a drain
    records ``paused_for_release`` and no attempt is counted; the resumed step
    starts at t1 and replays every settled turn free, so the first turn paid
    after the restart is the one the drain stopped before. A pause is a turn
    boundary, never mid-call.
D33 Moment "after_turn:<step>:<N>": the harness acts at the should_pause() the
    loop asks before turn N+1, on the step's first attempt, after turn N's call
    settled. It is the only new moment; KillAt keeps its own ordinal counting.
D34 A cost limit at turn N stops the step as any paid call at a limit does (D9);
    after a yes, the step runs from t1 and turns 1 to N-1 replay free.
D35 The lookup stand-in model does what the task's ``turns`` input says, turn
    by turn: "list_items", "open_item:<id>", any other name (a tool not
    offered), or "finish" (finish with the reference the most recent open_item
    returned). Past the end of ``turns`` it repeats the last entry. The brief
    carries ``turns`` so the stand-in can read it; it is a test knob, as
    SCRIPTED_INPUTS are for the scripted kind.
D36 A source change between generations is the action ItemChanged (an item's
    content is replaced); a re-run after it walks the steps per D12.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schema import ACTIONS, KIND_SKETCHES, REFERENCE_KINDS, Action, KindSketch, StepSketch, World

AGENT_REFERENCE_KINDS: dict[str, str] = {
    "lookup": "a survey of an outside list, an agent that opens items until one matches, then one note sent",
}

LOOKUP_TOOLS = ("list_items", "open_item")
LOOKUP_MAX_TURNS = 6
# wanted: what the found item must contain (the check reads the kept file for it).
# turns: the stand-in model's replies (D35). note: what the sent note says beside the item.
LOOKUP_INPUTS = ("wanted", "turns", "note")

AGENT_KIND_SKETCHES: dict[str, KindSketch] = {
    "lookup": KindSketch(
        steps=(
            StepSketch("survey", "code", fresh=True),
            StepSketch("find", "agent", paid=True, reads=("wanted", "turns"), after=("survey",), check=True),
            StepSketch("send", "code", reads=("note",), after=("find",), effects=("send_note",)),
        ),
    ),
}

TURN_MOMENT = "after_turn:"


def turn_moment(step: str, turn: int) -> str:
    return f"{TURN_MOMENT}{step}:{turn}"


def parse_turn_moment(when: str) -> tuple[str, int] | None:
    """(step, turn) of an "after_turn:<step>:<N>" moment, or None when it is not one."""
    if not when.startswith(TURN_MOMENT):
        return None
    step, _, turn = when.removeprefix(TURN_MOMENT).rpartition(":")
    return (step, int(turn)) if step and turn.isdigit() and int(turn) >= 1 else None


@dataclass(frozen=True)
class LookupWorld(World):
    """The outside list the lookup kind reads: (item id, content) pairs, in listing order."""

    items: tuple[tuple[str, str], ...] = (
        ("item-1", "a blue umbrella with a wooden handle"),
        ("item-2", "a red kettle with a whistle"),
        ("item-3", "a green notebook, lined"),
    )


@dataclass(frozen=True, kw_only=True)
class ItemChanged(Action):
    """The outside source replaces one item's content (D36)."""

    item: str
    content: str


AGENT_ACTIONS: tuple[type, ...] = (ItemChanged,)

# What the table checks rows against: piece 1's vocabulary and this module's together.
TABLE_REFERENCE_KINDS: dict[str, str] = {**REFERENCE_KINDS, **AGENT_REFERENCE_KINDS}
TABLE_KIND_SKETCHES: dict[str, KindSketch] = {**KIND_SKETCHES, **AGENT_KIND_SKETCHES}
TABLE_ACTIONS: tuple[type, ...] = ACTIONS + AGENT_ACTIONS
