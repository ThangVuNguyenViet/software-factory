import base64, html, os
D = '/tmp/sbs2'
def img(p):
    return 'data:image/jpeg;base64,' + base64.b64encode(open(p, 'rb').read()).decode()
HT = 'https://docs.hightouch.com/ai-decisioning/'
ROWS = [
  dict(n='Campaigns', brief='CMS · Media teams run several trials',
       ours='o-campaigns.jpg', theirs='k-aid-agents-overview-dashboard.jpg', who='Hightouch · Agents list', src=HT + 'agents',
       verdict='on par', why=[('Same', 'One row per agent or campaign, with status and channels'), ('Ours adds', 'Agent vs fixed path bars and a “needs you” count on every row'), ('Theirs has', 'Weekly sends and eligible users per agent')]),
  dict(n='Overview', brief='Outcomes: more new buyers · lower cost per incremental buyer',
       ours='o-overview.jpg', theirs='k-aid-agents-agent-overview-tab.jpg', who='Hightouch · Agent overview', src=HT + 'agents',
       verdict='better', why=[('Same', 'Lift against a holdout with a confidence range'), ('Ours adds', 'Cost per extra buyer, a brief outcome Hightouch does not show; the fixed path as a second baseline; health lights and the alert in the same place'), ('Theirs has', 'One lift row per goal (purchases, clicks, opens)')]),
  dict(n='Overview · alert', brief='Not in the brief · every competitor has guardrails',
       ours='o-alert.jpg', theirs='k-aid-insights-summary.jpg', who='Hightouch · Insights summary', src=HT + 'insights',
       verdict='better', why=[('Same', 'A written finding about what changed'), ('Ours adds', 'The spike as a chart, the message that caused it, and the fix in one panel'), ('Theirs has', 'A longer weekly written summary covering every finding')]),
  dict(n='Journey', brief='An adaptive journey … instead of a fixed path · action × timing × touchpoint',
       ours='o-journey.jpg', theirs='k-aid-insights-personalization-matrix.jpg', who='Hightouch · Personalization matrix and Timing', src=HT + 'insights', theirs2='k-aid-insights-timing.jpg',
       verdict='better', why=[('Same', 'Heatmap of what works for whom and when'), ('Ours adds', 'The adaptive journey drawn beside the fixed path, the brief’s own comparison; click a block to reach its trialists'), ('Theirs has', 'Any dimension × any outcome in the matrix; hour-of-day timing (our Q25: later)')]),
  dict(n='Messages', brief='Generative AI drafts · action × touchpoint',
       ours='o-messages.jpg', theirs='k-aid-messages-performance.jpg', who='Hightouch · Message performance', src=HT + 'messages', theirs2='k-aid-messages-base-content.jpg',
       verdict='on par', why=[('Same', 'Every version with its own performance; approve before it goes out'), ('Ours adds', 'Grid by action × touchpoint, so a gap shows at a glance; SMS part count and cost at approval'), ('Theirs has', 'Tags and audience rules per variant; a live preview of the full template')]),
  dict(n='Set-up', brief='Action × timing × touchpoint · the fixed path to beat',
       ours='o-setup.jpg', theirs='k-aid-agents-configuration.jpg', who='Hightouch · Configuration', src=HT + 'configuration',
       verdict='on par', why=[('Same', 'Audience split with a holdout, goals, channels'), ('Ours adds', 'The fixed path as its own group; draft → approve → Start as three visible steps'), ('Theirs has', 'Goals ranked best to worst; eligibility filters')]),
  dict(n='Trialist drawer', brief='Personalises the next action for each consumer',
       ours='o-drawer.jpg', theirs='k-aid-inspector-experience-timeline.jpg', who='Hightouch · Inspector timeline', src=HT + 'inspector',
       verdict='better', why=[('Same', 'One person’s messages in time order'), ('Ours adds', 'Why each pick, its chance to buy, and the survey reply that changed the next pick'), ('Theirs has', 'Every user attribute next to the timeline')]),
]
OTHERS = [('k-braze-85fdfa1ce5.jpg', 'Braze · performance report', 'https://www.braze.com/docs/user_guide/brazeai/decisioning_studio/reporting/performance'),
          ('k-aampe-5e09769bf9.jpg', 'Aampe · performance over time', 'https://kb.aampe.com/user-guide/how-do-i-know/analytics/composer-analytics')]
def row(r):
    t2 = f'<img src="{img(os.path.join(D, r["theirs2"]))}" alt="{html.escape(r["who"])}, second screen" loading="lazy">' if r.get('theirs2') else ''
    v = '<span class="v better">Better</span>' if r['verdict'] == 'better' else '<span class="v par">On par</span>'
    why = ''.join(f'<li><b>{html.escape(k)}</b>{html.escape(x)}</li>' for k, x in r['why'])
    return f'''<section class="pair"><header><h2>{html.escape(r["n"])}</h2>{v}<span class="brief">{html.escape(r["brief"])}</span></header>
<div class="cols"><figure><figcaption>Ours</figcaption><img src="{img(os.path.join(D, r["ours"]))}" alt="Our {html.escape(r["n"])}" loading="lazy"></figure>
<figure><figcaption><a href="{r["src"]}">{html.escape(r["who"])}</a></figcaption><img src="{img(os.path.join(D, r["theirs"]))}" alt="{html.escape(r["who"])}" loading="lazy">{t2}</figure></div>
<ul class="why">{why}</ul></section>'''
better = sum(r['verdict'] == 'better' for r in ROWS)
page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CMS-2 screens next to competitors</title><style>
:root{{--ink:#14201a;--mute:#56655d;--line:#dfe5df;--acc:#0f7a62;--soft:#e1f1ea;--fixed:#5a74a6}}
*{{box-sizing:border-box}}body{{margin:0;background:#eef1ed;color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:1500px;margin:0 auto;padding:24px}}
h1{{font-size:22px;margin:0 0 4px}}.lede{{color:var(--mute);margin:0 0 16px}}
.score{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}}.score span{{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 14px;font-weight:600}}
.score b{{font-size:20px;margin-right:6px}}
.pair{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:18px}}
.pair header{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}}.pair h2{{font-size:17px;margin:0}}
.brief{{font-size:12.5px;color:var(--mute);background:#f4f6f4;border-radius:6px;padding:3px 8px}}
.v{{font-size:12px;font-weight:700;border-radius:999px;padding:3px 10px}}.v.better{{background:var(--acc);color:#fff}}.v.par{{background:#e7ecf5;color:var(--fixed)}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}}
figure{{margin:0;display:flex;flex-direction:column;gap:6px}}figcaption{{font-size:12px;font-weight:700;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}}
figcaption a{{color:inherit}}figure img{{width:100%;border:1px solid var(--line);border-radius:10px;display:block}}
.why{{list-style:none;margin:12px 0 0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.why li{{background:#f7f9f6;border-radius:8px;padding:8px 10px;font-size:13px}}.why b{{display:block;font-size:11.5px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em;margin-bottom:2px}}
.why li:nth-child(2){{background:var(--soft)}}
.others{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
@media (max-width:900px){{.cols,.why,.others{{grid-template-columns:1fr}}}}
</style></head><body><main>
<h1>CMS-2 screens next to competitors</h1><p class="lede">Each of our 5 screens and the trialist drawer, beside the competitor screen that does the same job. Competitor images are from their public docs (linked).</p>
<div class="score"><span><b>{better}</b>better</span><span><b>{len(ROWS) - better}</b>on par</span><span><b>0</b>worse</span></div>
{''.join(row(r) for r in ROWS)}
<section class="pair"><header><h2>Same job, other vendors</h2><span class="brief">Results over time</span></header><div class="others">
{''.join(f'<figure><figcaption><a href="{u}">{html.escape(w)}</a></figcaption><img src="{img(os.path.join(D, f))}" alt="{html.escape(w)}" loading="lazy"></figure>' for f, w, u in OTHERS)}</div>
<ul class="why"><li><b>Same</b>A line over time per message or path</li><li><b>Ours adds</b>The fixed path as the line to beat</li><li><b>Theirs has</b>Braze: a driver tree of why a result moved</li></ul></section>
</main></body></html>'''
open(os.path.join(D, 'cms-2-vs-competitors.html'), 'w').write(page)
print(len(page))
