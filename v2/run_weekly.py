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


def radar_context(m: E.Market, pol: dict, uni: dict, facts: dict, d: str) -> dict:
    """What the Kansenradar (v2/thesis.py) needs from this report: the currencies, how to measure them, the regime.
    A currency's return = its deposit (exchange rate + its policy rate) in euro; the yardstick EUR = a euro deposit at the ECB rate."""
    import bisect
    sc = E.scan(m, uni["currencies"], pol, d)
    held = {p["id"] for p in facts["positions"]}
    names = {c["id"]: c for c in uni["currencies"]}
    priced = {r["id"]: r for r in facts.get("rates", [])}

    def eur(a: str, b: str) -> float | None:
        r = m.rate("EUR", a)
        return None if r is None else r / 100 * E.days_between(a, b) / pol["execution"]["day_count"]

    def excess(c: str, x: str) -> float | None:
        ds, vs = m.excess_index(c)
        i = bisect.bisect_right(ds, x) - 1
        return vs[i] if i >= 0 and E.days_between(ds[i], x) <= 5 else None

    def ret(c: str, a: str, b: str) -> float | None:
        e = eur(a, b)
        if c == "EUR" or e is None:
            return e
        xa, xb = excess(c, a), excess(c, b)
        return (xb / xa) * (1 + e) - 1 if xa and xb else None

    inst = []
    for r in sc["ranked"]:
        p = priced.get(r["id"]) or {}
        inst.append({"id": r["id"], "name": names[r["id"]]["name_en"], "central_bank": names[r["id"]]["bank"], "ref": "EUR", "held": r["id"] in held,
                     "rank": r["rank"], "policy_rate_pct": r["rate_pct"], "carry_vs_euro_pts": r["carry_pts"],
                     "priced_change_pts": None if p.get("exp_stale") else p.get("exp_priced_pts"),
                     "return_3m_pct": r["r63"], "return_12m_pct": r["r252"], "trend_up": bool(r["trend_up"]), "vs_200d_pct": r["trend_gap_pct"]})
    data = [{"what": f"Policy rate {r['bank']} ({r['id']}, %)", "value": r["rate_pct"], "value_3m_ago": r["rate_3m_ago_pct"], "value_1y_ago": r["rate_1y_ago_pct"],
             "last_change": r["changed_on"], "money_market_priced_change_pts": None if r.get("exp_stale") else r.get("exp_priced_pts"),
             "vs_euro_week_pct": r["spot_week_pct"], "vs_euro_12m_pct": r["spot_12m_pct"]} for r in facts.get("rates", [])]

    def regime(series: dict) -> tuple[str, dict]:
        from v2.thesis import summarize
        vix = summarize(series.get("VIX") or {}, d, "level") or {}
        calm = vix.get("latest") is not None and vix.get("median_12m") is not None and vix["latest"] < vix["median_12m"]
        usd = m.fx_vals.get("USD", [])[: bisect.bisect_right(m.fx_dates.get("USD", []), d)][-200:]
        strong = len(usd) >= 150 and usd[-1] < sum(usd) / len(usd)  # fewer dollars per euro than on average = strong dollar
        return (f"{'calm' if calm else 'stress'}_dollar_{'strong' if strong else 'weak'}",
                {"vix": vix.get("latest"), "vix_median_12m": vix.get("median_12m"), "vix_known": bool(vix), "dollar_known": len(usd) >= 150})

    return {"instruments": inst, "ret": ret, "benchmark": lambda a, b: ret("EUR", a, b), "cash_ret": lambda a, b: ret("EUR", a, b),
            "data": data, "regime": regime}


def report(m: E.Market, pol: dict, uni: dict, state: Path, step: dict, out: Path, extra: dict | None = None, radar: bool = False) -> tuple[dict, dict, dict]:
    """facts → (Kansenradar) → commentary → PDFs → checks. Raises if a check fails."""
    out.mkdir(parents=True, exist_ok=True)
    facts = build(m, pol, uni, state, step)
    facts.update(extra or {})
    if radar:
        try:  # Kansenradar (information only): a failure here never blocks the report
            from v2 import thesis as TH
            ctx = radar_context(m, pol, uni, facts, facts["report_date"])
            facts["theses"] = TH.run(facts["report_date"], ctx, state, out_dir=out)
        except Exception as exc:
            ctx = {"instruments": []}
            facts["theses"] = {"available": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        print("THESES " + json.dumps({k: facts["theses"].get(k) for k in ("source", "new_this_week", "problems", "error")}, ensure_ascii=False), flush=True)
        try:  # Stories of the week (information only), written after the probabilities are fixed; never blocks the report
            from v2 import stories as SR
            facts["stories"] = SR.run(facts["report_date"], facts, {i["id"]: {k: v for k, v in i.items() if k not in ("id", "name")} for i in ctx["instruments"]}, state)
        except Exception as exc:
            facts["stories"] = {"available": False, "problems": [f"{type(exc).__name__}: {str(exc)[:200]}"]}
        print("STORIES " + json.dumps({k: facts["stories"].get(k) for k in ("available", "source", "problems")}, ensure_ascii=False), flush=True)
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
    facts, commentary, rendered = report(m, pol, uni, STATE, step, out, {"price_checks": status}, radar=True)
    try:  # the radar reasoning as a separate attachment; never blocks the weekly report
        cards = R.render_cards(facts, out)
    except Exception as exc:
        cards = {}
        print(f"THESIS_CARDS_FAILED {type(exc).__name__}: {exc}", flush=True)
    delivery = mailer.deliver(facts, commentary, {k: Path(v["pdf"]) for k, v in rendered.items()}, dry_run=dry, warnings=[f"{k.upper()}: {w}" for k, v in rendered.items() for w in v.get("warnings", [])],
                              extras=cards)
    (out / "delivery.json").write_text(json.dumps(delivery, indent=1))
    print(f"RUN_OK {d}")


if __name__ == "__main__":
    main()
