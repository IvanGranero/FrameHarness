import polars as pl
from PyQt6.QtCore import QItemSelection, QItemSelectionModel
from PyQt6.QtWidgets import QApplication


def settle(window):
    for _ in range(4):
        window.jobs.wait_idle()
        QApplication.processEvents()


def select(window, top, left, bottom, right, command=QItemSelectionModel.SelectionFlag.ClearAndSelect):
    model = window.model
    window.table.selectionModel().select(QItemSelection(model.index(top, left), model.index(bottom, right)), command)


def action(window, title):
    return next(a for a in window.table.actions() if a.text() == title)


def test_cells_and_blocks_are_copied_as_shown_but_whole(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"can_id": [0x7A8, 0x100], "data": [b"Hi" * 400, None]},
                                        schema={"can_id": pl.UInt32, "data": pl.Binary}))
    settle(window)  # columns: can_id, data, ascii
    select(window, 0, 0, 0, 0)
    action(window, "Copy").trigger()
    settle(window)
    assert QApplication.clipboard().text() == "0x7a8"
    select(window, 0, 2, 0, 2)
    action(window, "Copy").trigger()
    settle(window)
    assert QApplication.clipboard().text() == "Hi" * 400  # not cut as the cell is
    select(window, 0, 0, 1, 1)
    action(window, "Copy with headers").trigger()
    settle(window)
    lines = QApplication.clipboard().text().split("\n")
    assert lines[0] == "can_id\tdata" and lines[1].startswith("0x7a8\t48 69") and lines[2] == "0x100\t"


def test_rows_far_from_the_shown_ones_can_be_copied(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.select(n=pl.int_range(0, 50_000)).lazy())
    settle(window)
    select(window, 0, 0, 0, 0)
    select(window, 40_000, 0, 40_002, 0, QItemSelectionModel.SelectionFlag.Select)
    action(window, "Copy").trigger()
    settle(window)
    assert QApplication.clipboard().text() == "0\n40000\n40001\n40002"
