import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_layers", ROOT / "scripts" / "check_layers.py")
check_layers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_layers)


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_source_tree_is_clean():
    assert check_layers.check(ROOT / "src") == []


def test_planted_violations_are_reported(tmp_path):
    _write(tmp_path, "frameharness/core/bad.py", "import socket\nfrom ..modules import files\n")
    _write(tmp_path, "frameharness/gui/bad.py", "from frameharness.modules.files import register\n")
    _write(tmp_path, "frameharness/modules/a/logic.py", "from frameharness.modules.b import x\nimport PyQt5\n")
    _write(tmp_path, "frameharness/modules/a/panel.py", "from frameharness.gui.window import MainWindow\n")
    problems = "\n".join(check_layers.check(tmp_path))
    for part in ("core/bad.py:1", "core/bad.py:2", "gui/bad.py:1", "a/logic.py:1", "a/logic.py:2", "a/panel.py:1"):
        assert part in problems


def test_allowed_imports(tmp_path):
    _write(tmp_path, "frameharness/modules/a/__init__.py", "from frameharness.core import Action\nfrom .logic import x\n")
    _write(tmp_path, "frameharness/modules/a/panel.py", "from frameharness.gui.extension import PanelHost\nimport PyQt6\n")
    assert check_layers.check(tmp_path) == []
