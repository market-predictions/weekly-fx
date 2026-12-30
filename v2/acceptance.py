"""Acceptance: does the product meet OUTCOME.md? Offline, deterministic, under a minute.

Each check names the failure it prevents. Run: python -m v2.acceptance
"""
from __future__ import annotations

import json
import tempfile
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
STATE = ROOT / "state"
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def pol() -> dict:
    return yaml.safe_load((ROOT / "policy.yml").read_text())


def history_reconciles() -> None:
    """Prevents: a value that does not equal units × rate + cash, or holdings that no ledger explains (the v1 failure: 3.24 USD gap, weights summing to 132%)."""
    from v2 import book as B
    bad = B.replay(STATE, float(pol()["starting_capital_eur"]))
    n = len(B.read(STATE, "history.csv"))
    check(n > 0 and not bad, f"every saved week replays from the ledgers and reconciles to the cent ({n} weeks){' — ' + '; '.join(bad[:3]) if bad else ''}")


def fresh_state() -> None:
    """Prevents: a report built on a portfolio that stopped being updated (v1: last report 5 Aug 2026)."""
    from v2 import book as B
    age = (date.today() - date.fromisoformat(B.load(STATE)["as_of"])).days
    check(age <= 15, f"saved portfolio is at most 15 days old ({age} days)")


def rules_hold() -> None:
    """Prevents: holdings or trading outside the agreed limits (leverage, concentration, churn)."""
    from v2 import book as B
    p = pol()
    hist = B.read(STATE, "history.csv")
    vals = B.read(STATE, "valuations.csv")
    nav = {h["date"]: float(h["nav_eur"]) for h in hist}
    max_w = max((float(v["value_eur"]) / nav[v["date"]] for v in vals), default=0)
    cap = p["slots"]["weight_each"] + p["turnover"]["rebalance_band_pts"] / 100
    check(max_w <= cap + 1e-9, f"no currency above {cap:.0%} of the portfolio after trading (max {max_w:.1%})")
    count = {}
    for v in vals:
        count[v["date"]] = count.get(v["date"], 0) + 1
    check(max(count.values(), default=0) <= p["slots"]["count"] + p["turnover"]["max_currency_changes_per_week"],
          f"at most {p['slots']['count']} currencies held (+ changes still pending): max {max(count.values(), default=0)}")
    check(all(float(h["cash_eur"]) >= 0 for h in hist) and all(float(v["units"]) > 0 for v in vals), "no borrowing: euro cash and every balance stay positive")
    changes = {}
    for t in B.read(STATE, "trades.csv"):
        if not t["reason"].startswith("resize"):
            changes[t["date"]] = changes.get(t["date"], 0) + 1
    first = hist[0]["date"] if hist else ""
    mx = max((n for d, n in changes.items() if d != first), default=0)
    check(mx <= p["turnover"]["max_currency_changes_per_week"], f"at most {p['turnover']['max_currency_changes_per_week']} currency changes a week after the start (max {mx})")


def report_ok() -> None:
    """Prevents: a broken or too long report, internal words, or numbers in the text that the facts do not contain."""
    from v2 import narrate as N
    from v2 import render as R
    latest = sorted((ROOT / "evidence").glob("report_*"))
    check(bool(latest), "a report exists in evidence/")
    if not latest:
        return
    facts = json.loads((latest[-1] / "facts.json").read_text())
    saved = json.loads((latest[-1] / "commentary.json").read_text())
    full_theses(facts)
    for lang in ("nl", "en"):
        probs = N.check(saved[lang], lang, facts)
        check(not probs, f"latest report text ({lang.upper()}): every number is in the facts{' — ' + '; '.join(probs[:3]) if probs else ''}")
    commentary = N.narrate(facts)  # fallback without a key; raises if it fails the number check
    with tempfile.TemporaryDirectory() as tmp:
        res = R.render(facts, commentary, Path(tmp))
    for lang, r in res.items():
        check(r["pages"] <= 4 and not r["problems"], f"report {lang.upper()} ≤ 4 pages, no layout problems ({r['pages']} pages{'; ' + '; '.join(r['problems']) if r['problems'] else ''})")
    over = [p for lang in ("nl", "en") for p in N.length_problems(commentary[lang])]
    check(not over, f"commentary within the length budget the page test assumes{' — ' + '; '.join(over) if over else ''}")
    wf, wc = worst_week(facts, commentary)
    with tempfile.TemporaryDirectory() as tmp:
        res = R.render(wf, wc, Path(tmp))
    for lang, r in res.items():
        check(r["pages"] <= 5 and not r["problems"], f"busiest plausible week, report {lang.upper()} ≤ 5 pages ({r['pages']} pages{'; ' + '; '.join(r['problems']) if r['problems'] else ''})")


def worst_week(facts: dict, commentary: dict) -> tuple[dict, dict]:
    """The busiest week the rules allow, on top of the current state.

    Prevents: a report that only fits in a quiet week (the plain render sees only the current week).
    Sizes: 6 trades (3 currency slots sold and bought), 3 deferred changes, and commentary at the
    longest length narrate accepts (narrate.LIMITS).
    """
    import copy
    f, c = copy.deepcopy(facts), copy.deepcopy(commentary)
    ids = [p["id"] for p in f["positions"]] or ["USD"]
    from v2.narrate import LIMITS
    filler = ("De portefeuille steeg deze week licht dankzij de rente op de vreemde valuta, terwijl de euro "
              "tegenover de dollar iets terrein verloor en de centrale banken afwachtend bleven.").split()
    words = lambda n: " ".join((filler * 5)[:n])
    f["trades"] = [dict((f["trades"] or [{}])[0], id=ids[k % len(ids)]) for k in range(6)] if f["trades"] else f["trades"]
    for lang in ("en", "nl"):
        s = c[lang]
        s["headline"] = words(LIMITS["headline"])
        for k in ("what_happened", "why", "what_we_do", "markets", "outlook"):
            s[k] = words(LIMITS[k])
        s["watch"] = [words(LIMITS["watch_item"])] * LIMITS["watch_items"]
        s["trades"] = [{"id": ids[k % len(ids)], "text": words(LIMITS["trade"])} for k in range(6)]
    return f, c


def full_theses(facts: dict) -> dict:
    """The Kansenradar at its fullest is a normal week once it runs: every row, the longest titles, a full world view."""
    from v2 import thesis as TH
    facts["theses"] = TH.fullest(TH.config(), [r["id"] for r in facts["scan"]] or ["USD", "GBP", "JPY"], facts["report_date"])
    from v2 import stories as S  # stories of the week at their longest, three of them
    facts["stories"] = S.fullest(S.config())
    return facts


def radar() -> None:
    """Prevents: an ungrounded or anchored thesis, a broken score, or a reasoning attachment that does not render."""
    from v2 import render as R
    from v2 import thesis as TH
    ids = [c["id"] for c in yaml.safe_load((ROOT / "universe.yml").read_text())["currencies"]]
    for ok, what in TH.acceptance_checks(TH.config(), ids, held=ids[0]):
        check(ok, what)
    f = full_theses({"report_date": "2026-12-16", "scan": [{"id": i} for i in ids]})
    with tempfile.TemporaryDirectory() as tmp:
        res = R.render_cards(f, Path(tmp))
        check(bool(res) and res["en"].exists() and res["en"].stat().st_size > 5000, "radar: the English reasoning attachment renders")


def no_addresses_in_repo() -> None:
    """Prevents: email addresses in a public repository (v1 had the recipient in the code)."""
    import re
    hits = []
    for p in REPO.rglob("*"):
        if p.is_file() and ".git" not in p.parts and p.suffix in (".py", ".yml", ".yaml", ".md", ".txt", ".json") and "evidence" not in p.parts:
            if re.search(r"[A-Za-z0-9._%+-]+@(gmail|outlook|hotmail|yahoo)\.", p.read_text(errors="ignore")):
                hits.append(str(p.relative_to(REPO)))
    check(not hits, f"no email addresses in the repository{' — ' + ', '.join(hits) if hits else ''}")


def size_budget() -> None:
    """Prevents: the document and workflow growth that buried v1 (16 workflows, 25 prompt and control files)."""
    docs = [p for p in REPO.rglob("*.md") if ".git" not in p.parts]
    flows = list((REPO / ".github" / "workflows").glob("*.yml"))
    check(len(docs) <= 5, f"≤ 5 documentation files ({len(docs)}: {', '.join(sorted(str(p.relative_to(REPO)) for p in docs)[:8])})")
    check(len(flows) <= 5, f"≤ 5 workflows ({len(flows)})")



def stories_rules() -> None:
    """Stories of the week (v2/stories.py): status by code, no invented numbers or sources, no anchoring of the radar."""
    from v2 import stories as S
    for ok, what in S.acceptance_checks():
        check(ok, "stories: " + what)

def main() -> None:
    for step in (history_reconciles, fresh_state, rules_hold, radar, report_ok, no_addresses_in_repo, size_budget, stories_rules):
        try:
            step()
        except Exception as exc:  # a crashing check is a failing check
            check(False, f"{step.__name__} crashed: {type(exc).__name__}: {exc}")
    print(f"\nACCEPTANCE {'OK' if not failures else 'FAILED'} ({len(failures)} failing)")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
