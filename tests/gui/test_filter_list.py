import polars as pl
from PyQt6.QtCore import QItemSelectionModel, Qt


def settle(window, qtbot=None):
    from PyQt6.QtWidgets import QApplication

    for _ in range(4):
        window.jobs.wait_idle()
        QApplication.processEvents()


def test_several_values_can_be_chosen_and_identifiers_read_in_hex(app, make_window, qapp):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"can_id": [0x7A8, 0x7A8, 0x100, 0x2DE, None]},
                                        schema={"can_id": pl.UInt32}))
    settle(window)
    assert window.model.index(0, 0).data() == "0x7a8"
    panel = window.panels["filters"]
    values = panel.values
    labels = [values.item(i).text() for i in range(values.count())]
    assert labels[1] == "0x7a8  (2)" and "null  (1)" in labels

    def choose(label, command):
        values.setCurrentItem(values.item(labels.index(label)), command)
        panel._debounce.stop()
        panel._filter()
        settle(window)

    choose("0x100  (1)", QItemSelectionModel.SelectionFlag.ClearAndSelect)
    choose("null  (1)", QItemSelectionModel.SelectionFlag.Select)
    assert app.workspace.get("t").frame()["can_id"].to_list() == [0x100, None]
    assert len(app.workspace.get("t").steps) == 1
    choose("(all rows)", QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert app.workspace.get("t").row_count() == 5 and not app.workspace.get("t").steps
