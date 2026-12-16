"""``apply_decoder``: run a protocol decoder that any module contributed.

A decoder is a contribution of kind ``decoder``: ``{"title": str, "inputs": [column, …],
"output": {column: polars dtype}, "decode": function(row dict) -> dict | None}``. ``"optional"`` may list columns that
are passed along when the dataset has them."""

import polars as pl

from frameharness.core import Action, ActionError, ActionResult, Param, Step


def apply_decoder(ctx, dataset, decoder, into=None) -> ActionResult:
    decoders = ctx.contributions("decoder")
    if decoder not in decoders:
        raise ActionError(f"There is no decoder '{decoder}'. Decoders: {', '.join(sorted(decoders)) or 'none'}")
    spec = decoders[decoder]
    schema = ctx.workspace.get(dataset).schema()
    missing = [name for name in spec["inputs"] if name not in schema]
    if missing:
        raise ActionError(f"Decoder '{decoder}' needs the column(s) {', '.join(missing)}")
    output, decode = spec["output"], spec["decode"]
    taken = [name for name in output if name in schema]
    if taken:
        raise ActionError(f"The dataset already has {', '.join(taken)}")

    inputs = [*spec["inputs"], *(n for n in spec.get("optional", ()) if n in schema)]

    def run(lf):
        fields = pl.struct(inputs).map_elements(decode, return_dtype=pl.Struct(output))
        return lf.with_columns(fields.alias("_decoded")).unnest("_decoded")

    result = ctx.workspace.apply(dataset, Step("apply_decoder", {"decoder": decoder}, run), into=into)
    return ActionResult(f"Added {', '.join(output)}", dataset=result.name)


def register(api) -> None:
    api.add_action(Action(
        "apply_decoder", "Decode protocol",
        "Add the fields of a protocol as columns. Decoders depend on the installed modules, for example uds, doip, "
        "someip, j1939; an unknown name lists them.",
        (Param("dataset", "dataset", "Dataset"), Param("decoder", "str", "Decoder name"),
         Param("into", "str", "Name of a new dataset for the result", required=False)),
        apply_decoder, menu="Data"))
    api.add_group("decode", "read protocol fields from payloads: diagnostics (UDS), DoIP, SOME/IP, J1939", ("apply_decoder",), columns=("data",))
