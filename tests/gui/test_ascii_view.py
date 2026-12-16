import polars as pl
from PyQt6.QtCore import Qt


def names(window):
    model = window.model
    return [model.headerData(i, Qt.Orientation.Horizontal) for i in range(model.columnCount())]


def settle(window):
    for _ in range(3):
        window.jobs.wait_idle()


def open_frame(window, app, frame, name="t"):
    app.workspace.add(name, frame.lazy())
    settle(window)


def choose(window, section, label):
    action = next(a for a in window.header_menu(section).actions() if a.text() == label)
    action.trigger()
    settle(window)


def test_readable_bytes_get_a_view_and_unreadable_ones_do_not(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"data": [b"\x00PU", None], "key": [b"\x00\x01", b"\xff\x80"], "n": [1, 2]}))
    assert names(window) == ["data", "ascii", "key", "n"]
    assert window.model.index(0, 1).data() == ".PU"
    assert window.model.source_column_count() == 3 and app.workspace.get("t").schema().names() == ["data", "key", "n"]
    choose(window, 2, "Show ASCII")
    assert names(window) == ["data", "ascii", "key", "key_ascii", "n"]
    choose(window, 1, "Hide ASCII")
    assert names(window) == ["data", "key", "key_ascii", "n"]


def test_a_view_column_can_be_added_and_sorted(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"data": [b"B\x00", b"A\x00"]}))
    window.table.horizontalHeader().sectionClicked.emit(1)  # the view sorts by its bytes
    settle(window)
    assert window.model.row_values(0) == {"data": b"A\x00"}
    choose(window, 1, "Add ASCII as a column")
    assert names(window) == ["data", "ascii"] and window.model.source_column_count() == 2
    assert app.workspace.get("t").frame()["ascii"].to_list() == ["A.", "B."]


def test_hex_text_can_be_read_as_hex(app, make_window):
    window = make_window(app)
    open_frame(window, app, pl.DataFrame({"payload": ["48 69", "0001"]}))
    choose(window, 0, "Read as hex")
    assert names(window) == ["payload", "payload_ascii"]
    assert window.model.index(0, 1).data() == "Hi"
