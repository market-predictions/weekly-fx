"""Every number the report may state. The text (AI or fallback) may only use these."""
from __future__ import annotations

from datetime import date, timedelta

from v2 import book as B
from v2 import engine as E


def _p(x, nd=2):
    return None if x is None else round(x * 100, nd)


def build(m: E.Market, pol: dict, uni: dict, state, step: dict) -> dict:
    hist = B.read(state, "history.csv")
    port = B.load(state)
    d = port["as_of"]
    cur = {c["id"]: c for c in uni["currencies"]}
    names = {**cur, uni["base"]["id"]: uni["base"]}
    row, prev = hist[-1], (hist[-2] if len(hist) > 1 else hist[-1])
    sc, dec = step["scan"], step["decision"]
    by = {r["id"]: r for r in sc["ranked"]}
    v = float(row["nav_eur"])
    rb = m.rate("EUR", d)

    positions = []
    for p in port["positions"]:
        c, u = p["ccy"], p["units"]
        val = round(u / m.fx(c, d, 7), 2)
        r = by.get(c, {})
        positions.append({"id": c, "name_nl": cur[c]["name_nl"], "name_en": cur[c]["name_en"], "units": u, "per_eur": m.fx(c, d, 7),
                          "value_eur": val, "weight_pct": round(val / v * 100, 1), "rate_pct": m.rate(c, d),
                          "carry_pts": round(m.rate(c, d) - rb, 2), "spot_week_pct": _p(E.spot_change(m, c, prev["date"], d)),
                          "rank": r.get("rank"), "score": r.get("score"), "trend": ("up" if r.get("trend_up") else "down") if r else None})

    # result per currency since the start, in euro: what it is worth now + what was taken out − what was put in (incl. interest and costs)
    pnl: dict[str, float] = {}
    for t in B.read(state, "trades.csv"):
        sgn = -1 if t["side"] == "buy" else 1
        pnl[t["ccy"]] = pnl.get(t["ccy"], 0) + sgn * float(t["amount_eur"]) - float(t["cost_eur"])
    for p in positions:
        pnl[p["id"]] = pnl.get(p["id"], 0) + p["value_eur"]
    eur_interest = sum(float(i["interest_eur"]) for i in B.read(state, "interest.csv") if i["ccy"] == "EUR")
    contrib = sorted([{"id": c, "eur": round(x, 2)} for c, x in pnl.items()] + [{"id": "EUR", "eur": round(eur_interest, 2)}], key=lambda x: -x["eur"])

    scan_rows = []
    for r in sc["ranked"]:
        scan_rows.append({"rank": r["rank"], "id": r["id"], "name_nl": cur[r["id"]]["name_nl"], "name_en": cur[r["id"]]["name_en"],
                          "score": r["score"], "carry_pts": r["carry_pts"], "return_3m_pct": r["r63"], "return_6m_pct": r["r126"],
                          "return_12m_pct": r["r252"], "trend": "up" if r["trend_up"] else "down", "held": r["id"] in port_ids(port)})

    def priced(c):
        """What the money market prices against the policy rate, relative to its usual gap (report context, not a rule input).
        The 3-month money-market rate normally sits a little above or below the policy rate (credit and term premium);
        the median gap of the previous 24 months is taken as 'normal', so only the part above or below normal is shown."""
        ser = m.expect.get(c, {})
        months = sorted(mo for mo in ser if mo < d[:7])
        if not months:
            return {"exp_3m_pct": None, "exp_month": None, "exp_priced_pts": None, "exp_stale": True}

        def gap(mo):
            y, k = int(mo[:4]), int(mo[5:])
            pr = m.rate(c, (date(y + k // 12, k % 12 + 1, 1) - timedelta(days=1)).isoformat())
            return None if pr is None else ser[mo] - pr
        mo = months[-1]
        hist = sorted(g for g in (gap(x) for x in months[-25:-1]) if g is not None)
        now = gap(mo)
        y, k = int(mo[:4]), int(mo[5:])
        stale = (int(d[:4]) * 12 + int(d[5:7])) - (y * 12 + k) > 3
        if now is None or len(hist) < 12:
            return {"exp_3m_pct": round(ser[mo], 2), "exp_month": mo, "exp_priced_pts": None, "exp_stale": stale}
        normal = hist[len(hist) // 2]
        return {"exp_3m_pct": round(ser[mo], 2), "exp_month": mo, "exp_priced_pts": round(now - normal, 2), "exp_stale": stale}

    rates = []
    for c in [uni["base"]["id"]] + [x["id"] for x in uni["currencies"]]:
        last_obs = m.rate_last_obs(c)
        rates.append({"id": c, "bank": names[c]["bank"], "rate_pct": m.rate(c, d),
                      "rate_3m_ago_pct": m.rate(c, (date.fromisoformat(d) - timedelta(days=91)).isoformat()),
                      "rate_1y_ago_pct": m.rate(c, (date.fromisoformat(d) - timedelta(days=365)).isoformat()),
                      "changed_on": m.rate_changed_on(c, d), "spot_week_pct": _p(E.spot_change(m, c, prev["date"], d)) if c != "EUR" else None,
                      "spot_12m_pct": _p(E.spot_change(m, c, (date.fromisoformat(d) - timedelta(days=365)).isoformat(), d)) if c != "EUR" else None,
                      **priced(c),
                      "stale": bool(last_obs and (date.fromisoformat(d) - date.fromisoformat(min(last_obs, d))).days > pol["data"]["max_rate_staleness_days"])})

    sl = pol["slots"]
    outlook = []
    for p in positions:
        r = by.get(p["id"], {})
        outlook.append({"id": p["id"], "held": True, "rank": r.get("rank"), "keep_while_rank_at_most": sl["hold_rank"],
                        "trend_gap_pct": r.get("trend_gap_pct"), "trend": p["trend"]})
    held_ids = {p["id"] for p in positions}
    weakest = max((by[c] for c in held_ids if c in by), key=lambda r: r["rank"], default=None)
    for r in sc["ranked"]:
        if r["id"] not in held_ids:
            outlook.append({"id": r["id"], "held": False, "rank": r["rank"], "score": r["score"], "trend": "up" if r["trend_up"] else "down",
                            "trend_gap_pct": r.get("trend_gap_pct"),
                            "score_needed_to_replace": (weakest["score"] + sl["replacement_margin_pts"]) if weakest and len(held_ids) >= sl["count"] else None})
            break

    def trade(t):
        return {"id": t["id"], "side": t["side"], "kind": t["kind"], "amount_eur": t["amount_eur"], "units": t["units"],
                "why": t["reason"]["why"], "params": t["reason"].get("params", {})}

    interest_week = sum(float(i["interest_eur"]) for i in step["interest"])
    interest_total = sum(float(i["interest_eur"]) for i in B.read(state, "interest.csv"))
    return {
        "report_date": d, "track_record_start": hist[0]["date"], "first_live_week": next((h["date"] for h in hist if h["source"] == "weekly_run"), None),
        "portfolio": {"value_eur": v, "cash_eur": float(row["cash_eur"]), "cash_pct": round(float(row["cash_eur"]) / v * 100, 1),
                      "foreign_pct": round(float(row["invested_eur"]) / v * 100, 1), "n_positions": len(positions),
                      "week_return_pct": round(float(row["week_return_pct"]), 2), "since_start_return_pct": round(float(row["cum_return_pct"]), 2),
                      "benchmark_week_return_pct": round(float(row["benchmark_week_return_pct"]), 2),
                      "benchmark_since_start_return_pct": round(float(row["benchmark_cum_return_pct"]), 2),
                      "difference_vs_benchmark_pts": round(float(row["cum_return_pct"]) - float(row["benchmark_cum_return_pct"]), 2),
                      "interest_week_eur": round(interest_week, 2), "interest_since_start_eur": round(interest_total, 2),
                      "costs_since_start_eur": round(sum(float(h["costs_eur"]) for h in hist), 2),
                      "ecb_rate_pct": rb},
        "positions": positions,
        "trades": [trade(t) for t in dec.trades],
        "deferred": [{"id": x["id"], "kind": x["kind"], "why": x["why"], "params": x.get("params", {}), "limit": x["limit"]} for x in dec.deferred],
        "scan": scan_rows,
        "rates": rates,
        "outlook": outlook,
        "contribution_eur": contrib,
        "chart": [{"date": h["date"], "portfolio_index": round(float(h["nav_eur"]) / float(hist[0]["nav_eur"]) * 100, 2),
                   "benchmark_index": round(float(h["benchmark_index"]), 2)} for h in hist],
        "rules": {"trend_sma_days": pol["scoring"]["trend_sma_days"], "slots": pol["slots"]["count"], "weight_each_pct": round(pol["slots"]["weight_each"] * 100), "hold_rank": pol["slots"]["hold_rank"],
                  "margin_pts": pol["slots"]["replacement_margin_pts"], "max_changes_per_week": pol["turnover"]["max_currency_changes_per_week"],
                  "band_pts": pol["turnover"]["rebalance_band_pts"], "cost_bps": pol["execution"]["cost_bps"], "n_currencies": len(cur),
                  "max_foreign_pct": round(pol["slots"]["count"] * pol["slots"]["weight_each"] * 100)},
    }


def port_ids(port: dict) -> set[str]:
    return {p["ccy"] for p in port["positions"]}
