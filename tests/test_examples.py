"""Each example installs as a package and loads through its real entry point."""

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).parents[1] / "examples"

CHECKS = {
    "action_module": """
        app.workspace.add("t", pl.LazyFrame({"name": ["ab", "cde"]}))
        app.run("add_length", {"dataset": "t", "column": "name"})
        assert app.workspace.get("t").frame()["name_len"].to_list() == [2, 3]
    """,
    "file_reader": """
        path = folder / "a.kv"
        path.write_text("id=1\\nname=x\\n\\nid=2\\n")
        app.run("open_file", {"path": str(path), "name": "t"})
        assert app.workspace.get("t").frame().to_dicts() == [{"id": "1", "name": "x"}, {"id": "2", "name": None}]
    """,
    "protocol_decoder": """
        app.workspace.add("t", pl.LazyFrame({"data": [bytes([7, 2, 65, 66]), b"x"]}))
        app.run("apply_decoder", {"dataset": "t", "decoder": "tlv"})
        assert app.workspace.get("t").frame()["tlv_value"].to_list() == [b"AB", None]
    """,
    "panel": """
        from PyQt6.QtCore import QSettings
        from PyQt6.QtWidgets import QApplication
        from frameharness.gui.window import MainWindow
        qt = QApplication([])
        window = MainWindow(app, QSettings(str(folder / "s.ini"), QSettings.Format.IniFormat))
        app.run("list_datasets")
        app.workspace.add("t", pl.LazyFrame({"n": [1, 2, 3]}))
        for _ in range(5):
            window.jobs.wait_idle()
        assert window.panels["row_counts"].toPlainText() == "t: 3 rows"
        window.close()
    """,
}


@pytest.mark.parametrize("example", CHECKS)
def test_example(example, tmp_path):
    source = shutil.copytree(EXAMPLES / example, tmp_path / "source",
                             ignore=shutil.ignore_patterns("build", "*.egg-info", "__pycache__"))
    site = tmp_path / "site"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--no-build-isolation", "--no-index",
                    "--target", str(site), str(source)], check=True, timeout=120)
    code = ("from pathlib import Path\nimport polars as pl\nfrom frameharness.core import App\n"
            f"folder = Path({str(tmp_path)!r})\napp = App()\nassert not app.failures, app.failures\n"
            + textwrap.dedent(CHECKS[example]) + "app.close()\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                          env={**os.environ, "PYTHONPATH": str(site), "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr


def test_examples_are_short():
    for source in EXAMPLES.glob("*/*.py"):
        assert len(source.read_text().splitlines()) < 60, source
