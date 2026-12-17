from frameharness.core.sandbox_help import SETUP_DOC, sandbox_hint


def test_the_hint_depends_on_the_reason():
    assert sandbox_hint("") == ""
    assert "apt install bubblewrap" in sandbox_hint("bwrap is not installed")
    userns = sandbox_hint("bwrap cannot create a sandbox here: bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted")
    assert SETUP_DOC in userns and "Ubuntu" in userns
    assert sandbox_hint("something else") == f"See {SETUP_DOC}."


def test_the_warning_names_the_risk_and_the_next_step():
    from frameharness.core.sandbox_help import unsandboxed_warning

    text = unsandboxed_warning("bwrap is not installed")
    assert "YOUR permissions" in text and "API key" in text and "apt install bubblewrap" in text
