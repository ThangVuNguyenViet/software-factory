// Draws every <pre class="mermaid"> (or <div class="mermaid">) on a review page in the page's own theme, and draws it again when the theme changes.
// The single place a review page's Mermaid gets its colours; bin/check-review-colours exempts this file and review-page.css only.
// Mermaid cannot read CSS variables or oklch(), so each variable is resolved to an opaque hex through a canvas, over the page background.
(() => {
  const MERMAID = 'https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.esm.min.mjs';
  const TOKENS = ['--rp-bg', '--rp-fg', '--rp-muted', '--rp-muted-fg', '--rp-card', '--rp-rule', '--rp-rule-strong', '--rp-good', '--rp-bad', '--rp-warn', '--rp-link', '--rp-chart-1', '--rp-chart-2', '--rp-chart-3', '--rp-chart-4', '--rp-chart-5', '--rp-chart-6', '--rp-good-wash', '--rp-bad-wash', '--rp-warn-wash', '--rp-sans'];
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const paint = canvas.getContext('2d', { willReadFrequently: true });
  const probe = document.createElement('span');

  // One CSS colour as #rrggbb, composited over the background so a translucent border becomes the colour a reader sees.
  const hex = (colour, over) => {
    probe.style.color = '';
    probe.style.color = colour;
    const resolved = getComputedStyle(probe).color;
    paint.clearRect(0, 0, 1, 1);
    if (over) { paint.fillStyle = over; paint.fillRect(0, 0, 1, 1); }
    paint.fillStyle = resolved;
    paint.fillRect(0, 0, 1, 1);
    const [r, g, b] = paint.getImageData(0, 0, 1, 1).data;
    return `#${[r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('')}`;
  };

  const palette = () => {
    document.body.appendChild(probe);
    const css = getComputedStyle(document.documentElement);
    const raw = Object.fromEntries(TOKENS.map((name) => [name, css.getPropertyValue(name).trim()]));
    const bg = hex(raw['--rp-bg']);
    const colours = Object.fromEntries(TOKENS.filter((name) => name !== '--rp-sans').map((name) => [name, hex(raw[name], bg)]));
    probe.remove();
    return { ...colours, font: raw['--rp-sans'] };
  };

  const luminance = (value) => {
    const [r, g, b] = [1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16) / 255);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  // Mermaid's base theme is the only one that takes every colour from themeVariables.
  const config = (p) => ({
    startOnLoad: false,
    theme: 'base',
    securityLevel: 'strict',
    flowchart: { htmlLabels: true, padding: 12, wrappingWidth: 220 },
    state: { padding: 12 },
    themeVariables: {
      darkMode: luminance(p['--rp-bg']) < 0.5,
      fontFamily: p.font || 'system-ui, sans-serif',
      fontSize: '14px',
      background: p['--rp-card'],
      primaryColor: p['--rp-muted'],
      primaryTextColor: p['--rp-fg'],
      primaryBorderColor: p['--rp-muted-fg'],
      secondaryColor: p['--rp-card'],
      secondaryTextColor: p['--rp-fg'],
      secondaryBorderColor: p['--rp-muted-fg'],
      tertiaryColor: p['--rp-bg'],
      tertiaryTextColor: p['--rp-fg'],
      tertiaryBorderColor: p['--rp-rule-strong'],
      mainBkg: p['--rp-muted'],
      nodeBorder: p['--rp-muted-fg'],
      nodeTextColor: p['--rp-fg'],
      textColor: p['--rp-fg'],
      titleColor: p['--rp-fg'],
      lineColor: p['--rp-muted-fg'],
      defaultLinkColor: p['--rp-muted-fg'],
      edgeLabelBackground: p['--rp-card'],
      labelBackground: p['--rp-card'],
      labelTextColor: p['--rp-fg'],
      clusterBkg: p['--rp-bg'],
      clusterBorder: p['--rp-rule-strong'],
      noteBkgColor: p['--rp-muted'],
      noteTextColor: p['--rp-fg'],
      noteBorderColor: p['--rp-muted-fg'],
      // State diagrams
      stateBkg: p['--rp-muted'],
      stateLabelColor: p['--rp-fg'],
      compositeBackground: p['--rp-bg'],
      compositeTitleBackground: p['--rp-muted'],
      altBackground: p['--rp-bg'],
      transitionColor: p['--rp-muted-fg'],
      transitionLabelColor: p['--rp-fg'],
      specialStateColor: p['--rp-fg'],
      innerEndBackground: p['--rp-fg'],
      // Sequence diagrams
      actorBkg: p['--rp-muted'],
      actorBorder: p['--rp-muted-fg'],
      actorTextColor: p['--rp-fg'],
      actorLineColor: p['--rp-muted-fg'],
      signalColor: p['--rp-fg'],
      signalTextColor: p['--rp-fg'],
      activationBkgColor: p['--rp-card'],
      activationBorderColor: p['--rp-muted-fg'],
      sequenceNumberColor: p['--rp-bg'],
      ...Object.fromEntries([1, 2, 3, 4, 5, 6].map((n) => [`cScale${n - 1}`, p[`--rp-chart-${n}`]])),
      ...Object.fromEntries([1, 2, 3, 4, 5, 6].map((n) => [`pie${n}`, p[`--rp-chart-${n}`]])),
    },
  });

  // The classes a diagram may name, drawn in the theme: good/bad/warn/context for hand-written diagrams (review-page.mjs restyle
  // turns `style X fill:#...` into them) and added/removed/changed/context for design/graph.mjs, whose own classDefs are replaced,
  // and model/code/people/third/unbuilt for the explainer's diagrams.
  const CLASSES = ['good', 'bad', 'warn', 'context', 'added', 'removed', 'changed', 'model', 'code', 'people', 'third', 'unbuilt']
  const classDefs = (p) => {
    const fg = `color:${p['--rp-fg']}`
    const defs = {
      good: `fill:${p['--rp-good-wash']},stroke:${p['--rp-good']},${fg}`,
      bad: `fill:${p['--rp-bad-wash']},stroke:${p['--rp-bad']},${fg}`,
      warn: `fill:${p['--rp-warn-wash']},stroke:${p['--rp-warn']},${fg}`,
      context: `fill:${p['--rp-card']},stroke:${p['--rp-muted-fg']},stroke-dasharray:4 3,${fg}`,
    }
    defs.added = defs.good
    // The explainer's system and data-flow diagrams: model green, our plain code teal, people and client gray, third party amber,
    // not built or not wired dashed.
    defs.model = defs.good
    defs.code = `fill:${p['--rp-card']},stroke:${p['--rp-chart-2']},stroke-width:2.5px,${fg}`
    defs.people = `fill:${p['--rp-muted']},stroke:${p['--rp-muted-fg']},${fg}`
    defs.third = defs.warn
    defs.unbuilt = defs.context
    defs.removed = `${defs.bad},stroke-dasharray:4 3`
    defs.changed = `${defs.warn},stroke-width:3px`
    return defs
  }
  const hue = (hex) => {
    const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
    const max = Math.max(r, g, b)
    const spread = max - Math.min(r, g, b)
    if (spread < 0.06) return null
    const h = (max === r ? ((g - b) / spread + 6) % 6 : max === g ? (b - r) / spread + 2 : (r - g) / spread + 4) * 60
    return h < 25 || h >= 330 ? 'bad' : h < 70 ? 'warn' : h < 170 ? 'good' : null
  }
  const themed = (source, p) => {
    // In a state diagram `;` ends a statement, so a `;` inside a transition label splits the label into stray states.
    if (/^\s*stateDiagram/m.test(source)) source = source.replace(/^(\s*\S+\s*-->\s*\S+\s*:)(.*)$/gm, (_, head, label) => head + label.replaceAll(';', '#59;'))
    const kind = (source.match(/^\s*(flowchart|graph|stateDiagram(?:-v2)?)\b/m) ?? [])[1]
    if (!kind) return source
    const defs = classDefs(p)
    const tones = { good: p['--rp-good'], bad: p['--rp-bad'], warn: p['--rp-warn'] }
    const lines = source.split('\n').filter((line) => !new RegExp(`^\\s*classDef\\s+(${CLASSES.join('|')})\\b`).test(line))
      .map((line) => (/^\s*linkStyle\b/.test(line) ? line.replace(/(stroke|color)\s*:\s*(#[0-9a-fA-F]{6})/g, (all, prop, hex) => (hue(hex) ? `${prop}:${tones[hue(hex)]}` : `${prop}:${p['--rp-muted-fg']}`)) : line))
    const used = CLASSES.filter((name) => new RegExp(`(:::${name}\\b|^\\s*class\\s+\\S+\\s+${name}\\s*$)`, 'm').test(source))
    return [...lines, ...used.map((name) => `  classDef ${name} ${defs[name]}`)].join('\n')
  }

  // A tap on a picture opens it at full size over the page; a tap or Escape closes it.
  let lightbox = null;
  const enlarge = (img) => {
    if (!lightbox) {
      lightbox = document.createElement('dialog');
      lightbox.className = 'rp-lightbox';
      lightbox.appendChild(document.createElement('img'));
      lightbox.addEventListener('click', () => lightbox.close());
      document.body.appendChild(lightbox);
    }
    const big = lightbox.querySelector('img');
    big.src = img.currentSrc || img.src;
    big.alt = img.alt;
    lightbox.showModal();
  };
  for (const img of document.querySelectorAll('main img')) {
    img.classList.add('rp-enlarge');
    img.addEventListener('click', () => enlarge(img));
  }

  // Each diagram sits in a box of its own: the wheel zooms about the pointer, a drag pans, a double-click fits it again.
  // The box is sized from the SVG's viewBox and the transform goes on a wrapper, so the SVG keeps its own size; svg-pan-zoom's
  // fit shrank diagrams to a speck and blew a state diagram up until only its start dot showed.
  const MAX_SCALE = 8;
  const MIN_SCALE = 0.1;
  const zoomable = (host) => {
    const svg = host.querySelector('svg');
    if (!svg) return;
    const box = svg.viewBox?.baseVal;
    let w = box?.width;
    let h = box?.height;
    if (!w || !h) ({ width: w, height: h } = svg.getBBox());
    if (!w || !h) return;
    svg.removeAttribute('style');
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(h));
    const stage = document.createElement('div');
    stage.className = 'rp-stage';
    host.replaceChildren(stage);
    stage.appendChild(svg);
    host.classList.add('rp-zoom');
    host.title = 'Scroll to zoom, drag to pan, double-click to fit';
    // At most its own size, never wider than the page: the box is as tall as the diagram drawn at that scale.
    const natural = Math.min(1, (host.clientWidth - 16) / w);
    const tallest = Math.max(240, Math.min(window.innerHeight * 0.75, 640));
    host.style.height = `${Math.round(Math.max(120, Math.min(tallest, h * natural + 16)))}px`;
    const view = { s: 1, x: 0, y: 0 };
    const apply = () => { stage.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.s})`; };
    const fit = () => {
      const bw = host.clientWidth;
      const bh = host.clientHeight;
      view.s = Math.min(1, (bw - 16) / w, (bh - 16) / h);
      view.x = (bw - w * view.s) / 2;
      view.y = (bh - h * view.s) / 2;
      apply();
    };
    host.rpView = { view, apply, fit, size: { w, h } };
    fit();
    if (host.rpZoomBound) return;
    host.rpZoomBound = true;
    host.addEventListener('wheel', (event) => {
      const z = host.rpView;
      if (!z) return;
      event.preventDefault();
      const rect = host.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      const step = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1;
      const next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, z.view.s * Math.exp(-event.deltaY * step * 0.0015)));
      z.view.x = mx - ((mx - z.view.x) * next) / z.view.s;
      z.view.y = my - ((my - z.view.y) * next) / z.view.s;
      z.view.s = next;
      z.apply();
    }, { passive: false });
    let drag = null;
    host.addEventListener('pointerdown', (event) => {
      if (event.button !== 0 || !host.rpView) return;
      drag = { px: event.clientX, py: event.clientY, x: host.rpView.view.x, y: host.rpView.view.y };
      host.setPointerCapture?.(event.pointerId);
      host.classList.add('rp-dragging');
    });
    host.addEventListener('pointermove', (event) => {
      if (!drag) return;
      host.rpView.view.x = drag.x + event.clientX - drag.px;
      host.rpView.view.y = drag.y + event.clientY - drag.py;
      host.rpView.apply();
    });
    const stop = () => { drag = null; host.classList.remove('rp-dragging'); };
    host.addEventListener('pointerup', stop);
    host.addEventListener('pointercancel', stop);
    host.addEventListener('dblclick', () => host.rpView?.fit());
  };

  // Each source moves out of its <pre> into a plain <div>: inside a <pre>, white-space and the monospace font leak into
  // Mermaid's label boxes, which it measured in another font, and the labels come out clipped.
  const diagrams = [...document.querySelectorAll('pre.mermaid, div.mermaid')].map((pre) => {
    const host = document.createElement('div');
    host.className = 'rp-diagram';
    // A <br> in a label is parsed as an element inside <pre>; put it back as text so Mermaid still breaks the line there.
    for (const br of pre.querySelectorAll('br')) br.replaceWith('<br>');
    const source = pre.textContent;
    host.dataset.source = source;
    const fallback = document.createElement('pre');
    fallback.className = 'rp-diagram-source';
    fallback.textContent = source;
    host.appendChild(fallback);
    pre.replaceWith(host);
    return host;
  });
  if (!diagrams.length) {
    document.documentElement.dataset.rpDrawn = '0';
    return;
  }

  let mermaid = null;
  let drawn = '';
  let drawing = Promise.resolve();
  const draw = () => {
    drawing = drawing.then(async () => {
      const p = palette();
      const key = JSON.stringify(p);
      if (key === drawn) return;
      drawn = key;
      mermaid.initialize(config(p));
      for (const [at, host] of diagrams.entries()) {
        try {
          const { svg } = await mermaid.render(`rp-diagram-${at}-${Date.now()}`, themed(host.dataset.source, p));
          host.innerHTML = svg;
          host.classList.remove('rp-failed');
          zoomable(host);
        } catch (error) {
          host.innerHTML = '';
          host.classList.remove('rp-zoom');
          host.style.height = '';
          host.rpView = null;
          const source = document.createElement('pre');
          source.className = 'rp-diagram-source';
          source.textContent = host.dataset.source;
          host.appendChild(source);
          host.classList.add('rp-failed');
          console.warn(`review page: diagram ${at + 1} did not draw: ${error.message ?? error}`);
        }
      }
    });
    return drawing;
  };

  const start = async () => {
    try {
      // A page built without Archify carries Mermaid inline (window.mermaid), so it draws offline and inside sandboxed viewers.
      ({ default: mermaid } = window.mermaid ? { default: window.mermaid } : await import(MERMAID));
    } catch {
      // Offline: each diagram stays as its source, in the page's own colours.
      return;
    }
    if (document.fonts?.ready) await document.fonts.ready;
    await draw();
    document.documentElement.dataset.rpDrawn = String(diagrams.length);
    // The reader switches light or dark: the system setting outside AO, AO's own theme inside it (AO swaps the variables live).
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', draw);
    const watch = new MutationObserver(draw);
    watch.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] });
    watch.observe(document.head, { childList: true, subtree: true, characterData: true });
  };
  start();
})();
