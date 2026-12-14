"""Scan, decision and bookkeeping for Weekly FX v2. Pure functions, no network.

Market:   per-currency ECB fixings (units per EUR) and policy-rate step series.
scan():   ranks currencies on carry (rate gap with the euro) and momentum of the
          euro return including interest, with a 200-day trend filter.
decide(): turns the scan and current holdings into trades, applying policy.yml.
accrue(): books one period of interest on every balance (the carry).
apply():  applies trades. All money amounts are rounded to cents at every step,
          so the saved history can be replayed exactly (acceptance.py does).
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import date


def days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


class Market:
    def __init__(self, fx: dict[str, dict[str, float]], rates: dict[str, dict[str, float]], base: str = "EUR", day_count: int = 365):
        self.base, self.dc = base, day_count
        self.fx_dates = {c: sorted(s) for c, s in fx.items() if s}
        self.fx_vals = {c: [fx[c][d] for d in ds] for c, ds in self.fx_dates.items()}
        self.r_dates = {c: sorted(s) for c, s in rates.items() if s}
        self.r_vals = {c: [rates[c][d] for d in ds] for c, ds in self.r_dates.items()}
        self._idx: dict[str, tuple[list[str], list[float]]] = {}
        self.expect: dict[str, dict[str, float]] = {}  # {ccy: {YYYY-MM: 3-month interbank rate}}, optional

    # ── lookups (as of a date, never after it) ──
    def fx(self, c: str, d: str, max_stale: int = 3) -> float | None:
        ds = self.fx_dates.get(c, [])
        i = bisect.bisect_right(ds, d) - 1
        if i < 0 or days_between(ds[i], d) > max_stale:
            return None
        return self.fx_vals[c][i]

    def fx_date(self, c: str, d: str) -> str | None:
        ds = self.fx_dates.get(c, [])
        i = bisect.bisect_right(ds, d) - 1
        return ds[i] if i >= 0 else None

    def rate(self, c: str, d: str) -> float | None:
        ds = self.r_dates.get(c, [])
        i = bisect.bisect_right(ds, d) - 1
        return self.r_vals[c][i] if i >= 0 else None

    def rate_last_obs(self, c: str) -> str | None:
        ds = self.r_dates.get(c, [])
        return ds[-1] if ds else None

    def rate_changed_on(self, c: str, d: str) -> str | None:
        """Date the rate in force on d took effect."""
        ds, vs = self.r_dates.get(c, []), self.r_vals.get(c, [])
        i = bisect.bisect_right(ds, d) - 1
        if i < 0:
            return None
        while i > 0 and vs[i - 1] == vs[i]:
            i -= 1
        return ds[i]

    # ── excess-return index: holding currency c (earning its rate) vs holding euros (earning the euro rate) ──
    def excess_index(self, c: str) -> tuple[list[str], list[float]]:
        if c in self._idx:
            return self._idx[c]
        ds, vs = self.fx_dates.get(c, []), self.fx_vals.get(c, [])
        out_d, out_v, lvl = [], [], 100.0
        for i, d in enumerate(ds):
            if i:
                n = days_between(ds[i - 1], d)
                rc, rb = self.rate(c, ds[i - 1]), self.rate(self.base, ds[i - 1])
                if rc is None or rb is None:
                    out_d, out_v, lvl = [], [], 100.0  # restart once rates are known
                    continue
                lvl *= (vs[i - 1] / vs[i]) * (1 + rc / 100 * n / self.dc) / (1 + rb / 100 * n / self.dc)
            out_d.append(d)
            out_v.append(lvl)
        self._idx[c] = (out_d, out_v)
        return self._idx[c]

    def excess_upto(self, c: str, d: str) -> list[float]:
        ds, vs = self.excess_index(c)
        return vs[: bisect.bisect_right(ds, d)]


def _ret(s: list[float], n: int) -> float | None:
    return s[-1] / s[-1 - n] - 1 if len(s) > n else None


def spot_change(m: Market, c: str, a: str, b: str) -> float | None:
    """Change in the euro value of one unit of c from a to b (positive = c rose against the euro)."""
    fa, fb = m.fx(c, a), m.fx(c, b)
    return fa / fb - 1 if fa and fb else None


def expectation(m: Market, c: str, d: str) -> dict:
    """What the money market prices, relative to the euro, as published by date d.
    level:  (3-month rate − policy rate) of c minus the same for EUR: > 0 = relatively more hikes (or fewer cuts) expected.
    change: change over 3 months of the 3-month rate gap c − EUR: the market moving toward c."""
    from datetime import timedelta
    from v2.expectations import usable

    def gap(ccy, month):
        x = m.expect.get(ccy, {}).get(month)
        if x is None:
            return None
        y, mo = int(month[:4]), int(month[5:])
        end = (date(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).isoformat()
        p = m.rate(ccy, end)
        return None if p is None else x - p
    u_c, u_b = usable(m.expect.get(c, {}), d), usable(m.expect.get(m.base, {}), d)
    if not u_c or not u_b or u_c[0] != u_b[0]:
        return {"exp_level_pts": None, "exp_change_pts": None, "exp_month": None}
    mo = u_c[0]
    gc, gb = gap(c, mo), gap(m.base, mo)
    level = round(gc - gb, 3) if gc is not None and gb is not None else None
    y, k = int(mo[:4]), int(mo[5:]) - 3
    prev = f"{y - (k <= 0)}-{(k - 1) % 12 + 1:02d}"
    a, b = m.expect.get(c, {}).get(prev), m.expect.get(m.base, {}).get(prev)
    change = round((u_c[1] - u_b[1]) - (a - b), 3) if a is not None and b is not None else None
    return {"exp_level_pts": level, "exp_change_pts": change, "exp_month": mo}


# ── Scan ─────────────────────────────────────────────────────────────────────
def scan(m: Market, currencies: list[dict], pol: dict, d: str) -> dict:
    sc, wins = pol["scoring"], pol["scoring"]["momentum_windows_days"]
    rb = m.rate(m.base, d)
    rows = []
    for cur in currencies:
        c = cur["id"]
        s = m.excess_upto(c, d)
        px, rc = m.fx(c, d, pol["data"]["max_fx_staleness_days"]), m.rate(c, d)
        if px is None or rc is None or rb is None or len(s) < 2:
            rows.append({"id": c, "rankable": False, "why_not": "no current rate"})
            continue
        n = sc["trend_sma_days"]
        sma = sum(s[-n:]) / n if len(s) >= n else None
        row = {"id": c, "per_eur": px, "rate_pct": rc, "carry_pts": round(rc - rb, 2),
               "trend_up": (s[-1] > sma) if sma else None,
               "trend_gap_pct": round((s[-1] / sma - 1) * 100, 2) if sma else None,
               "trend_up_prev": (s[-6] > sum(s[-n - 5:-5]) / n) if len(s) >= n + 5 else None}
        for w in wins:
            r = _ret(s, w)
            row[f"r{w}"] = round(r * 100, 2) if r is not None else None
        row["rankable"] = len(s) >= sc["min_history_days"] and sma is not None and all(row[f"r{w}"] is not None for w in wins)
        rows.append(row)
    ranked = [r for r in rows if r["rankable"]]
    k = len(ranked)

    def pct(key):
        order = sorted(ranked, key=lambda r: r[key])
        for i, r in enumerate(order):
            r["pct_" + key] = 100.0 * i / (k - 1) if k > 1 else 50.0
    for w in wins:
        pct(f"r{w}")
    pct("carry_pts")
    cw = sc["carry_weight"]
    ew = sc.get("expectation_weights") or {}  # optional: {"level": w, "change": w}, taken from carry + momentum pro rata
    if ew and m.expect:
        for r in ranked:
            r.update(expectation(m, r["id"], d))
        for key in ("exp_level_pts", "exp_change_pts"):
            have = [r for r in ranked if r.get(key) is not None]
            order = sorted(have, key=lambda r: r[key])
            for i, r in enumerate(order):
                r["pct_" + key] = 100.0 * i / (len(order) - 1) if len(order) > 1 else 50.0
            for r in ranked:
                r.setdefault("pct_" + key, 50.0)  # no published expectation: neutral
    e_tot = sum(ew.values()) if (ew and m.expect) else 0.0
    for r in ranked:
        mom = sum(r[f"pct_r{w}"] for w in wins) / len(wins)
        base = cw * r["pct_carry_pts"] + (1 - cw) * mom
        if e_tot:
            base = (1 - e_tot) * base + ew.get("level", 0) * r["pct_exp_level_pts"] + ew.get("change", 0) * r["pct_exp_change_pts"]
        r["score"] = round(base)
    ranked.sort(key=lambda r: (-r["score"], -r["carry_pts"], r["id"]))
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    return {"date": d, "rows": rows, "ranked": ranked, "n_ranked": k, "base_rate_pct": rb}


# ── Bookkeeping ──────────────────────────────────────────────────────────────
def nav(m: Market, units: dict[str, float], cash: float, d: str) -> float:
    return round(cash + sum(round(u / m.fx(c, d, 7), 2) for c, u in units.items()), 2)


def accrue(m: Market, units: dict[str, float], cash: float, a: str, b: str) -> tuple[dict[str, float], float, list[dict]]:
    """Interest for the period a → b on every balance, at the rate in force on a."""
    n = days_between(a, b)
    rows, out = [], {}
    for c, u in sorted(units.items()):
        r = m.rate(c, a) or 0.0
        i = round(u * r / 100 * n / m.dc, 2)
        out[c] = round(u + i, 2)
        rows.append({"date": b, "ccy": c, "balance": u, "rate_pct": r, "days": n, "interest": i,
                     "interest_eur": round(i / m.fx(c, b, 7), 2)})
    r = m.rate(m.base, a) or 0.0
    i = round(cash * r / 100 * n / m.dc, 2)
    rows.append({"date": b, "ccy": m.base, "balance": cash, "rate_pct": r, "days": n, "interest": i, "interest_eur": i})
    return out, round(cash + i, 2), rows


@dataclass
class Decision:
    date: str
    nav_before: float
    targets: dict[str, float]
    trades: list[dict] = field(default_factory=list)
    deferred: list[dict] = field(default_factory=list)
    selected: list[str] = field(default_factory=list)


def _mirror(ranked: list[dict]) -> list[dict]:
    """The same scan seen from the short side: weakest first, a downtrend counts as 'with the trend'."""
    n = len(ranked)
    out = []
    for r in reversed(ranked):
        x = dict(r)
        x["rank"], x["score"] = n + 1 - r["rank"], 100 - r["score"]
        x["trend_up"] = None if r["trend_up"] is None else not r["trend_up"]
        x["trend_up_prev"] = None if r["trend_up_prev"] is None else not r["trend_up_prev"]
        out.append(x)
    return out


def _side(ranked: list[dict], held: list[str], n: int, sl: dict, n_ranked: int, side: str) -> tuple[list[dict], list[dict]]:
    """Which holdings on one side stay, which new ones enter, and why the others leave."""
    by = {r["id"]: r for r in ranked}
    exits, kept = [], []
    for c in held:
        r = by.get(c)
        if r is None:
            exits.append({"id": c, "why": "not_rankable", "params": {}, "side": side})
        elif not r["trend_up"] and (sl["trend_exit_confirm_weeks"] < 2 or r["trend_up_prev"] is False):
            exits.append({"id": c, "why": "trend_down" if side == "long" else "trend_up", "params": {"rank": r["rank"]}, "side": side})
        elif r["rank"] > sl["hold_rank"]:
            exits.append({"id": c, "why": "rank_dropped", "params": {"rank": r["rank"], "n": n_ranked, "keep": sl["hold_rank"]}, "side": side})
        else:
            kept.append(r)
    kept.sort(key=lambda r: r["rank"])
    sel = list(kept)
    for r in ranked:
        if len(sel) >= n:
            break
        if r["id"] not in held and r["trend_up"]:
            sel.append(r)
    if n and len(kept) == n:
        weakest = max(kept, key=lambda r: r["rank"])
        for r in ranked:
            if r["id"] in held or not r["trend_up"]:
                continue
            if r["score"] >= weakest["score"] + sl["replacement_margin_pts"]:
                sel = [k for k in kept if k is not weakest] + [r]
                exits.append({"id": weakest["id"], "why": "replaced", "side": side,
                              "params": {"new_id": r["id"], "new_score": r["score"], "old_score": weakest["score"], "margin": sl["replacement_margin_pts"]}})
            break
    return sel, exits


def decide(m: Market, d: str, units: dict[str, float], cash: float, pol: dict, sc: dict) -> Decision:
    sl = pol["slots"]
    n, w_each = sl["count"], sl["weight_each"]
    sh = pol.get("shorts") or {"count": 0, "weight_each": 0.0}
    by = {r["id"]: r for r in sc["ranked"]}
    v = nav(m, units, cash, d)
    longs = sorted(c for c, u in units.items() if u > 0)
    shorts = sorted(c for c, u in units.items() if u < 0)
    held = longs + shorts
    sel_l, ex_l = _side(sc["ranked"], longs, n, sl, sc["n_ranked"], "long")
    sel_s, ex_s = _side(_mirror(sc["ranked"]), shorts, sh["count"], sl, sc["n_ranked"], "short")
    taken = {r["id"] for r in sel_l}
    sel_s = [r for r in sel_s if r["id"] not in taken]
    exits = ex_l + ex_s
    sel = sel_l
    targets = {r["id"]: w_each for r in sel}
    targets.update({r["id"]: -sh["weight_each"] for r in sel_s})
    dec = Decision(d, v, {}, selected=[r["id"] for r in sel] + [r["id"] for r in sel_s])

    # 4. Changes: exits first, then entries by rank; at most N per week
    changes = [(0, "exit", e["id"], e) for e in exits if e["id"] not in targets]
    changes += [(1 + by[c]["rank"] / 100, "entry", c,
                 {"id": c, "why": "selected" if t > 0 else "selected_short", "params": {"rank": by[c]["rank"], "n": sc["n_ranked"], "score": by[c]["score"],
                                                                         "carry_pts": by[c]["carry_pts"]}})
                for c, t in targets.items() if c not in held]
    changes.sort(key=lambda x: x[0])
    lim = pol["turnover"]["max_currency_changes_per_week"]
    allowed, later = changes[:lim], changes[lim:]
    for _, kind, c, info in later:
        dec.deferred.append({**info, "kind": kind, "limit": lim})
        if kind == "exit":
            targets[c] = None  # keep as is this week
        else:
            targets.pop(c, None)
    kinds = {c: (kind, info) for _, kind, c, info in allowed}

    # 5. Orders
    bps = pol["execution"]["cost_bps"] / 10_000
    band = pol["turnover"]["rebalance_band_pts"] / 100
    orders = []
    for c in sorted(set(held) | set(targets)):
        px = m.fx(c, d, pol["data"]["max_fx_staleness_days"])
        cur_v = round(units.get(c, 0) / px, 2) if px else 0.0
        tgt = targets.get(c, 0.0)
        if tgt is None:
            continue
        kind, info = kinds.get(c, (None, None))
        diff = tgt * v - cur_v
        if kind is None and abs(diff) <= band * v:
            continue
        if kind is None and c not in held:
            continue
        reason = info or {"id": c, "why": "resize", "params": {"weight_pct": round(cur_v / v * 100, 1), "target_pct": round(tgt * 100, 1),
                                                                 "band_pts": pol["turnover"]["rebalance_band_pts"]}}
        if diff < 0:
            u = units[c] if (tgt == 0 and units.get(c, 0) > 0) else round(-diff * px, 2)
            amt = round(u / px, 2)
            orders.append({"id": c, "side": "sell", "units": u, "per_eur": px, "amount_eur": amt, "cost_eur": round(amt * bps, 2), "kind": kind or "resize", "reason": reason})
        else:
            amt = round(-units[c] / px, 2) if (tgt == 0 and units.get(c, 0) < 0) else round(diff, 2)
            orders.append({"id": c, "side": "buy", "units": round(-units[c], 2) if (tgt == 0 and units.get(c, 0) < 0) else round(amt * px, 2), "per_eur": px, "amount_eur": amt, "cost_eur": round(amt * bps, 2), "kind": kind or "resize", "reason": reason})
    # Buys never exceed the euro cash available after sells (no borrowing); keep 1% as a buffer for costs.
    avail = cash + sum(o["amount_eur"] - o["cost_eur"] for o in orders if o["side"] == "sell") - 0.01 * v
    need = sum(o["amount_eur"] + o["cost_eur"] for o in orders if o["side"] == "buy")
    if need > 0 and need > avail:
        k = max(0.0, avail) / need
        for o in orders:
            if o["side"] == "buy":
                o["amount_eur"] = round(o["amount_eur"] * k, 2)
                o["units"] = round(o["amount_eur"] * o["per_eur"], 2)
                o["cost_eur"] = round(o["amount_eur"] * bps, 2)
        orders = [o for o in orders if o["side"] == "sell" or o["amount_eur"] > 0]
    dec.trades = sorted(orders, key=lambda o: o["side"] != "sell")
    dec.targets = {c: t for c, t in targets.items() if t}
    return dec


def apply(units: dict[str, float], cash: float, trades: list[dict]) -> tuple[dict[str, float], float]:
    u, c = dict(units), cash
    for t in trades:
        if t["side"] == "sell":
            u[t["id"]] = round(u.get(t["id"], 0) - t["units"], 2)
            c = round(c + t["amount_eur"] - t["cost_eur"], 2)
        else:
            u[t["id"]] = round(u.get(t["id"], 0) + t["units"], 2)
            c = round(c - t["amount_eur"] - t["cost_eur"], 2)
    return {k: x for k, x in u.items() if abs(x) >= 0.005}, c


def stats(weekly_values: list[float], weeks_per_year: float = 52.18) -> dict:
    """Annualised return, volatility and maximum drawdown of a weekly value series."""
    if len(weekly_values) < 3:
        return {}
    rets = [b / a - 1 for a, b in zip(weekly_values, weekly_values[1:])]
    yrs = len(rets) / weeks_per_year
    mu = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1))
    peak, mdd = weekly_values[0], 0.0
    for x in weekly_values:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    return {"years": round(yrs, 2), "ann_return_pct": round(((weekly_values[-1] / weekly_values[0]) ** (1 / yrs) - 1) * 100, 2),
            "ann_vol_pct": round(sd * math.sqrt(weeks_per_year) * 100, 2), "max_drawdown_pct": round(mdd * 100, 2)}
