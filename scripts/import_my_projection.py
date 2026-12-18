"""Import Nathaniel's own storage projection into the site.

The input is a CSV with one row per gas day and the EU fill level in % for three cases:

    date,base,optimistic,conservative
    12/3/2026,63.31,63.31,63.31
    ...

Dates may be M/D/YYYY (as Excel saves them), YYYY-MM-DD, or D-Mon without a year (e.g. 16-Dec, as pasted
from a sheet; the winter is taken from --made). The file may be comma- or tab-separated and may leave out the
header, in which case the columns are date, base, optimistic, conservative. Rows with no values are skipped.
The script checks the numbers (0-100, dates in order, optimistic >= base >= conservative), then

  * writes a clean copy to site/data/my_projection.csv (ISO dates), keeping the previous file as
    site/data/my_projection_archive/<made>.csv, and
  * adds the new version to site/data/projections.json as the current "mine" source; earlier versions
    stay in the file marked "archived" (the site can show the latest one as "previous").

    python scripts/import_my_projection.py path/to/file.csv --made 2026-12-04
    python scripts/import_my_projection.py path/to/file.csv --shift-days -1   # move every date one day earlier
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJ = os.path.join(ROOT, "site", "data", "projections.json")
OUT_CSV = os.path.join(ROOT, "site", "data", "my_projection.csv")
ARCHIVE = os.path.join(ROOT, "site", "data", "my_projection_archive")
CASES = ("base", "optimistic", "conservative")
LABEL = {"base": "My base", "optimistic": "My optimistic", "conservative": "My conservative"}


MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_day(s, made=None):
    s = s.strip()
    parts = s.replace(" ", "-").split("-")
    if len(parts) == 2 and parts[1][:3].lower() in MON:   # 16-Dec: the year comes from the winter of `made`
        d, m = int(parts[0]), MON[parts[1][:3].lower()]
        md = dt.date.fromisoformat(made or dt.date.today().isoformat())
        y0 = md.year if md.month >= 7 else md.year - 1
        return dt.date(y0 if m >= 7 else y0 + 1, m, d).isoformat()
    if "/" in s:
        m, d, y = (int(p) for p in s.split("/"))
        return dt.date(y, m, d).isoformat()
    return dt.date.fromisoformat(s).isoformat()


def read_rows(path, shift=0, made=None):
    """[(iso_day, {case: value})] for the rows that have all three values; dates moved by `shift` days."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    first = text.splitlines()[0] if text.strip() else ""
    delim = "\t" if "\t" in first else ","
    has_head = "date" in first.lower()
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f, delimiter=delim, fieldnames=None if has_head else ["date"] + list(CASES))
        head = [h.strip().lower() for h in rd.fieldnames or []]
        missing = [c for c in ("date",) + CASES if c not in head]
        if missing:
            raise ValueError("missing column(s): " + ", ".join(missing))
        rows = []
        for k, raw in enumerate(rd, start=2 if has_head else 1):
            r = {(a or "").strip().lower(): (b or "").strip() for a, b in raw.items() if a is not None}
            if not r.get("date"):
                continue
            vals = [r.get(c, "") for c in CASES]
            if not any(vals):
                continue
            if not all(vals):
                raise ValueError(f"line {k}: give all three cases or none")
            day = (dt.date.fromisoformat(parse_day(r["date"], made)) + dt.timedelta(days=shift)).isoformat()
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
        "note": f"Daily EU fill level, % of working gas volume, {first} to {end}; three cases. Made {made}.",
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
    rows = read_rows(a.csv, a.shift_days, a.made)
    errs = check(rows)
    if errs:
        print("Not imported:\n  " + "\n  ".join(errs[:20]), file=sys.stderr)
        return 1
    with open(PROJ, encoding="utf-8") as f:
        doc = json.load(f)
    new = source(rows, a.made)
    prev = [s for s in doc["sources"] if s.get("mine") and not s.get("archived") and s["id"] != new["id"]]
    if prev and os.path.exists(OUT_CSV):   # keep the CSV of the version being replaced
        os.makedirs(ARCHIVE, exist_ok=True)
        shutil.copyfile(OUT_CSV, os.path.join(ARCHIVE, prev[-1]["published"] + ".csv"))
    for s in prev:
        s["archived"] = True
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("date",) + CASES)
        for d, v in rows:
            w.writerow([d] + [round(v[c], 6) for c in CASES])
    doc["sources"] = [s for s in doc["sources"] if s["id"] != new["id"]] + [new]   # a re-import on the same day replaces that version
    doc["meta"]["updated"] = dt.date.today().isoformat()
    with open(PROJ, "w", encoding="utf-8") as f:
        f.write(dumps(doc))
    end = {c: rows[-1][1][c] for c in CASES}
    print(f"Imported {len(rows)} days, {rows[0][0]} to {rows[-1][0]}; last day "
          + ", ".join(f"{c} {end[c]:.1f}%" for c in CASES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
