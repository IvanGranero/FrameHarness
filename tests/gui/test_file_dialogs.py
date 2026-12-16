from PyQt6.QtWidgets import QFileDialog, QInputDialog


def settle(window):
    from PyQt6.QtWidgets import QApplication

    for _ in range(4):
        window.jobs.wait_idle()
        QApplication.processEvents()


def test_several_files_open_and_format_is_asked_only_when_needed(app, make_window, monkeypatch, tmp_path):
    (tmp_path / "a.csv").write_text("x\n1\n")
    (tmp_path / "B.CSV").write_text("x\n2\n")
    (tmp_path / "c.txt").write_text("x\n3\n")
    asked, shown = [], []

    def pick(parent, title, folder, filters):
        shown.append(filters)
        return [str(tmp_path / n) for n in ("a.csv", "B.CSV", "c.txt")], filters.split(";;")[0]

    def choose(parent, title, question, items, current, editable):
        asked.append(question)
        return next(i for i in items if i == "CSV"), True

    monkeypatch.setattr(QFileDialog, "getOpenFileNames", pick)
    monkeypatch.setattr(QInputDialog, "getItem", choose)
    window = make_window(app)
    window.open_form("open_file")
    settle(window)
    assert sorted(app.workspace.names()) == ["B", "a", "c"] and asked == ["How should c.txt be read?"]
    assert shown[0].startswith("All supported (") and "*.log *.LOG" in shown[0]
    assert window.settings.value("files/folder") == str(tmp_path)


def test_export_takes_the_format_from_the_file_type(app, make_window, monkeypatch, tmp_path, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "t"})
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (
        str(tmp_path / "out"), next(f for f in a[3].split(";;") if f.startswith("JSON lines"))))
    window = make_window(app)
    settle(window)
    window.open_form("export_file")
    settle(window)
    assert (tmp_path / "out.ndjson").read_text().startswith('{"id":1')


def test_steps_are_saved_as_a_script(app, make_window, monkeypatch, tmp_path, csv_file):
    app.run("open_file", {"path": str(csv_file), "name": "t"})
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "mine"), a[3]))
    window = make_window(app)
    window.open_form("export_script")
    settle(window)
    assert "app.run('open_file'" in (tmp_path / "mine.py").read_text()
