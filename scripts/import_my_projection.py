"""Import Nathaniel's own storage projection into the site.

The input is a CSV with one row per gas day and the EU fill level in % for three cases:

    date,base,optimistic,conservative
    12/3/2026,63.31,63.31,63.31
    ...

Dates may be M/D/YYYY (as Excel saves them) or YYYY-MM-DD. Rows with no values are skipped.
The script checks the numbers (0-100, dates in order, optimistic >= base >= conservative), then

  * writes a clean copy to site/data/my_projection.csv (ISO dates), and
  * replaces the "mine" source in site/data/projections.json with the new version.

Only the latest version is kept on the site; older ones stay in the git history.

    python scripts/import_my_projection.py path/to/file.csv --made 2026-12-04
    python scripts/import_my_projection.py path/to/file.csv --shift-days -1   # move every date one day earlier
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.join(ROOT, "site", "data", "projections.json")
OUT_CSV = os.path.join(ROOT, "site", "data", "my_projection.csv")
CASES = ("base", "optimistic", "conservative")
LABEL = {"base": "My base", "optimistic": "My optimistic", "conservative": "My conservative"}


def parse_day(s):
    s = s.strip()
    if "/" in s:
        m, d, y = (int(p) for p in s.split("/"))
        return dt.date(y, m, d).isoformat()
    return dt.date.fromisoformat(s).isoformat()


def read_rows(path, shift=0):
    """[(iso_day, {case: value})] for the rows that have all three values; dates moved by `shift` days."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        head = [h.strip().lower() for h in rd.fieldnames or []]
        missing = [c for c in ("date",) + CASES if c not in head]
        if missing:
            raise ValueError("missing column(s): " + ", ".join(missing))
        rows = []
        for k, raw in enumerate(rd, start=2):
            r = {(a or "").strip().lower(): (b or "").strip() for a, b in raw.items()}
            if not r.get("date"):
                continue
            vals = [r.get(c, "") for c in CASES]
            if not any(vals):
                continue
            if not all(vals):
                raise ValueError(f"line {k}: give all three cases or none")
            day = (dt.date.fromisoformat(parse_day(r["date"])) + dt.timedelta(days=shift)).isoformat()
            rows.append((day, {c: float(v) for c, v in zip(CASES, vals)}))
    return rows


def check(rows):
    errs = []
    if not rows:
        return ["no rows with values"]
    last = ""
    for day, v in rows:
        if day <= last:
            errs.append(f"{day}: dates must increase (after {last})")
        last = day
        for c in CASES:
            if not 0 <= v[c] <= 100:
                errs.append(f"{day}: {c} {v[c]} is outside 0-100")
        if not v["optimistic"] + 1e-9 >= v["base"] >= v["conservative"] - 1e-9:
            errs.append(f"{day}: expected optimistic >= base >= conservative, got {v['optimistic']}, {v['base']}, {v['conservative']}")
    return errs


def source(rows, made):
    first, end = rows[0][0], rows[-1][0]
    return {
        "id": "mine-" + made,
        "mine": True,
        "org": "Nathaniel (own projection)",
        "short": "My projection",
        "title": "Daily EU storage path in three cases",
        "published": made,
        "status": "approved",
        "access": "public",
        "note": f"Daily EU fill level, % of working gas volume, {first} to {end}; three cases. Imported from data/my_projection.csv.",
        "series": [{"region": "EU", "scenario": LABEL[c], "case": c, "unit": "%", "read": "own",
                    "points": [[d, round(v[c], 6)] for d, v in rows]} for c in CASES],
    }


def dumps(doc):
    """indent=1 like the rest of the file, but each [date, value] point on one line"""
    txt = json.dumps(doc, ensure_ascii=False, indent=1)
    return re.sub(r'\[\s+("\d{4}-\d{2}-\d{2}"),\s+(-?[0-9.eE+-]+)\s+\]', r'[\1, \2]', txt) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv")
    ap.add_argument("--made", default=dt.date.today().isoformat(), help="the day the projection was made (YYYY-MM-DD)")
    ap.add_argument("--shift-days", type=int, default=0, help="move every date by this many days (e.g. -1 to line the first day up with the last actual)")
    a = ap.parse_args(argv)
    dt.date.fromisoformat(a.made)
    rows = read_rows(a.csv, a.shift_days)
    errs = check(rows)
    if errs:
        print("Not imported:\n  " + "\n  ".join(errs[:20]), file=sys.stderr)
        return 1
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("date",) + CASES)
        for d, v in rows:
            w.writerow([d] + [round(v[c], 6) for c in CASES])
    with open(PROJ, encoding="utf-8") as f:
        doc = json.load(f)
    doc["sources"] = [s for s in doc["sources"] if not s.get("mine")] + [source(rows, a.made)]
    doc["meta"]["updated"] = dt.date.today().isoformat()
    with open(PROJ, "w", encoding="utf-8") as f:
        f.write(dumps(doc))
    end = {c: rows[-1][1][c] for c in CASES}
    print(f"Imported {len(rows)} days, {rows[0][0]} to {rows[-1][0]}; last day "
          + ", ".join(f"{c} {end[c]:.1f}%" for c in CASES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
