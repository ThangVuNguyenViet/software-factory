# Publish the page

The script built `{page}` from the checked JSON, in this session's artifact folder. Publish exactly that file as one AO artifact: on the first round run `ao artifact add {page}`, then `ao report --checkpoint --artifact {page} --note "<what the page explains>"`. In a Chat session, also run `ao render {page}` so the page shows in the thread. On a later round the script writes the same path again: AO keeps it as a new version with the same share link, so do not add it again; report it again with `ao report --checkpoint --artifact {page}`. Do not edit the HTML: change the JSON and run the procedure again.

Then tell the owner in one plain message: what the page explains, its link, and `Reply ok, or say what to change.` Attach the page to that message. Keep `explainer.json` and `index.html` in that folder and write no other copy (no `.md`, `.mmd` or `.png`).

End your turn. When the owner answers, return JSON with `verdict` (`ship` for an approval, `changes` for anything to change) and `notes` (their notes, or an empty string). After `changes`, apply the notes to the JSON and run the procedure again; at most two rework rounds. When an expert corrects a fact, change its badge and mark its question answered.
