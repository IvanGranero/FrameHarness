"""Nothing in the source evaluates text as code or unpickles data."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
CALLS = {"eval", "exec", "compile", "__import__"}
MODULES = {"pickle", "marshal", "shelve"}


def test_no_eval_exec_or_pickle():
    found = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALLS:
                found.append(f"{path}:{node.lineno}: {node.func.id}")
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
            found += [f"{path}:{node.lineno}: {n}" for n in names if n.split(".")[0] in MODULES]
    assert found == []
