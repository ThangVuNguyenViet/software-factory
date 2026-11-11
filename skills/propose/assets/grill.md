# Grill the owner

The idea: {idea}

The questions you had:

{questions}

What is already on record, found by script in memory, saved research, the efforts' assets, closed issues and the owner's past grill answers (`source: grill` is a question the owner already answered):

{prior}

1. Drop every question the record already answers. Do not ask the owner anything twice: a `grill` hit with the same question is answered, and so is a decision in a closed issue or a map.
2. If no question is left, return an empty `answers` list without asking.
3. Otherwise run the `/batch-grill-me` skill (Matt Pocock's) with the questions left; invoke the skill itself, do not improvise the interview. This is the owner's only interruption before the explainer. Do not cap the questions or the answers by length; keep it concise but lose nothing.

End your turn and wait for the answers. Then return JSON with `answers`: a list of objects with `question` and `answer`, one per question the owner answered in this round, in their words. The next step saves them.
