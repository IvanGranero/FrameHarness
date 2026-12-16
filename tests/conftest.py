import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from frameharness.core import App  # noqa: E402

CSV = "id,name,length\n1,alpha,3\n2,bravo,8\n3,alpha,9\n4,charlie,2\n"


@pytest.fixture
def csv_file(tmp_path) -> Path:
    path = tmp_path / "frames.csv"
    path.write_text(CSV)
    return path


@pytest.fixture
def app():
    application = App()
    assert application.failures == []
    yield application
    application.close()


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path):
    """The user's real QSettings are never touched: an ini file of the test's own."""
    from PyQt6.QtCore import QSettings

    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def make_window(qapp, settings):
    from frameharness.gui.window import MainWindow

    windows = []

    def make(application, **kwargs):
        window = MainWindow(application, settings, **kwargs)
        window.resize(1400, 800)
        window.show()
        qapp.processEvents()
        windows.append(window)
        return window

    yield make
    for window in windows:
        window.close()
