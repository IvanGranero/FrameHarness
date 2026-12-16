import asyncio

import polars as pl
from pyharness.testing import ScriptedCall, ScriptedModel, ScriptedReply

from frameharness.core.agent import ChatAgent


def offered(request):
    return set(request["tools"])


async def talk(agent, text):
    return [e async for e in agent.converse(text)]


def test_a_loaded_group_appears_in_a_following_turn(app):
    app.workspace.add("t", pl.LazyFrame({"n": [1, 2]}))
    model = ScriptedModel([
        ScriptedReply(calls=[ScriptedCall("1", "load_tools", {"group": "combine"})]), "Loading.",
        ScriptedReply(calls=[ScriptedCall("2", "group_aggregate", {
            "dataset": "t", "by": ["n"], "aggregations": [{"column": "n", "function": "count", "name": "c"}],
            "into": "g"})]), "Done.",
    ])
    asyncio.run(talk(ChatAgent(app, model, approve=lambda *_: False), "count by n"))
    first, third = offered(model.requests[0]), offered(model.requests[2])
    assert {"search", "filter_rows", "load_tools"} <= first and "group_aggregate" not in first
    assert "group_aggregate" in third and "plot" not in third
    assert "filter_value" not in first and "g" in app.workspace.names()


def test_groups_follow_the_data(app):
    agent = ChatAgent(app, ScriptedModel([]), approve=lambda *_: False)
    assert agent.offered_groups() == set()
    app.workspace.add("c", pl.LazyFrame({"can_id": [1], "data": [b"x"]}))
    assert agent.offered_groups() == {"can", "dbc", "decode"}


def test_every_group_names_real_actions(app):
    for group in app.registry.groups.values():
        assert set(group.actions) <= set(app.registry.actions)
