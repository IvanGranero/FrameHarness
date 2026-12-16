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
        ScriptedReply(calls=[ScriptedCall("2", "concat_datasets", {"datasets": ["t", "t"], "into": "g", "how": None})]),
        "Done.",
    ])
    asyncio.run(talk(ChatAgent(app, model, approve=lambda *_: False), "stack t on itself"))
    first, third = offered(model.requests[0]), offered(model.requests[2])
    assert first == {"list_datasets", "describe_dataset", "value_counts", "undo", "open_file", "search",
                     "query", "plot", "run_python", "load_tools"}
    assert third - first == {"join_datasets", "pivot_table", "unpivot", "concat_datasets"}
    assert "filter_value" not in first and "g" in app.workspace.names()


def test_asking_for_a_group_already_there_says_to_use_it(app):
    app.workspace.add("c", pl.LazyFrame({"can_id": [1], "data": [b"x"]}))
    model = ScriptedModel([ScriptedReply(calls=[ScriptedCall("1", "load_tools", {"group": "can"})]), "Done."])
    asyncio.run(talk(ChatAgent(app, model, approve=lambda *_: False), "summarise"))
    assert len(model.requests) == 2 and "Already available" in str(model.requests[1]["messages"])


def test_groups_follow_the_data(app):
    agent = ChatAgent(app, ScriptedModel([]), approve=lambda *_: False)
    assert agent.offered_groups() == set()
    app.workspace.add("c", pl.LazyFrame({"can_id": [1], "data": [b"x"]}))
    assert agent.offered_groups() == {"can", "dbc", "decode"}


def test_every_group_names_real_actions(app):
    for group in app.registry.groups.values():
        assert set(group.actions) <= set(app.registry.actions)
