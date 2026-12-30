"""Render the weekly report (NL + EN) to HTML and PDF with WeasyPrint.

Page 1 is the summary; decisions, positions, method, scan, central banks and outlook flow on from page 2 (no fixed page breaks, so a longer week adds lines, not empty pages). Every number
comes from facts; every sentence of commentary comes from narrate (AI or fallback).
"""
from __future__ import annotations

import html
import re
from datetime import date
from pathlib import Path

from v2 import stories as S
from v2 import thesis as TH

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / "assets" / "fonts"
BLUE, ORANGE = "#2a78d6", "#eb6834"

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
    "nl": ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"],
}
T = {
    "title": {"en": "Weekly FX Review", "nl": "Wekelijkse FX Review"},
    "subtitle": {"en": "Currency model portfolio in euros", "nl": "Valuta-modelportefeuille in euro"},
    "footer": {"en": "Model portfolio · rules-based · not personal advice", "nl": "Modelportefeuille · regelgebaseerd · geen persoonlijk advies"},
    "value": {"en": "Portfolio value", "nl": "Waarde portefeuille"},
    "week": {"en": "This week", "nl": "Deze week"},
    "since": {"en": "Since", "nl": "Sinds"},
    "foreign": {"en": "Outside the euro", "nl": "Buiten de euro"},
    "vs": {"en": "benchmark", "nl": "benchmark"},
    "h_happened": {"en": "What happened", "nl": "Wat er gebeurde"},
    "h_why": {"en": "Why", "nl": "Waarom"},
    "h_do": {"en": "What we are doing", "nl": "Wat we doen"},
    "contrib_title": {"en": "Result per currency since the start", "nl": "Resultaat per valuta sinds de start"},
    "contrib_sub": {"en": "Euros, including interest and costs", "nl": "Euro, inclusief rente en kosten"},
    "bench_label": {"en": "Benchmark (euros at the ECB rate)", "nl": "Benchmark (euro tegen de ECB-rente)"},
    "chart_title": {"en": "Value of €100 invested on", "nl": "Waarde van €100 belegd op"},
    "portfolio": {"en": "Portfolio", "nl": "Portefeuille"},
    "decisions": {"en": "This week's decisions", "nl": "Besluiten deze week"},
    "action": {"en": "Action", "nl": "Actie"}, "currency": {"en": "Currency", "nl": "Valuta"},
    "amount": {"en": "Amount", "nl": "Bedrag"}, "why": {"en": "Why", "nl": "Waarom"},
    "buy": {"en": "Buy", "nl": "Koop"}, "sell": {"en": "Sell", "nl": "Verkoop"}, "planned": {"en": "Planned", "nl": "Gepland"},
    "no_trades": {"en": "No trades this week: every holding is within its rules.", "nl": "Geen transacties deze week: alle posities vallen binnen de regels."},
    "positions": {"en": "Positions after this week's trades", "nl": "Posities na de transacties van deze week"},
    "positions_now": {"en": "Positions this week", "nl": "Posities deze week"},  # weeks without trades (review 2026-12-30)
    "units": {"en": "Units", "nl": "Eenheden"}, "rate": {"en": "Per €1", "nl": "Per €1"},
    "weight": {"en": "Weight", "nl": "Gewicht"}, "w1": {"en": "1 wk", "nl": "1 wk"},
    "m3": {"en": "3 mo", "nl": "3 mnd"}, "m6": {"en": "6 mo", "nl": "6 mnd"}, "m12": {"en": "12 mo", "nl": "12 mnd"},
    "policy": {"en": "Policy rate", "nl": "Beleidsrente"}, "carry": {"en": "Gap vs €", "nl": "Verschil met €"},
    "trend": {"en": "Trend", "nl": "Trend"}, "rank": {"en": "Rank", "nl": "Rang"}, "score": {"en": "Score", "nl": "Score"},
    "up": {"en": "Up", "nl": "Op"}, "down": {"en": "Down", "nl": "Neer"},
    "cash": {"en": "Euro cash", "nl": "Euro (kas)"},
    "scan": {"en": "The scan: all currencies ranked", "nl": "De scan: alle valuta's gerangschikt"},
    "scan_intro": {"en": "Score 0–100: half the interest-rate gap with the euro, half the 3-, 6- and 12-month return against holding euros (interest included). Trend is up when that return is above its 200-day average.",
                   "nl": "Score 0–100: voor de helft het renteverschil met de euro, voor de helft het rendement over 3, 6 en 12 maanden ten opzichte van euro's aanhouden (rente meegerekend). De trend is op wanneer dat rendement boven het 200-daags gemiddelde staat."},
    "held": {"en": "held", "nl": "in bezit"},
    "rates": {"en": "Central banks and currencies", "nl": "Centrale banken en valuta's"},
    "bank": {"en": "Central bank", "nl": "Centrale bank"}, "now": {"en": "Now", "nl": "Nu"},
    "m3ago": {"en": "3 mo ago", "nl": "3 mnd geleden"}, "y1ago": {"en": "1 yr ago", "nl": "1 jaar geleden"},
    "changed": {"en": "Last change", "nl": "Laatste wijziging"}, "vs_eur": {"en": "vs € 1 wk", "nl": "t.o.v. € 1 wk"}, "vs_eur12": {"en": "12 mo", "nl": "12 mnd"},
    "not_current": {"en": "not current", "nl": "niet actueel"},
    "priced": {"en": "Priced", "nl": "Markt prijst"},
    "outlook": {"en": "Looking ahead", "nl": "Vooruitblik"},
    "priced_note": {"en": "Priced: the gap between the 3-month money-market rate and the policy rate (latest published month, OECD), compared with its usual level over the previous two years. Above 0 the market leans towards hikes, below 0 towards cuts. Context only: the rules do not use it.",
                    "nl": "Markt prijst: het verschil tussen de 3-maands geldmarktrente en de beleidsrente (laatst gepubliceerde maand, OECD), vergeleken met het gebruikelijke verschil over de twee jaar daarvoor. Boven 0 neigt de markt naar verhogingen, onder 0 naar verlagingen. Alleen ter informatie: de regels gebruiken dit niet."},
    "watch": {"en": "What the rules are watching", "nl": "Waar de regels op letten"},
    "method": {"en": "How this portfolio works", "nl": "Zo werkt deze portefeuille"},
    "data": {"en": "Data and method", "nl": "Data en methode"},
    "disclaimer": {"en": "Important information", "nl": "Belangrijke informatie"},
}
WHY_DROP = re.compile(r"[a-z]+_[a-z_]+")


def t(key: str, lang: str, **kw) -> str:
    entry = T.get(key)
    return entry[lang].format(**kw) if entry else str(key).replace("_", " ")


def e(x) -> str:
    return html.escape(str(x))


def num(v, lang: str, nd: int = 2, sign: bool = False) -> str:
    if v is None:
        return "–"
    s = f"{v:+,.{nd}f}" if sign else f"{v:,.{nd}f}"
    if lang == "nl":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return s.replace("-", "−")


def eur(v, lang: str, nd: int = 0) -> str:
    return ("€ " if lang == "nl" else "€") + num(v, lang, nd)


def long_date(d: str, lang: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.day} {MONTHS[lang][x.month - 1]} {x.year}"


def tone(v) -> str:
    return "" if v is None else ("pos" if v > 0 else "neg" if v < 0 else "")


def fx_nd(v: float) -> int:
    return 2 if v >= 50 else 4


def chart_svg(points: list[dict], lang: str) -> str:
    W, H, L, R, TP, B = 640, 230, 44, 92, 14, 30
    ys = [p["portfolio_index"] for p in points] + [p["benchmark_index"] for p in points]
    lo, hi = min(ys), max(ys)
    pad = max(0.5, (hi - lo) * 0.15)
    lo, hi = lo - pad, hi + pad
    n = len(points)
    X = lambda i: L + (W - L - R) * (i / (n - 1 if n > 1 else 1))
    Y = lambda v: TP + (H - TP - B) * (1 - (v - lo) / (hi - lo))
    step = 1 if hi - lo <= 6 else 2 if hi - lo <= 12 else 5
    grid = []
    g = int(lo // step + 1) * step
    while g < hi:
        grid.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(g):.1f}" y2="{Y(g):.1f}" stroke="{'#b9b6ae' if g == 100 else '#e6e4df'}" stroke-width="1"/>'
                    f'<text x="{L - 6}" y="{Y(g) + 3.5:.1f}" font-family="Inter" font-size="9" fill="#6b6a66" text-anchor="end">{num(g, lang, 0)}</text>')
        g += step
    xl, seen = [], set()
    for i, p in enumerate(points):
        m = p["date"][:7]
        if m not in seen:
            seen.add(m)
            d = date.fromisoformat(p["date"])
            xl.append(f'<text x="{X(i):.1f}" y="{H - 10}" font-family="Inter" font-size="9" fill="#6b6a66" text-anchor="middle">{MONTHS[lang][d.month - 1][:3]}</text>')
    def path(key):
        return "M" + " L".join(f"{X(i):.1f},{Y(p[key]):.1f}" for i, p in enumerate(points))
    lp, lb = points[-1]["portfolio_index"], points[-1]["benchmark_index"]
    yp, yb = Y(lp), Y(lb)
    if abs(yp - yb) < 14:  # keep end labels apart
        mid = (yp + yb) / 2
        yp, yb = (mid - 7, mid + 7) if lp >= lb else (mid + 7, mid - 7)
    return f'''<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img">
{''.join(grid)}{''.join(xl)}
<path d="{path("benchmark_index")}" fill="none" stroke="{ORANGE}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
<path d="{path("portfolio_index")}" fill="none" stroke="{BLUE}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
<circle cx="{X(n - 1):.1f}" cy="{Y(lb):.1f}" r="3" fill="{ORANGE}" stroke="#fff" stroke-width="2"/>
<circle cx="{X(n - 1):.1f}" cy="{Y(lp):.1f}" r="3" fill="{BLUE}" stroke="#fff" stroke-width="2"/>
<text x="{X(n - 1) + 8:.1f}" y="{yp + 3:.1f}" font-family="Inter" font-weight="600" font-size="9.5" fill="#1d1d1b">{t("portfolio", lang)} {num(lp, lang)}</text>
<text x="{X(n - 1) + 8:.1f}" y="{yb + 3:.1f}" font-family="Inter" font-weight="600" font-size="9.5" fill="#1d1d1b">Benchmark {num(lb, lang)}</text>
</svg>'''


def contrib_svg(items: list[dict], lang: str) -> str:
    W, row, L, R = 250, 17, 34, 52
    H = row * len(items) + 6
    m = max(1.0, max(abs(x["eur"]) for x in items))
    has_neg, has_pos = any(x["eur"] < 0 for x in items), any(x["eur"] > 0 for x in items)
    zero = L + (W - L - R) * 0.5 if has_neg and has_pos else (W - R if has_neg else L)
    scale = (W - L - R) * (0.5 if has_neg and has_pos else 1.0) / m
    out = []
    for k, x in enumerate(items):
        y = 3 + k * row
        w = abs(x["eur"]) * scale
        x0 = zero - w if x["eur"] < 0 else zero
        out.append(f'<text x="{L - 6}" y="{y + 11:.1f}" font-family="Inter" font-weight="600" font-size="8.5" fill="#1d1d1b" text-anchor="end">{e(x["id"])}</text>')
        if w >= 0.5:
            out.append(f'<rect x="{x0:.1f}" y="{y + 3:.1f}" width="{w:.1f}" height="10" rx="2" fill="{ORANGE if x["eur"] < 0 else BLUE}"/>')
        vx, anchor = ((x0 - 4), "end") if x["eur"] < 0 else ((zero + w + 4), "start")
        if x["eur"] < 0 and vx < L + 26:
            vx, anchor = zero + 4, "start"
        out.append(f'<text x="{vx:.1f}" y="{y + 11:.1f}" font-family="Inter" font-size="8" fill="#3a3936" text-anchor="{anchor}">{num(x["eur"], lang, 0, True)}</text>')
    out.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="0" y2="{H}" stroke="#8a8882" stroke-width="1"/>')
    return f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" role="img">{"".join(out)}</svg>'


def kpi(label, main, sub="", cls=""):
    return f'<div class="kpi"><div class="k-label">{label}</div><div class="k-main {cls}">{main}</div><div class="k-sub">{sub}</div></div>'


def page_summary(f, c, lang):
    p = f["portfolio"]
    tiles = "".join([
        kpi(t("value", lang), eur(p["value_eur"], lang), f'{p["n_positions"]} ' + ("currencies + euro" if lang == "en" else "valuta's + euro")),
        kpi(t("week", lang), num(p["week_return_pct"], lang, sign=True) + "%", f'{t("vs", lang)} {num(p["benchmark_week_return_pct"], lang, sign=True)}%', tone(p["week_return_pct"])),
        kpi(f'{t("since", lang)} {long_date(f["track_record_start"], lang)}', num(p["since_start_return_pct"], lang, sign=True) + "%",
            f'{t("vs", lang)} {num(p["benchmark_since_start_return_pct"], lang, sign=True)}%', tone(p["since_start_return_pct"])),
        kpi(t("foreign", lang), num(p["foreign_pct"], lang, 1) + "%", ("target " if lang == "en" else "doel ") + f'{f["rules"]["slots"]} × {f["rules"]["weight_each_pct"]}%'),
    ])
    side = ""
    if f["contribution_eur"]:
        side = (f'<div class="att"><div class="att-title">{t("contrib_title", lang)}</div><div class="att-sub">{t("contrib_sub", lang)}</div>'
                f'{contrib_svg(f["contribution_eur"], lang)}</div>')
    return f'''<section class="page first">
<header class="mast"><div><div class="brand">{t("title", lang)}</div><div class="subbrand">{t("subtitle", lang)}</div></div><div class="date">{long_date(f["report_date"], lang)}</div></header>
<h1>{e(c["headline"])}</h1>
<div class="kpis">{tiles}</div>
<div class="chart-head"><span>{t("chart_title", lang)} {long_date(f["track_record_start"], lang)}</span>
<span class="legend"><i style="background:{BLUE}"></i>{t("portfolio", lang)} <i style="background:{ORANGE}"></i>{t("bench_label", lang)}</span></div>
{chart_svg(f["chart"], lang)}
<div class="story"><div class="narr">
<h3>{t("h_happened", lang)}</h3><p>{e(c["what_happened"])}</p>
<h3>{t("h_why", lang)}</h3><p>{e(c["why"])}</p>
<h3>{t("h_do", lang)}</h3><p>{e(c["what_we_do"])}</p>
</div>{side}</div>
</section>'''


def page_positions(f, c, lang):
    texts = {x.get("id"): x.get("text", "") for x in c.get("trades", []) if isinstance(x, dict)}
    rows = [f'<tr><td><span class="tag {tr["side"]}">{t(tr["side"], lang)}</span></td><td><b>{e(tr["id"])}</b></td>'
            f'<td class="num">{eur(tr["amount_eur"], lang)}</td><td>{e(texts.get(tr["id"], ""))}</td></tr>' for tr in f["trades"]]
    if f["deferred"]:
        ids = ", ".join(x["id"] for x in f["deferred"])
        note = (f"Volgen in een volgende week: maximaal {f['rules']['max_changes_per_week']} wissels per week." if lang == "nl"
                else f"Follow in a later week: at most {f['rules']['max_changes_per_week']} changes per week.")
        rows.append(f'<tr class="muted"><td><span class="tag planned">{t("planned", lang)}</span></td><td colspan="2"><b>{e(ids)}</b></td><td>{e(note)}</td></tr>')
    dec = (f'<table class="dec"><thead><tr><th>{t("action", lang)}</th><th>{t("currency", lang)}</th><th class="num">{t("amount", lang)}</th><th>{t("why", lang)}</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
           if rows else f'<p class="note">{t("no_trades", lang)}</p>')
    pos = []
    for p in f["positions"]:
        pos.append(f'<tr><td><b>{e(p["id"])}</b> <span class="sub-inline">{e(p["name_" + lang])}</span></td><td class="num">{num(p["units"], lang, 0)}</td>'
                   f'<td class="num">{num(p["per_eur"], lang, fx_nd(p["per_eur"]))}</td><td class="num">{eur(p["value_eur"], lang)}</td><td class="num">{num(p["weight_pct"], lang, 1)}%</td>'
                   f'<td class="num {tone(p["spot_week_pct"])}">{num(p["spot_week_pct"], lang, sign=True)}%</td><td class="num">{num(p["rate_pct"], lang)}%</td>'
                   f'<td class="num {tone(p["carry_pts"])}">{num(p["carry_pts"], lang, sign=True)}</td><td>{t(p["trend"], lang) if p["trend"] else "–"}</td><td class="num">{p["rank"] or "–"}</td></tr>')
    pf = f["portfolio"]
    pos.append(f'<tr class="muted"><td><b>{t("cash", lang)}</b></td><td></td><td></td><td class="num">{eur(pf["cash_eur"], lang)}</td><td class="num">{num(pf["cash_pct"], lang, 1)}%</td>'
               f'<td></td><td class="num">{num(pf["ecb_rate_pct"], lang)}%</td><td></td><td></td><td></td></tr>')
    watch = "".join(f"<li>{e(w)}</li>" for w in c.get("watch", []))
    return f'''<section class="flow">
<h2>{t("decisions", lang)}</h2>
{dec}
<h2>{t("positions" if f["trades"] else "positions_now", lang)}</h2>
<table><thead><tr><th>{t("currency", lang)}</th><th class="num">{t("units", lang)}</th><th class="num">{t("rate", lang)}</th><th class="num">{"Value" if lang == "en" else "Waarde"}</th>
<th class="num">{t("weight", lang)}</th><th class="num">{t("w1", lang)}</th><th class="num">{t("policy", lang)}</th><th class="num">{t("carry", lang)}</th><th>{t("trend", lang)}</th><th class="num">{t("rank", lang)}</th></tr></thead>
<tbody>{"".join(pos)}</tbody></table>
<h2>{t("watch", lang)}</h2><ul class="watch">{watch}</ul>
</section>'''


def page_scan(f, c, lang):
    rows = []
    for r in f["scan"]:
        pill = f' <span class="pill">{t("held", lang)}</span>' if r["held"] else ""
        bar = f'<span class="bar"><span style="width:{max(2, r["score"])}%"></span></span>'
        rows.append(f'<tr><td class="num">{r["rank"]}</td><td><b>{e(r["id"])}</b> <span class="sub-inline">{e(r["name_" + lang])}</span>{pill}</td><td class="num">{r["score"]} {bar}</td>'
                    f'<td class="num {tone(r["carry_pts"])}">{num(r["carry_pts"], lang, sign=True)}</td>'
                    f'<td class="num {tone(r["return_3m_pct"])}">{num(r["return_3m_pct"], lang, 1, True)}%</td><td class="num {tone(r["return_6m_pct"])}">{num(r["return_6m_pct"], lang, 1, True)}%</td>'
                    f'<td class="num {tone(r["return_12m_pct"])}">{num(r["return_12m_pct"], lang, 1, True)}%</td><td>{t(r["trend"], lang)}</td></tr>')
    rt = []
    for r in f["rates"]:
        stale = f' <span class="pill">{t("not_current", lang)}</span>' if r["stale"] else ""
        rt.append(f'<tr><td style="white-space:nowrap"><b>{e(r["id"])}</b> <span class="sub-inline">{e(r["bank"])}</span>{stale}</td><td class="num"><b>{num(r["rate_pct"], lang)}%</b></td>'
                  f'<td class="num">{num(r["rate_3m_ago_pct"], lang)}%</td><td class="num">{num(r["rate_1y_ago_pct"], lang)}%</td>'
                  f'<td class="num sub-inline">{long_date(r["changed_on"], lang) if r["changed_on"] else "–"}</td>'
                  f'<td class="num {tone(r["spot_week_pct"])}">{num(r["spot_week_pct"], lang, sign=True) + "%" if r["spot_week_pct"] is not None else ""}</td>'
                  f'<td class="num {tone(r["spot_12m_pct"])}">{num(r["spot_12m_pct"], lang, 1, True) + "%" if r["spot_12m_pct"] is not None else ""}</td>'
                  f'<td class="num {tone(r.get("exp_priced_pts"))}">{"" if r.get("exp_priced_pts") is None or r.get("exp_stale") else num(r["exp_priced_pts"], lang, 2, True)}</td></tr>')
    return f'''<section class="flow">
<h2>{t("scan", lang)}</h2>
<p class="note">{t("scan_intro", lang)}</p>
<table class="scan"><thead><tr><th class="num">#</th><th>{t("currency", lang)}</th><th class="num">{t("score", lang)}</th><th class="num">{t("carry", lang)}</th>
<th class="num">{t("m3", lang)}</th><th class="num">{t("m6", lang)}</th><th class="num">{t("m12", lang)}</th><th>{t("trend", lang)}</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
</section>
<section class="flow">
<h2>{t("rates", lang)}</h2>
<p>{e(c["markets"])}</p>
<table><thead><tr><th>{t("bank", lang)}</th><th class="num">{t("now", lang)}</th><th class="num">{t("m3ago", lang)}</th><th class="num">{t("y1ago", lang)}</th>
<th class="num">{t("changed", lang)}</th><th class="num">{t("vs_eur", lang)}</th><th class="num">{t("vs_eur12", lang)}</th><th class="num">{t("priced", lang)}</th></tr></thead><tbody>{"".join(rt)}</tbody></table>
<p class="note">{t("priced_note", lang)}</p>
<h2>{t("outlook", lang)}</h2>
<p>{e(c.get("outlook", ""))}</p>
{TH.section_html(f.get("theses"), lang, show_direction=True)}
{S.html(S.for_week(f), lang, e)}
</section>'''


def page_method(f, lang):
    r = f["rules"]
    if lang == "nl":
        how = [
            f"De portefeuille is een eurorekening die tegoeden in andere valuta's mag aanhouden: alleen kopen, geen hefboom, niet lenen. Maximaal {r['slots']} valuta's van {r['weight_each_pct']}%, dus een doel van hooguit {r['max_foreign_pct']}% buiten de euro; de rest blijft in euro.",
            f"Elke week worden {r['n_currencies']} valuta's gerangschikt op renteverschil met de euro en op rendement inclusief rente over 3, 6 en 12 maanden. De sterkste met een opwaartse trend vullen de vrije plaatsen.",
            f"Een valuta blijft zolang ze in de top {r['hold_rank']} staat en de trend op is; verkoop op trend volgt na twee weken onder het 200-daags gemiddelde. Een nieuwe valuta vervangt een positie alleen bij minstens {r['margin_pts']} punten meer.",
            f"Maximaal {r['max_changes_per_week']} wissels per week; een positie wordt alleen bijgesteld als ze meer dan {r['band_pts']} procentpunt van haar doel afwijkt. De regels beloven geen beter rendement dan euro's aanhouden.",
        ]
        data = ("Koersen: officiële eurowisselkoersen van de ECB (woensdag, rond 16:00 uur), gecontroleerd tegen Yahoo Finance. Rente: beleidsrentes van de centrale banken (BIS). "
                "Elk tegoed krijgt wekelijks de beleidsrente van zijn valuta bijgeschreven (rente × dagen / 365); dat benadert wat een spaartegoed of termijncontract oplevert, maar is niet gelijk aan het tarief van een bank. "
                f"Transacties tegen de ECB-koers van woensdag met {num(r['cost_bps'] / 100, 'nl')}% geschatte kosten per wissel. Benchmark: euro's tegen de ECB-rente. "
                "De weken vóór de eerste wekelijkse run zijn achteraf met dezelfde regels berekend.")
        disc = ("Dit rapport beschrijft een fictieve modelportefeuille die volgens vaste regels wordt beheerd. Er wordt niet daadwerkelijk belegd. Het is algemene informatie en geen persoonlijk "
                "beleggingsadvies. Valutaposities kunnen snel in waarde dalen; u kunt (een deel van) uw inleg verliezen. In het verleden behaalde resultaten bieden geen garantie voor de toekomst.")
    else:
        how = [
            f"The portfolio is a euro account that may hold balances in other currencies: long only, no leverage, no borrowing. At most {r['slots']} currencies of {r['weight_each_pct']}% each, so a target of at most {r['max_foreign_pct']}% outside the euro; the rest stays in euros.",
            f"Every week {r['n_currencies']} currencies are ranked on their interest-rate gap with the euro and on their 3-, 6- and 12-month return including interest. The strongest in an uptrend fill the free slots.",
            f"A currency stays while it ranks in the top {r['hold_rank']} and its trend is up; a trend sale follows two weeks below the 200-day average. A newcomer replaces a holding only if it scores at least {r['margin_pts']} points higher.",
            f"At most {r['max_changes_per_week']} changes per week; a holding is resized only when it is more than {r['band_pts']} percentage points off target. The rules do not promise to beat holding euros.",
        ]
        data = ("Prices: official ECB euro reference rates (Wednesday, around 16:00 CET), cross-checked against Yahoo Finance. Interest: central-bank policy rates (BIS). "
                "Each balance is credited weekly with its currency's policy rate (rate × days / 365); this approximates a deposit or forward, but is not a bank's actual rate. "
                f"Trades at the Wednesday ECB rate with an estimated {num(r['cost_bps'] / 100, 'en')}% cost per exchange. Benchmark: euros at the ECB rate. "
                "Weeks before the first weekly run were computed afterwards with the same rules.")
        disc = ("This report describes a hypothetical model portfolio managed by fixed rules. No money is actually invested. It is general information, not personal investment advice. "
                "Currency positions can fall quickly; you can lose some or all of your money. Past performance is no guarantee of future results.")
    items = "".join(f"<li>{e(x)}</li>" for x in how)
    how_block = f'<h2>{t("method", lang)}</h2><ol class="how">{items}</ol>' if S.show_method(f) else ""  # stories take its place (except the first report of a month)
    return f'''{how_block}
<h2>{t("data", lang)}</h2><p class="small">{e(data)}</p>
<h2>{t("disclaimer", lang)}</h2><p class="small">{e(disc)}</p>
</section>'''


CSS = f"""
@font-face {{ font-family: Inter; src: url('{(FONTS / "Inter-Regular.otf").as_uri()}'); font-weight: 400; }}
@font-face {{ font-family: Inter; src: url('{(FONTS / "Inter-Medium.otf").as_uri()}'); font-weight: 500; }}
@font-face {{ font-family: Inter; src: url('{(FONTS / "Inter-SemiBold.otf").as_uri()}'); font-weight: 600; }}
@font-face {{ font-family: Inter; src: url('{(FONTS / "Inter-Bold.otf").as_uri()}'); font-weight: 700; }}
@font-face {{ font-family: InterDisplay; src: url('{(FONTS / "InterDisplay-SemiBold.otf").as_uri()}'); font-weight: 600; }}
@page {{ size: A4; margin: 16mm 15mm 16mm 15mm;
  @bottom-left {{ content: var(--footer); font: 7.5pt Inter; color: #8a8882; }}
  @bottom-right {{ content: counter(page) " / " counter(pages); font: 7.5pt Inter; color: #8a8882; }} }}
html {{ font-family: Inter, sans-serif; font-size: 9pt; color: #1d1d1b; line-height: 1.45; }}
.page {{ page-break-after: always; }} .page:last-child {{ page-break-after: auto; }}
h2, h3 {{ page-break-after: avoid; }} tr, li {{ page-break-inside: avoid; }}
.mast {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2px solid #1d1d1b; padding-bottom: 6pt; margin-bottom: 14pt; }}
.brand {{ font: 600 17pt InterDisplay, Inter; letter-spacing: -0.2pt; white-space: nowrap; }}
.subbrand {{ font-size: 8.5pt; color: #6b6a66; }}
.date {{ font-weight: 500; font-size: 9.5pt; }}
h1 {{ font: 600 19pt/1.2 InterDisplay, Inter; margin: 0 0 8pt; letter-spacing: -0.3pt; }}
h2 {{ font: 600 11.5pt InterDisplay, Inter; margin: 16pt 0 6pt; padding-top: 6pt; border-top: 1px solid #e6e4df; }}
h3 {{ font-size: 9pt; font-weight: 600; margin: 10pt 0 4pt; color: #52514e; text-transform: uppercase; letter-spacing: 0.4pt; }}
.lead {{ font-size: 10.5pt; color: #2e2d2a; margin: 0 0 12pt; }}
.kpis {{ display: flex; gap: 8pt; margin-bottom: 4pt; }}
.kpi {{ flex: 1; background: #f6f5f2; border-radius: 4pt; padding: 8pt 9pt; }}
.k-label {{ font-size: 7.5pt; color: #6b6a66; text-transform: uppercase; letter-spacing: 0.3pt; }}
.k-main {{ font: 600 15pt InterDisplay, Inter; margin: 2pt 0; }}
.k-sub {{ font-size: 8pt; color: #6b6a66; }}
.pos {{ color: #1a7f37; }} .neg {{ color: #b42318; }}
table {{ width: 100%; border-collapse: collapse; font-size: 8.3pt; }}
th {{ text-align: left; font-weight: 600; color: #6b6a66; font-size: 7.5pt; text-transform: uppercase; letter-spacing: 0.3pt; border-bottom: 1px solid #1d1d1b; padding: 3pt 4pt; }}
td {{ padding: 4pt 4pt; border-bottom: 1px solid #ecebe7; vertical-align: top; }}
.num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.sub {{ font-size: 7.3pt; color: #6b6a66; }} .sub-inline {{ font-size: 7.3pt; color: #8a8882; }}
.muted td {{ color: #6b6a66; }}
.tag {{ display: inline-block; font-size: 7pt; font-weight: 600; text-transform: uppercase; letter-spacing: 0.3pt; padding: 1.5pt 5pt; border-radius: 3pt; }}
.tag.buy {{ background: #e3f1e7; color: #1a7f37; }} .tag.sell {{ background: #fbe7e5; color: #b42318; }} .tag.planned {{ background: #efeee9; color: #52514e; }}
.tag.pos-bg {{ background: #e3f1e7; color: #1a7f37; }} .tag.neg-bg {{ background: #fbe7e5; color: #b42318; }}
.dec td:last-child {{ width: 52%; }}
.pill {{ font-size: 6.5pt; font-weight: 600; color: #52514e; background: #efeee9; border-radius: 6pt; padding: 0.5pt 4pt; margin-left: 2pt; }}
.pill.new {{ color: #1c5cab; background: #e6eefb; }}
.bar {{ display: inline-block; width: 34pt; height: 4pt; background: #efeee9; border-radius: 2pt; margin-left: 4pt; vertical-align: middle; }}
.bar span {{ display: block; height: 4pt; background: {BLUE}; border-radius: 2pt; }}
.state {{ display: flex; gap: 8pt; align-items: center; font-size: 8.5pt; margin-bottom: 4pt; }}
.note {{ color: #6b6a66; font-size: 8pt; margin: 2pt 0 6pt; }}
.chart-head {{ display: flex; justify-content: space-between; font-size: 8pt; color: #52514e; margin-bottom: 2pt; }}
.legend i {{ display: inline-block; width: 10pt; height: 2pt; vertical-align: middle; margin: 0 3pt 0 8pt; border-radius: 1pt; }}
table.gap {{ margin-top: 10pt; }} h2.top {{ margin-top: 0; }}
b {{ font-feature-settings: "zero" 1; }}
ul.watch, ol.how {{ margin: 0; padding-left: 14pt; }} ul.watch li {{ margin-bottom: 4pt; }}
ol.how li {{ margin-bottom: 2.5pt; font-size: 8.5pt; }}
.small {{ font-size: 7.8pt; color: #3a3936; margin: 0 0 4pt; }}
.kpis {{ margin-bottom: 12pt; }}
.story {{ display: flex; gap: 16pt; margin-top: 8pt; border-top: 1px solid #e6e4df; padding-top: 4pt; }}
.narr {{ flex: 1.45; }} .narr p {{ margin: 0 0 4pt; font-size: 9.3pt; color: #2e2d2a; }}
.att {{ flex: 1; padding-top: 10pt; }}
.att-title {{ font-weight: 600; font-size: 9pt; }} .att-sub {{ font-size: 7.5pt; color: #6b6a66; margin-bottom: 4pt; }}
.att-total {{ font-size: 8pt; color: #52514e; border-top: 1px solid #e6e4df; margin-top: 3pt; padding-top: 3pt; }}
"""

def render_html(f: dict, c: dict, lang: str) -> str:
    css = CSS.replace("var(--footer)", f'"{T["footer"][lang]}"') + S.CSS
    # method, data and disclaimer at the end, after the scan and the radar (review 2026-12-30)
    body = page_summary(f, c, lang) + page_positions(f, c, lang) + page_scan(f, c, lang) + '<section class="flow">' + page_method(f, lang)
    return f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><title>{t("title", lang)} {f["report_date"]}</title><style>{css}</style></head><body>{body}</body></html>'


def layout_problems(html_text: str, pdf_pages: int) -> list[str]:
    """Hard problems only (they block delivery). Length is not one: see layout_warnings."""
    probs = []
    text = re.sub(r"<style>.*?</style>", "", html_text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    for bad in ("/tmp", "/home/", r"\bNone\b", r"\bnan\b", r"\bnull\b"):
        if re.search(bad, text):
            probs.append(f"forbidden text: {bad}")
    ids = WHY_DROP.findall(text)
    if ids:
        probs.append(f"internal identifiers in text: {sorted(set(ids))[:5]}")
    return probs


def layout_warnings(pdf_pages: int) -> list[str]:
    """Soft problems: the report is still correct, so it is sent, with a warning to the owner."""
    return [f"page count {pdf_pages} above 4"] if pdf_pages > 4 else []


def render_cards(f: dict, out_dir: Path) -> dict:
    """The Kansenradar reasoning as a separate English PDF (attachment). {} when there is nothing to show."""
    return TH.render_cards(f.get("theses"), CSS.replace("var(--footer)", '"Weekly FX Review · opportunity radar · information only"'), out_dir,
                           f"kansenradar_en_{f['report_date'].replace('-', '')}", "Weekly FX Review")


def render(f: dict, c: dict, out_dir: Path) -> dict:
    from weasyprint import HTML
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for lang in ("nl", "en"):
        h = render_html(f, c[lang], lang)
        stem = f"weekly_fx_review_{'nl_' if lang == 'nl' else ''}{f['report_date'].replace('-', '')}"
        (out_dir / f"{stem}.html").write_text(h, encoding="utf-8")
        doc = HTML(string=h, base_url=str(ROOT)).render()
        doc.write_pdf(out_dir / f"{stem}.pdf")
        result[lang] = {"pdf": str(out_dir / f"{stem}.pdf"), "pages": len(doc.pages), "problems": layout_problems(h, len(doc.pages)), "warnings": layout_warnings(len(doc.pages))}
    return result
