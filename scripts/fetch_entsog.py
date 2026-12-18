"""LNG entry flows into the transmission grid, as reported by the TSOs: site/data/lng_tso.json.

Source: ENTSOG Transparency Platform (https://transparency.entsog.eu), indicator "Physical Flow",
daily, at every point where an LNG terminal connects to a TSO network in the countries below.
TSOs must publish these flows (Regulation (EC) 715/2009, Annex I). The points are found from the
platform's interconnection list (from-infrastructure = LNG terminal), so new terminals are picked up
by themselves. When more than one operator reports the same point, the first that has data is used.
Values are kWh/d on the platform and stored as GWh/d. If ENTSOG can't be reached, the existing file
is kept unchanged.

    python scripts/fetch_entsog.py            # last 120 days, merged into the existing file
    python scripts/fetch_entsog.py --full     # from 2021-01-01
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "site", "data", "lng_tso.json")
API = "https://transparency.entsog.eu/api/v1/"
COUNTRIES = ("DE", "NL", "IT", "FR")
FROM_FULL = "2021-01-01"


def get(endpoint, params, tries=4):
    url = API + endpoint + "?" + urllib.parse.urlencode(params)
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "gasfill (github.com/nathanielbryann/gasfill)", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:          # the platform answers 404 when a query has no rows
                return {}
            err = e
        except Exception as e:         # noqa: BLE001
            err = e
        time.sleep(3 * (k + 1))
    raise RuntimeError(f"{endpoint}: {err}")


def rows(js, key):
    """The list in an ENTSOG answer ({'interconnections': [...]} etc.), whatever its exact casing."""
    for k, v in (js or {}).items():
        if k.lower() == key.lower() and isinstance(v, list):
            return v
    return []


def lng_points():
    """[(country, operatorKey, pointKey, pointLabel)] for LNG terminal -> TSO entry points."""
    js = get("interconnections", {"limit": -1})
    out, seen = [], set()
    for r in rows(js, "interconnections"):
        frm = " ".join(str(r.get(k) or "") for k in ("fromInfrastructureTypeLabel", "fromSystemLabel", "fromInfrastructureTypeKey")).lower()
        if "lng" not in frm:
            continue
        cc = (r.get("toCountryKey") or "").upper()
        if cc not in COUNTRIES:
            continue
        op, pk = r.get("toOperatorKey"), r.get("toPointKey") or r.get("pointKey")
        if not op or not pk or (op, pk) in seen:
            continue
        seen.add((op, pk))
        out.append((cc, op, pk, r.get("toPointLabel") or r.get("pointLabel") or pk))
    return out


def flows(op, pk, d0, d1):
    """{day: kWh/d} of entry physical flow at one operator's point."""
    out = {}
    a = dt.date.fromisoformat(d0)
    end = dt.date.fromisoformat(d1)
    while a <= end:
        b = min(end, a + dt.timedelta(days=365))
        js = get("operationaldatas", {"operatorKey": op, "pointKey": pk, "directionKey": "entry", "indicator": "Physical Flow",
                                      "periodType": "day", "from": a.isoformat(), "to": b.isoformat(), "timezone": "CET", "limit": -1})
        for r in rows(js, "operationaldatas"):
            v, day = r.get("value"), str(r.get("periodFrom") or "")[:10]
            if v is None or not day:
                continue
            unit = str(r.get("unit") or "kWh/d").lower()
            v = float(v) * (1000.0 if unit.startswith("mwh") else 1.0)   # store as kWh/d before converting
            out[day] = out.get(day, 0.0) + v
        a = b + dt.timedelta(days=1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args(argv)
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    full = a.full or not old
    today = dt.date.today()
    d0 = FROM_FULL if full else (today - dt.timedelta(days=120)).isoformat()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    try:
        pts = lng_points()
    except Exception as e:   # noqa: BLE001
        print(f"ENTSOG not reachable ({e}); keeping the existing file.", file=sys.stderr)
        return 0
    print(f"{len(pts)} LNG entry points: " + "; ".join(f"{c} {p} ({o}) {l}" for c, o, p, l in pts))
    per_point, used = {}, []
    for cc, op, pk, label in pts:
        if pk in per_point:        # same physical point reported by another operator
            continue
        try:
            f = flows(op, pk, d0, d1)
        except Exception as e:     # noqa: BLE001
            print(f"  {cc} {pk} ({op}): {e}", file=sys.stderr)
            continue
        if not f:
            print(f"  {cc} {pk} ({op}) {label}: no data")
            continue
        per_point[pk] = (cc, f)
        used.append({"country": cc, "operator": op, "point": pk, "label": label})
        print(f"  {cc} {pk} ({op}) {label}: {len(f)} days, last {max(f)}")
    if not per_point:
        print("No flows found; keeping the existing file.", file=sys.stderr)
        return 0
    start = FROM_FULL if full else old["start"]
    days = (dt.date.fromisoformat(d1) - dt.date.fromisoformat(start)).days + 1
    series = {}
    for cc in COUNTRIES:
        arr = list(old["series"].get(cc, [])) if (old and not full) else []
        arr = (arr + [None] * days)[:days]
        tot = {}
        for c, f in per_point.values():
            if c == cc:
                for day, v in f.items():
                    tot[day] = tot.get(day, 0.0) + v
        for day, v in tot.items():
            i = (dt.date.fromisoformat(day) - dt.date.fromisoformat(start)).days
            if 0 <= i < days:
                arr[i] = round(v / 1e6, 2)   # kWh/d -> GWh/d
        series[cc] = arr
    doc = {"meta": {"source": "ENTSOG Transparency Platform, Physical Flow at LNG terminal entry points (https://transparency.entsog.eu)",
                    "unit": "GWh/d", "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "points": used},
           "start": start, "end": d1, "series": series}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    print(f"Wrote {OUT}: {start} to {d1}, " + ", ".join(f"{c} {sum(1 for v in series[c] if v is not None)} days" for c in COUNTRIES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
