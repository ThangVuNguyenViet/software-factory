#!/usr/bin/env python3
"""Collect public evidence about one market, then apply the pass marks.

  market.py collect market.json out/     raw rows from every free source into out/raw.csv
  market.py score evidence.csv           pass marks and verdict per market, from rows a reader has tagged

Standard library only. No sign-in, no key; TINYFISH_API_KEY adds web, Reddit, X and forum search when set.
A source that refuses is written to out/sources.txt and never retried around its block.
"""
import csv, gzip, html, json, os, re, sys, threading, time, urllib.parse as up, urllib.request as ur
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (market research; reads public pages)"}
RAW = ["source", "place", "date", "stars", "money", "title", "text", "link"]


PACE = {"itunes.apple.com": 3.5, "api.search.tinyfish.ai": 2.5, "tranco-list.eu": 1.2}  # seconds between calls, under each free limit
NEXT, LOCK = defaultdict(float), threading.Lock()


def get(url, headers=None):
    host = up.urlparse(url).netloc
    with LOCK:
        at = NEXT[host] = max(NEXT[host] + PACE.get(host, 0.5), time.time())
    time.sleep(max(0, at - time.time()))
    with ur.urlopen(ur.Request(url, headers={**UA, **(headers or {})}), timeout=30) as r:
        body = r.read()
        return (gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body).decode("utf-8", "replace")


def js(url, headers=None):
    return json.loads(get(url, headers))


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def freelance(query):
    """Paid job posts of the last 180 days, open and closed, with their budgets. Two or three plain words work best."""
    since = int(time.time()) - 180 * 86400
    base = "https://www.freelancer.com/api/projects/0.1/projects/all/?" + up.urlencode(
        {"query": query, "limit": 50, "from_time": since, "full_description": "true"})
    res = js(base)["result"]
    words = query.lower().split()
    for p in res["projects"]:
        if not all(w in (p["title"] + " " + (p.get("description") or "")).lower() for w in words):
            continue  # the site matches any word; keep posts that hold every word
        b, cur = p["budget"], p["currency"]["code"]
        yield dict(source="job", place="Freelancer.com", date=day(p["time_submitted"]), title=p["title"],
                   money=f"{b['minimum']:.0f}-{b.get('maximum') or 0:.0f} {cur} {p['type']}, {p['bid_stats']['bid_count']} bids",
                   text=clean(p.get("description")), link="https://www.freelancer.com/projects/" + p["seo_url"])


def appstore(app, country="us"):
    """Newest reviews of an App Store app, three stars or fewer. app = numeric id or a search term."""
    if not str(app).isdigit():
        hit = js("https://itunes.apple.com/search?" + up.urlencode({"term": app, "entity": "software", "limit": 1, "country": country}))["results"]
        if not hit:
            return
        app, name = hit[0]["trackId"], hit[0]["trackName"]
    else:
        name = str(app)
    for page in range(1, 6):
        feed = js(f"https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={app}/sortby=mostrecent/json")["feed"].get("entry", [])
        for e in feed if isinstance(feed, list) else [feed]:
            if "im:rating" in e and int(e["im:rating"]["label"]) <= 3:
                yield dict(source="review", place=f"App Store: {name}", date=e["updated"]["label"][:10], stars=e["im:rating"]["label"],
                           title=e["title"]["label"], text=clean(e["content"]["label"]), link=f"https://apps.apple.com/{country}/app/id{app}")


def shopify(slug):
    """One- to three-star reviews of a Shopify app."""
    found = False
    for stars in (1, 2, 3):
        url = f"https://apps.shopify.com/{slug}/reviews?ratings%5B%5D={stars}&sort_by=newest"
        for block in re.split(r"data-merchant-review(?!-)", get(url))[1:]:
            t = clean(block.split("data-merchant-review-reply")[0].split(">", 1)[1].rsplit("<", 1)[0])
            d = re.search(r"([A-Z][a-z]+ \d{1,2}, \d{4})", t)
            if d:
                found = True
                yield dict(source="review", place=f"Shopify: {slug}", stars=stars, text=t[d.end():][:900].strip(), title="",
                           date=datetime.strptime(d[1], "%B %d, %Y").date().isoformat(), link=url)
    if not found:
        raise RuntimeError("no low-star review read: none exist, or the page changed")


def suggest(phrase, site="", country="us", lang="en"):
    """What people type after a phrase, from Google (site='') or YouTube (site='yt'). Wording only, never volume."""
    url = "https://suggestqueries.google.com/complete/search?" + up.urlencode({"client": "firefox", "ds": site, "gl": country, "hl": lang, "q": phrase})
    for s in js(url)[1]:
        yield dict(source="suggest", place="YouTube" if site else "Google", title=s, text="", link="")


def hackernews(query):
    since = int(time.time()) - 540 * 86400
    for h in js("https://hn.algolia.com/api/v1/search?" + up.urlencode({"query": query, "tags": "comment", "hitsPerPage": 20, "numericFilters": f"created_at_i>{since}"}))["hits"]:
        yield dict(source="post", place="Hacker News", date=h["created_at"][:10], title=h.get("story_title") or "", text=clean(h["comment_text"]),
                   link=f"https://news.ycombinator.com/item?id={h['objectID']}")


def search(query):
    """Web, Reddit, X, Facebook group and forum search. Snippets only: open a post before counting it."""
    key = os.environ.get("TINYFISH_API_KEY")
    if not key:
        raise RuntimeError("no TINYFISH_API_KEY")
    for r in js("https://api.search.tinyfish.ai?" + up.urlencode({"query": query}), {"X-API-Key": key}).get("results", []):
        yield dict(source="search", place=up.urlparse(r["url"]).netloc.replace("www.", ""), title=r["title"], text=clean(r.get("snippet")), link=r["url"])


def rank(domain):
    """Tranco popularity rank, latest and 30 days back. No entry means outside the top million."""
    ranks = js(f"https://tranco-list.eu/api/ranks/domain/{domain}")["ranks"]
    yield dict(source="rank", place="Tranco", date=ranks[0]["date"] if ranks else "", title=domain, link="https://tranco-list.eu/query",
               text=f"{ranks[0]['rank']} now, {ranks[-1]['rank']} on {ranks[-1]['date']}" if ranks else "outside the top million")


SOURCES = {f.__name__: f for f in (freelance, appstore, shopify, suggest, hackernews, search, rank)}


def collect(spec, out):
    """spec: {"freelance": ["bid proposal"], "appstore": [["Name", "vn"]], ...}; a list item is one call's arguments."""
    os.makedirs(out, exist_ok=True)
    jobs = [(n, a if isinstance(a, list) else [a]) for n, calls in json.load(open(spec)).items() for a in calls]
    unknown = {n for n, _ in jobs} - SOURCES.keys()
    if unknown:
        sys.exit(f"no source called {', '.join(sorted(unknown))}; there are {', '.join(SOURCES)}")

    def run(job):
        name, args = job
        best, err = [], ""
        for wait in (0, 65):
            time.sleep(wait)
            got = []
            try:
                for r in SOURCES[name](*args):
                    got.append(r)
                return job, got, ""
            except Exception as e:  # keep the pages read before the failure
                best, err = max(best, got, key=len), f"{type(e).__name__} {e}"
                if "HTTP Error 4" in err and "429" not in err:
                    break
        return job, best, err

    seen, rows, log = set(), [], []
    with ThreadPoolExecutor(5) as pool:
        for (name, args), got, err in pool.map(run, jobs):
            log.append(f"{name}\t{args}\t{len(got)} rows\t{err}")
            for r in got:
                k = (r["link"], r["title"], r["text"][:80])
                if k not in seen:
                    seen.add(k)
                    rows.append(r)
    with open(f"{out}/raw.csv", "w", newline="") as f:
        w = csv.DictWriter(f, RAW, restval="")
        w.writeheader()
        w.writerows(rows)
    open(f"{out}/sources.txt", "w").write("\n".join(log) + "\n")
    print("\n".join(log))


MARKS = {"pain", "pay", "gap", "blocker", "searched", "reach", "visitor", "signup", "call", "call-no", "paid"}


def read(path):
    """Evidence rows, cleaned. Every bad row is named and nothing is scored until all are right."""
    rows, bad = [], []
    with open(path, encoding="utf-8-sig", newline="") as f:
        table = list(csv.DictReader(f))
    for i, r in enumerate(table, 2):
        r = {k: (v or "").strip() for k, v in r.items() if k}
        r["mark"], r["who"], r["kind"] = r["mark"].lower(), r["who"].lower(), r["kind"].lower()
        if r["mark"] not in MARKS:
            bad.append(f"line {i}: mark '{r['mark']}' is not one of {', '.join(sorted(MARKS))}")
        if r["who"] not in ("person", "seller"):
            bad.append(f"line {i}: who '{r['who']}' must be person or seller")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"]):
            bad.append(f"line {i}: date '{r['date']}' must be YYYY-MM-DD")
        if not r["market"] or not r["place"]:
            bad.append(f"line {i}: market and place are needed")
        if r["mark"] in ("visitor", "signup") and not re.match(r"\d+( |$)", r["note"]):
            bad.append(f"line {i}: the note of a {r['mark']} row starts with the count, as in '120 from one group'")
        rows.append(r)
    if bad:
        sys.exit("\n".join(bad))
    return rows


def score(path):
    """Apply the pass marks in SKILL.md to tagged rows and print a verdict per market."""
    markets = defaultdict(list)
    for r in read(path):
        markets[r["market"]].append(r)
    fresh = (datetime.now(timezone.utc) - timedelta(days=548)).date().isoformat()
    for name, rows in markets.items():
        def pick(mark):  # one row per person: the same post tagged twice is one; reviews sharing a page differ by date
            return list({(r["link"], r["place"], r["date"]): r for r in rows
                         if r["mark"] == mark and r["who"] == "person" and r["date"] >= fresh}.values())
        total = lambda m: sum(int(r["note"].split()[0]) for r in rows if r["mark"] == m)
        n = lambda rs, k: len({r[k] for r in rs})
        pain, pay, gap, reach = map(pick, ("pain", "pay", "gap", "reach"))
        calls, no, paid = (len(pick(m)) for m in ("call", "call-no", "paid"))
        blockers = [r["place"] for r in rows if r["mark"] == "blocker"]
        searched = any(r["mark"] == "searched" for r in rows)
        visitors, signups = total("visitor"), total("signup")
        marks = {
            "pain": (len(pain) >= 5 and n(pain, "place") >= 3 and n(pain, "kind") >= 2,
                     f"{len(pain)} people, {n(pain, 'place')} places, {n(pain, 'kind')} kinds of source"),
            "pay": (len(pay) >= 3 and n(pay, "kind") >= 2, f"{len(pay)} proofs of spending, {n(pay, 'kind')} kinds"),
            "gap": (len(gap) >= 5 and n(gap, "place") >= 2 and searched and not blockers,
                    f"{len(gap)} complaints about {n(gap, 'place')} rivals; free rivals doing the whole job: "
                    + (", ".join(blockers) or ("none found" if searched else "NOT SEARCHED"))),
            "reach": (n(reach, "place") >= 2, f"{n(reach, 'place')} open ways to reach buyers"),
            "real people": (paid >= 3 or (calls >= 5 and calls > no and visitors >= 100 and signups * 10 >= visitors),
                            f"{visitors} visitors, {signups} sign-ups, {calls} calls with the problem, {no} without, {paid} paid"),
        }
        ok = {k: v[0] for k, v in marks.items()}
        if paid >= 3 and ok["reach"]:
            verdict = "BUILD (people paid)"
        elif blockers:
            verdict = "DROP (a free rival does the job)"
        elif not (ok["pain"] and ok["pay"]):
            verdict = "DROP (" + " and ".join(k for k in ("pain", "pay") if not ok[k]) + " not shown)"
        else:
            verdict = "BUILD" if all(ok.values()) else "TEST FURTHER"
        print(f"\n{name}: {verdict}")
        for k, (passed, why) in marks.items():
            print(f"  {'pass' if passed else 'FAIL'}  {k:12} {why}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "collect":
        collect(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "score":
        score(sys.argv[2])
    else:
        sys.exit(__doc__)
