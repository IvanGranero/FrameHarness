"""What the investigation tests share: a complete report and a scripted tool call."""

from pyharness.testing import ScriptedCall, ScriptedReply

REPORT = """## Answer
It is a counter.
## Findings
Byte 1 rises by one in 99.8% of 1,000 frames. Evidence: 998 of 1,000 steps are +1.
## Confidence
High for the counter, not verified for anything else.
## Ruled out
Base64: no run of 8 base64 characters in any of 1,000 payloads.
## Still unknown
What bytes 2-3 measure.
## What would settle it
A recording while turning the wheel.
## Method
One script per byte position; one query over all frames.
"""


def call(name, arguments, number="1"):
    return ScriptedReply(calls=[ScriptedCall(number, name, arguments)])
