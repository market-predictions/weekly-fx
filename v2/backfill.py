"""Start (or restart) the portfolio: compute every week from policy.yml's track_record_start
up to the latest Wednesday with the same code as the weekly run, then build that week's
report (not sent). Replaces any saved state.

  python -m v2.backfill            fetch data, rebuild state, write evidence/report_<date>/
  V2_OFFLINE=1                     use the saved state/fx.csv and rates.csv (no fetch)
  V2_LAST=YYYY-MM-DD               stop at this Wednesday instead of the latest one
"""
from __future__ import annotations

import os
from datetime import date, timedelta

from v2 import book as B
from v2 import market
from v2 import run_weekly as W


def wednesdays(a: date, b: date) -> list[str]:
    d = a + timedelta(days=(2 - a.weekday()) % 7)
    out = []
    while d <= b:
        out.append(d.isoformat())
        d += timedelta(days=7)
    return out


def run(state=W.STATE, last: str | None = None, out_root=None) -> dict:
    m, pol, uni = W.load(state)
    start = date.fromisoformat(pol["track_record_start"])
    last = last or os.environ.get("V2_LAST") or W.report_date()
    if os.environ.get("V2_OFFLINE") != "1":
        problems = market.fetch(start - timedelta(days=800), state, keep_from=start - timedelta(days=800))
        market.fetch_expect(state, date.fromisoformat(last) - timedelta(days=430))
        if problems:
            raise SystemExit("BACKFILL_BLOCKED: " + "; ".join(problems))
        m, pol, uni = W.load(state)
    weeks = wednesdays(start, date.fromisoformat(last))
    blockers = W.data_blockers(m, pol, uni, weeks[-1], [])
    if blockers:
        raise SystemExit("BACKFILL_BLOCKED: " + "; ".join(blockers))
    B.reset(state)
    step = None
    for d in weeks:
        step = B.step(m, pol, uni["currencies"], state, d, "backfill")
    print(f"BACKFILL {weeks[0]} → {weeks[-1]}: {len(weeks)} weeks, value {step['row']['nav_eur']}", flush=True)
    out = (out_root or (W.ROOT / "evidence")) / f"report_{weeks[-1].replace('-', '')}"
    W.report(m, pol, uni, state, step, out, {"source": "backfill (not sent)"})
    print(f"REPORT {out}")
    return step


if __name__ == "__main__":
    run()
