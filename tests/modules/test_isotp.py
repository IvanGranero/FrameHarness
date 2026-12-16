from frameharness.modules.can.isotp import reassemble

REPLY = ["101562F197524144", "3000000000000000", "21494F20434F4E54", "22524F4C20554E49", "2354AAAAAAAAAAAA"]


def log(app, tmp_path, frames):
    path = tmp_path / "a.log"
    path.write_text("".join(f"({1 + i / 1000:.6f}) can0 {frame}\n" for i, frame in enumerate(frames)))
    app.run("open_file", {"path": str(path), "name": "c"})


def test_a_split_name_becomes_searchable(app, tmp_path):
    frames = ["7A0#0322F197", "7A8#" + REPLY[0], "123#0511223344556677", "7A0#" + REPLY[1],
              *("7A8#" + data for data in REPLY[2:]), "7E8#0322F190"]
    log(app, tmp_path, frames)
    assert app.run("search", {"dataset": "c", "text": "radio", "count_only": True}).message.startswith("4 row")
    app.run("reassemble_isotp", {"dataset": "c", "into": "m"})
    rows = app.workspace.get("m").frame().to_dicts()
    # 0x7A0 and 0x123 are not diagnostic identifiers and sent nothing in pieces
    assert [(r["identifier"], r["frames"], r["length"]) for r in rows] == [("0x7a8", 4, 21), ("0x7e8", 1, 3)]
    assert rows[0]["data"] == bytes.fromhex("62F197") + b"RADIO CONTROL UNIT"
    assert app.run("search", {"dataset": "m", "text": "radio", "into": "found"}).message.startswith("1 row")
    app.run("apply_decoder", {"dataset": "m", "decoder": "uds"})
    assert app.workspace.get("m").frame()["uds_service"].to_list() == ["ReadDataByIdentifier"] * 2
    app.run("reassemble_isotp", {"dataset": "c", "ids": ["0x7A0"], "into": "asked"})
    assert app.workspace.get("asked").row_count() == 1


def test_lost_and_late_pieces_are_counted_not_guessed():
    frame = lambda time, data: (time, "can0", 0x7E8, False, bytes.fromhex(data))  # noqa: E731
    for frames in ([frame(0, REPLY[0]), frame(0, REPLY[3])],  # piece 1 missing
                   [frame(0, REPLY[0]), frame(5, REPLY[2])],  # too late
                   [frame(0, REPLY[0])]):  # never finished
        messages, incomplete, _ = reassemble(frames)
        assert messages == [] and incomplete == 1
