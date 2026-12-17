## Answer

No. CAN ID 0x3E9 is not carrying base64-encoded text. In this recording it is a fixed-layout, 8-byte, 100 Hz frame whose content is a constant `0x2A` header byte, a rolling 0–255 counter in byte 1, a smoothly oscillating 16-bit value in bytes 2–3 (range 16640–18947), and four constant zero bytes (bytes 4–7). No frame of 0x3E9 contains any run of base64 characters four or more long, and none contains more than 4 printable ASCII bytes out of 8. Base64 requires every character to be printable ASCII, so the hypothesis is disproved for this data. Note that the identifier alone does not say which module sent the frame — no DBC, list or user statement identifies a sender — so "radio information" cannot be confirmed either; only the "base64" part is settled (negatively).

## Findings

1. **0x3E9 payload is a fixed binary layout, not text.**
   Evidence: 1000 frames, all DLC 8, standard 11-bit, non-FD. `printable_count` per frame: mean 2.718 of 8 bytes, maximum 4. Frames with ≥6 printable bytes: **0/1000**. Frames whose 8 bytes all fall in the base64 charset: **0/1000**. The constant bytes are byte0 = `0x2A` in 1000/1000 and bytes 4–7 = `00 00 00 00` in 1000/1000.

2. **No base64 anywhere in the frame, in either alignment.**
   Evidence: a base64 encoding of 4 bytes in an 8-byte field must be 6 chars + `==`, so ≥6 printable, charset-conforming bytes; that count is 0. Frames containing any substring matching `[A-Za-z0-9+/]{4,}`: **0/1000** for 0x3E9. (For comparison, random-bytes ID 0x100 scores 17/1000 on that same test, showing the test does fire on noise-less accidental matches.)

3. **Bytes 2–3 are a dynamic 16-bit value, not a code page.**
   Evidence: only 10 distinct high bytes (0x41–0x4A), so the field spans just 1308 values: min 16640, max 18947. Successive frames change by small amounts that shrink and reverse sign — e.g. `0x4563`=17795 → 17824 → 17849 … → 18946, then down through 17169 → 16858 and back up to 17612 at 10.99 s. Per-second min/max: 17795–18946, 16640–18483, 16689–18863, … i.e. the value oscillates smoothly within ~16640–18947 across the whole capture.

4. **Byte 1 is a plain rolling counter.**
   Evidence: values 1…234, `diff() == +1` on 994/999 transitions, 3 decrements (wraps through 0, i.e. 0–255 wrapping), 2 transitions with a different step. Period exactly 10 ms (100.08 frames/s over 10 s).

5. **It is not text split over several frames.**
   Evidence: ISO-TP reassembly on `0x3e9` returned **0 messages** (all frames are single frames with no SF/CF structure).

6. **The other two IDs are also not base64** (checked so the negative covers the whole dataset).
   Evidence: 0x100 — 1000 frames, 0/1000 fully printable, max printable run 7, changing bytes 0–7 (looks like random/opaque data). 0x200 — 1000 frames, 0/1000 printable ≥6, max 1 printable byte; byte0 counter 0–255, bytes 1–3 constant `05 05 05`, bytes 4–7 zero.

## Confidence

High (~95%) that 0x3E9 does not carry base64 text: the negative is direct and exhaustive over all 1000 frames of that ID, and base64 characters are by definition printable ASCII, so a byte-level printable/charset test on every frame is decisive. Confidence about what the frame *is* is lower: the layout (header + counter + oscillating 16-bit value + padding) is measured, but its meaning is not established. Confidence about "radio information" is nil — nothing in the dataset identifies a sender or a signal meaning.

## Ruled out

- **Base64 as 8 characters per frame**: 0/1000 frames have ≥6 printable bytes; max printable bytes is 4.
- **Base64 as 6 characters + 2 zero pad bytes**: 0/1000 frames contain a 4+ run of `[A-Za-z0-9+/]`.
- **Base64 spread over several frames (ISO-TP/segmented text)**: reassembly of `0x3e9` produced 0 messages.
- **The apparent "printable" bytes being the signal**: the only often-printable bytes are the constant `0x2A` (always 1 printable) and the counter/field bytes; the mean of 2.7 is fully accounted for by `0x2A` plus occasional printable counter values, not by text.
- **It being a hidden text field in another ID**: 0x100, 0x200 and 0x3E9 all fail the same tests (0/3000 frames fully printable, 0/3000 fully base64-charset).

## Still unknown

- Which module sends 0x3E9 — no DBC file, sender list or user statement was available.
- What the 16-bit value in bytes 2–3 actually represents (smoothly oscillating between ~16640 and ~18947 at 100 Hz; could be a sensor or status quantity, but that is speculation). Whether it is a "radio" quantity at all is undetermined.
- What byte 0's constant `0x2A` denotes (a fixed message tag in this trace).
- Whether a different capture from the same vehicle would show base64 in 0x3E9 — this trace only covers 1.0–10.99 s.

## What would settle it

A DBC (or equivalent signal list from the user) defining 0x3E9's sender and bytes 2–3, plus a capture where the suspected radio quantity is deliberately changed (tune to a different station/band) and compared frame-by-frame — as done here, that comparison would show whether the 16-bit field tracks the change. To test base64 conclusively for any future capture, decode a frame's bytes as ASCII and check they all fall in `[A-Za-z0-9+/]` with correct `=` padding; here that fail count is 1000/1000.

## Method

- `describe_dataset(bus)`: 3000 rows, 3 identifiers, all standard 11-bit, non-FD, `fd_flags` all null, `length` always 8, times 1.0–10.992.
- `summarize_can_ids(bus)` → `investigation_2`: 0x100, 0x200, 0x3E9 each 1000 frames at 100 Hz / 10 ms; changing bytes 0–7, {0}, {1,2,3} respectively.
- query on 0x3E9, 40 rows sorted by time: read raw hex payloads, hand-verified `2a014583…` → b0=0x2A, b1=1, BE16(2,3)=17795, tail zeros.
- query read before/after filter (`can_id == 0x3E9` → 1000 rows; `can_id == 256` → 10 ms spacing) to confirm filtering applies.
- query grouped by can_id: printable_count sums (0x3E9: 2718/8000 bytes), base64-charset matches (1483/8000), distinct payloads (1000/1000/256).
- query grouped by can_id: printable-per-frame histogram (≥6 → 0, ==8 → 0), full-charset regex `^[A-Za-z0-9+/=]{8}$` → 0 anywhere, 4+ base64 run per ID (17/0/0).
- query grouped by can_id: per-byte min/max/uniq and diff tests (0x3E9: b0 = 42 constant, b1 wraps 3× and +1 on 994/999, b2 10 distinct 65–74, BE16 16640–18947).
- query grouped by floor(time) for 0x3E9: per-second BE16 min/max and byte1 min/max, showing the smooth oscillation and the 0–255 counter wraparound (10 seconds, 100 frames each).
- query 0x3E9 at t=5.00–5.15 and t≥10.85 (raw hex + BE16) to inspect the ramp direction mid- and end-capture.
- `reassemble_isotp(bus, ids=["0x3e9"])` → `investigation_isotp`: 0 messages reassembled.
- `run_python` was refused by the user, so byte-level checks were done with `bin.get()`, `ascii()`, `printable_count()` and `str.count_matches()` in query instead.