"""The weekly run: data → checks → interest → decision → new state → report → delivery.

Atomic by construction: this script only changes files in the checkout; the workflow
commits them only if the whole run (including delivery) succeeded. A failed run leaves
the saved state untouched and can simply be rerun; a second run for the same week does nothing.

Environment:
  V2_REPORT_DATE   override the report date (YYYY-MM-DD, a Wednesday)
  V2_DRY_RUN=1     do everything except sending email
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from v2 import book as B
from v2 import engine as E
from v2 import mailer, market
from v2 import narrate as N
from v2 import render as R
from v2 import sources as S
from v2.facts import build

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
NO_FIX = {"01-01", "05-01", "12-25", "12-26"}  # TARGET holidays: the ECB publishes no reference rate


def report_date() -> str:
    if os.environ.get("V2_REPORT_DATE"):
        return os.environ["V2_REPORT_DATE"]
    now = datetime.now(timezone.utc)
    d = now.date() - timedelta(days=(now.weekday() - 2) % 7)  # latest Wednesday
    if d == now.date() and now.hour < 16:  # the ECB publishes around 15:00 UTC
        d -= timedelta(days=7)
    return d.isoformat()


def load(state: Path = STATE) -> tuple[E.Market, dict, dict]:
    pol = yaml.safe_load((ROOT / "policy.yml").read_text())
    uni = yaml.safe_load((ROOT / "universe.yml").read_text())
    m = E.Market(market.load_fx(state), market.load_rates(state), "EUR", pol["execution"]["day_count"])
    m.expect = market.load_expect(state)
    return m, pol, uni


def data_blockers(m: E.Market, pol: dict, uni: dict, d: str, held: list[str]) -> list[str]:
    out = []
    exact = d[5:] not in NO_FIX
    for c in [x["id"] for x in uni["currencies"]]:
        fd = m.fx_date(c, d)
        if fd is None or (exact and fd != d) or m.fx(c, d, pol["data"]["max_fx_staleness_days"]) is None:
            out.append(f"{c}: no ECB reference rate for {d} (latest {fd})")
    for c in set(held) | {"EUR"}:
        lo = m.rate_last_obs(c)
        if lo is None or (date.fromisoformat(d) - date.fromisoformat(min(lo, d))).days > pol["data"]["max_rate_staleness_days"]:
            out.append(f"{c}: policy rate not confirmed since {lo}")
    return out


def cross_check(m: E.Market, pol: dict, uni: dict, d: str) -> tuple[dict, list[str]]:
    status, blockers = {}, []
    tol = pol["data"]["crosscheck_tolerance_pct"]
    for c in [x["id"] for x in uni["currencies"]]:
        y, err = S.yahoo_fx(c, date.fromisoformat(d) - timedelta(days=7), date.fromisoformat(d))
        p, v = m.fx(c, d), y.get(m.fx_date(c, d) or "")
        if v is None:
            status[c] = f"unverified ({err or 'no Yahoo close'})"
        elif abs(p - v) / p * 100 > tol:
            status[c] = "disagreement"
            blockers.append(f"{c}: ECB {p} vs Yahoo {v:.6g} (> {tol}%)")
        else:
            status[c] = "verified"
    return status, blockers


def report(m: E.Market, pol: dict, uni: dict, state: Path, step: dict, out: Path, extra: dict | None = None) -> tuple[dict, dict, dict]:
    """facts → commentary → PDFs → checks. Raises if a check fails."""
    out.mkdir(parents=True, exist_ok=True)
    facts = build(m, pol, uni, state, step)
    facts.update(extra or {})
    (out / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False))
    commentary = N.narrate(facts)
    (out / "commentary.json").write_text(json.dumps(commentary, indent=1, ensure_ascii=False))
    rendered = R.render(facts, commentary, out)
    problems = [p for r in rendered.values() for p in r["problems"]]
    problems += B.replay(state, float(pol["starting_capital_eur"]))
    checks = {"report_date": facts["report_date"], "commentary_source": commentary["source"], "commentary_problems": commentary["problems"],
              "render": {k: {"pages": v["pages"], "problems": v["problems"], "warnings": v.get("warnings", [])} for k, v in rendered.items()}, **(extra or {})}
    (out / "checks.json").write_text(json.dumps(checks, indent=1, ensure_ascii=False))
    if problems:
        raise SystemExit("RUN_BLOCKED: report checks failed: " + "; ".join(problems[:10]))
    return facts, commentary, rendered


def main() -> None:
    d = report_date()
    dry = os.environ.get("V2_DRY_RUN") == "1"
    print(f"RUN report_date={d} dry_run={dry} delivery_mode={mailer.mode()}", flush=True)
    hist = B.read(STATE, "history.csv")
    if not hist:
        raise SystemExit("RUN_BLOCKED: no saved portfolio; run python -m v2.backfill first")
    if any(h["date"] == d for h in hist):
        print(f"ALREADY_DONE {d}: state already contains this week; nothing to do")
        return
    if hist[-1]["date"] > d:
        raise SystemExit(f"RUN_BLOCKED: report date {d} is older than saved state {hist[-1]['date']}")
    if (date.fromisoformat(d) - date.fromisoformat(hist[-1]["date"])).days > 7:
        raise SystemExit(f"RUN_BLOCKED: a week is missing between {hist[-1]['date']} and {d}; run the backfill for the missing weeks")

    problems = market.fetch(date.fromisoformat(d) - timedelta(days=800), STATE, keep_from=date.fromisoformat(d) - timedelta(days=800))
    market.fetch_expect(STATE, date.fromisoformat(d) - timedelta(days=900))
    m, pol, uni = load()
    held = [p["ccy"] for p in B.load(STATE)["positions"]]
    blockers = data_blockers(m, pol, uni, d, held)
    if blockers:
        raise SystemExit("RUN_BLOCKED: " + "; ".join(blockers) + (f" (fetch: {'; '.join(problems)})" if problems else ""))
    status, blockers = cross_check(m, pol, uni, d)
    print("CROSS_CHECK " + json.dumps(status), flush=True)
    if blockers:
        raise SystemExit("RUN_BLOCKED: " + "; ".join(blockers))

    step = B.step(m, pol, uni["currencies"], STATE, d, "weekly_run")
    print(f"STATE_SAVED nav={step['row']['nav_eur']} trades={len(step['decision'].trades)} deferred={len(step['decision'].deferred)}", flush=True)
    out = ROOT / "evidence" / f"report_{d.replace('-', '')}"
    facts, commentary, rendered = report(m, pol, uni, STATE, step, out, {"price_checks": status})
    delivery = mailer.deliver(facts, commentary, {k: Path(v["pdf"]) for k, v in rendered.items()}, dry_run=dry, warnings=[f"{k.upper()}: {w}" for k, v in rendered.items() for w in v.get("warnings", [])])
    (out / "delivery.json").write_text(json.dumps(delivery, indent=1))
    print(f"RUN_OK {d}")


if __name__ == "__main__":
    main()
