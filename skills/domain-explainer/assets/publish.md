# Publish the page

The script built `{page}` from the checked JSON. Publish exactly that file with the Artifact tool, as one page. On a later round, publish from the same path so the link stays the same. Do not edit the HTML: change the JSON and run the procedure again.

Then tell the owner in one plain message: what the page explains, its link, and `Reply ship, or changes: <notes>.` Attach the page to that message. Keep `explainer.json` and `index.html` in that folder and write no other copy (no `.md`, `.mmd` or `.png`).

End your turn. When the owner answers, return JSON with `verdict` (`ship` or `changes`) and `notes` (their notes, or an empty string). After `changes`, apply the notes to the JSON and run the procedure again; at most two rework rounds. When an expert corrects a fact, change its badge and mark its question answered.
