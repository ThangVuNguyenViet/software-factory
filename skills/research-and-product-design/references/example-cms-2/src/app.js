const D = __DATA__;
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const fmt = (n) => Number(n).toLocaleString('en');
const kv = (v) => `${(v / 1000).toFixed(1)}k`;

const ACT = { survey: 'Survey', tip: 'Tip', sample: 'Sample', coupon: 'Coupon', none: 'No more messages' };
const ACOL = { survey: '#5a74a6', tip: '#0f7a62', sample: '#c07a12', coupon: '#7a4fc0', none: '#cfd6d1' };
const TP = { sms: 'SMS', email: 'Email', 'sales-rep': 'Sales rep' };
const COST = { sms: 700, email: 50, 'sales-rep': 15000 };
const I = {
  check: '<path d="M4 12l5 5L20 6"/>',
  alert: '<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4M12 17.5v.5"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>',
  msg: '<path d="M4 5h16v11H9l-5 4z"/>',
  back: '<path d="M15 6l-6 6 6 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
  cart: '<path d="M3 4h2l2.5 11h11L21 7H6.5"/><circle cx="9" cy="19.5" r="1.3"/><circle cx="17" cy="19.5" r="1.3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  reply: '<path d="M10 8L4 13l6 5M4 13h11a5 5 0 015 5"/>',
};
const icon = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;
const spark = (vals, color, w = 88, h = 26) => {
  const lo = Math.min(...vals), hi = Math.max(...vals), sx = w / (vals.length - 1);
  const pts = vals.map((v, i) => `${(i * sx).toFixed(1)},${(h - 3 - ((v - lo) / (hi - lo || 1)) * (h - 6)).toFixed(1)}`).join(' ');
  return `<svg class="spk" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
};

/* ---------- Campaigns ---------- */
const TIP = {
  'NESCAFÉ Café Việt': { sms: 'Nestlé: Gợi ý cho {name}: {product} pha với đá và một chút sữa đặc cho buổi sáng.', email: 'Chào {name},\nCà phê sữa đá 2 phút: một gói {product}, 50 ml nước nóng, thêm đá.' },
  'MAGGI dầu hào': { sms: 'Nestlé: Gợi ý cho {name}: rau cải xào {product} trong 3 phút.', 'sales-rep': 'Gợi ý cho {name} món rau xào với {product}.' },
};
function bankFor(product, actions, tps, live) {
  const b = [];
  for (const a of actions) for (const tp of tps) b.push({ id: `${a}.${tp}.v1`, a, tp, n: 1, text: (a === 'tip' && TIP[product]?.[tp]) || D.tpl[a][tp], state: live ? 'live' : 'draft', rate: null });
  return b;
}
function freshCampaigns() {
  const milo = { id: 'milo', name: 'MILO 3 trong 1 · school trial', product: 'MILO 3 trong 1', tint: '#0f7a62', status: 'running', since: '4 Oct', trialists: 33867, actions: ['survey', 'tip', 'sample', 'coupon'], tps: ['sms', 'email', 'sales-rep'], days: [2, 5, 9], paused: false, alert: 'open' };
  milo.bank = bankFor(milo.product, milo.actions, milo.tps, true);
  const rates = { 'survey.sms': 15.1, 'survey.email': 14.9, 'survey.sales-rep': 18.2, 'tip.sms': 24.8, 'tip.email': 21.7, 'tip.sales-rep': 26.0, 'sample.sms': 23.9, 'sample.email': 22.4, 'sample.sales-rep': 29.3, 'coupon.sms': 25.6, 'coupon.email': 23.1, 'coupon.sales-rep': 27.4 };
  milo.bank.forEach((m) => (m.rate = rates[`${m.a}.${m.tp}`]));
  milo.bank.push({ id: 'coupon.sms.v2', a: 'coupon', tp: 'sms', n: 2, state: 'waiting', rate: null, why: 'Shorter, with a stop line', text: 'Nestlé: {name} ơi, mã giảm 10% cho lần mua {product} tiếp theo, dùng trong 14 ngày. Nhắn TU CHOI để ngừng nhận tin.' });
  milo.bank.push({ id: 'tip.email.v2', a: 'tip', tp: 'email', n: 2, state: 'waiting', rate: null, why: 'Same tip, one recipe per email', text: 'Chào {name},\nMột ly {product} ấm với sữa tươi và yến mạch: bữa sáng 5 phút cho bé trước giờ đến trường.' });
  const nes = { id: 'nescafe', name: 'NESCAFÉ Café Việt · supermarket sampling', product: 'NESCAFÉ Café Việt', tint: '#7a4b2a', status: 'draft', since: null, trialists: 12480, actions: ['tip', 'coupon'], tps: ['sms', 'email'], days: [2, 5, 9], paused: false, alert: 'none' };
  nes.bank = [];
  const maggi = { id: 'maggi', name: 'MAGGI dầu hào · market booths', product: 'MAGGI dầu hào', tint: '#c0392b', status: 'running', since: '2 Nov', trialists: 9310, actions: ['survey', 'tip', 'coupon'], tps: ['sms', 'sales-rep'], days: [2, 5, 9], paused: false, alert: 'none' };
  maggi.bank = bankFor(maggi.product, maggi.actions, maggi.tps, true);
  return [milo, nes, maggi];
}
const RESULTS = {
  milo: { agent: [22.3, 21.2, 23.4], fixed: [16.4, 14.9, 18.0], none: [14.7, 12.9, 16.5], cpeAgent: [21.3, 16.6, 29.6], cpeFixed: [98.7, 42.0, null], weeks: [15.2, 17.0, 18.9, 20.1, 21.0, 21.9, 22.3], weeksF: [16.0, 16.6, 16.1, 16.3, 16.5, 16.4, 16.4], headline: 'The agent turns 1 in 4.5 trialists into buyers, at a fifth of the fixed path’s cost per extra buyer.' },
  maggi: { agent: [18.6, 16.9, 20.4], fixed: [15.8, 14.0, 17.7], none: [13.9, 11.8, 16.0], cpeAgent: [31.5, 19.8, 70.2], cpeFixed: [54.0, 24.1, null], weeks: [14.1, 16.0, 17.2, 18.6], weeksF: [15.2, 15.9, 15.7, 15.8], headline: 'Four weeks in, the agent is ahead on buyers; its cost range still overlaps the fixed path’s.' },
};

const S = { view: 'campaigns', cid: null, tab: 'overview', camps: freshCampaigns(), open: null, editing: null, panel: null, branch: null, drawer: null, q: '', toast: null, seen: {}, active: null };
const C = () => S.camps.find((c) => c.id === S.cid);
const waiting = (c) => c.bank.filter((m) => m.state === 'waiting' || m.state === 'draft');
const needCount = (c) => (c.alert === 'open' || c.alert === 'stopped' ? 1 : 0) + waiting(c).length;

/* ---------- Journeys (prototype guide, outside the product) ---------- */
const UC = [
  { id: 'start', name: 'Start a campaign', when: 'Once per trial', start: 'A new trial needs a follow-up', end: 'Campaign running; first picks next morning',
    reset() { S.camps = freshCampaigns(); S.view = 'campaigns'; S.cid = null; S.seen = {}; },
    steps: [
      { t: 'Open the new campaign', g: 'camp-nescafe', done: () => S.cid === 'nescafe' || S.camps[1].status === 'running' },
      { t: 'Check product, actions, touchpoints, days', sub: 'Set-up', g: 'draft-msgs', done: () => S.camps[1].bank.length > 0 },
      { t: 'Approve each AI draft once', sub: 'Messages', g: 'approve', done: () => S.camps[1].bank.length > 0 && waiting(S.camps[1]).length === 0 },
      { t: 'Start', g: 'start', done: () => S.camps[1].status === 'running' },
    ], finished: () => S.camps[1].status === 'running' },
  { id: 'daily', name: 'Every morning', when: 'Daily, by itself', start: '08:00: trialists due today', end: 'Sent; outcomes come back within 21 days',
    reset() { S.view = 'campaigns'; S.cid = null; S.seen = {}; },
    steps: [
      { t: 'Agent picks action × day × touchpoint', sub: 'No one needed', done: () => true },
      { t: 'Sending checks: consent, opt-out, hours', sub: 'No one needed', done: () => true },
      { t: 'Optional: see today on Overview', g: 'camp-milo', done: () => !!S.seen.today },
    ], finished: () => !!S.seen.today },
  { id: 'msg', name: 'Approve a message', when: 'A few a week', start: 'The AI drafted a version', end: 'Live from the next morning',
    reset() { S.camps = freshCampaigns(); S.view = 'campaigns'; S.cid = null; },
    steps: [
      { t: 'Open MILO from Campaigns', g: 'camp-milo', done: () => S.cid === 'milo' || waiting(S.camps[0]).length < 2 },
      { t: 'Open it from Needs you', g: 'need-msg', done: () => S.tab === 'messages' || waiting(S.camps[0]).length < 2 },
      { t: 'Approve, edit or reject', g: 'approve', done: () => waiting(S.camps[0]).length < 2 },
    ], finished: () => waiting(S.camps[0]).length < 2 },
  { id: 'alert', name: 'Handle an alert', when: 'When a light turns red', start: 'Opt-outs on SMS rise to 3×', end: 'Light green; sending on',
    reset() { S.camps = freshCampaigns(); S.view = 'campaigns'; S.cid = null; S.panel = null; },
    steps: [
      { t: 'Open MILO from Campaigns', g: 'camp-milo', done: () => S.cid === 'milo' || S.camps[0].alert !== 'open' },
      { t: 'Open the alert', g: 'need-alert', done: () => S.panel === 'alert' || S.camps[0].alert !== 'open' },
      { t: 'Stop using the message it names', g: 'stop-msg', done: () => S.camps[0].alert !== 'open' },
      { t: 'Close the alert', g: 'close-alert', done: () => S.camps[0].alert === 'closed' },
    ], finished: () => S.camps[0].alert === 'closed' },
  { id: 'results', name: 'Check results', when: 'Weekly', start: 'Monday: results refreshed', end: 'Read; optionally a new version asked',
    reset() { S.view = 'campaigns'; S.cid = null; S.seen = {}; },
    steps: [
      { t: 'Agent vs fixed path', sub: 'Overview', g: 'camp-milo', done: () => S.cid === 'milo' },
      { t: 'What works for whom', sub: 'Journey', g: 'tab-journey', done: () => !!S.seen.journey },
    ], finished: () => !!S.seen.journey },
  { id: 'person', name: 'Look up one trialist', when: 'When asked', start: 'A question about one person', end: 'Answered from the timeline',
    reset() { S.view = 'campaigns'; S.cid = null; S.drawer = null; S.branch = null; },
    steps: [
      { t: 'Open MILO, then Journey', g: 'camp-milo', done: () => S.cid === 'milo' },
      { t: 'Click a branch or search', g: 'branch', done: () => !!S.branch || !!S.drawer },
      { t: 'Open their timeline', g: 'tid', done: () => !!S.drawer },
    ], finished: () => !!S.drawer },
];
const nextStep = (uc) => uc.steps.find((s) => !s.done());

/* ---------- Shared ---------- */
const fill = (t, c) => esc(t).replaceAll('{product}', `<span class="tok">${esc(c.product)}</span>`).replaceAll('{name}', '<span class="tok">tên</span>');
const filled = (t, c) => t.replaceAll('{product}', c.product).replaceAll('{name}', 'chị Mai');
const smsParts = (t) => (t.length <= 70 ? 1 : Math.ceil(t.length / 67));
const gA = (id) => `data-g="${id}"`;
const toast = (text, undo) => { S.toast = { text, undo }; clearTimeout(S.tt); S.tt = setTimeout(() => { S.toast = null; draw(); }, 6000); };
const statusPill = (c) => c.status === 'draft' ? '<span class="pill">Set-up</span>' : c.paused ? '<span class="pill warn">Paused</span>' : '<span class="pill ok"><i class="dot"></i>Running</span>';

function preview(m, c) {
  const t = filled(m.text, c);
  if (m.tp === 'sms') { const p = smsParts(t); return `<div class="phone"><div class="ph-h">SMS · ${t.length} chars · <b>${p} ${p === 1 ? 'part' : 'parts'}</b> · ${fmt(COST.sms * p)} VND</div><div class="bubble" data-prose>${esc(t)}</div></div>`; }
  if (m.tp === 'email') return `<div class="mail"><div class="mh">Nestlé Việt Nam · ${fmt(COST.email)} VND</div><div class="mb">${esc(t)}</div></div>`;
  return `<div class="script"><div class="ph-h">Sales rep script · ${fmt(COST['sales-rep'])} VND a visit</div>${esc(t)}</div>`;
}

/* ---------- Screen: Campaigns ---------- */
function campaigns() {
  const row = (c) => {
    const r = RESULTS[c.id];
    const bar = r ? `<div class="mini"><span><i style="width:${(r.agent[0] / 30) * 100}%;background:var(--acc)"></i></span><span><i style="width:${(r.fixed[0] / 30) * 100}%;background:var(--fixed)"></i></span></div><span class="tiny mute">${r.agent[0]}% vs ${r.fixed[0]}% bought</span>` : `<span class="tiny mute">Starts after set-up</span>`;
    const n = needCount(c);
    return `<button class="camp" data-cid="${c.id}" ${gA(`camp-${c.id}`)}><span class="tile" style="background:${c.tint}">${esc(c.product[0])}</span>
      <span class="cn"><b>${esc(c.name)}</b><span class="tiny mute">${fmt(c.trialists)} trialists · ${c.actions.length} actions · ${c.tps.map((t) => TP[t]).join(', ')}${c.since ? ` · since ${c.since}` : ''}</span></span>
      ${statusPill(c)}<span class="cbar">${bar}</span><span class="nb ${n ? 'on' : ''}">${n ? `${n} need${n === 1 ? 's' : ''} you` : 'Nothing to do'}</span></button>`;
  };
  return `<div class="row sb"><div><h1>Campaigns</h1><p class="sub">Every trial follow-up the media teams run</p></div><button class="btn primary" data-act="new">${icon('plus')}New campaign</button></div>
  <div class="legend"><span><i style="background:var(--acc)"></i>Agent</span><span><i style="background:var(--fixed)"></i>Fixed path</span><span class="tiny mute">share of trialists who bought within 21 days</span></div>
  <section class="camps">${S.camps.map(row).join('')}</section>`;
}

/* ---------- Screen: Overview ---------- */
function rangeBar(label, v, color, max, unit) {
  const [pt, lo, hi] = v;
  const x = (n) => `${Math.min(100, (n / max) * 100)}%`;
  return `<div class="rb"><span>${label}</span><div class="rbt"><i class="rng" style="left:${x(lo)};width:calc(${x(hi ?? max)} - ${x(lo)});background:${color}33"></i><i class="bar" style="width:${x(pt)};background:${color}"></i></div><b>${unit(pt)}</b><span class="tiny mute">${unit(lo)}–${hi == null ? 'no gain' : unit(hi)}</span></div>`;
}
function overview(c) {
  S.seen.today = true;
  const r = RESULTS[c.id];
  if (!r) return `<section class="card empty-c"><b>Results start the day after Start</b><button class="btn primary" data-tab="setup">Open set-up</button></section>`;
  const items = [];
  if (c.alert === 'open' || c.alert === 'stopped') items.push(`<div class="need bad" ${gA('need-alert')} data-panel="alert" role="button" tabindex="0"><span class="ic">${icon('alert')}</span><b>Opt-outs on SMS are 3× the usual rate</b><span class="go">Open</span></div>`);
  if (waiting(c).length) items.push(`<div class="need ai" ${gA('need-msg')} data-tab="messages" role="button" tabindex="0"><span class="ic">${icon('msg')}</span><b>${waiting(c).length} message ${waiting(c).length === 1 ? 'version' : 'versions'} to approve</b><span class="go">Review</span></div>`);
  const lights = [
    ['Opt-outs', c.alert === 'closed' || c.alert === 'none' ? 'ok' : 'bad', c.alert === 'closed' || c.alert === 'none' ? [4, 5, 4, 5, 4, 4, 5] : [4, 5, 4, 5, 6, 11, 14], c.alert === 'closed' || c.alert === 'none' ? '0.4%' : '1.3%'],
    ['Failed sends', 'ok', [2, 1, 2, 1, 1, 2, 1], '1.2%'],
    ['Sales rep notes', 'ok', [0, 1, 0, 0, 1, 0, 0], '0 this week'],
    ['Agent vs fixed', 'ok', r.weeks.map((w, i) => w - r.weeksF[i]), `+${(r.agent[0] - r.fixed[0]).toFixed(1)} pts`],
  ];
  const panel = S.panel === 'alert' && c.alert !== 'closed' ? alertPanel(c) : '';
  return `<p class="headline"><span class="pill ai">${icon('spark')}AI</span>${esc(r.headline)}</p>
  ${items.length ? `<section class="needs">${items.join('')}</section>` : ''}
  ${panel}
  <div class="grid2">
    <section class="card"><h2 class="ch">New buyers</h2><p class="cs">Bought within 21 days of the trial</p>
      ${rangeBar('Agent', r.agent, '#0f7a62', 30, (n) => `${n}%`)}${rangeBar('Fixed path', r.fixed, '#5a74a6', 30, (n) => `${n}%`)}${rangeBar('No message', r.none, '#97a29c', 30, (n) => `${n}%`)}</section>
    <section class="card"><h2 class="ch">Cost per extra buyer</h2><p class="cs">Spend ÷ buyers above the no-message group</p>
      ${rangeBar('Agent', r.cpeAgent, '#0f7a62', 120, (n) => `${n}k`)}${rangeBar('Fixed path', r.cpeFixed, '#5a74a6', 120, (n) => `${n}k`)}<p class="tiny mute" style="margin:8px 0 0">VND · bar: best estimate · shade: likely range</p></section>
  </div>
  <section class="lights">${lights.map(([n, s, v, now]) => `<div class="light ${s}"><i></i><span><b>${n}</b><span class="tiny">${now}</span></span>${spark(v, s === 'ok' ? '#0f7a62' : '#b42318')}</div>`).join('')}</section>
  <section class="card today" ${gA('today')}><span><b>Today 08:00</b> · 412 trialists due</span><span class="stack">${[['tip', 31], ['coupon', 24], ['sample', 11], ['survey', 16], ['none', 18]].map(([a, p]) => `<i style="width:${p}%;background:${ACOL[a]}" title="${ACT[a]} ${p}%"></i>`).join('')}</span><span class="tiny mute">${c.paused ? 'Held: paused' : 'Sent 09:00 · file to SMS, email and sales-rep tools'}</span></section>`;
}
function alertPanel(c) {
  const stopped = c.alert === 'stopped';
  return `<section class="alertp"><div class="row sb"><b>${icon('alert')} Opt-outs on SMS · 41 in 2 days, 13 expected</b><button class="iconbtn" data-panel="" aria-label="Close">${icon('x')}</button></div>
    <div class="ap-body">${spark([4, 5, 4, 5, 6, 11, 14], '#b42318', 220, 54)}<div><div class="tiny mute">34 of 41 came after</div><div class="msgchip" style="--c:${ACOL.coupon}">Coupon · SMS · v1</div><div class="tiny mute" style="margin-top:6px">v2, shorter with a stop line, is waiting in Messages</div></div></div>
    <div class="row wrap" style="gap:8px">${stopped ? `<span class="pill ok">${icon('check')}v1 no longer used</span>` : `<button class="btn" data-act="stop-msg" ${gA('stop-msg')}>Stop using v1</button>`}<button class="btn primary" data-act="close-alert" ${gA('close-alert')} ${stopped ? '' : 'disabled'}>Close alert</button></div></section>`;
}

/* ---------- Screen: Journey (with insights) ---------- */
const FLOW = [
  { day: 'Day 2', split: [['tip', 34], ['coupon', 22], ['survey', 18], ['sample', 12], ['none', 14]] },
  { day: 'Day 5', split: [['coupon', 31], ['tip', 20], ['survey', 10], ['sample', 9], ['none', 30]] },
  { day: 'Day 9', split: [['coupon', 17], ['tip', 9], ['sample', 6], ['none', 68]] },
];
const HEAT = { survey: [1.2, 0.8, null], tip: [6.1, 4.0, 2.2], sample: [7.4, 5.1, 3.0], coupon: [5.3, 8.9, 4.1] };
const GROUPS = [['Worried about price', 19.6, 14.8, 24.5], ['Liked it', 11.4, 3.0, 18.9], ['Unsure', 7.9, 2.8, 12.7], ['No answer', 2.3, -2.4, 6.8]];
const PEOPLE = ['T33316', 'T33318', 'T33321', 'T33327', 'T33330'];
function journey(c) {
  S.seen.journey = true;
  const r = RESULTS[c.id];
  if (!r) return `<section class="card empty-c"><b>The journey fills in from the first morning</b></section>`;
  const col = (f, i) => `<div class="fcol"><div class="fday">${f.day}</div><div class="fstack">${f.split.map(([a, p]) => `<button class="fblk ${S.branch === `${i}.${a}` ? 'sel' : ''}" style="flex:${p};--c:${ACOL[a]}" data-branch="${i}.${a}" ${i === 0 && a === 'coupon' ? gA('branch') : ''} title="${ACT[a]} ${p}%"><span>${a === 'none' ? 'None' : ACT[a]}</span><em>${p}%</em></button>`).join('')}</div></div>`;
  const heatMax = 9;
  const W = 520, H = 140, xs = (i, n) => 30 + (i * (W - 50)) / (n - 1), ys = (v) => H - 20 - ((v - 12) / 12) * (H - 40);
  const line = (arr, color) => `<polyline points="${arr.map((v, i) => `${xs(i, arr.length).toFixed(1)},${ys(v).toFixed(1)}`).join(' ')}" fill="none" stroke="${color}" stroke-width="2.4" stroke-linejoin="round"/>${arr.map((v, i) => `<circle cx="${xs(i, arr.length)}" cy="${ys(v)}" r="3" fill="${color}"/>`).join('')}`;
  const bx = (v) => ((v + 5) / 32) * 100;
  return `<div class="row sb wrap"><div><h1 class="h1s">Journey</h1><p class="sub">65% of trialists · what the agent sent, by day</p></div>
    <label class="search">${icon('search')}<input id="q" placeholder="Trialist ID" value="${esc(S.q)}" aria-label="Search trialist ID"></label></div>
  <section class="card flowcard">
    <div class="flow"><div class="fnode start"><b>${fmt(Math.round(c.trialists * 0.65))}</b><span>in the agent group</span></div>${FLOW.map(col).join('<span class="farrow"></span>')}<span class="farrow"></span><div class="fnode end"><b>${r.agent[0]}%</b><span>bought</span></div></div>
    <div class="fixedrow"><span class="tag">Fixed path · 25%</span><span class="fx" style="--c:${ACOL.survey}">Day 2 · Survey</span><span class="farrow s"></span><span class="fx" style="--c:${ACOL.coupon}">Day 5 · Coupon</span><span class="farrow s"></span><span class="fnode end sm"><b>${r.fixed[0]}%</b><span>bought</span></span></div>
    ${S.branch ? (() => { const [i, a] = S.branch.split('.'); return `<div class="branchbar"><span><b>${FLOW[i].day} · ${ACT[a]}</b> · ${a === 'none' ? 'the agent stopped here' : `${HEAT[a]?.[i] ?? 0} extra buyers per 100`}</span><span class="row" style="gap:6px">${PEOPLE.map((p, k) => `<button class="chip" data-tid="${p}" ${k === 0 ? gA('tid') : ''}>${icon('user')}${p}</button>`).join('')}</span></div>`; })() : `<p class="tiny mute" style="margin:10px 0 0">Click a block to see its trialists</p>`}
  </section>
  <div class="grid3">
    <section class="card"><h2 class="ch">Extra buyers per 100 sent</h2><p class="cs">Action × day, against no message</p>
      <table class="heat"><thead><tr><th></th><th>Day 2</th><th>Day 5</th><th>Day 9</th></tr></thead><tbody>${Object.entries(HEAT).map(([a, vals]) => `<tr><th><i style="background:${ACOL[a]}"></i>${ACT[a]}</th>${vals.map((v) => v == null ? '<td class="na">–</td>' : `<td style="background:rgba(15,122,98,${(0.08 + (v / heatMax) * 0.8).toFixed(2)});color:${v > 5 ? '#fff' : 'var(--ink)'}">${v}</td>`).join('')}</tr>`).join('')}</tbody></table></section>
    <section class="card"><h2 class="ch">Who gains most</h2><p class="cs">Extra buyers per 100, by what they said at the trial</p>
      <div class="gbars">${GROUPS.map(([n, pt, lo, hi]) => `<div class="gb"><span>${n}</span><div class="gbt"><u style="left:${bx(0)}%"></u><i style="left:${bx(lo)}%;width:${bx(hi) - bx(lo)}%" class="${lo <= 0 ? 'z' : ''}"></i><b style="left:${bx(pt)}%"></b></div><em>+${pt}</em></div>`).join('')}</div></section>
    <section class="card"><h2 class="ch">Bought, week by week</h2><p class="cs">Agent pulls ahead from week 2</p>
      <svg viewBox="0 0 ${W} ${H}" class="trend" role="img" aria-label="Agent ${r.weeks.at(-1)}% vs fixed ${r.weeksF.at(-1)}%">${[12, 16, 20, 24].map((v) => `<line x1="30" x2="${W - 20}" y1="${ys(v)}" y2="${ys(v)}" stroke="#e3e8e4"/><text x="4" y="${ys(v) + 4}" font-size="11" fill="#56655d">${v}%</text>`).join('')}${line(r.weeksF, '#5a74a6')}${line(r.weeks, '#0f7a62')}</svg>
      <div class="legend"><span><i style="background:var(--acc)"></i>Agent</span><span><i style="background:var(--fixed)"></i>Fixed path</span></div></section>
  </div>`;
}

/* ---------- Screen: Messages ---------- */
function messages(c) {
  const sel = c.bank.find((m) => m.id === S.open) ?? waiting(c)[0] ?? null;
  if (!c.bank.length) return `<section class="card empty-c"><b>No messages yet</b><span class="mute small">The AI drafts one per action and touchpoint from Set-up</span><button class="btn primary" data-tab="setup">Open set-up</button></section>`;
  const cell = (a, tp) => {
    const vs = c.bank.filter((m) => m.a === a && m.tp === tp && m.state !== 'rejected');
    return `<td>${vs.map((m) => `<button class="mcard ${m.state} ${sel?.id === m.id ? 'sel' : ''}" data-open="${m.id}" ${m.state === 'waiting' || m.state === 'draft' ? gA('mcard') : ''}>
      <span class="mtop"><b>v${m.n}</b>${m.state === 'live' ? '<span class="pill ok">Live</span>' : m.state === 'retired' ? '<span class="pill">Not used</span>' : '<span class="pill ai">To approve</span>'}</span>
      <span class="mtext">${esc(filled(m.text, c))}</span>
      ${m.rate != null ? `<span class="mrate"><i style="width:${(m.rate / 30) * 100}%"></i></span><span class="tiny mute">${m.rate}% bought</span>` : `<span class="tiny mute">${esc(m.why ?? 'AI draft')}</span>`}</button>`).join('')}</td>`;
  };
  let side = '';
  if (sel) {
    const ed = S.editing === sel.id, todo = sel.state === 'waiting' || sel.state === 'draft';
    side = `<aside class="card mside"><div class="row sb"><b>${ACT[sel.a]} · ${TP[sel.tp]} · v${sel.n}</b>${todo ? '<span class="pill ai">To approve</span>' : sel.state === 'live' ? '<span class="pill ok">Live</span>' : '<span class="pill">Not used</span>'}</div>
      ${ed ? `<textarea id="ed">${esc(sel.text)}</textarea>` : preview(sel, c)}
      ${todo ? `<div class="row wrap" style="gap:6px">${ed ? '<button class="btn" data-act="cancel-edit">Cancel</button><button class="btn primary" data-act="save-edit">Save as new version</button>' : `<button class="btn danger" data-act="reject">Reject</button><button class="btn" data-act="edit">Edit</button><button class="btn primary" data-act="approve" ${gA('approve')}>${icon('check')}Approve</button>`}</div><p class="tiny mute" style="margin:0">Approved: the agent can pick it from the next morning</p>` : `<button class="btn" data-act="ask-ai">${icon('spark')}Ask the AI for a new version</button>`}</aside>`;
  }
  return `<div class="row sb wrap"><div><h1 class="h1s">Messages</h1><p class="sub">${c.bank.filter((m) => m.state === 'live').length} live · ${waiting(c).length} to approve</p></div><div class="legend"><span><i style="background:var(--acc)"></i>buy rate, 0–30%</span></div></div>
  <div class="msgs"><section class="card mgrid"><table><thead><tr><th></th>${c.tps.map((t) => `<th>${TP[t]}<span class="tiny mute"> · ${fmt(COST[t])} VND</span></th>`).join('')}</tr></thead>
    <tbody>${c.actions.map((a) => `<tr><th><i style="background:${ACOL[a]}"></i>${ACT[a]}</th>${c.tps.map((tp) => cell(a, tp)).join('')}</tr>`).join('')}</tbody></table></section>${side}</div>`;
}

/* ---------- Screen: Set-up ---------- */
function setup(c) {
  const run = c.status === 'running';
  const ready = c.bank.length > 0 && waiting(c).length === 0;
  const chip = (on, label, data, dis) => `<button class="tog ${on ? 'on' : ''}" ${data} ${dis ? 'disabled' : ''} aria-pressed="${on}">${on ? icon('check') : ''}${label}</button>`;
  return `<div class="row sb wrap"><div><h1 class="h1s">Set-up</h1><p class="sub">${run ? `Running since ${c.since}` : 'What the agent may choose from'}</p></div></div>
  <section class="card form">
    <div class="fr"><label>Product tried</label><div><span class="prod"><span class="tile sm" style="background:${c.tint}">${esc(c.product[0])}</span>${esc(c.product)}</span></div></div>
    <div class="fr"><label>Actions</label><div class="row wrap">${['survey', 'tip', 'sample', 'coupon'].map((a) => chip(c.actions.includes(a), `<i class="sw" style="background:${ACOL[a]}"></i>${ACT[a]}`, `data-act-tog="${a}"`, run)).join('')}</div></div>
    <div class="fr"><label>Touchpoints</label><div class="row wrap">${Object.keys(TP).map((t) => chip(c.tps.includes(t), `${TP[t]} <span class="tiny mute">${fmt(COST[t])} VND</span>`, `data-tp-tog="${t}"`, run)).join('')}</div></div>
    <div class="fr"><label>Days after trial</label><div class="row wrap">${[2, 5, 9].map((d) => chip(c.days.includes(d), `Day ${d}`, '', true)).join('')}<span class="tiny mute">at most one message a day</span></div></div>
    <div class="fr"><label>Who gets what</label><div><div class="split"><i style="flex:65;background:var(--acc)">Agent 65%</i><i style="flex:25;background:var(--fixed)">Fixed 25%</i><i style="flex:10;background:var(--hold)">10%</i></div><span class="tiny mute">10% get no message, so “extra buyers” can be counted</span></div></div>
    <div class="fr"><label>Goal</label><div><b>New buyer</b> <span class="small mute">first paid purchase within 21 days of the trial</span></div></div>
  </section>
  ${run ? '' : `<section class="card startbar"><div class="steps3"><span class="${c.bank.length ? 'ok' : 'on'}">${c.bank.length ? icon('check') : '1'} AI drafts ${c.actions.length * c.tps.length} messages</span><span class="${ready ? 'ok' : c.bank.length ? 'on' : ''}">${ready ? icon('check') : '2'} Approve each</span><span class="${ready ? 'on' : ''}">3 Start</span></div>
    ${c.bank.length ? (ready ? `<button class="btn primary" data-act="start" ${gA('start')}>Start</button>` : `<button class="btn" data-tab="messages">${waiting(c).length} to approve</button>`) : `<button class="btn primary" data-act="draft" ${gA('draft-msgs')}>${icon('spark')}Draft messages</button>`}</section>`}`;
}

/* ---------- Drawer: one trialist ---------- */
function drawer(c) {
  if (!S.drawer) return '';
  const [bi, ba] = (S.branch ?? '0.tip').split('.');
  const pick = (d, dflt) => (Number(bi) === d ? ba : dflt);
  const a2 = pick(0, 'tip'), a5 = pick(1, 'coupon'), a9 = Number(bi) === 2 ? ba : null;
  const why = { tip: 'Liked it: tips added the most buyers in this group', coupon: 'Price worry or no purchase yet: a coupon', survey: 'No answer at trial: a survey to learn more', sample: 'Liked it, child under 6: one more pack', none: 'The agent stopped here: more messages added no buyers' };
  const step = (d, a, p) => a === 'none' ? ['x', d, 'No more messages', why.none] : ['msg', d, `${ACT[a]} · SMS · v1`, why[a], a, p];
  const ev = [
    ['user', '15 Nov', 'Trial · online pack', 'Said: liked it · child under 6'],
    step('Day 2', a2, '34% (27–41)'),
    ...(a2 === 'none' ? [] : [['reply', 'Day 3', 'Survey reply', '“Bé thích, hơi ngọt” → used for the next pick']]),
    ...(a2 === 'none' ? [] : [step('Day 5', a5, '41% (33–49)')]),
    ...(a9 ? [step('Day 9', a9, '29% (22–36)')] : []),
    a2 === 'none' || a5 === 'none' ? ['user', 'Day 21', 'Window closed', 'No purchase'] : ['cart', a9 ? 'Day 12' : 'Day 8', `Bought ${esc(c.product)}`, `${a5 === 'coupon' || a2 === 'coupon' ? 'Coupon used · ' : ''}new buyer`],
  ];
  return `<div class="scrim" data-tid=""></div><aside class="drawer" role="dialog" aria-label="Trialist ${S.drawer}"><div class="row sb"><div><h2 class="h1s">${S.drawer}</h2><span class="tiny mute">Agent group · ${esc(c.product)}</span></div><button class="iconbtn" data-tid="" aria-label="Close">${icon('x')}</button></div>
    <ol class="tl2">${ev.map(([ic, d, t, s, a, p]) => `<li><span class="tic" style="${a ? `background:${ACOL[a]};color:#fff` : ''}">${icon(ic)}</span><div><span class="tiny mute">${d}</span><b>${t}</b><span class="small">${s}</span>${p ? `<span class="pill">Chance to buy ${p}</span>` : ''}</div></li>`).join('')}</ol></aside>`;
}

/* ---------- Shell ---------- */
const TABS = [['overview', 'Overview'], ['journey', 'Journey'], ['messages', 'Messages'], ['setup', 'Set-up']];
const SCREENS = { overview, journey, messages, setup };
function guide() {
  return `<h2>Journeys</h2><p class="lede">Each starts with an event and ends in a clear state.</p><a class="flowlink" href="cms-2-ui-flow.html" target="_blank" rel="noopener">Open the flow graph</a>
  ${UC.map((u) => { const on = S.active === u.id, fin = u.finished(), nx = nextStep(u);
    return `<section class="uc ${on ? 'on' : ''}"><div class="uc-h"><b>${esc(u.name)}</b><span class="when">${esc(u.when)}</span></div><div class="uc-start"><i>Start</i><span>${esc(u.start)}</span></div>
      ${on ? `<ol>${u.steps.map((s) => `<li class="${s.done() ? 'done' : s === nx ? 'next' : ''}"><span class="dot">${s.done() ? icon('check') : ''}</span><span>${esc(s.t)}${s.sub ? `<small>${esc(s.sub)}</small>` : ''}</span></li>`).join('')}</ol>` : ''}
      <div class="uc-end ${on && fin ? 'done' : ''}"><i>End</i><span>${esc(u.end)}</span></div><div class="go">${on ? `<button data-uc="${u.id}">Restart</button>${fin ? '<span class="pill ok">Reached the end</span>' : ''}` : `<button class="start" data-uc="${u.id}">Walk it</button>`}</div></section>`; }).join('')}`;
}
function draw() {
  const c = C();
  const head = !c ? `<div class="shell-top"><div><div class="crumb">Growth Hub · Nestlé Việt Nam</div><div class="title">Trial to buyer</div></div></div>`
    : `<div class="shell-top"><div><button class="crumb link" data-home>${icon('back')}Campaigns</button><div class="title">${esc(c.name)}</div></div>${statusPill(c)}
      ${c.status === 'running' ? `<button class="switch" role="switch" aria-checked="${!c.paused}" data-act="pause"><span class="knob"></span>${c.paused ? 'Paused' : 'Sending'}</button>` : ''}</div>
      <nav class="tabs" role="tablist">${TABS.map(([id, l]) => { const n = id === 'messages' ? waiting(c).length : 0; return `<button role="tab" aria-selected="${S.tab === id}" data-tab="${id}" ${gA(`tab-${id}`)}>${l}${n ? `<span class="n">${n}</span>` : ''}</button>`; }).join('')}</nav>`;
  document.getElementById('app').innerHTML = `<header class="shell">${head}</header><main class="body">${c ? SCREENS[S.tab](c) : campaigns()}</main>${c ? drawer(c) : ''}
    <div class="toast" role="status" aria-live="polite">${S.toast ? `${icon('check')}${esc(S.toast.text)}${S.toast.undo ? `<button data-act="${S.toast.undo}">Undo</button>` : ''}` : ''}</div>`;
  document.getElementById('guide').innerHTML = guide();
  document.querySelectorAll('.g-next').forEach((e) => e.classList.remove('g-next'));
  const uc = UC.find((u) => u.id === S.active), nx = uc && nextStep(uc);
  if (nx?.g) (document.querySelector(`#app [data-g="${nx.g}"]`) ?? (nx.g.startsWith('camp-') ? null : document.querySelector('#app [data-home]')))?.classList.add('g-next');
}

document.addEventListener('click', (e) => {
  const t = e.target, c = C();
  const q = (s) => t.closest(s);
  if (q('[data-uc]')) { const u = UC.find((x) => x.id === q('[data-uc]').dataset.uc); S.active = u.id; S.drawer = null; S.panel = null; S.branch = null; S.toast = null; u.reset(); S.tab = 'overview'; return draw(); }
  if (q('[data-home]')) { S.view = 'campaigns'; S.cid = null; S.drawer = null; S.panel = null; return draw(); }
  if (q('[data-cid]')) { S.cid = q('[data-cid]').dataset.cid; S.tab = C().status === 'draft' ? 'setup' : 'overview'; S.open = null; S.branch = null; return draw(); }
  if (q('[data-tab]')) { S.tab = q('[data-tab]').dataset.tab; S.open = null; S.editing = null; return draw(); }
  if (q('[data-panel]')) { S.panel = q('[data-panel]').dataset.panel || null; return draw(); }
  if (q('[data-branch]')) { S.branch = q('[data-branch]').dataset.branch; return draw(); }
  if (q('[data-tid]')) { S.drawer = q('[data-tid]').dataset.tid || null; return draw(); }
  if (q('[data-open]')) { S.open = q('[data-open]').dataset.open; S.editing = null; return draw(); }
  if (q('[data-act-tog]') && c) { const a = q('[data-act-tog]').dataset.actTog; c.actions = c.actions.includes(a) ? c.actions.filter((x) => x !== a) : [...c.actions, a]; c.bank = []; return draw(); }
  if (q('[data-tp-tog]') && c) { const a = q('[data-tp-tog]').dataset.tpTog; c.tps = c.tps.includes(a) ? c.tps.filter((x) => x !== a) : [...c.tps, a]; c.bank = []; return draw(); }
  const a = q('[data-act]')?.dataset.act;
  if (!a) return;
  if (a === 'new') { toast('New campaign: fill the set-up'); S.cid = 'nescafe'; S.tab = 'setup'; return draw(); }
  if (!c) return;
  const m = c.bank.find((x) => x.id === S.open) ?? waiting(c)[0];
  if (a === 'pause') { c.paused = !c.paused; toast(c.paused ? 'Sending paused. Nothing goes out until you turn it back on.' : 'Sending on.'); }
  if (a === 'stop-msg') { c.bank.find((x) => x.id === 'coupon.sms.v1').state = 'retired'; c.alert = 'stopped'; toast('Coupon · SMS · v1 is no longer used.', 'undo-stop'); }
  if (a === 'undo-stop') { c.bank.find((x) => x.id === 'coupon.sms.v1').state = 'live'; c.alert = 'open'; S.toast = null; }
  if (a === 'close-alert') { c.alert = 'closed'; S.panel = null; toast('Alert closed. Opt-outs light is green.'); }
  if (a === 'draft') { c.bank = bankFor(c.product, c.actions, c.tps, false); c.bank.forEach((x) => (x.why = 'AI draft')); toast(`The AI drafted ${c.bank.length} messages. Approve each once.`); }
  if (a === 'approve' && m) { m.state = 'live'; S.open = waiting(c)[0]?.id ?? m.id; toast(`${ACT[m.a]} · ${TP[m.tp]} · v${m.n} approved`); }
  if (a === 'reject' && m) { m.state = 'rejected'; S.open = waiting(c)[0]?.id ?? null; }
  if (a === 'edit' && m) S.editing = m.id;
  if (a === 'cancel-edit') S.editing = null;
  if (a === 'save-edit' && m) { const text = document.getElementById('ed').value; m.state = 'rejected'; const nv = { ...m, n: m.n + 1, id: `${m.a}.${m.tp}.v${m.n + 1}`, text, state: 'waiting', why: 'Your edit' }; c.bank.push(nv); S.open = nv.id; S.editing = null; }
  if (a === 'ask-ai' && m) { const nv = { ...m, n: Math.max(...c.bank.filter((x) => x.a === m.a && x.tp === m.tp).map((x) => x.n)) + 1, state: 'waiting', rate: null, why: 'AI draft on request' }; nv.id = `${m.a}.${m.tp}.v${nv.n}`; c.bank.push(nv); S.open = nv.id; toast('The AI drafted a new version'); }
  if (a === 'start') { c.status = 'running'; c.since = '29 Nov'; c.alert = 'none'; S.tab = 'overview'; toast('Started. First picks tomorrow at 08:00.'); }
  draw();
});
document.addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[role="button"]')) { e.preventDefault(); e.target.click(); } if (e.key === 'Escape' && S.drawer) { S.drawer = null; draw(); } });
document.addEventListener('input', (e) => { if (e.target.id === 'q') { S.q = e.target.value; const hit = PEOPLE.find((p) => p.toLowerCase() === S.q.trim().toLowerCase()); if (hit) { S.drawer = hit; draw(); } } });
draw();
