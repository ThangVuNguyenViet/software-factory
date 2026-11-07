---
name: "domain-explainer"
description: "Explain a domain or use case to the owner as one page: actors, current workflow, before vs after, worked examples, UI preview per actor."
---

# Domain explainer

This skill is a procedure in the software-factory repository: you write the page's content as JSON, and scripts check it and draw the page. Do not write the page's HTML yourself.

1. Get a software-factory checkout. In a cloud thread, clone `https://github.com/ThangVuNguyenViet/software-factory`.
2. If `aip` is missing, install it with `uv tool install agent-instruction-protocol`.
3. From the checkout, write `start.json` with `case` (a short name such as `sc-4`) and `brief` (what to explain, with links to the primary source), then run `bin/skill-run skills/domain-explainer --input start.json`. Do what each pause asks, and continue with the `skill-run --resume` command it prints.

If `aip` cannot be installed, follow the same steps by hand. Write `explainers/<case>/explainer.json` as `skills/domain-explainer/assets/write.md` says. Check it with `node explainer/check-explainer.mjs <file>` until it prints `ok`. Draw it with `node explainer/render-explainer.mjs <file> --out <its folder>`, then publish as `skills/domain-explainer/assets/publish.md` says.
