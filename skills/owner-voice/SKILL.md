---
name: owner-voice
description: The owner's own writing voice, kept in ~/.agents/voice/owner.md. Read it before writing or editing any copy for him (landing pages, UI strings, PR text, messages), alongside humanizer (as its voice-calibration sample) and copywriting (as its style input). After he edits generated copy, append the before/after pair with scripts/add_pair.py. Invoke with /owner-voice.
---

# Owner voice

One data file, `~/.agents/voice/owner.md` (override with `OWNER_VOICE_FILE`). It is personal data and is not in this repository. It holds his style rules, the words and phrases he rejects, and before/after pairs taken from his own edits. His edit is always the "after" side.

This skill does not change `humanizer` or `copywriting`. It is read next to them.

## Before writing or editing copy for him

1. Read `~/.agents/voice/owner.md` in full. If it is missing, say so and write without it; do not invent his voice.
2. Use it as the inputs the other skills already accept:
   - `humanizer`: pass `owner.md` as the **voice calibration sample**. Match the rules and the "after" side of the pairs, not the "before" side.
   - `copywriting`: treat the style rules and rejected words as its style input.
3. Never carry product-specific voices into general copy. A product's mascot or naming (for example CareHub's pet voice) belongs to that product's own copy, not to his style.

## After he edits copy you generated

Record the pair the moment you see his edit (a diff, a commit he made, or text he pastes). Plain code, no model:

```sh
python3 skills/owner-voice/scripts/add_pair.py BEFORE AFTER --where "<project, file or place>" --why "<what he changed, one line>"
```

`BEFORE` and `AFTER` are each a file path or a literal string (a path that exists is read as a file). Add `--source "<commit or link>"`. The script appends a numbered, dated pair at the end of `owner.md` and prints the pair count. Do not paste his text into any other file.

Record only his edits. Text an agent changed on its own, and a change he asked an agent to apply, is a pair only when the "after" is what he approved; say which in `--why`.

## Every 10 pairs, or when he asks

`python3 skills/owner-voice/scripts/add_pair.py --status` prints how many pairs are not yet summarised. At 10 or more, or on request, in the same session:

1. Read the pairs after the last `summarised through pair N` marker.
2. Move each pattern that repeats (two or more pairs) into **Style rules**, or into **Words and phrases he rejects**, with the pair numbers as evidence. A one-off stays a pair.
3. Run `python3 skills/owner-voice/scripts/add_pair.py --mark-summarised` to write the marker.

This is an ordinary step in the session, not a background job and not a hidden model call.
