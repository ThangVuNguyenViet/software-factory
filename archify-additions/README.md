# archify-additions

Local additions to the third-party Archify skill (`~/.agents/skills/archify`, tt-a1i/archify). `npx skills update` replaces that folder, so nothing in it is edited; these files live here and call Archify from outside.

| File | What it adds | Used by |
| --- | --- | --- |
| `charts.mjs` | `funnel` and `heatmap` charts as static SVG in the page's own colours | the explainer's measure block (funnel), the prototype's chart set (heatmap, action × day) |
| `driver-tree.mjs` | a driver-tree recipe on Archify's `tree` type: a metric split into the numbers that move it, each node showing its value and formula | the explainer's measure block |

```
node archify-additions/charts.mjs funnel  in.json out.html
node archify-additions/charts.mjs heatmap in.json out.html
node archify-additions/driver-tree.mjs in.json candidate.json && node ~/.agents/skills/archify/bin/archify.mjs finalize tree candidate.json out.html --quality showcase --json
```

Tests: `node --test archify-additions/*.test.mjs`. The proposal to move them upstream: [UPSTREAM-PROPOSAL.md](UPSTREAM-PROPOSAL.md).
