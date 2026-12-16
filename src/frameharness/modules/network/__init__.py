"""Packet capture and analysis: pcap files, passive capture, UDS/DoIP/SOME/IP decoders and a packet inspector."""

from frameharness.core import Action, ActionResult, PanelSpec, Param

from . import capture, pcap
from .protocols import DECODERS


def plot_messages_per_source(ctx, dataset) -> ActionResult:
    return ctx.run("plot", {"dataset": dataset, "kind": "bar", "x": "source"})


def _inspector(host):
    from .panel import Inspector

    return Inspector(host)


def _controls(host):
    from .panel import CaptureControls

    return CaptureControls(host)


def register(api) -> None:
    for reader in pcap.READERS:
        api.add_reader(reader)
    for writer in pcap.WRITERS:
        api.add_writer(writer)
    for name, decoder in DECODERS.items():
        api.contribute("decoder", name, decoder)
    api.add_action(Action("list_interfaces", "List interfaces", "Network interfaces that can be captured from.", (),
                          capture.list_interfaces, menu="Capture"))
    api.add_action(Action(
        "start_capture", "Start capture",
        "Capture frames from network interfaces into a new live dataset (listen only).",
        (Param("interfaces", "strings", "Interface names"),
         Param("bpf_filter", "str", "Capture filter, for example 'udp port 13400'", required=False),
         Param("duration_s", "int", "Stop after this many seconds", required=False, default=60),
         Param("name", "str", "Dataset name", required=False)),
        capture.start_capture, effects=frozenset({"network"}), menu="Capture"))
    api.add_action(Action("stop_capture", "Stop capture", "Stop the running capture.", (), capture.stop_capture,
                          menu="Capture"))
    api.add_action(Action(
        "plot_messages_per_source", "Messages per source", "Bar chart of how many frames each source sent.",
        (Param("dataset", "dataset", "Dataset"),), plot_messages_per_source, menu="Plot"))
    api.add_group("capture", "record network traffic live from an interface, count packets per source", ("list_interfaces", "start_capture", "stop_capture",
                  "plot_messages_per_source"), columns=("raw", "linktype"))
    api.add_prompt("Capture datasets have columns time, source, destination, protocol, length, info, identifier "
                   "(destination port or CAN id), data (payload bytes) and raw (whole frame). Search data in hex mode.")
    api.add_panel(PanelSpec("packet_inspector", "Packet", "bottom", _inspector))
    api.add_panel(PanelSpec("capture", "Capture", "left", _controls))
