"""CAN: log files, receive-only live monitoring, J1939 and an identifier filter."""

from frameharness.core import Action, ActionResult, PanelSpec, Param

from . import isotp, j1939, logs, monitor, summary


def plot_messages_per_id(ctx, dataset) -> ActionResult:
    return ctx.run("plot", {"dataset": dataset, "kind": "bar", "x": "identifier"})


def _panel(host):
    from .panel import IdentifierPanel

    return IdentifierPanel(host)


def register(api) -> None:
    for reader in logs.READERS:
        api.add_reader(reader)
    for writer in logs.WRITERS:
        api.add_writer(writer)
    api.contribute("decoder", "j1939", j1939.DECODER)
    api.contribute("search_join", "isotp", isotp.joined_payloads)
    api.contribute("on_open", "can_hex", isotp.data_from_hex)
    api.contribute("column_format", "can_id", "0x{:x}".format)
    api.add_action(Action(
        "start_can_monitor", "Start CAN monitor",
        "Listen on a SocketCAN interface into a new live dataset (receive only).",
        (Param("interface", "str", "Interface name, such as can0, or 'any'"),
         Param("ids", "strings", "Only these hexadecimal identifiers", required=False),
         Param("duration_s", "int", "Stop after this many seconds", required=False, default=60),
         Param("name", "str", "Dataset name", required=False)),
        monitor.start_can_monitor, effects=frozenset({"network"}), menu="Capture"))
    api.add_action(Action("stop_can_monitor", "Stop CAN monitor", "Stop the running CAN monitor.", (),
                          monitor.stop_can_monitor, menu="Capture"))
    api.add_action(Action(
        "plot_messages_per_id", "Messages per identifier", "Bar chart of how many frames each CAN identifier sent.",
        (Param("dataset", "dataset", "Dataset"),), plot_messages_per_id, menu="Plot"))
    api.add_action(Action(
        "reassemble_isotp", "Reassemble ISO-TP",
        "Join long messages (diagnostics, names, serial numbers) that are split over several CAN frames into one row "
        "each, for example before decoding UDS. search already looks inside such messages.",
        (Param("dataset", "dataset", "CAN dataset"),
         Param("ids", "strings", "Only these hexadecimal identifiers", required=False),
         Param("into", "str", "Name of the new dataset", required=False)),
        isotp.reassemble_isotp, menu="Data"))
    api.add_action(Action(
        "summarize_can_ids", "Summarise identifiers",
        "One row per CAN identifier: how often it is sent, its lengths, how many payloads and which bytes change.",
        (Param("dataset", "dataset", "CAN dataset"), Param("into", "str", "Name of the new dataset", required=False)),
        summary.summarize_can_ids, menu="Data"))
    api.add_action(Action(
        "compare_can_recordings", "Compare recordings",
        "Compare two CAN recordings per identifier, for example without and with a knob being turned: what is new, "
        "what changed how often and which bytes started to change.",
        (Param("dataset", "dataset", "The recording before, or without the action"),
         Param("other", "dataset", "The recording after, or with it"),
         Param("into", "str", "Name of the new dataset", required=False)),
        summary.compare_can_recordings, menu="Data"))
    api.add_group("can", "CAN bus: join long messages split over frames (module names, serial numbers, diagnostics), "
                  "see how each identifier behaves, compare two recordings to see what an action changed, listen live",
                  ("summarize_can_ids", "compare_can_recordings", "reassemble_isotp", "start_can_monitor", "stop_can_monitor", "plot_messages_per_id"),
                  columns=("can_id",))
    api.add_prompt("CAN datasets have columns time, interface, identifier (hex text such as 0x1a0), can_id (integer), "
                   "extended, rtr, fd, fd_flags, length and data (payload bytes). Write CAN identifiers in hex in your "
                   "answers, also those from can_id.")
    api.add_panel(PanelSpec("can_ids", "CAN IDs", "left", _panel))
