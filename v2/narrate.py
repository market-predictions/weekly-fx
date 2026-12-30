"""Commentary for the report — narrates facts, never computes or decides.

With CLAUDE_CODE_OAUTH_TOKEN (the owner's Claude subscription) the model writes the text from the facts JSON; every number in
it must already exist in the facts, otherwise it is rejected, retried once, and
replaced by the deterministic fallback text. Without a key the fallback is used.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

import subprocess

LANGS = ("en", "nl")
SECTIONS = ("headline", "what_happened", "why", "what_we_do", "trades", "markets", "outlook", "watch")
BANNED = {
    "en": ["you should", "we recommend", "guaranteed", "will rise", "will fall", "certain to", "buy now", "sell now"],
    "nl": ["u moet", "je moet", "wij raden", "we raden", "gegarandeerd", "zal stijgen", "zal dalen", "nu kopen", "nu verkopen"],
}

SYSTEM = """You write the commentary for a weekly report on a rules-based currency model portfolio run from euros.

Hard rules:
1. Use ONLY the facts in the JSON you receive. Do not add any number, date, rate, event, central-bank decision or name that is not in it.
2. Copy every number exactly as it appears in the facts (same rounding). You may drop a minus sign when the sentence already says "fell"/"daalde".
3. Explain trades mechanically from their "why" and "params": which rule triggered, with its numbers.
4. No forecasts of your own, no personal advice, no "you should". This is a model portfolio run by fixed rules.
   Looking ahead is wanted, but only in two factual ways: (a) what the money market prices for each central bank
   ("rates": exp_priced_pts = the gap between the 3-month money-market rate and the policy rate in exp_month, compared with
   its usual level over the two years before; above 0 = the market leans towards hikes, below 0 = towards cuts; describe it
   as "the market leans towards", never as your view; it is a lean, not a certain decision), and (b) how close the rules are to a
   decision ("outlook": rank against the hold limit, distance to the 200-day trend in trend_gap_pct, the score a candidate
   would need). Rates with exp_stale true are not current: say so or leave them out.
5. Calm, precise, plain language for private investors. The portfolio holds at most a few foreign currencies next to euros;
   each currency earns its own central-bank rate ("carry"). Never claim or imply that the rules will beat holding euros.
6. Rates with "stale": true must be described as not current, or left out.

Never write field names or codes with underscores (such as risk_on or risk_off); use plain words.

Return a JSON object with exactly these keys, in the requested language:
- "headline": one sentence, at most 14 words.
- "what_happened": 2-3 sentences, at most 45 words: result this week and since the start, against the benchmark (euros earning the ECB rate).
- "why": 2-3 sentences, at most 45 words: which currencies contributed most since the start ("contribution_eur"), and the role of interest.
- "what_we_do": 2-3 sentences, at most 50 words: what the rules decided this week and why.
- "trades": a list with one object {"id": <currency code>, "text": <one sentence, at most 35 words>} per trade, then one per deferred change.
- "markets": 2-3 sentences, at most 60 words, on the rates table: policy rates, recent changes, and currency moves against the euro.
- "outlook": 3-4 sentences, at most 90 words, looking ahead: what the money market prices for the central banks of the held currencies
  and the euro, and which central banks are priced to move most; then what would make the rules act.
- "watch": a list of 2-3 short sentences (at most 20 words each) on what the rules are watching next.
"""


# ── Number check ─────────────────────────────────────────────────────────────
NUM_RE = re.compile(r"(?<![\w])-?\d[\d.,]*")
IDENT_RE = re.compile(r"\b[a-z]+_[a-z_]+\b")  # field names such as risk_on must never reach the reader


def _parse(token: str, lang: str) -> float | None:
    t = token.strip(".,")
    if not t or not re.search(r"\d", t):
        return None
    if lang == "nl":
        t = t.replace(".", "").replace(",", ".") if "," in t else (t.replace(".", "") if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t) else t)
    else:
        t = t.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def allowed_numbers(facts: Any) -> set[float]:
    out: set[float] = set()

    def walk(x):
        if isinstance(x, bool):
            return
        if isinstance(x, (int, float)):
            out.add(round(abs(float(x)), 2))  # the value as displayed (2 decimals)
            out.add(abs(float(x)))  # or exactly as it stands in the facts
        elif isinstance(x, str):
            for tok in NUM_RE.findall(x):
                v = _parse(tok, "en")
                if v is not None:
                    out.add(round(abs(v), 2))
            for part in re.findall(r"\d+", x):  # dates and codes: 2026, 11, 14
                out.add(float(int(part)))
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(facts)
    return out


def unknown_numbers(text: str, lang: str, allowed: set[float]) -> list[str]:
    bad = []
    for tok in NUM_RE.findall(text):
        v = _parse(tok, lang)
        if v is None:
            continue
        a = abs(v)
        if a not in allowed:
            bad.append(tok)
    return bad


# Length budget: the report is tested at exactly these lengths (acceptance.worst_week), so longer text could break the page limit.
LIMITS = {"headline": 16, "what_happened": 45, "why": 45, "what_we_do": 50, "markets": 60, "outlook": 90, "watch_items": 3, "watch_item": 20, "trade": 35}


def length_problems(sections: dict) -> list[str]:
    problems = []
    for k in ("headline", "what_happened", "why", "what_we_do", "markets", "outlook"):
        if len(str(sections.get(k, "")).split()) > LIMITS[k]:
            problems.append(f"{k} longer than {LIMITS[k]} words")
    watch = sections.get("watch", [])
    if len(watch) > LIMITS["watch_items"] or any(len(str(w).split()) > LIMITS["watch_item"] for w in watch):
        problems.append(f"watch: at most {LIMITS['watch_items']} items of {LIMITS['watch_item']} words")
    if any(isinstance(t, dict) and len(str(t.get("text", "")).split()) > LIMITS["trade"] for t in sections.get("trades", [])):
        problems.append(f"trade text longer than {LIMITS['trade']} words")
    return problems


def check(sections: dict, lang: str, facts: dict) -> list[str]:
    problems = []
    for k in SECTIONS:
        if k not in sections:
            problems.append(f"missing section {k}")
    allowed = allowed_numbers(facts)
    texts = []
    for k in ("headline", "what_happened", "why", "what_we_do", "markets", "outlook"):
        texts.append(str(sections.get(k, "")))
    texts += [str(t.get("text", "")) for t in sections.get("trades", []) if isinstance(t, dict)]
    texts += [str(t) for t in sections.get("watch", [])]
    blob = "\n".join(texts)
    for tok in unknown_numbers(blob, lang, allowed):
        problems.append(f"number not in facts: {tok}")
    for tok in sorted(set(IDENT_RE.findall(blob))):
        problems.append(f"internal identifier: {tok} (write plain words)")
    low = blob.lower()
    for b in BANNED[lang]:
        if b in low:
            problems.append(f"banned phrase: {b}")
    return problems


# ── Model call ───────────────────────────────────────────────────────────────
def _parse_json(text: str) -> dict:
    """The model is asked for bare JSON; tolerate a ```json fence or text around it."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in model answer")
    return json.loads(m.group(0))


def _call_claude(facts: dict, lang: str, feedback: str | None) -> dict:
    """One call to Claude through the Claude Code CLI, authenticated with the owner's
    Claude subscription (CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`): no API key
    or separate credits. No tools, no session saved; the prompt goes in on stdin."""
    model = os.environ.get("V2_CLAUDE_MODEL", "sonnet")
    lang_name = {"en": "English", "nl": "Dutch (Netherlands; use comma as decimal separator, e.g. 0,49%)"}[lang]
    user = f"Language: {lang_name}.\n\nFacts JSON:\n{json.dumps(facts, ensure_ascii=False)}"
    if feedback:
        user += f"\n\nYour previous answer was rejected: {feedback}. Fix it; use only numbers that appear in the facts."
    user += "\n\nAnswer with the JSON object only, no other text."
    r = subprocess.run(
        ["claude", "-p", "--model", model, "--system-prompt", SYSTEM, "--tools", "",
         "--output-format", "json", "--no-session-persistence"],
        input=user, capture_output=True, text=True, timeout=300)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"claude exit {r.returncode}: {(r.stderr or r.stdout)[-200:]}")
    if r.returncode != 0 or out.get("is_error"):
        raise RuntimeError(f"claude exit {r.returncode}: {str(out.get('result'))[:200]}")
    return _parse_json(out["result"])


def _facts_for_model(facts: dict) -> dict:
    return {k: v for k, v in facts.items() if k not in ("chart", "theses", "stories")}  # the radar has its own section and its own Claude step


# ── Deterministic fallback ───────────────────────────────────────────────────
def _fmt(v: float, lang: str, nd: int = 2) -> str:
    s = f"{v:,.{nd}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") if lang == "nl" else s


def name(facts: dict, c: str, lang: str) -> str:
    for s in facts["scan"] + facts["positions"]:
        if s["id"] == c:
            return s["name_" + lang]
    return "euro" if c == "EUR" else c


def reason_text(t: dict, lang: str) -> str:
    p, w, nl = t.get("params") or {}, t.get("why"), lang == "nl"
    f = lambda v, nd=1: _fmt(v, lang, nd)
    if w == "selected":
        return (f"Nieuw: plaats {p['rank']} van {p['n']} in de scan (score {p['score']}), opwaartse trend; renteverschil met de euro {f(p['carry_pts'], 2)} procentpunt." if nl
                else f"New: rank {p['rank']} of {p['n']} in the scan (score {p['score']}), in an uptrend; rate gap with the euro {f(p['carry_pts'], 2)} percentage points.")
    if w == "trend_down":
        return ("Twee weken op rij onder het 200-daags gemiddelde: de trend is gekeerd, de positie gaat terug naar euro." if nl
                else "Below its 200-day average for two weeks running: the trend has turned, so the position goes back to euros.")
    if w == "rank_dropped":
        return (f"Gezakt naar plaats {p['rank']} van {p['n']}; een valuta blijft alleen zolang ze in de top {p['keep']} staat." if nl
                else f"Dropped to rank {p['rank']} of {p['n']}; a currency stays only while it ranks in the top {p['keep']}.")
    if w == "replaced":
        return (f"Vervangen door {p['new_id']}: score {p['new_score']} tegen {p['old_score']}, minstens {p['margin']} punten verschil." if nl
                else f"Replaced by {p['new_id']}: score {p['new_score']} against {p['old_score']}, a margin of at least {p['margin']} points.")
    if w == "resize":
        return (f"Gewicht {f(p['weight_pct'])}% tegen doel {f(p['target_pct'])}%; bijgesteld omdat het verschil groter is dan {p['band_pts']} procentpunt." if nl
                else f"Weight {f(p['weight_pct'])}% against a target of {f(p['target_pct'])}%; resized because the gap exceeds {p['band_pts']} percentage points.")
    if w == "not_rankable":
        return ("Geen actuele koers of rente meer: de positie gaat terug naar euro." if nl else "No current rate or interest rate: the position goes back to euros.")
    return w or ""


def fallback(facts: dict, lang: str) -> dict:
    p, nl = facts["portfolio"], lang == "nl"
    f = lambda v, nd=2: _fmt(v, lang, nd)
    up = lambda v: (("steeg" if v >= 0 else "daalde") if nl else ("rose" if v >= 0 else "fell"))
    from v2.render import long_date
    start = long_date(facts["track_record_start"], lang)
    headline = (f"Portefeuille {up(p['week_return_pct'])} {f(abs(p['week_return_pct']))}% deze week" if nl
                else f"Portfolio {up(p['week_return_pct'])} {f(abs(p['week_return_pct']))}% this week")
    diff = p["difference_vs_benchmark_pts"]
    happened = (f"De modelportefeuille {up(p['week_return_pct'])} deze week {f(abs(p['week_return_pct']))}%, tegen {f(p['benchmark_week_return_pct'])}% voor euro's tegen de ECB-rente. "
                f"Sinds {start} is het rendement {f(p['since_start_return_pct'])}% tegen {f(p['benchmark_since_start_return_pct'])}%, "
                + (f"een voorsprong van {f(diff)} procentpunt." if diff > 0 else f"een achterstand van {f(abs(diff))} procentpunt." if diff < 0 else "gelijk aan de benchmark.")
                if nl else
                f"The model portfolio {up(p['week_return_pct'])} {f(abs(p['week_return_pct']))}% this week, against {f(p['benchmark_week_return_pct'])}% for euros at the ECB rate. "
                f"Since {start} it returned {f(p['since_start_return_pct'])}% against {f(p['benchmark_since_start_return_pct'])}%, "
                + (f"{f(diff)} percentage points ahead." if diff > 0 else f"{f(abs(diff))} percentage points behind." if diff < 0 else "level with the benchmark."))
    con = [c for c in facts["contribution_eur"] if c["id"] != "EUR"]
    why = ""
    if con:
        best, worst = con[0], con[-1]
        why = (f"Sinds de start leverde {name(facts, best['id'], lang)} het meeste op ({f(best['eur'])} euro)" if nl
               else f"Since the start the {name(facts, best['id'], lang)} contributed most ({f(best['eur'])} euros)")
        if worst["id"] != best["id"] and worst["eur"] < 0:
            why += (f"; {name(facts, worst['id'], lang)} kostte het meest ({f(worst['eur'])} euro). " if nl
                    else f"; the {name(facts, worst['id'], lang)} cost most ({f(worst['eur'])} euros). ")
        else:
            why += ". "
    why += (f"Rente op alle tegoeden bracht sinds de start {f(p['interest_since_start_eur'])} euro op, waarvan {f(p['interest_week_eur'])} euro deze week." if nl
            else f"Interest on all balances has earned {f(p['interest_since_start_eur'])} euros since the start, {f(p['interest_week_eur'])} euros of it this week.")
    n_tr, n_def = len(facts["trades"]), len(facts["deferred"])
    held = ", ".join(x["id"] for x in facts["positions"]) or ("geen" if nl else "none")
    what_we_do = (("Geen transacties deze week" if not n_tr else f"De regels leiden deze week tot {n_tr} transacties") + (f"; {n_def} wijzigingen volgen later door het maximum van {facts['rules']['max_changes_per_week']} per week" if n_def else "")
                  + f". In bezit na deze week: {held}; {f(p['foreign_pct'], 1)}% buiten de euro." if nl else
                  ("No trades this week" if not n_tr else f"The rules lead to {n_tr} trades this week") + (f"; {n_def} changes follow later because of the limit of {facts['rules']['max_changes_per_week']} a week" if n_def else "")
                  + f". Held after this week: {held}; {f(p['foreign_pct'], 1)}% outside the euro.")
    trades = [{"id": t["id"], "text": reason_text(t, lang)} for t in facts["trades"]]
    trades += [{"id": x["id"], "text": reason_text(x, lang) + (" Gepland voor een volgende week." if nl else " Planned for a later week.")} for x in facts["deferred"]]
    moves = [r for r in facts["rates"] if r["spot_week_pct"] is not None]
    markets = ""
    if moves:
        hi, lo = max(moves, key=lambda r: r["spot_week_pct"]), min(moves, key=lambda r: r["spot_week_pct"])
        markets = (f"Sterkste valuta tegen de euro deze week: {name(facts, hi['id'], lang)} ({f(hi['spot_week_pct'])}%); zwakste: {name(facts, lo['id'], lang)} ({f(lo['spot_week_pct'])}%). " if nl
                   else f"Strongest currency against the euro this week: the {name(facts, hi['id'], lang)} ({f(hi['spot_week_pct'])}%); weakest: the {name(facts, lo['id'], lang)} ({f(lo['spot_week_pct'])}%). ")
    markets += (f"De ECB-rente staat op {f(p['ecb_rate_pct'])}%." if nl else f"The ECB rate stands at {f(p['ecb_rate_pct'])}%.")
    watch = [(f"Gepland: {'koop' if x['kind'] == 'entry' else 'verkoop'} {x['id']}." if nl else f"Planned: {'buy' if x['kind'] == 'entry' else 'sell'} {x['id']}.") for x in facts["deferred"][:2]]
    edge = [r for r in facts["scan"] if r["held"] and r["rank"] > facts["rules"]["hold_rank"] - 2]
    watch += [(f"{r['id']} staat op plaats {r['rank']}; boven plaats {facts['rules']['hold_rank']} blijft de positie." if nl
               else f"{r['id']} ranks {r['rank']}; the position stays while it ranks {facts['rules']['hold_rank']} or better.") for r in edge[:2]]
    watch = watch or ["Geen geplande wijzigingen." if nl else "No planned changes."]
    return {"headline": headline, "what_happened": happened, "why": why, "what_we_do": what_we_do, "trades": trades, "markets": markets,
            "outlook": outlook_text(facts, lang), "watch": watch}


def outlook_text(facts: dict, lang: str) -> str:
    nl, f = lang == "nl", (lambda v, nd=2: _fmt(v, lang, nd))
    held = {p["id"] for p in facts["positions"]} | {"EUR"}
    pr = [r for r in facts["rates"] if r["exp_priced_pts"] is not None and not r["exp_stale"]]
    parts = []
    if pr:
        mo = max(r["exp_month"] for r in pr)
        from v2.render import MONTHS
        mlabel = f"{MONTHS[lang][int(mo[5:]) - 1]} {mo[:4]}"
        def say(r):
            v = r["exp_priced_pts"]
            who = r["bank"]
            if abs(v) < 0.1:
                return (f"{who}: geen duidelijke richting ({f(v)})" if nl else f"{who}: no clear lean ({f(v)})")
            return ((f"{who}: neiging naar verhoging (+{f(v)})" if v > 0 else f"{who}: neiging naar verlaging ({f(v)})") if nl
                    else (f"{who}: leaning towards a hike (+{f(v)})" if v > 0 else f"{who}: leaning towards a cut ({f(v)})"))
        hs = [r for r in pr if r["id"] in held]
        parts.append((f"Wat de geldmarkt in {mlabel} prijsde, in procentpunt boven of onder normaal: " if nl else f"What the money market priced in {mlabel}, in percentage points above or below normal: ") + "; ".join(say(r) for r in hs) + ".")
        big = max((r for r in pr if r["id"] not in held), key=lambda r: abs(r["exp_priced_pts"]), default=None)
        if big and abs(big["exp_priced_pts"]) >= 0.1:
            parts.append((f"Sterkste neiging buiten de portefeuille: {say(big)}." if nl else f"Strongest lean outside the portfolio: {say(big)}."))
    for o in facts.get("outlook", []):
        if o["held"] and o.get("trend_gap_pct") is not None and o["trend_gap_pct"] < 1:
            g = o["trend_gap_pct"]
            parts.append((f"{o['id']} staat {f(abs(g))}% {'boven' if g >= 0 else 'onder'} zijn 200-daags gemiddelde; twee weken eronder en de regels verkopen." if nl
                          else f"{o['id']} is {f(abs(g))}% {'above' if g >= 0 else 'below'} its 200-day average; two weeks below it and the rules sell."))
        if not o["held"] and o.get("score_needed_to_replace"):
            parts.append(f"Eerste kandidaat is {o['id']} (score {o['score']}); die komt erin bij een score van {o['score_needed_to_replace']} en een opwaartse trend." if nl
                         else f"First candidate is {o['id']} (score {o['score']}); it enters at a score of {o['score_needed_to_replace']} with an uptrend.")
    return " ".join(parts) or ("Geen gegevens over verwachtingen beschikbaar." if nl else "No expectation data available.")


def narrate(facts: dict) -> dict:
    """Return {"en": sections, "nl": sections, "source": {...}, "problems": {...}}."""
    out: dict[str, Any] = {"source": {}, "problems": {}}
    model_facts = _facts_for_model(facts)
    for lang in LANGS:
        sections, problems = None, []
        if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
            feedback = None
            for attempt in (1, 2):
                try:
                    cand = _call_claude(model_facts, lang, feedback)
                    problems = check(cand, lang, facts) + length_problems(cand)
                    if not problems:
                        sections = cand
                        out["source"][lang] = f"ai:claude-{os.environ.get('V2_CLAUDE_MODEL', 'sonnet')}:attempt{attempt}"
                        break
                    feedback = "; ".join(problems[:10])
                except Exception as exc:
                    problems = [f"api_error: {type(exc).__name__}: {str(exc)[:120]}"]
                    break
        else:
            problems = ["no CLAUDE_CODE_OAUTH_TOKEN"]
        if sections is None:
            sections = fallback(facts, lang)
            out["source"][lang] = "fallback"
            fb = check(sections, lang, facts)
            if fb:
                raise SystemExit(f"fallback text failed its own number check ({lang}): {fb}")
        out[lang] = sections
        out["problems"][lang] = problems
    return out
