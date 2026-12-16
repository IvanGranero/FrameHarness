def play(panel, events, outcome=""):
    panel.view.add_user("question")
    panel._answer = panel._failure = ""
    panel._acted = False
    panel.view.show_thinking()
    for kind, data in events:
        panel._show_event(kind, data)
    status = panel.view.toPlainText()
    panel._turn_finished(outcome)
    return status, panel.view.toPlainText()


def test_only_the_answer_stays(app, make_window):
    panel = make_window(app).chat
    status, chat = play(panel, [
        ("text", {"text": "Loading."}),
        ("tool_start", {"name": "describe_dataset", "arguments": {"dataset": "leaf"}}),
        ("tool_end", {"output": '{"error": "no such thing"}'}),
        ("tool_start", {"name": "search", "arguments": {"text": "mhz"}}),
    ])
    assert "Search: mhz" in status and "Describe" not in status
    assert not {"Search", "Loading", "no such thing", "Working"} & {w for w in chat.replace(".", " ").split()}
    _, chat = play(panel, [("tool_start", {"name": "search", "arguments": {}}), ("text", {"text": "Ten rows."})])
    assert chat.count("Ten rows.") == 1 and "Search" not in chat


def test_a_turn_without_an_answer_says_so(app, make_window):
    panel = make_window(app).chat
    _, chat = play(panel, [("tool_start", {"name": "query", "arguments": {}}),
                           ("tool_end", {"output": '{"error": "bad expression"}'})])
    assert "No answer was given. The last action failed: bad expression" in chat
