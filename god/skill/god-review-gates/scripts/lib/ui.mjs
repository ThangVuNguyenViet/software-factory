// Whether a change is visible to a user (derived from the diff's paths), and the reviewer's required visual verdict.

// Extensions whose change shows on screen.
const VISIBLE_EXT = /\.(tsx|jsx|vue|svelte|astro|html?|css|scss|sass|less|styl|mdx|dart|swift|kt|xib|storyboard|arb|svg|png|jpe?g|gif|webp|ico|ttf|otf|woff2?)$/i;
// Folders whose files render UI whatever their extension.
const VISIBLE_DIR = /(^|\/)(components?|pages|screens|widgets|views|layouts|templates|styles|theme|ui|public|assets|res\/(layout|drawable|values)[^/]*|app\/\(.*\)|l10n|i18n|locales)\//i;
// Tests, goldens, docs and tooling are never the visible change itself.
const NOT_VISIBLE = /(^|\/)(tests?|__tests__|spec|e2e|fixtures?|docs?|\.github|scripts)\/|\.(test|spec|stories)\.[cm]?[jt]sx?$|_test\.dart$|(^|\/)goldens?\//i;

// Native app code (Dart, Swift, Kotlin) in a data, domain or service layer does not render.
const NATIVE_CODE = /\.(dart|swift|kt)$/i;
const NON_UI_LAYER = /(^|\/)(data|domain|services?|repositor(y|ies)|models?|api|engine|backend|server)\//i;

export function visiblePaths(paths) {
  return paths.filter((p) => p && !NOT_VISIBLE.test(p) && !(NATIVE_CODE.test(p) && NON_UI_LAYER.test(p) && !VISIBLE_DIR.test(p))
    && (VISIBLE_EXT.test(p) || VISIBLE_DIR.test(p)));
}

export function deriveUi(paths) {
  const hits = visiblePaths(paths);
  return { ui: hits.length > 0, hits };
}

export const VISUAL_CRITERIA = ['hierarchy', 'spacing', 'clipping', 'consistency', 'accessibility'];
export const REQUIRED_WIDTHS = 3;

// The reviewer must confirm or overturn the spec's UI classification. Returns { problems, ui } where ui is the final call.
// uiCheck: { derived: "yes"|"no", reviewer: "yes"|"no", why }
export function uiCheckProblems(manifest, specUi) {
  const p = [];
  const c = manifest.uiCheck;
  if (!c || typeof c !== 'object') return { problems: ['uiCheck missing: the reviewer must confirm whether the change is visible (uiCheck.derived, uiCheck.reviewer, uiCheck.why)'], ui: specUi };
  const want = specUi ? 'yes' : 'no';
  if (c.derived !== want) p.push(`uiCheck.derived is ${c.derived}; the spec classified the change as ui=${want}`);
  if (!['yes', 'no'].includes(c.reviewer)) p.push('uiCheck.reviewer must be yes or no');
  if (!c.why || !String(c.why).trim()) p.push('uiCheck.why missing: say what in the diff makes it visible or not');
  const ui = c.reviewer === 'yes';
  const hasBlock = manifest.ui === true || (manifest.ui && typeof manifest.ui === 'object');
  if (ui && !hasBlock) p.push('uiCheck.reviewer is yes but the manifest has no ui block (scenarios, flow graph, visual verdict)');
  if (!ui && hasBlock) p.push('uiCheck.reviewer is no but the manifest carries a ui block; pick one');
  return { problems: p, ui };
}

// visual: { widths: [{ name, width }] x3, hierarchy: { result: pass|fail, note }, spacing, clipping, consistency, accessibility }
// A fail is Must-Fix: the manifest must be must-fix and list a Must-Fix item with `visual: <criterion>` for it.
export function visualProblems(manifest) {
  const p = [];
  const ui = typeof manifest.ui === 'object' ? manifest.ui : {};
  const v = ui.visual;
  if (!v || typeof v !== 'object') return ['ui.visual missing: a UI review needs the visual verdict (hierarchy, spacing, clipping, consistency, accessibility at three named widths)'];
  const widths = Array.isArray(v.widths) ? v.widths : [];
  if (widths.length !== REQUIRED_WIDTHS) p.push(`ui.visual.widths must name exactly ${REQUIRED_WIDTHS} widths (got ${widths.length})`);
  const names = new Set(); const px = new Set();
  for (const w of widths) {
    if (!w?.name || !String(w.name).trim()) p.push('ui.visual.widths: a width has no name');
    if (!(Number.isInteger(w?.width) && w.width > 0)) p.push(`ui.visual.widths: ${w?.name ?? '?'} has no pixel width`);
    if (names.has(w?.name)) p.push(`ui.visual.widths: ${w.name} named twice`);
    if (px.has(w?.width)) p.push(`ui.visual.widths: ${w.width}px listed twice`);
    names.add(w?.name); px.add(w?.width);
  }
  const shotWidths = new Set((ui.scenarios || []).map((s) => s.viewport?.width));
  for (const w of widths) if (Number.isInteger(w?.width) && !shotWidths.has(w.width)) p.push(`ui.visual.widths: no scenario was captured at ${w.name} (${w.width}px)`);
  const failed = [];
  for (const c of VISUAL_CRITERIA) {
    const r = v[c];
    if (!r || typeof r !== 'object') { p.push(`ui.visual.${c} missing`); continue; }
    if (!['pass', 'fail'].includes(r.result)) p.push(`ui.visual.${c}.result must be pass or fail`);
    if (!r.note || !String(r.note).trim()) p.push(`ui.visual.${c}.note missing: say what was checked`);
    if (r.result === 'fail') failed.push(c);
  }
  if (failed.length) {
    if (manifest.verdict === 'approve') p.push(`visual ${failed.join(', ')} failed: a visual fail is Must-Fix, so the verdict cannot be approve`);
    const covered = new Set((manifest.mustFix || []).map((m) => m.visual).filter(Boolean));
    for (const c of failed) if (!covered.has(c)) p.push(`visual ${c} failed but no Must-Fix item has "visual": "${c}"`);
  }
  return p;
}

export const visualSummary = (visual) => (visual
  ? `${VISUAL_CRITERIA.map((c) => `${c} ${visual[c]?.result ?? '?'}`).join(', ')} at ${(visual.widths || []).map((w) => `${w.name} ${w.width}px`).join(', ')}`
  : null);
