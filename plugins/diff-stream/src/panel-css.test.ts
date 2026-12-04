// The diff colours cannot be looked at here, so the stylesheets are read: no rule of the vendored diff2html
// may leave a changed row or word on its pale light colours, and Orca's theme sets every colour it uses.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = (f: string) => readFileSync(new URL(`../panel/${f}`, import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
const lib = read('vendor/diff2html.min.css')
const own = read('style.css')

type Rule = { selector: string; decls: [string, string][] }
function rules(css: string): Rule[] {
  const out: Rule[] = []
  for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const decls = m[2].split(';').map((d) => d.trim()).filter(Boolean).map((d): [string, string] => {
      const i = d.indexOf(':')
      return [d.slice(0, i).trim(), d.slice(i + 1).trim()]
    })
    out.push({ selector: m[1].trim().replace(/^@media[^{]*$/, '').trim(), decls })
  }
  return out
}
const libRules = rules(lib)
const ownRules = rules(own)

/** Our variables from the :root rule, then the light-theme overrides from html.light. */
function vars(light: boolean): Map<string, string> {
  const map = new Map<string, string>()
  for (const r of ownRules) {
    if (r.selector === ':root' || (light && r.selector === 'html.light')) for (const [k, v] of r.decls) if (k.startsWith('--')) map.set(k, v)
  }
  return map
}
function resolve(value: string, map: Map<string, string>, depth = 0): string {
  if (depth > 10) throw new Error('variable loop in ' + value)
  return value.replace(/var\((--[\w-]+)(?:,\s*([^)]*))?\)/g, (_, name: string, fallback?: string) => {
    const v = map.get(name)
    return v !== undefined ? resolve(v, map, depth + 1) : (fallback ?? `UNSET(${name})`)
  })
}

// What diff2html draws in this panel: rows, words, gutters, hunk lines, empty placeholders. Its file header
// is hidden and no file list is drawn, so those rules are out of scope.
const DRAWN = /d2h-(ins|del|change|cntx|info|emptyplaceholder|code|diff|file-diff|files-diff|wrapper|file-wrapper)|\b(ins|del)\b|line-num/
const COLOURED = /^(background|background-color|color|border|border-color|border-left|border-right|border-top|border-bottom)$/
const LITERAL = /#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(|\b(white|black)\b/i

test('every colour the library paints a drawn row or word with comes from a variable', () => {
  const bad: string[] = []
  for (const r of libRules) {
    if (!DRAWN.test(r.selector) || /d2h-file-(header|list|stats|name|collapse)|d2h-(tag|icon|lines-)/.test(r.selector)) continue
    const last = new Map<string, string>() // the declaration that wins in a rule is the last one
    for (const [k, v] of r.decls) if (COLOURED.test(k)) last.set(k, v)
    for (const [k, v] of last) if (LITERAL.test(v.replace(/var\([^)]*\)/g, ''))) bad.push(`${r.selector} { ${k}: ${v} }`)
  }
  assert.deepEqual(bad, [])
})

test('Orca sets every diff2html variable, in its light and its dark set', () => {
  const root = libRules.find((r) => r.selector.includes(':root'))!
  const wanted = root.decls.map(([k]) => k)
  assert.ok(wanted.length > 40)
  const ours = vars(false)
  assert.deepEqual(wanted.filter((k) => !ours.has(k)), [])
  // and none is left on a variable of the library's own that we do not set
  const used = new Set([...lib.matchAll(/var\((--d2h-[\w-]+)\)/g)].map((m) => m[1]))
  assert.deepEqual([...used].filter((k) => !ours.has(k)), [])
  for (const k of wanted) assert.ok(!/UNSET/.test(resolve(`var(${k})`, ours)), k)
  for (const k of wanted) assert.ok(!LITERAL.test(ours.get(k)!.replace(/rgba?\(var\([^)]*\)(,\s*var\([^)]*\))?\)/g, '').replace(/var\([^)]*\)/g, '')) || /^rgba?\(/.test(ours.get(k)!), k)
})

function rgba(value: string): [number, number, number, number] {
  const m = /^rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\s*\)$/.exec(value.trim())
  assert.ok(m, `not an rgb colour: ${value}`)
  return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])]
}

for (const light of [false, true]) {
  test(`changed rows and words are red or green tints, never yellow or pale (${light ? 'light' : 'dark'} Orca theme)`, () => {
    const map = vars(light)
    const colour = (k: string) => rgba(resolve(`var(--d2h-${k})`, map))
    const green = ['ins-bg-color', 'ins-border-color', 'ins-highlight-bg-color', 'change-ins-color', 'dark-ins-bg-color', 'dark-ins-highlight-bg-color', 'dark-change-ins-color']
    const red = ['del-bg-color', 'del-border-color', 'del-highlight-bg-color', 'change-del-color', 'dark-del-bg-color', 'dark-del-highlight-bg-color', 'dark-change-del-color']
    for (const k of green) {
      const [r, g, b, a] = colour(k)
      assert.ok(g > r + 40 && g > b + 40, `${k} is green`)
      assert.ok(a <= 0.55, `${k} is translucent, so the theme's own background shows through`)
    }
    for (const k of red) {
      const [r, g, b, a] = colour(k)
      assert.ok(r > g + 100 && r > b + 100, `${k} is red`)
      assert.ok(a <= 0.55, `${k} is translucent`)
    }
    // words are a stronger shade than their row
    assert.ok(colour('ins-highlight-bg-color')[3] > colour('ins-bg-color')[3])
    assert.ok(colour('del-highlight-bg-color')[3] > colour('del-bg-color')[3])
    // a paired change row has the same tint as an inserted or deleted one
    assert.deepEqual(colour('change-ins-color'), colour('ins-bg-color'))
    assert.deepEqual(colour('change-del-color'), colour('del-bg-color'))
  })
}

test('text on every changed row and word is the theme colour', () => {
  const colourOf = (sel: string) => {
    const hits = ownRules.filter((r) => r.selector.split(',').map((x) => x.trim()).includes(sel))
    return hits.flatMap((r) => r.decls).filter(([k]) => k === 'color').map(([, v]) => v).pop()
  }
  for (const sel of ['.d2h-ins', '.d2h-del', '.d2h-code-line ins', '.d2h-code-line del', '.d2h-code-line-ctn', '.d2h-cntx']) {
    assert.match(colourOf(sel) ?? '', /^var\(--orca-(card-)?foreground\b/, sel)
  }
  // and no rule of ours puts a fixed colour on a row or word
  for (const r of ownRules) {
    if (!/d2h-(ins|del|change)|\bins\b|\bdel\b/.test(r.selector) || /hljs|^\s*\.meta/.test(r.selector)) continue
    for (const [k, v] of r.decls) if (COLOURED.test(k)) assert.ok(!LITERAL.test(v.replace(/var\([^)]*\)/g, '')), `${r.selector} { ${k}: ${v} }`)
  }
})
