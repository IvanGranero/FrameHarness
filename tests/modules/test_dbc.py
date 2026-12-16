import polars as pl

DBC = '''VERSION ""
NS_ :
BS_:
BU_: Radio Engine
BO_ 291 RadioStatus: 8 Radio
 SG_ Volume : 0|8@1+ (1,0) [0|100] "%" Engine
 SG_ Source : 8|8@1+ (1,0) [0|3] "" Engine
BO_ 2566844672 EngineData: 8 Engine
 SG_ Rpm : 0|16@1+ (0.25,0) [0|16000] "rpm" Radio
VAL_ 291 Source 1 "FM" 2 "AM" ;
'''


def test_dbc_opens_as_messages_and_decodes(app, tmp_path):
    database = tmp_path / "car.dbc"
    database.write_text(DBC)
    name = app.run("open_file", {"path": str(database)}).dataset
    messages = app.workspace.get(name).frame()
    assert messages["message"].to_list() == ["RadioStatus", "EngineData"]
    assert messages["senders"].to_list() == ["Radio", "Engine"] and messages["extended"].to_list() == [False, True]

    log = tmp_path / "a.log"
    log.write_text("(1.000000) can0 123#2A02000000000000\n(2.000000) can0 18FEF100#A00F000000000000\n"
                   "(3.000000) can0 7FF#00\n")
    app.run("open_file", {"path": str(log), "name": "c"})
    result = app.run("decode_dbc", {"dataset": "c", "path": str(database)})
    assert "1 frames are not in the database" in result.message
    rows = app.workspace.get("c_signals").frame().select("message", "senders", "signal", "value", "label").rows()
    assert rows == [("RadioStatus", "Radio", "Volume", 42.0, None), ("RadioStatus", "Radio", "Source", 2.0, "AM"),
                    ("EngineData", "Engine", "Rpm", 1000.0, None)]
