import polars as pl
from PyQt6.QtCore import QItemSelectionModel, Qt


def settle(window, qtbot=None):
    from PyQt6.QtWidgets import QApplication

    for _ in range(4):
        window.jobs.wait_idle()
        QApplication.processEvents()


def listed(values):
    """[(value, rows)] as shown, without "(all rows)"."""
    items = [values.topLevelItem(i) for i in range(1, values.topLevelItemCount())]
    return [(i.text(0), "" if values.isColumnHidden(1) else i.text(1)) for i in items]


def test_several_values_can_be_chosen_and_identifiers_read_in_hex(app, make_window, qapp):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"can_id": [0x7A8, 0x7A8, 0x100, 0x2DE, None]},
                                        schema={"can_id": pl.UInt32}))
    settle(window)
    assert window.model.index(0, 0).data() == "0x7a8"
    panel = window.panels["filters"]
    values = panel.values
    assert listed(values) == [("0x100", "1"), ("0x2de", "1"), ("0x7a8", "2"), ("null", "1")]
    labels = ["(all rows)", *(value for value, _ in listed(values))]

    def choose(label, command):
        values.setCurrentItem(values.topLevelItem(labels.index(label)), 0, command)
        panel._debounce.stop()
        panel._filter()
        settle(window)

    choose("0x100", QItemSelectionModel.SelectionFlag.ClearAndSelect)
    choose("null", QItemSelectionModel.SelectionFlag.Select)
    assert app.workspace.get("t").frame()["can_id"].to_list() == [0x100, None]
    assert len(app.workspace.get("t").steps) == 1
    choose("(all rows)", QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert app.workspace.get("t").row_count() == 5 and not app.workspace.get("t").steps


def test_values_are_listed_in_order_and_headers_sort(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"identifier": ["0x100", "0x2", "0x2", "0x1ca"]}))
    settle(window)
    panel = window.panels["filters"]
    assert listed(panel.values) == [("0x2", "2"), ("0x100", "1"), ("0x1ca", "1")]
    panel.values.topLevelItem(2).setSelected(True)  # 0x100 stays selected through the sorting
    panel._debounce.stop()
    for section, order in ((1, ["0x2", "0x100", "0x1ca"]), (1, ["0x100", "0x1ca", "0x2"]),
                           (0, ["0x2", "0x100", "0x1ca"]), (0, ["0x1ca", "0x100", "0x2"])):
        panel.values.header().sectionClicked.emit(section)
        settle(window)
        assert [value for value, _ in listed(panel.values)] == order
        assert [i.text(0) for i in panel.values.selectedItems()] == ["0x100"]


def test_rows_are_hidden_when_every_value_appears_once(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"time": [3.0, 1.0, 2.0]}))
    settle(window)
    assert listed(window.panels["filters"].values) == [("1.0", ""), ("2.0", ""), ("3.0", "")]


def test_find_reaches_values_beyond_the_listed_ones(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"can_id": list(range(3000))}, schema={"can_id": pl.UInt32}))
    settle(window)
    panel = window.panels["filters"]
    assert panel.values.topLevelItemCount() == 1001 and "find one above" in panel.note.text()
    panel.find.setText("0xbb0")  # 2992
    panel._finding.stop()
    panel._load_values()
    settle(window)
    assert listed(panel.values) == [("0xbb0", "")]
    panel.find.setText("zz")
    panel._finding.stop()
    panel._load_values()
    settle(window)
    assert listed(panel.values) == [] and panel.note.text() == "No value matches."


def test_a_time_range_from_the_start_of_the_data(app, make_window):
    window = make_window(app)
    app.workspace.add("t", pl.LazyFrame({"time": [100.0, 105.0, 110.0, 130.0], "name": ["a", "b", "c", "d"]}))
    settle(window)
    panel = window.panels["filters"]
    assert not panel.range.isHidden() and "30.000 s" in panel.low.toolTip()
    panel.low.setText("+5")
    panel.high.setText("110")
    panel.high.returnPressed.emit()
    settle(window)
    assert app.workspace.get("t").frame()["name"].to_list() == ["b", "c"]
    panel.low.setText("")
    panel.high.setText("+5")  # takes the place of the first range
    panel.high.returnPressed.emit()
    settle(window)
    assert app.workspace.get("t").frame()["name"].to_list() == ["a", "b"] and len(app.workspace.get("t").steps) == 1
    panel.high.setText("")
    panel.high.returnPressed.emit()
    settle(window)
    assert app.workspace.get("t").row_count() == 4
    panel.column.setCurrentText("name")
    settle(window)
    assert panel.range.isHidden()
