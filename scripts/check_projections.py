"""Check site/data/projections.json before it is published.

Projections are added via chat with Claude: Claude extracts the values from a link, PDF or
screenshot, Nathaniel checks them, and they are saved here. This script catches the mistakes that
would break or mislead the page: missing fields, bad dates, unknown units or cases (base, optimistic,
conservative), more than one base case per region in an edition, or % values outside 0-100.

    python scripts/check_projections.py            # exit 1 if anything is wrong
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(os.path.dirname(HERE), "site", "data", "projections.json")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONTH = re.compile(r"^\d{4}-\d{2}$")
UNITS = {"%", "bcm", "TWh"}
READS = {"text", "table", "chart", "own"}
CASES = {"base", "optimistic", "conservative"}


def check(doc):
    errs = []
    if not isinstance(doc.get("sources"), list):
        return ["'sources' must be a list"]
    ids = set()
    if sum(1 for s in doc["sources"] if s.get("mine") and not s.get("archived")) > 1:
        errs.append("more than one current mine source; mark the older ones archived")
    for k, s in enumerate(doc["sources"]):
        where = f"source {k} ({s.get('id', '?')})"
        for f in ("id", "org", "title", "published", "status", "series"):
            if not s.get(f):
                errs.append(f"{where}: missing '{f}'")
        if s.get("id") in ids:
            errs.append(f"{where}: duplicate id")
        ids.add(s.get("id"))
        pub = str(s.get("published", ""))
        if not (DAY.match(pub) or MONTH.match(pub)):
            errs.append(f"{where}: published must be YYYY-MM-DD or YYYY-MM, got {pub!r}")
        if s.get("status") not in ("draft", "approved"):
            errs.append(f"{where}: status must be draft or approved")
        if s.get("access", "public") not in ("public", "paywalled"):
            errs.append(f"{where}: access must be public or paywalled")
        if not s.get("mine") and not s.get("url"):
            errs.append(f"{where}: missing 'url'")
        cap = s.get("capacity_bcm")
        if cap is not None and not (isinstance(cap, (int, float)) and cap > 0):
            errs.append(f"{where}: capacity_bcm must be a positive number")
        bases = {}
        for j, x in enumerate(s.get("series") or []):
            w2 = f"{where} series {j} ({x.get('scenario', '?')})"
            for f in ("region", "scenario", "unit", "points"):
                if not x.get(f) and x.get(f) != 0:
                    errs.append(f"{w2}: missing '{f}'")
            if x.get("unit") not in UNITS:
                errs.append(f"{w2}: unit must be one of {sorted(UNITS)}")
            if x.get("read", "text") not in READS:
                errs.append(f"{w2}: read must be one of {sorted(READS)}")
            if x.get("region") == "NWE" and x.get("unit") != "%":
                errs.append(f"{w2}: NWE has no capacity on Gasfill, so give it in %")
            if x.get("case") not in CASES:
                errs.append(f"{w2}: case must be one of {sorted(CASES)}")
            if x.get("case") == "base":
                bases[x.get("region")] = bases.get(x.get("region"), 0) + 1
            last = ""
            for p in x.get("points") or []:
                if not (isinstance(p, list) and len(p) == 2 and DAY.match(str(p[0])) and isinstance(p[1], (int, float))):
                    errs.append(f"{w2}: point {p!r} must be [YYYY-MM-DD, number]")
                    continue
                if p[0] <= last:
                    errs.append(f"{w2}: dates must increase ({p[0]} after {last})")
                last = p[0]
                if x.get("unit") == "%" and not 0 <= p[1] <= 100:
                    errs.append(f"{w2}: {p[1]}% is outside 0-100")
                if p[1] < 0:
                    errs.append(f"{w2}: negative value {p[1]}")
        for r, n in bases.items():
            if n > 1:
                errs.append(f"{where}: {n} base cases for {r}; mark one")
    return errs


def main():
    with open(PATH, encoding="utf-8") as f:
        doc = json.load(f)
    errs = check(doc)
    for e in errs:
        print("ERROR", e)
    n = sum(len(s.get("series") or []) for s in doc.get("sources", []))
    print(f"{len(doc.get('sources', []))} editions, {n} series" + ("" if errs else ", all OK"))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
