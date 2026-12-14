"""Market rate expectations per currency, from free official data (monthly).

The 3-month interbank rate prices the policy rate the market expects over the next
three months. So 3-month rate − policy rate > 0 means the market expects hikes,
< 0 means cuts. Sources: OECD (Main Economic Indicators, dataset FINMARK), with
FRED's copy of the same OECD series as fallback. Monthly averages, published with a
lag: a month is used only from `PUBLICATION_LAG_DAYS` after its end (no look-ahead).
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

import requests

UA = {"User-Agent": "Mozilla/5.0 (weekly-fx v2)"}
PUBLICATION_LAG_DAYS = 45
OECD_AREA = {"EUR": "EA20", "USD": "USA", "GBP": "GBR", "JPY": "JPN", "CHF": "CHE", "AUD": "AUS",
             "CAD": "CAN", "NZD": "NZL", "SEK": "SWE", "NOK": "NOR", "MXN": "MEX"}
FRED_CODE = {"EUR": "EZ", "USD": "US", "GBP": "GB", "JPY": "JP", "CHF": "CH", "AUD": "AU",
             "CAD": "CA", "NZD": "NZ", "SEK": "SE", "NOK": "NO", "MXN": "MX"}


def oecd(start: date) -> tuple[dict[str, dict[str, float]], str | None]:
    """{ccy: {YYYY-MM: 3-month rate %}} from the OECD SDMX API."""
    url = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/all"
    out: dict[str, dict[str, float]] = {c: {} for c in OECD_AREA}
    try:
        r = requests.get(url, params={"startPeriod": start.strftime("%Y-%m"), "dimensionAtObservation": "AllDimensions",
                                      "format": "csvfile"}, headers=UA, timeout=180)
        if r.status_code != 200:
            return out, f"oecd http_{r.status_code}"
        rev = {v: k for k, v in OECD_AREA.items()}
        for row in csv.DictReader(io.StringIO(r.text)):
            if row.get("FREQ") == "M" and row.get("MEASURE") == "IR3TIB" and row.get("REF_AREA") in rev and row.get("OBS_VALUE"):
                out[rev[row["REF_AREA"]]][row["TIME_PERIOD"][:7]] = float(row["OBS_VALUE"])
        return out, None
    except Exception as exc:
        return out, f"oecd {type(exc).__name__}: {exc}"


def fred(start: date) -> tuple[dict[str, dict[str, float]], str | None]:
    out: dict[str, dict[str, float]] = {c: {} for c in FRED_CODE}
    errs = []
    for c, cc in FRED_CODE.items():
        try:
            r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": f"IR3TIB01{cc}M156N", "cosd": start.isoformat()},
                             headers=UA, timeout=60)
            for row in csv.reader(io.StringIO(r.text)):
                if len(row) == 2 and row[1] not in ("", ".") and row[0][:1].isdigit():
                    out[c][row[0][:7]] = float(row[1])
        except Exception as exc:
            errs.append(f"{c} {type(exc).__name__}")
    return out, ("fred " + ", ".join(errs)) if errs else None


def fetch(start: date) -> tuple[dict[str, dict[str, float]], list[str]]:
    """OECD first; per currency, FRED where OECD has nothing."""
    a, e1 = oecd(start)
    problems = [e1] if e1 else []
    if any(not a[c] for c in a):
        b, e2 = fred(start)
        if e2:
            problems.append(e2)
        for c in a:
            if not a[c] and b.get(c):
                a[c] = b[c]
    problems += [f"no 3-month rate for {c}" for c in a if not a[c]]
    return a, problems


def usable(series: dict[str, float], d: str) -> tuple[str, float] | None:
    """Latest monthly value that was published by date d."""
    cutoff = (date.fromisoformat(d) - timedelta(days=PUBLICATION_LAG_DAYS)).strftime("%Y-%m")
    ms = [m for m in series if m < cutoff]  # month m ends before d - lag
    if not ms:
        return None
    m = max(ms)
    return m, series[m]


if __name__ == "__main__":
    s, p = fetch(date(2005, 1, 1))
    print("PROBLEMS", p)
    for c, x in s.items():
        print(f"EXPECT {c}: {len(x)} months, first {min(x) if x else None}, last {max(x) if x else None} = {x[max(x)] if x else None}")
    o, e = oecd(date(2024, 1, 1))
    print("OECD_ONLY", e, {c: (max(v) if v else None) for c, v in o.items()})
    f, e = fred(date(2024, 1, 1))
    print("FRED_ONLY", e, {c: (max(v) if v else None) for c, v in f.items()})
