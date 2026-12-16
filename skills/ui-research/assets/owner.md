# Show the owner

The references page is {page}. It is read-only; the owner's marks are recorded in {references_file}.

Look at it first: screenshot it with headless Chrome (`<chrome> --headless=new --window-size=1440,1800 --screenshot=<png> file://{page}`)
and read the image: every screenshot shows, every link works.

The owner sees the references on the task's grill page (its research panel, served by the one Mac page server at localhost:8765), never as a file:// tab (legacy-ok: names the old way). Ask him there to mark each reference good, bad or neutral, naming each by product and job as the page shows it; his Send reaches you as a message. The owner
answers in plain words ("1 good, Aampe bad, the rest fine"); read the answer, and ask again for any reference left unmarked.
Write each mark into its entry in {references_file} as `"verdict": "good|bad|neutral"`, with `"note"` when the owner gave a reason.
Never read marks from browser storage. From then on build only from the references marked good, avoid what the bad ones do, and ignore
the neutral ones.

Keep the research with the project: when the folder is not already under the project's `docs/research/ui/<topic>/`, copy {references_file}
with its shots/, research.md, crawl.json, walkthrough.json and the page there. Cite the reference urls in the change's description.
{research_line}

Return JSON with `shown`: true once the page is open and every reference has the owner's mark.
