"""Free data sources for Weekly FX v2. Fetchers never raise for data problems:
they return what they got plus an error string, so callers decide.

- ECB euro reference rates (official, units of currency per 1 EUR, ~16:00 CET)
- BIS central-bank policy rates (dataset WS_CBPOL, daily)
- ECB deposit facility rate from the ECB Data Portal (the euro rate, current to the day;
  the BIS series can lag an ECB decision by days)
- Yahoo Finance FX closes, only as an independent cross-check of the ECB rate
"""
from __future__ import annotations

import csv
import io
import time
import zipfile
from datetime import date, datetime, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (weekly-fx v2)"}
TIMEOUT = 60


def _get(url: str, **kw) -> requests.Response:
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=TIMEOUT, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"http_{r.status_code}"
                time.sleep(5 * (attempt + 1))
                continue
            return r
        except requests.RequestException as exc:
            last = type(exc).__name__
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(last or "request failed")


def ecb_fx(ccys: list[str], start: date) -> tuple[dict[str, dict[str, float]], str | None]:
    """{ccy: {date: units per EUR}} from the ECB Data Portal."""
    url = f"https://data-api.ecb.europa.eu/service/data/EXR/D.{'+'.join(ccys)}.EUR.SP00.A"
    out: dict[str, dict[str, float]] = {c: {} for c in ccys}
    try:
        r = _get(url, params={"startPeriod": start.isoformat(), "format": "csvdata"})
        if r.status_code != 200:
            return out, f"ecb http_{r.status_code}"
        for row in csv.DictReader(io.StringIO(r.text)):
            v = row.get("OBS_VALUE")
            if row.get("CURRENCY") in out and v not in (None, "", "NaN"):
                out[row["CURRENCY"]][row["TIME_PERIOD"]] = float(v)
    except Exception as exc:
        return out, f"ecb {type(exc).__name__}: {exc}"
    return out, None


def _bis_rows(text: str, areas: set[str], start: str) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {a: {} for a in areas}
    rd = csv.DictReader(io.StringIO(text))
    for row in rd:
        # API csv and bulk flat file both carry these columns (sometimes as "CODE:Label")
        g = {k.split(":")[0].strip(): (v or "").split(":")[0].strip() for k, v in row.items() if k}
        area, freq, tp, v = g.get("REF_AREA"), g.get("FREQ"), g.get("TIME_PERIOD"), g.get("OBS_VALUE")
        if area in out and freq == "D" and tp and tp >= start and v not in ("", "NaN", None):
            out[area][tp[:10]] = float(v)
    return out


def bis_policy_rates(areas: list[str], start: date) -> tuple[dict[str, dict[str, float]], str | None]:
    """{bis_area: {date: policy rate %}} — tries the BIS SDMX API, then the bulk flat file."""
    want = set(areas)
    errors = []
    try:
        url = f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{'+'.join(sorted(want))}/all"
        r = _get(url, params={"startPeriod": start.isoformat(), "format": "csv"})
        if r.status_code == 200 and "OBS_VALUE" in r.text[:2000]:
            got = _bis_rows(r.text, want, start.isoformat())
            if all(got[a] for a in want):
                return got, None
            errors.append("api: missing " + ",".join(a for a in sorted(want) if not got[a]))
        else:
            errors.append(f"api http_{r.status_code}")
    except Exception as exc:
        errors.append(f"api {type(exc).__name__}")
    try:
        r = _get("https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip")
        if r.status_code != 200:
            return {a: {} for a in want}, "; ".join(errors + [f"bulk http_{r.status_code}"])
        z = zipfile.ZipFile(io.BytesIO(r.content))
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        got = _bis_rows(z.read(name).decode("utf-8-sig"), want, start.isoformat())
        missing = [a for a in sorted(want) if not got[a]]
        return got, ("; ".join(errors + ["bulk: missing " + ",".join(missing)]) if missing else None)
    except Exception as exc:
        return {a: {} for a in want}, "; ".join(errors + [f"bulk {type(exc).__name__}: {exc}"])


def ecb_deposit_rate(start: date) -> tuple[dict[str, float], str | None]:
    """{date: ECB deposit facility rate %} from the ECB Data Portal (series FM.D.U2.EUR.4F.KR.DFR.LEV)."""
    try:
        r = _get("https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV",
                 params={"startPeriod": start.isoformat(), "format": "csvdata"})
        if r.status_code != 200:
            return {}, f"ECB deposit rate http_{r.status_code}"
        out = {row["TIME_PERIOD"][:10]: float(row["OBS_VALUE"]) for row in csv.DictReader(io.StringIO(r.text))
               if row.get("OBS_VALUE") not in (None, "", "NaN") and row.get("TIME_PERIOD")}
        return out, (None if out else "ECB deposit rate: no observations")
    except Exception as exc:
        return {}, f"ECB deposit rate {type(exc).__name__}"


def yahoo_fx(ccy: str, start: date, end: date) -> tuple[dict[str, float], str | None]:
    """{date: units of ccy per EUR} from Yahoo (symbol EURxxx=X)."""
    sym = f"EUR{ccy}=X"
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    p2 = int(datetime(end.year, end.month, end.day, 23, 59, tzinfo=timezone.utc).timestamp())
    err = None
    for host in ("query1", "query2"):
        try:
            r = _get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}",
                     params={"period1": p1, "period2": p2, "interval": "1d"})
            if r.status_code != 200:
                err = f"http_{r.status_code}"
                continue
            res = ((r.json().get("chart") or {}).get("result") or [None])[0]
            if not res:
                err = "no_result"
                continue
            off = int((res.get("meta") or {}).get("gmtoffset") or 0)
            closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            out = {}
            for t, v in zip(res.get("timestamp") or [], closes):
                if v is not None:
                    out[datetime.fromtimestamp(t + off, tz=timezone.utc).date().isoformat()] = float(v)
            return out, None
        except Exception as exc:
            err = type(exc).__name__
    return {}, err
