#!/usr/bin/env python3
"""Which features changed since somebody last used them. Reads and rewrites the state of contracts/<repo>/features-used.prose.md; calls no model.

    features_changed.py --repo ~/carehub --state DIR/features-used.json [--main origin/main]

The two trees are compared, not the histories: a build that was tried and then squashed into main is no ancestor of main.
"""
import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

REACHED = {"proven", "worked"}


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def verdict(row, changed):
    """`used` only for a goal that was reached on code that is still the same."""
    if not row.get("used") or row.get("goal") == "not tried":
        return "never used"
    if row.get("goal") not in REACHED:
        return "goal not reached"
    if not row["paths"]:
        return "no files listed"
    return "changed since" if changed else "used"


def look(repo, main, row):
    there = [path for path in row["paths"] if git(repo, "ls-tree", main, path.rstrip("/"))]
    gone = [path for path in row["paths"] if path not in there]
    changed = []
    if row.get("used") and there:
        changed = git(repo, "diff", "--name-only", row["used"], main, "--", *there, ":!*.test.*").splitlines()
    return {**row, "gone": gone, "changed": len(changed), "verdict": verdict({**row, "paths": there}, changed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--main", default="origin/main")
    args = parser.parse_args()
    state = json.loads(args.state.read_text())
    rows = [look(args.repo, args.main, row) for row in state["rows"]]
    args.state.write_text(json.dumps({"main": git(args.repo, "rev-parse", args.main), "rows": rows}, ensure_ascii=False, indent=1) + "\n")
    for name, count in Counter(row["verdict"] for row in rows).most_common():
        print(f"{count:3} {name}: {', '.join(row['row'] for row in rows if row['verdict'] == name)}")
    for row in rows:
        if row["gone"]:
            print(f"{row['row']}: no longer there: {', '.join(row['gone'])}")


if __name__ == "__main__":
    main()
