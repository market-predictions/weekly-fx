"""Historical test of policy.yml: the same weekly code run over a long history, in a scratch
directory (the saved state is never touched). Writes evidence/simulation.json.

Read it as a check on the rules' behaviour (turnover, drawdowns, the role of interest),
not as a forecast: the universe and rules were chosen in 2026, with hindsight.

  python -m v2.simulate                 fetch from 2005 and run from 2007
"""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date
from pathlib import Path

from v2 import book as B
from v2 import engine as E
from v2 import market
from v2 import run_weekly as W
from v2.backfill import wednesdays

SPLIT = "2016-12-31"  # rules were not tuned on either part; the split shows whether results are stable


def period(hist: list[dict], a: str, b: str) -> dict:
    h = [x for x in hist if a <= x["date"] <= b]
    if len(h) < 3:
        return {}
    p = E.stats([float(x["nav_eur"]) for x in h])
    bm = E.stats([float(x["benchmark_index"]) for x in h])
    return {"from": h[0]["date"], "to": h[-1]["date"], "portfolio": p, "benchmark": bm,
            "excess_ann_return_pts": round(p["ann_return_pct"] - bm["ann_return_pct"], 2)}


def run(fetch_from: str = "2005-01-01", start: str = "2007-01-03") -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="fx_sim_"))
    try:
        state = tmp / "state"
        problems = market.fetch(date.fromisoformat(fetch_from), state)
        m, pol, uni = W.load(state)
        last = max(max(s) for s in m.fx_dates.values())
        for d in wednesdays(date.fromisoformat(start), date.fromisoformat(last)):
            B.step(m, pol, uni["currencies"], state, d, "simulation")
        hist = B.read(state, "history.csv")
        trades = B.read(state, "trades.csv")
        interest = B.read(state, "interest.csv")
        changes = {}
        for t in trades:
            if not t["reason"].startswith("resize"):
                changes[t["date"]] = changes.get(t["date"], 0) + 1
        years = len(hist) / 52.18
        result = {
            "note": "Same code as the weekly run. Hindsight: universe and rules chosen in 2026.",
            "data_problems": problems,
            "whole": period(hist, hist[0]["date"], hist[-1]["date"]),
            "before_split": period(hist, hist[0]["date"], SPLIT),
            "after_split": period(hist, SPLIT, hist[-1]["date"]),
            "interest_eur": round(sum(float(i["interest_eur"]) for i in interest if i["ccy"] != "EUR"), 2),
            "costs_eur": round(sum(float(t["cost_eur"]) for t in trades), 2),
            "currency_changes_per_year": round(sum(changes.values()) / years, 1),
            "max_changes_in_a_week": max(changes.values(), default=0),
            "replay_problems": B.replay(state, float(pol["starting_capital_eur"]))[:5],
            "weeks_by_currency": {c: sum(1 for v in B.read(state, "valuations.csv") if v["ccy"] == c) for c in [x["id"] for x in uni["currencies"]]},
        }
        out = W.ROOT / "evidence" / "simulation.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1) + "\n")
        print("SIMULATION " + json.dumps(result), flush=True)
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run()
