# Proposal for tt-a1i/archify: funnel and heatmap charts, and a driver-tree recipe

Status: written 2026-11-29, not sent. Send as a GitHub issue, then a PR if the shape is welcome.

## Why

Explainer pages answer "where do we lose people?" and "what works when?" These come up in every conversion or experimentation explainer. Today `explainer/charts.mjs` draws `pie`, `xychart-beta`, `quadrantChart`, `sankey-beta`, `radar-beta` and `venn-beta`. Two common shapes have no fence, and the `tree` type has no recipe for decomposing a metric.

## Proposal

1. **`funnel`** chart fence. Input: ordered stages with values. Bars narrow stage by stage and show each stage's share of the first and what was lost since the previous one. A stage larger than the one before is a validation error. Mermaid has no funnel; `@chart type=funnel data=stages.csv x=stage y=users` would match the existing `@chart` form.
2. **`heatmap`** chart fence. Input: rows, columns and one value per cell (`@chart type=heatmap data=cells.csv x=day y=bought row=action`). Cell opacity follows the value, the value is printed in the cell, a blank cell is an error (as for `bar`/`line`: missing data is not zero).
3. **Driver-tree recipe** in `recipes/` on the `tree` type: each node's `sublabel` carries `<value> · <formula>`; a validator checks that a parent whose formula is `a × b` has exactly the children `a` and `b`. A decomposition with a missing driver fails before drawing.

## Reference implementation

`archify-additions/` in software-factory (Apache-2.0 compatible, MIT-style offer to relicense): `charts.mjs` (`funnelSvg`, `heatmapSvg`; static SVG using the page's CSS variables with light fallbacks, so it follows the theme), `driver-tree.mjs`, and tests in `charts.test.mjs`. The pele renderer would be the natural home for the two charts; the SVG here would be replaced by pele diagrams.

## Out of scope

Interactivity (hover, click) on the two charts; dashboards (Archify is "not for dashboards").
