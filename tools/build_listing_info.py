#!/usr/bin/env python3
"""Build data/listing_info.json: what the site may honestly say about when a listing's source was copied
and, for a few listings, which areas it serves.

  python3 tools/build_listing_info.py            # rebuild the dates from git history (about 30 s)
  python3 tools/build_listing_info.py --check    # validate the file; writes nothing

The file has three parts:
  refreshed  external_id prefix -> date of the last "Refresh <label>: ..." commit for that source. On that
             day every row with the prefix was compared with a fresh copy of the register. A refresh that
             finds no change makes no commit, so the true date can only be later, never earlier.
  added      source string -> [first, last] date on which listings from that source were added here.
             It says when we copied them, not that anyone checked them one by one.
  scopes     hand-written, never generated: "<name>|<source>" -> the area a listing serves, with the page
             it was read on and the date it was read. This script leaves this part alone.

Nothing here is a claim that a listing itself was verified. A source with no entry shows "not recorded".
tools/refresh_source.py stamps `refreshed` after each scheduled refresh (see stamp()).
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from urllib.parse import urlparse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(REPO, "data", "listing_info.json")
REGISTRY = os.path.join(REPO, "tools", "refresh_sources.json")
DATE = re.compile(r"^20\d\d-\d\d-\d\d$")


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, check=True).stdout


def load(path=PATH):
    if not os.path.exists(path):
        return {"refreshed": {}, "added": {}, "scopes": {}}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(info, path=PATH):
    """One entry per line, so a refresh changes one line of the diff."""
    parts = []
    for key in ("refreshed", "added", "scopes"):
        rows = [f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
                for k, v in sorted(info.get(key, {}).items())]
        parts.append(f'"{key}": {{\n' + ",\n".join(rows) + "\n}")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(parts) + "\n}\n")
    os.replace(tmp, path)


def stamp(prefixes, day, path=PATH):
    """Record that every row with these external_id prefixes was compared with its register on `day`."""
    info = load(path)
    for p in prefixes:
        info["refreshed"][p] = max(day, info["refreshed"].get(p, ""))
    save(info, path)


def refreshed_from_git():
    with open(REGISTRY, encoding="utf-8") as f:
        prefixes = {s["label"]: sorted({g["prefix"] for g in s["groups"]}) for s in json.load(f)["sources"]}
    out = {}
    for line in git("log", "--reverse", "--format=%ad|%s", "--date=short", "--", "data").decode().splitlines():
        day, subject = line.split("|", 1)
        m = re.match(r"Refresh (.+): \+\d+ added, -\d+ removed, ~\d+ changed$", subject)
        for p in prefixes.get(m.group(1), []) if m else []:
            out[p] = day
    return out


def added_from_git():
    """Days on which a source's row count went up, from every version of the dataset in history."""
    blobs, days, prev = {}, defaultdict(list), Counter()

    def counts(sha):
        if sha not in blobs:
            rows = json.loads(git("cat-file", "blob", sha))
            blobs[sha] = Counter((r.get("source") or "").strip() for r in rows if isinstance(r, dict))
        return blobs[sha]

    log = git("log", "--reverse", "--format=%H|%ad", "--date=short", "--", "data", "community_resources.json")
    for line in log.decode().splitlines():
        commit, day = line.split("|")
        files = [(ln.split("\t")[1], ln.split()[2]) for ln in
                 git("ls-tree", "-r", commit, "--", "data", "community_resources.json").decode().splitlines()]
        shards = [f for f in files if re.match(r"data/[^/]+/[^/]+\.json$", f[0])]
        total = Counter()
        for _, sha in shards or [f for f in files if f[0] == "community_resources.json"]:
            total += counts(sha)
        for s in total:
            if s and total[s] > prev[s]:
                days[s].append(day)
        prev = total
    return {s: [d[0], d[-1]] for s, d in days.items() if prev[s]}


def problems(info):
    out = []
    today = dt.date.today().isoformat()
    for p, d in info.get("refreshed", {}).items():
        if not DATE.match(d) or d > today:
            out.append(f"refreshed[{p}]: bad date {d!r}")
    for s, d in info.get("added", {}).items():
        if len(d) != 2 or not all(DATE.match(x) for x in d) or d[0] > d[1] or d[1] > today:
            out.append(f"added[{s}]: bad dates {d!r}")
    rows = {f"{r.get('name')}|{r.get('source')}" for r in us_national()}
    for k, v in info.get("scopes", {}).items():
        if k not in rows:
            out.append(f"scopes[{k}]: no such listing in data/us/national.json")
        if not v.get("label") or not v.get("detail"):
            out.append(f"scopes[{k}]: label and detail are required")
        if not DATE.match(v.get("checked", "")) or v["checked"] > today:
            out.append(f"scopes[{k}]: 'checked' must be the day the page was read")
        if urlparse(v.get("url", "")).scheme != "https":
            out.append(f"scopes[{k}]: 'url' must be the https page it was read on")
    return out


def us_national():
    with open(os.path.join(REPO, "data", "us", "national.json"), encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="validate the file and write nothing")
    args = ap.parse_args()
    info = load()
    if not args.check:
        info["refreshed"] = refreshed_from_git()
        info["added"] = added_from_git()
    bad = problems(info)
    for b in bad:
        print("PROBLEM:", b)
    if bad:
        return 1
    if not args.check:
        save(info)
    print(f"{len(info['refreshed'])} refreshed prefixes, {len(info['added'])} sources, "
          f"{len(info['scopes'])} checked scopes; {os.path.getsize(PATH) / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
