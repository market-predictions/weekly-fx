"""Rule research: a small grid of candidate rules, fixed before looking at results,
chosen on 2007–2016 only and then tested once on 2017–2026. Writes evidence/research_rules.json.

Choice criterion (fixed in advance): the highest return per unit of risk on the training
period (excess return over euro cash / volatility), among candidates whose largest fall
on the training period stays above −25%.
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
from datetime import date
from pathlib import Path

from v2 import book as B
from v2 import market
from v2 import run_weekly as W
from v2.backfill import wednesdays
from v2.simulate import SPLIT, period

GRID = [  # (label, long slots, long weight each, carry weight, short slots, short weight each) — fixed before running
    # round 1 (long only)
    ("4x12 mix", 4, 0.12, 0.5, 0, 0.0),
    ("4x20 mix", 4, 0.20, 0.5, 0, 0.0),
    ("4x25 mix", 4, 0.25, 0.5, 0, 0.0),
    ("3x33 mix", 3, 0.33, 0.5, 0, 0.0),
    ("4x25 carry", 4, 0.25, 1.0, 0, 0.0),
    ("4x25 momentum", 4, 0.25, 0.0, 0, 0.0),
    ("3x33 carry", 3, 0.33, 1.0, 0, 0.0),
    ("3x33 momentum", 3, 0.33, 0.0, 0, 0.0),
    # round 2 (2026-12-14, owner allowed borrowing currencies): long-short, gross exposure at most 2x
    ("3L3S x33 mix", 3, 0.33, 0.5, 3, 0.33),
    ("3L3S x33 carry", 3, 0.33, 1.0, 3, 0.33),
    ("3L3S x33 momentum", 3, 0.33, 0.0, 3, 0.33),
    ("3L3S x20 mix", 3, 0.20, 0.5, 3, 0.20),
    ("2L2S x25 mix", 2, 0.25, 0.5, 2, 0.25),
    # round 3 (2026-12-14, owner: anticipate central-bank policy): add money-market expectations
    # (v2/expectations.py: OECD 3-month rates, used only 45 days after month end) to the current 3x33 rules
    ("3x33 +exp level", 3, 0.33, 0.5, 0, 0.0, {"level": 1 / 3}),
    ("3x33 +exp change", 3, 0.33, 0.5, 0, 0.0, {"change": 1 / 3}),
    ("3x33 +exp both", 3, 0.33, 0.5, 0, 0.0, {"level": 0.25, "change": 0.25}),
    ("3x33 momentum+exp change", 3, 0.33, 0.0, 0, 0.0, {"change": 0.5}),
]
MAX_DD_TRAIN = -25.0


def sharpe(p: dict) -> float | None:
    if not p:
        return None
    ex = p["portfolio"]["ann_return_pct"] - p["benchmark"]["ann_return_pct"]
    return round(ex / p["portfolio"]["ann_vol_pct"], 3) if p["portfolio"]["ann_vol_pct"] else None


def run(fetch_from: str = "2005-01-01", start: str = "2007-01-03") -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="fx_research_"))
    try:
        data = tmp / "data"
        problems = market.fetch(date.fromisoformat(fetch_from), data)
        m, pol0, uni = W.load(data)
        last = max(max(s) for s in m.fx_dates.values())
        weeks = wednesdays(date.fromisoformat(start), date.fromisoformat(last))
        rows = []
        from v2 import expectations as X
        m.expect, xp = X.fetch(date.fromisoformat(fetch_from))
        problems = problems + xp
        for label, n, w, cw, ns, ws, *rest in GRID:
            pol = copy.deepcopy(pol0)
            pol["slots"]["count"], pol["slots"]["weight_each"], pol["scoring"]["carry_weight"] = n, w, cw
            pol["shorts"] = {"count": ns, "weight_each": ws}
            pol["scoring"]["expectation_weights"] = rest[0] if rest else {}
            st = tmp / label.replace(" ", "_")
            st.mkdir()
            for d in weeks:
                B.step(m, pol, uni["currencies"], st, d, "research")
            hist = B.read(st, "history.csv")
            tr, te = period(hist, hist[0]["date"], SPLIT), period(hist, SPLIT, hist[-1]["date"])
            rows.append({"label": label, "slots": n, "weight_each": w, "carry_weight": cw, "short_slots": ns, "short_weight_each": ws, "expectation_weights": rest[0] if rest else {},
                         "train": tr, "test": te, "train_ratio": sharpe(tr), "test_ratio": sharpe(te),
                         "whole": period(hist, hist[0]["date"], hist[-1]["date"])})
            print(f"RESEARCH {label}: train {tr['portfolio']} ratio {sharpe(tr)} | test {te['portfolio']} ratio {sharpe(te)}", flush=True)
        ok = [r for r in rows if r["train"]["portfolio"]["max_drawdown_pct"] > MAX_DD_TRAIN and r["train_ratio"] is not None]
        chosen = max(ok, key=lambda r: r["train_ratio"])["label"] if ok else None
        result = {"criterion": __doc__.strip().splitlines()[-2:], "split": SPLIT, "data_problems": problems,
                  "benchmark_train": rows[0]["train"]["benchmark"], "benchmark_test": rows[0]["test"]["benchmark"],
                  "chosen_on_train": chosen, "candidates": rows}
        out = W.ROOT / "evidence" / "research_rules.json"
        out.write_text(json.dumps(result, indent=1) + "\n")
        print("CHOSEN " + str(chosen), flush=True)
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run()
