"""Opening and saving with the system's file dialogs. The formats come from the registered readers and writers."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

ALL_FILES = "All files (*)"
FOLDER = "files/folder"


def _patterns(extensions) -> str:
    # Both cases: some system dialogs tell LOG from log.
    return " ".join(f"*{e}" for ext in extensions for e in dict.fromkeys((ext, ext.upper())))


def _label(item) -> str:
    return f"{item.title or item.name} ({_patterns(item.extensions)})"


def _matching(items, path: str) -> list:
    name = Path(path).name.lower()
    return [item for item in items if name.endswith(item.extensions)]


def _start(window, name: str = "") -> str:
    folder = window.settings.value(FOLDER, str(Path.home()), str)
    return str(Path(folder) / name)


def _remember(window, path: str) -> None:
    window.settings.setValue(FOLDER, str(Path(path).parent))


def open_files(window) -> None:
    """Each chosen file becomes a dataset. The format is asked for only when the file's extension does not say."""
    readers = list(window.app.registry.readers.values())
    everything = [e for reader in readers for e in reader.extensions]
    filters = {_label(reader): reader for reader in readers}
    supported = f"All supported ({_patterns(everything)})"
    paths, chosen = QFileDialog.getOpenFileNames(window, "Open", _start(window),
                                                 ";;".join([supported, *filters, ALL_FILES]))
    for path in paths:
        arguments = {"path": path}
        if not _matching(readers, path):
            if chosen in filters:
                arguments["format"] = filters[chosen].name
            else:
                titles = {reader.title or reader.name: reader.name for reader in readers}
                title, picked = QInputDialog.getItem(
                    window, "Open", f"How should {Path(path).name} be read?", list(titles), 0, False)
                if not picked:
                    continue
                arguments["format"] = titles[title]
        _remember(window, path)
        window.run_action("open_file", arguments)


def save_script(window) -> None:
    """The steps so far, as a Python script."""
    path, _ = QFileDialog.getSaveFileName(window, "Save steps as Python script", _start(window, "steps.py"),
                                          "Python script (*.py)")
    if not path:
        return
    if not path.lower().endswith(".py"):
        path += ".py"
        if Path(path).exists() and QMessageBox.question(
                window, "Save steps", f"Replace {Path(path).name}?") != QMessageBox.StandardButton.Yes:
            return
    _remember(window, path)
    window.run_action("export_script", {"path": path, "overwrite": True})


def export_dataset(window) -> None:
    """Save the active dataset; the format follows the file type chosen, or the extension typed."""
    dataset = window.active_dataset()
    writers = list(window.app.registry.writers.values())
    if not dataset or not writers:
        window.show_error("There is no dataset to export" if not dataset else "No module can write files")
        return
    filters = {_label(writer): writer for writer in writers}
    path, chosen = QFileDialog.getSaveFileName(window, f"Export {dataset}",
                                               _start(window, dataset + writers[0].extensions[0]), ";;".join(filters))
    if not path:
        return
    if not _matching(writers, path):
        path += filters.get(chosen, writers[0]).extensions[0]
        # The dialog asked about the name as typed, not about this one.
        if Path(path).exists() and QMessageBox.question(
                window, "Export", f"Replace {Path(path).name}?") != QMessageBox.StandardButton.Yes:
            return
    _remember(window, path)
    window.run_action("export_file", {"dataset": dataset, "path": path, "overwrite": True})
