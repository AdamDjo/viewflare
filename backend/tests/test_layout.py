"""The layout rules of the backend: which folder may import which. See AGENTS.md."""

import ast
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

PACKAGE = Path(__file__).parents[1] / "viewflare"
# The folders each of these may import from. The others may import any folder but TOP.
ALLOWED = {"core": {"core", "migrations"}, "platforms": {"platforms", "core"}}
# The top layer: no other folder builds on these.
TOP = {"api", "jobs"}


def _name(path: Path) -> str:
    parts = ("viewflare", *path.relative_to(PACKAGE).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


MODULES = {_name(path): path for path in PACKAGE.rglob("*.py")}


def _imports(path: Path) -> set[str]:
    """The ViewFlare modules a file imports, wherever in the file it does."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: import from 'viewflare...', not relatively"
            for alias in node.names:
                submodule = f"{node.module}.{alias.name}"
                found.add(submodule if submodule in MODULES else node.module)
    return found & MODULES.keys()


def _folder(module: str) -> str | None:
    """The folder of a module; None for the top level (the entry points and the version)."""
    path = MODULES[module].relative_to(PACKAGE)
    return path.parts[0] if len(path.parts) > 1 else None


def test_imports_between_folders_go_one_way():
    broken = []
    for module, path in MODULES.items():
        source = _folder(module)
        for imported in _imports(path):
            target = _folder(imported)
            if target is None:
                continue
            if source in ALLOWED:
                wrong = target not in ALLOWED[source]
            else:
                wrong = source is not None and target in TOP and source not in TOP
            if wrong or (target == "api" and source == "jobs"):
                broken.append(f"{module} imports {imported}")
    assert not broken


def test_no_circular_import():
    graph = {module: _imports(path) for module, path in MODULES.items()}
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        raise AssertionError(" -> ".join(exc.args[1])) from None


def test_only_the_entry_points_stay_at_the_top_level():
    top_level = {path.name for path in PACKAGE.glob("*.py")}
    assert top_level == {"__init__.py", "__main__.py", "app.py"}
