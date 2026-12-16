"""Check that imports only point downward: core, then modules, with the GUI as a separate host.

Usage: python scripts/check_layers.py [SRC_DIR]. Exits 1 and lists every violation.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

PACKAGE = "frameharness"
BANNED_IN_CORE = ("PyQt6", "scapy", "matplotlib", "socket", "subprocess", f"{PACKAGE}.modules", f"{PACKAGE}.gui")


def _is(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def imported_names(tree: ast.AST, module: str, is_package: bool) -> list[tuple[int, str]]:
    """Every imported module name as an absolute name, relative imports resolved."""
    found = []
    parts = module.split(".") if is_package else module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = parts[: len(parts) - node.level + 1] if node.level else []
            target = ".".join([*base, *([node.module] if node.module else [])])
            found.append((node.lineno, target))
            found += [(node.lineno, f"{target}.{alias.name}") for alias in node.names]
    return found


def violation(module: str, name: str) -> str | None:
    if _is(name, "PyQt5"):
        return "PyQt5 is not used; the GUI is PyQt6"
    parts = module.split(".")
    layer = parts[1] if len(parts) > 1 else ""
    if layer == "core" and any(_is(name, banned) for banned in BANNED_IN_CORE):
        return f"core must not import {name}"
    if layer == "gui" and _is(name, f"{PACKAGE}.modules"):
        return "gui must not import a module"
    if layer == "modules" and _is(name, PACKAGE) and len(parts) > 2:
        own = ".".join(parts[:3])
        if _is(name, own) or name in (PACKAGE, f"{PACKAGE}.core") or _is_core_member(name):
            return None
        if parts[-1].startswith("panel") and (_is(name, f"{PACKAGE}.gui.extension") or name == f"{PACKAGE}.gui"):
            return None
        return f"a module may import only frameharness.core and itself, not {name}"
    return None


def _is_core_member(name: str) -> bool:
    """``from frameharness.core import X`` also yields ``frameharness.core.X``; a public name is fine, a submodule is not."""
    prefix = f"{PACKAGE}.core."
    if not name.startswith(prefix) or "." in name[len(prefix):]:
        return False
    member = name[len(prefix):]
    return not (Path(__file__).resolve().parent.parent / "src" / PACKAGE / "core" / f"{member}.py").exists()


def check(src: Path) -> list[str]:
    problems = []
    for path in sorted(src.rglob("*.py")):
        relative = path.relative_to(src).with_suffix("")
        is_package = relative.name == "__init__"
        module = ".".join(relative.parts[:-1] if is_package else relative.parts)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        seen = set()
        for line, name in imported_names(tree, module, is_package):
            reason = violation(module, name)
            if reason and (line, reason.split(" not ")[0]) not in seen:
                seen.add((line, reason.split(" not ")[0]))
                problems.append(f"{path}:{line}: {reason}")
    return problems


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "src"
    problems = check(src)
    print("\n".join(problems) if problems else "layers ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
