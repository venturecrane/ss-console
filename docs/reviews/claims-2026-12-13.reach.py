"""Which modules under operator/runners/jobs/jobs are unreachable from any
non-test code outside them (plus jobs/__main__.py)? Import graph by AST, plus
string mentions of a dotted module name anywhere in non-test operator code
(subprocess -m, importlib) count as roots."""
import ast, os, re, sys
from pathlib import Path

ROOT = Path(sys.argv[1])
OP = ROOT / "operator"
PKG = OP / "runners/jobs"           # sys.path entry for the `jobs` package
TEST = re.compile(r"(/tests?/|/test_[^/]*\.py$|conftest\.py$|_test\.py$)")

def modname(p: Path) -> str:
    rel = p.relative_to(PKG).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)

mods = {}
for p in (PKG / "jobs").rglob("*.py"):
    if TEST.search(str(p)):
        continue
    mods[modname(p)] = p

def imports_of(p: Path, selfmod: str | None):
    try:
        tree = ast.parse(p.read_text(errors="replace"))
    except SyntaxError:
        return set()
    out = set()
    pkg = selfmod.rsplit(".", 1)[0] if selfmod and not p.name == "__init__.py" else selfmod
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.add(a.name)
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level and pkg is not None:
                parts = pkg.split(".")
                up = parts[: len(parts) - (n.level - 1)] if n.level > 1 else parts
                base = ".".join(up + ([base] if base else []))
            out.add(base)
            for a in n.names:
                out.add(f"{base}.{a.name}" if base else a.name)
    return out

def resolve(names):
    hit = set()
    for nm in names:
        while nm:
            if nm in mods:
                hit.add(nm)
                break
            nm = nm.rsplit(".", 1)[0] if "." in nm else ""
    return hit

edges = {m: resolve(imports_of(p, m)) for m, p in mods.items()}
# package __init__ chain: importing a.b.c imports a and a.b
for m in list(edges):
    parts = m.split(".")
    for i in range(1, len(parts)):
        edges[m].add(".".join(parts[:i]))

roots = set()
mention = re.compile(r"\bjobs(?:\.[a-z_0-9]+)+")
for p in OP.rglob("*"):
    if not p.is_file() or TEST.search(str(p)) or "__pycache__" in str(p):
        continue
    if p.suffix not in (".py", ".sh", ".yaml", ".yml", ".json", ".toml", "") :
        continue
    try:
        txt = p.read_text(errors="replace")
    except Exception:
        continue
    inside = str(p).startswith(str(PKG / "jobs"))
    if p.suffix == ".py" and not inside:
        roots |= resolve(imports_of(p, None))
    if not inside:
        roots |= resolve(mention.findall(txt))
roots.add("jobs.__main__")
roots |= resolve(mention.findall((PKG / "jobs/__main__.py").read_text()))

seen, stack, par = set(), list(roots), {}
while stack:
    m = stack.pop()
    if m in seen:
        continue
    seen.add(m)
    for x in edges.get(m, ()):
        par.setdefault(x, m)
    stack.extend(edges.get(m, ()))
for t in sys.argv[2:]:
    chain = [t]
    while chain[-1] in par and par[chain[-1]] not in chain:
        chain.append(par[chain[-1]])
    print("CHAIN", " <- ".join(chain), "| ROOT" if chain[-1] in roots else "")

dead = sorted(set(mods) - seen)
lines = 0
for m in dead:
    n = sum(1 for _ in open(mods[m], errors="replace"))
    lines += n
    print(f"{n:6d} {mods[m].relative_to(ROOT)}")
print(f"UNREACHABLE: {len(dead)} modules, {lines} lines (of {len(mods)} modules)")
