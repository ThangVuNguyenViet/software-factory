# Publish the page

The script built `{page}` from the checked JSON. Show exactly that file in Pane: `runpane panels open --file {page} --title "<what the page explains>" --yes`. On a later round the script writes the same path again and Pane reuses the tab, so open it again only to refresh it. Do not edit the HTML: change the JSON and run the procedure again.

Then ask the owner on a card: `runpane notify --ui options --title "<what the page explains>"`, with the choices Ship (recommended) and Changes. The card has a note box; their note is the `notes` below. Keep `explainer.json` and `index.html` in that folder and write no other copy (no `.md`, `.mmd` or `.png`).

The call waits for the answer. Return JSON with `verdict` (`ship` or `changes`) and `notes` (their notes, or an empty string). After `changes`, apply the notes to the JSON and run the procedure again; at most two rework rounds. When an expert corrects a fact, change its badge and mark its question answered.
