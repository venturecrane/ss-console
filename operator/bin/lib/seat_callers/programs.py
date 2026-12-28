"""Python programs written inside a shell script, and how the script calls each one.

A shell script hands Python a program three ways: a heredoc (``python3 - "$X" <<'PY'``),
a quoted word (``python3 -c '...'``), or a variable that holds it (``PARSE_PY="..."``).
Each piece of text in one of those places that parses as Python is a program. It is a
site like a function is one, named by where it stands: the shell function around it, then
the variable it fills or the quoted label its command opens with (``check "name" ...``).

A yaml load in a script that no program holds is an error, not a skip: the reader would
be missing from the table without a word (``Unread``).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass

YAML_LOAD = re.compile(r"\byaml\.(?:safe_)?load\(")
_COMMENT = re.compile(r"^\s*#")
_HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(\\?[\"']?)(\w+)[\"']?")
#: ``-c '`` or ``NAME="``: a quoted word that may be a program (the quote may itself be escaped).
_QUOTED = re.compile(r"(?:-c[ \t]+|(?P<var>\b\w+)=)(?P<slashes>\\*)(?P<quote>[\"'])")
_FUNCTION = re.compile(r"^(?P<indent>[ \t]*)(?:function[ \t]+)?(?P<name>[\w-]+)[ \t]*\(\)[ \t]*\{", re.M)
_FILLS = re.compile(r"(?:^|[\s;])(\w+)=\"?\$\(")
_LABEL = re.compile(r"^\s*\w+[ \t]+\"([\w.-]+)\"")
_WORD = re.compile(r"[ \t]+(?:\\\n[ \t]*)?(\\?\"(?:\\.|[^\"\\])*\"|'[^']*'|[^\s\"'|;&<>()]+)")
_ASSIGN = re.compile(r"^\s*(?:export |local |readonly )?(\w+)=(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'();]*)[ \t]*$", re.M)
#: The innermost expansions: one inside another's default is replaced first.
_EXPANSION = re.compile(r"\$\{(?P<braced>\w+)(?::?-(?P<default>[^{}]*))?\}|\$(?P<bare>[A-Za-z_]\w*)")


class Unread(ValueError):
    """A script loads yaml in Python that no program found in it holds."""


@dataclass(frozen=True)
class Program:
    place: str  # the shell function around it, or ""
    label: str  # the variable it fills, or its command's label, or ""
    text: str  # the Python; a variable the script does not set itself is still ``${NAME}`` in it
    argv: tuple[str, ...]  # the words the script passes it, the same way

    @property
    def symbol(self) -> str:
        return ":".join(p for p in (self.place, self.label) if p) or "<program>"


def fill(text: str, value: Callable[[str, str | None], str]) -> str:
    """``text`` with each ``${NAME}``, ``${NAME:-default}`` and ``$NAME`` replaced by ``value(name, default)``."""
    for _ in range(4):
        text = _EXPANSION.sub(lambda m: value(m["braced"] or m["bare"], m["default"]), text)
    return text


def expand(text: str, values: dict[str, str]) -> str:
    """``text`` with each expansion that ``values`` names replaced; a value may name another."""
    for _ in range(4):
        text = _EXPANSION.sub(lambda m: values.get(m["braced"] or m["bare"], m[0]), text)
    return text


def assignments(text: str) -> dict[str, str]:
    """A script's own ``NAME=word`` lines, the first of each name; ``X="${X:-}"`` says nothing about X."""
    out: dict[str, str] = {}
    for m in _ASSIGN.finditer(text):
        if not re.search(rf"\$\{{?{m[1]}\b", m[2]):
            out.setdefault(m[1], m[2].strip("\"'"))
    return out


def _python(text: str) -> str | None:
    """The program a piece of shell text holds, its shell escapes undone; None when it is not one."""
    for _ in range(4):
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            unescaped = re.sub(r"\\([\\\"$`])", r"\1", text)
            if unescaped == text:
                return None
            text = unescaped
            continue
        return text if any(isinstance(n, ast.Import | ast.ImportFrom) for n in ast.walk(tree)) else None
    return None


def _close(text: str, start: int, slashes: str, quote: str) -> int:
    """Where the word opened by ``slashes`` + ``quote`` ends: the next quote escaped exactly as deep."""
    if quote == "'":
        return text.find("'", start)
    for m in re.finditer(r"(\\*)\"", text[start:]):
        if m[1] == slashes:
            return start + m.start()
    return -1


def _words(text: str, at: int) -> tuple[str, ...]:
    """The plain words of a command from ``at`` to its end or its first redirection."""
    out = []
    while m := _WORD.match(text, at):
        at = m.end()
        if text[at : at + 1] in ("<", ">"):  # ``2>``: the redirection's own number
            break
        out.append(m[1].strip("\\\"'"))
    return tuple(out)


def _found(text: str) -> list[tuple[int, int, str, str, tuple[str, ...]]]:
    """(start, end, program, the variable that holds it, its arguments) for each program, outermost first."""
    out = []
    for m in _HEREDOC.finditer(text):
        body = text.find("\n", m.end()) + 1
        end = re.compile(rf"^[ \t]*{re.escape(m[2])}[ \t]*$", re.M).search(text, body) if body else None
        program = _python(text[body : end.start()]) if end else None
        if end is None or program is None:
            continue
        dash = re.compile(r"[ \t]-(?=[\s\\])").search(text, _command(text, m.start()), m.start())
        out.append((body, end.start(), program, "", _words(text, dash.end()) if dash else ()))
    for m in _QUOTED.finditer(text):
        close = _close(text, m.end(), m["slashes"], m["quote"])
        program = _python(text[m.end() : close]) if close > 0 else None
        if program is not None:
            argv = () if m["var"] else _words(text, close + 1)
            out.append((m.end(), close, program, m["var"] or "", argv))
    # A heredoc of shell that itself hands Python a program can parse as Python too: only the inner one is one.
    inner = [p for p in out if not any(p is not q and p[0] <= q[0] and q[1] <= p[1] for q in out)]
    return sorted(inner, key=lambda p: p[0])


def _command(text: str, at: int) -> int:
    """Where the command that holds ``at`` starts, its continued lines and an open ``$(`` included."""
    start = text.rfind("\n", 0, at) + 1
    while start and text[: start - 1].endswith(("\\", "$(")):
        start = text.rfind("\n", 0, start - 1) + 1
    return start


def _place(text: str, at: int) -> str:
    """The innermost shell function around ``at``, or "" (a body ends at the ``}`` its opening line is indented like)."""
    name = ""
    for m in _FUNCTION.finditer(text, 0, at):
        line_end = text.find("\n", m.end())
        if text[m.end() : line_end].rstrip().endswith("}"):  # opened and closed on one line
            end = line_end
        else:
            close = re.compile(rf"^{m['indent']}\}}", re.M).search(text, m.end())
            end = close.start() if close else len(text)
        name = m["name"] if at < end else name
    return name


def programs(text: str, layout: dict[str, str]) -> list[Program]:
    """Every Python program in a shell script. Raises ``Unread`` for a yaml load outside them all.

    ``layout`` is what the script sources: the seat layout's paths by name."""
    out, held = [], []
    values = {**layout, **assignments(text)}
    for start, end, program, variable, argv in _found(text):
        held.append((start, end))
        command = text[_command(text, start - 1) : start]
        fills, label = _FILLS.findall(command), _LABEL.search(command)
        named = variable or (fills[-1] if fills else label[1] if label else "")
        out.append(Program(_place(text, start), named, expand(program, values), tuple(expand(w, values) for w in argv)))
    for m in YAML_LOAD.finditer(text):
        line = text[text.rfind("\n", 0, m.start()) + 1 : m.start()]
        if not _COMMENT.match(line) and not any(a <= m.start() < b for a, b in held):
            raise Unread(f"line {text.count(chr(10), 0, m.start()) + 1}: {text[m.start() : m.start() + 60]!r}")
    return out
