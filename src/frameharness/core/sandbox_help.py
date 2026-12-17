"""What to tell the user when the sandbox cannot be built. One place, so the app, the card and the error agree."""

from __future__ import annotations

SETUP_DOC = "docs/sandbox-setup.md"


def sandbox_hint(reason: str) -> str:
    """A short next step for the reason PyHarness gave (``Sandbox.reason``); ``""`` when there is no reason to explain."""
    text = (reason or "").lower()
    if not text:
        return ""
    if "not installed" in text or "no such file" in text or "not found" in text:
        return f"Install it with: sudo apt install bubblewrap (see {SETUP_DOC})."
    if "operation not permitted" in text or "permission denied" in text or "rtm_newaddr" in text or "userns" in text:
        return ("The system is refusing to let bubblewrap create its isolated network, which is typical of Ubuntu "
                f"24.04 and later outside VS Code. It is a one-time fix: see {SETUP_DOC}.")
    return f"See {SETUP_DOC}."


def unsandboxed_warning(reason: str) -> str:
    """What a user must know before approving a script that runs without a sandbox."""
    hint = sandbox_hint(reason)
    return ("There is no sandbox here" + (f" ({reason})" if reason else "") + "." + (f" {hint}" if hint else "")
            + " This script runs with YOUR permissions: it can read and change your files, use the network and see "
            "your environment variables, an API key among them. Read it before you allow it.")
