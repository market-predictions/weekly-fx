"""Refresh the saved market data: state/fx.csv (ECB) and state/rates.csv (BIS).

fx.csv     ccy,date,per_eur          one row per ECB fixing (units of ccy per 1 EUR)
rates.csv  ccy,date,rate_pct         policy rate change points, plus each currency's
                                     latest observation (so its freshness is visible)
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

import yaml

from v2 import sources as S

ROOT = Path(__file__).resolve().parent


def universe() -> tuple[dict, list[dict]]:
    u = yaml.safe_load((ROOT / "universe.yml").read_text())
    return u["base"], u["currencies"]


def load_fx(state: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    p = state / "fx.csv"
    if p.exists():
        for r in csv.DictReader(p.open()):
            out.setdefault(r["ccy"], {})[r["date"]] = float(r["per_eur"])
    return out


def load_rates(state: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    p = state / "rates.csv"
    if p.exists():
        for r in csv.DictReader(p.open()):
            out.setdefault(r["ccy"], {})[r["date"]] = float(r["rate_pct"])
    return out


def load_expect(state: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    p = state / "expect.csv"
    if p.exists():
        for r in csv.DictReader(p.open()):
            out.setdefault(r["ccy"], {})[r["month"]] = float(r["rate3m_pct"])
    return out


def fetch_expect(state: Path, start: date) -> list[str]:
    """Monthly 3-month money-market rates (OECD) → state/expect.csv. Report context only: never blocks a run."""
    from v2 import expectations as X
    new, problems = X.fetch(start)
    old = load_expect(state)
    with (state / "expect.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ccy", "month", "rate3m_pct"])
        for c in sorted(set(old) | set(new)):
            merged = {**old.get(c, {}), **new.get(c, {})}
            for mo in sorted(merged):
                if mo >= start.strftime("%Y-%m"):
                    w.writerow([c, mo, merged[mo]])
    print(f"EXPECTATIONS last={ {c: max(v) for c, v in new.items() if v} } problems={problems}", flush=True)
    return problems


def compress(series: dict[str, float]) -> dict[str, float]:
    """Keep only the dates where the rate changes, plus the latest observation."""
    out, last = {}, None
    ds = sorted(series)
    for d in ds:
        if series[d] != last:
            out[d] = series[d]
            last = series[d]
    if ds:
        out[ds[-1]] = series[ds[-1]]
    return out


def save(state: Path, fx: dict, rates: dict) -> None:
    state.mkdir(parents=True, exist_ok=True)
    with (state / "fx.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ccy", "date", "per_eur"])
        for c in sorted(fx):
            for d in sorted(fx[c]):
                w.writerow([c, d, f"{fx[c][d]:.6f}".rstrip("0").rstrip(".")])
    with (state / "rates.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ccy", "date", "rate_pct"])
        for c in sorted(rates):
            for d, v in sorted(compress(rates[c]).items()):
                w.writerow([c, d, v])


def fetch(start: date, state: Path, keep_from: date | None = None) -> list[str]:
    """Fetch from `start`, merge with saved data, save. Returns problems (empty = ok)."""
    base, cur = universe()
    ccys = [c["id"] for c in cur]
    fx, rates = load_fx(state), load_rates(state)
    problems = []
    new_fx, err = S.ecb_fx(ccys, start)
    if err:
        problems.append(err)
    for c in ccys:
        if not new_fx.get(c):
            problems.append(f"ECB: no rates for {c}")
        fx.setdefault(c, {}).update(new_fx.get(c, {}))
    area = {x["bis"]: x["id"] for x in cur + [base]}
    # fetch rates from a year before `start` so the rate in force on `start` is known
    new_r, err = S.bis_policy_rates(list(area), start - timedelta(days=400))
    if err:
        problems.append("BIS: " + err)
    for a, series in new_r.items():
        c = area[a]
        merged = {**rates.get(c, {}), **series}
        rates[c] = merged
        if not series:
            problems.append(f"BIS: no policy rate for {c}")
    # The euro rate comes from the ECB itself: BIS can lag an ECB decision by days, which left the
    # December 2026 hike out of the FX report while the ETF reports showed it (review 2026-12-30).
    # On a failure the BIS value stays, so the run never stops on this.
    dfr, err = S.ecb_deposit_rate(start - timedelta(days=400))
    if err:
        problems.append(err)
    if dfr:
        rates[base["id"]] = {**rates.get(base["id"], {}), **dfr}
    if keep_from:
        k = keep_from.isoformat()
        fx = {c: {d: v for d, v in s.items() if d >= k} for c, s in fx.items()}
    save(state, fx, rates)
    print(f"MARKET fx_last={max((max(s) for s in fx.values() if s), default=None)} "
          f"rates_last={ {c: max(s) for c, s in rates.items() if s} } problems={problems}", flush=True)
    return problems


def main() -> None:
    import os
    state = ROOT / "state"
    start = date.today() - timedelta(days=int(os.environ.get("V2_FETCH_DAYS", "800")))
    fetch(start, state, keep_from=start)


if __name__ == "__main__":
    main()
