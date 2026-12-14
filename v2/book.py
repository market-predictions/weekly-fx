"""The saved portfolio and one weekly step. Used by both the backfill and the weekly run,
so every week in the history is produced by exactly the same code.

state/portfolio.json   holdings after the latest week
state/history.csv      one row per week: value, cash, interest, returns, benchmark
state/valuations.csv   one row per currency per week: units × rate = value
state/trades.csv       every exchange, with its rule
state/interest.csv     every interest booking (the carry)
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from v2 import engine as E

FILES = {
    "history.csv": ["date", "nav_eur", "cash_eur", "invested_eur", "interest_eur", "costs_eur", "week_return_pct", "cum_return_pct",
                    "benchmark_index", "benchmark_week_return_pct", "benchmark_cum_return_pct", "source"],
    "valuations.csv": ["date", "ccy", "units", "per_eur", "fx_date", "value_eur"],
    "trades.csv": ["date", "side", "ccy", "units", "per_eur", "amount_eur", "cost_eur", "reason"],
    "interest.csv": ["date", "ccy", "balance", "rate_pct", "days", "interest", "interest_eur"],
}


def read(state: Path, name: str) -> list[dict]:
    p = state / name
    return list(csv.DictReader(p.open())) if p.exists() else []


def append(state: Path, name: str, rows: list[dict]) -> None:
    p = state / name
    new = not p.exists()
    with p.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FILES[name], extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)


def reset(state: Path) -> None:
    for name in FILES:
        (state / name).unlink(missing_ok=True)
    (state / "portfolio.json").unlink(missing_ok=True)


def load(state: Path) -> dict | None:
    p = state / "portfolio.json"
    return json.loads(p.read_text()) if p.exists() else None


def reason_str(r: dict) -> str:
    return r["why"] + (": " + ", ".join(f"{k}={v}" for k, v in r.get("params", {}).items()) if r.get("params") else "")


def step(m: E.Market, pol: dict, currencies: list[dict], state: Path, d: str, source: str) -> dict:
    """Book interest since the last week, decide, trade, value, save. Returns what happened."""
    port = load(state)
    hist = read(state, "history.csv")
    if port is None:  # first week: the starting capital in euro
        units, cash, prev = {}, float(pol["starting_capital_eur"]), None
        interest_rows = []
        b_idx, prev_nav = 100.0, cash
    else:
        prev = hist[-1]
        units = {p["ccy"]: float(p["units"]) for p in port["positions"]}
        cash = float(port["cash_eur"])
        units, cash, interest_rows = E.accrue(m, units, cash, prev["date"], d)
        rb = m.rate(m.base, prev["date"]) or 0.0
        b_idx = round(float(prev["benchmark_index"]) * (1 + rb / 100 * E.days_between(prev["date"], d) / m.dc), 6)
        prev_nav = float(prev["nav_eur"])
    units_before, cash_before = dict(units), cash
    sc = E.scan(m, currencies, pol, d)
    dec = E.decide(m, d, units, cash, pol, sc)
    units, cash = E.apply(units, cash, dec.trades)
    if cash < 0:
        raise SystemExit(f"RUN_BLOCKED: negative euro cash {cash} on {d}")
    vals = [{"date": d, "ccy": c, "units": u, "per_eur": m.fx(c, d, 7), "fx_date": m.fx_date(c, d),
             "value_eur": round(u / m.fx(c, d, 7), 2)} for c, u in sorted(units.items())]
    invested = round(sum(v["value_eur"] for v in vals), 2)
    v = round(cash + invested, 2)
    start_nav = float(hist[0]["nav_eur"]) if hist else v
    row = {"date": d, "nav_eur": v, "cash_eur": cash, "invested_eur": invested,
           "interest_eur": round(sum(r["interest_eur"] for r in interest_rows), 2),
           "costs_eur": round(sum(t["cost_eur"] for t in dec.trades), 2),
           "week_return_pct": round((v / prev_nav - 1) * 100, 4) if prev else 0.0,
           "cum_return_pct": round((v / start_nav - 1) * 100, 4) if hist else 0.0,
           "benchmark_index": b_idx,
           "benchmark_week_return_pct": round((b_idx / float(prev["benchmark_index"]) - 1) * 100, 4) if prev else 0.0,
           "benchmark_cum_return_pct": round((b_idx / 100.0 - 1) * 100, 4), "source": source}
    append(state, "interest.csv", interest_rows)
    append(state, "trades.csv", [{"date": d, "side": t["side"], "ccy": t["id"], "units": t["units"], "per_eur": t["per_eur"],
                                  "amount_eur": t["amount_eur"], "cost_eur": t["cost_eur"], "reason": reason_str(t["reason"])} for t in dec.trades])
    append(state, "valuations.csv", vals)
    append(state, "history.csv", [row])
    (state / "portfolio.json").write_text(json.dumps({
        "as_of": d, "track_record_start": (port or {}).get("track_record_start", d), "base_currency": "EUR",
        "cash_eur": cash, "nav_eur": v, "positions": [{"ccy": c, "units": u} for c, u in sorted(units.items())],
    }, indent=1) + "\n")
    return {"scan": sc, "decision": dec, "units_before": units_before, "cash_before": cash_before,
            "units_after": units, "cash_after": cash, "interest": interest_rows, "row": row}


def replay(state: Path, starting_capital: float) -> list[str]:
    """Rebuild every week from the ledgers alone and compare with what was saved. Returns problems."""
    hist = read(state, "history.csv")
    def by(name: str) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {h["date"]: [] for h in hist}
        for r in read(state, name):
            out.setdefault(r["date"], []).append(r)
        return out
    tr, it, va = by("trades.csv"), by("interest.csv"), by("valuations.csv")
    units: dict[str, float] = {}
    cash = starting_capital
    bad = []
    for h in hist:
        d = h["date"]
        for r in it[d]:
            if r["ccy"] == "EUR":
                cash = round(cash + float(r["interest"]), 2)
            else:
                units[r["ccy"]] = round(units.get(r["ccy"], 0) + float(r["interest"]), 2)
        for t in tr[d]:
            sgn = 1 if t["side"] == "buy" else -1
            units[t["ccy"]] = round(units.get(t["ccy"], 0) + sgn * float(t["units"]), 2)
            cash = round(cash - sgn * float(t["amount_eur"]) - float(t["cost_eur"]), 2)
        units = {c: u for c, u in units.items() if abs(u) >= 0.005}
        saved = {v["ccy"]: float(v["units"]) for v in va[d]}
        if {c: round(u, 2) for c, u in units.items()} != saved:
            bad.append(f"{d}: units {units} != saved {saved}")
        if abs(cash - float(h["cash_eur"])) > 0.005:
            bad.append(f"{d}: cash {cash} != saved {h['cash_eur']}")
        value = round(cash + sum(round(float(v["units"]) / float(v["per_eur"]), 2) for v in va[d]), 2)
        if abs(value - float(h["nav_eur"])) > 0.005:
            bad.append(f"{d}: units × rate + cash = {value} != saved value {h['nav_eur']}")
    return bad
