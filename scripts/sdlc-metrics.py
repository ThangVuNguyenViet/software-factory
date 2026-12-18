#!/usr/bin/env python3
"""Token-free spend and flow report for the prompt-only workflow.

Reads Claude Code session transcripts (JSONL, as written under
~/.claude/projects) and merged pull requests (gh api), and prints a
Markdown table plus an optional HTML page. It never calls a model.

  scripts/sdlc-metrics.py --transcripts DIR [--repo OWNER/NAME --since ISO]
                          [--html out.html] [--json out.json]

Stage of a turn = what its first tool call did (see STAGES). Cost is list
price from the usage of every assistant message, de-duplicated by message id.
A transcript joins a PR through the git branch recorded on its lines.
"""
import argparse, glob, html, json, os, re, subprocess, sys
from collections import defaultdict
from datetime import datetime, timezone

# USD per million tokens: input, cache write, cache read, output.
PRICE = {
    "opus": (5.0, 6.25, 0.5, 25.0),
    "sonnet": (3.0, 3.75, 0.3, 15.0),
    "haiku": (1.0, 1.25, 0.1, 5.0),
}
STAGES = ["plan", "research", "implement", "checks", "review", "visual", "artifact", "status"]

CHECK_RE = re.compile(r"\b(test|vitest|pytest|tsc|typecheck|lint|eslint|ship-gate|repo-checks|migration-check|journey|build|bash -n)\b")
GIT_RE = re.compile(r"\bgit (add|commit|push|checkout|switch|merge|rebase|fetch)\b|\bgh (pr|api)\b")
READ_RE = re.compile(r"^\s*(cat|ls|head|tail|grep|rg|find|sed -n|git (log|show|diff|status)|curl|wc)\b")
VISUAL_RE = re.compile(r"screenshot|atlas|ui-diff|visual-review|playwright|chrome|cdp|drive\.mjs")


def stage_of(name, inp):
    n = name or ""
    cmd = (inp or {}).get("command", "") if isinstance(inp, dict) else ""
    if n.startswith("mcp__hearthbot__"):
        return "status"
    if n in ("TaskCreate", "TaskUpdate", "TodoWrite", "ExitPlanMode", "EnterPlanMode"):
        return "plan"
    if n in ("WebSearch", "WebFetch") or "tinyfish" in n.lower():
        return "research"
    if n in ("Agent", "Task"):
        sub = json.dumps(inp)[:400].lower()
        return "review" if "review" in sub else "research"
    if n == "Skill":
        s = str((inp or {}).get("skill", "")).lower()
        if any(k in s for k in ("review", "impeccable", "taste", "design-os", "code-review", "thermo")):
            return "review"
        if "visual" in s or "ui-diff" in s or "atlas" in s:
            return "visual"
        return "plan"
    if n.startswith("mcp__claude-artifacts__") or n.startswith("mcp__Claude_Docs__"):
        return "artifact"
    if n.startswith("mcp__claude-in-chrome__") or n.startswith("mcp__remote-devices__"):
        return "visual"
    if n in ("Edit", "Write", "NotebookEdit"):
        return "implement"
    if n == "Bash":
        if VISUAL_RE.search(cmd):
            return "visual"
        if CHECK_RE.search(cmd):
            return "checks"
        if GIT_RE.search(cmd):
            return "implement"
        if READ_RE.search(cmd):
            return "research"
        return "implement"
    if n in ("Read", "Grep", "Glob") or n.startswith("mcp__memory__"):
        return "research"
    return "status"


def price_of(model):
    m = (model or "").lower()
    for k, v in PRICE.items():
        if k in m:
            return v
    return PRICE["sonnet"]


def cost_of(usage, model):
    pi, pw, pr, po = price_of(model)
    return (usage.get("input_tokens", 0) * pi + usage.get("cache_creation_input_tokens", 0) * pw
            + usage.get("cache_read_input_tokens", 0) * pr + usage.get("output_tokens", 0) * po) / 1e6


def read_sessions(root):
    """Return {branch: {stage: usd}} and {branch: total_turns}."""
    by_branch = defaultdict(lambda: defaultdict(float))
    turns = defaultdict(int)
    for path in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True):
        seen = set()
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                msg = e.get("message")
                if e.get("type") != "assistant" or not isinstance(msg, dict) or not msg.get("usage"):
                    continue
                mid = msg.get("id") or e.get("uuid")
                if mid in seen:
                    continue
                seen.add(mid)
                tools = [b for b in msg.get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"]
                st = stage_of(tools[0].get("name"), tools[0].get("input")) if tools else "status"
                branch = e.get("gitBranch") or "(none)"
                by_branch[branch][st] += cost_of(msg["usage"], msg.get("model"))
                turns[branch] += 1
    return by_branch, turns


def gh(path):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


KEY_RE = re.compile(r"\b(fix(es|ed)?|follow-?up|redo|revert|correct(s|ion)?|regression|hotfix|broke|missed)\b", re.I)
REF_RE = re.compile(r"(?:#|/pull/)(\d+)")


def is_rework(p, merged_before):
    """Rework: a fix/redo/revert keyword in the title or branch, or in the body next to a reference to
    a PR merged earlier in the same window. Reverts count on their own."""
    title, body = p["title"], p.get("body") or ""
    if title.lower().startswith("revert"):
        return True
    refs = {int(n) for n in REF_RE.findall(title + " " + body)} & merged_before
    refs.discard(p["number"])
    if refs and KEY_RE.search(title + " " + body):
        return True
    return bool(KEY_RE.search(title + " " + p["head"]["ref"])) and bool(refs)


def read_prs(repo, since):
    prs, page = [], 1
    while True:
        batch = gh(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100&page={page}")
        if not batch:
            break
        for p in batch:
            if p.get("merged_at") and p["merged_at"] >= since:
                prs.append(p)
        if batch[-1]["updated_at"] < since:
            break
        page += 1
    rows = []
    prs.sort(key=lambda p: p["merged_at"])
    done = set()
    for p in prs:
        d = gh(f"repos/{repo}/pulls/{p['number']}")
        commits = gh(f"repos/{repo}/pulls/{p['number']}/commits?per_page=100")
        opened = parse_ts(p["created_at"])
        late = any(parse_ts(c["commit"]["committer"]["date"]).timestamp() - opened.timestamp() > 180 for c in commits)
        rows.append({
            "number": p["number"], "title": p["title"], "branch": p["head"]["ref"],
            "lines": d["additions"] + d["deletions"], "commits": len(commits),
            "minutes_open": (parse_ts(p["merged_at"]) - opened).total_seconds() / 60,
            "late_commit": late, "rework": is_rework(p, done),
        })
        done.add(p["number"])
    return rows


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else 0.0


def build(by_branch, prs):
    total = defaultdict(float)
    for b in by_branch.values():
        for s, v in b.items():
            total[s] += v
    grand = sum(total.values()) or 1.0
    per_pr = []
    for p in prs:
        c = sum(by_branch.get(p["branch"], {}).values())
        per_pr.append({**p, "usd": c if p["branch"] in by_branch else None})
    costed = [p["usd"] for p in per_pr if p["usd"] is not None]
    return {
        "stages": [{"stage": s, "usd": total[s], "share": total[s] / grand} for s in STAGES],
        "total_usd": sum(total.values()),
        "prs": per_pr,
        "merged": len(prs),
        "first_time_right": (sum(1 for p in prs if not p["late_commit"]) / len(prs)) if prs else None,
        "rework_share": (sum(1 for p in prs if p["rework"]) / len(prs)) if prs else None,
        "median_usd_per_pr": median(costed),
        "prs_with_cost": len(costed),
        "median_minutes_open": median([p["minutes_open"] for p in prs]),
    }


def markdown(r):
    L = ["| Stage | USD | Share |", "|---|---:|---:|"]
    L += [f"| {s['stage']} | {s['usd']:.2f} | {s['share']:.0%} |" for s in r["stages"]]
    L += [f"| **total** | {r['total_usd']:.2f} | |", ""]
    if r["merged"]:
        L += [f"Merged PRs: {r['merged']} ({r['prs_with_cost']} tied to a transcript)",
              f"First time right (no commit more than 3 min after opening): {r['first_time_right']:.0%}",
              f"Rework PRs (fix/redo/revert wording that points at an earlier merged PR): {r['rework_share']:.0%}",
              f"Median cost per costed PR: ${r['median_usd_per_pr']:.2f}",
              f"Median minutes open: {r['median_minutes_open']:.0f}"]
    return "\n".join(L)


def page(r):
    rows = "".join(f"<tr><td>{html.escape(s['stage'])}</td><td>${s['usd']:.2f}</td>"
                   f"<td><div style='background:#2b6;height:12px;width:{s['share']*300:.0f}px'></div></td>"
                   f"<td>{s['share']:.0%}</td></tr>" for s in r["stages"])
    prs = "".join(f"<tr><td>#{p['number']}</td><td>{html.escape(p['title'])}</td>"
                  f"<td>{'' if p['usd'] is None else '$%.2f' % p['usd']}</td>"
                  f"<td>{'yes' if not p['late_commit'] else 'no'}</td><td>{'rework' if p['rework'] else ''}</td></tr>"
                  for p in sorted(r["prs"], key=lambda p: -(p["usd"] or 0)))
    return (f"<!doctype html><meta charset=utf-8><title>Spend by stage</title>"
            "<style>body{font:15px system-ui;margin:2rem;max-width:56rem}td,th{padding:.25rem .6rem;text-align:left}</style>"
            f"<h1>Spend by stage</h1><table>{rows}</table><pre>{html.escape(markdown(r))}</pre>"
            f"<h2>Merged PRs, costliest first</h2><table><tr><th>PR<th>Title<th>Cost<th>First time right<th></tr>{prs}</table>")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--transcripts", required=True)
    ap.add_argument("--repo")
    ap.add_argument("--since", default="1970-01-01T00:00:00Z")
    ap.add_argument("--html")
    ap.add_argument("--json")
    a = ap.parse_args()
    by_branch, _ = read_sessions(a.transcripts)
    prs = read_prs(a.repo, a.since) if a.repo else []
    r = build(by_branch, prs)
    print(markdown(r))
    if a.html:
        open(a.html, "w", encoding="utf-8").write(page(r))
    if a.json:
        json.dump(r, open(a.json, "w"), indent=2)


if __name__ == "__main__":
    sys.exit(main())
