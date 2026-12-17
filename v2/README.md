# Weekly FX Review — v2

A weekly, rules-based currency model portfolio run from euros, published as a 3-page
report in Dutch and English. Goal and definition of done: `../OUTCOME.md`.

**Design rule:** code computes and decides; the AI (optional) only writes commentary, and
every number in that commentary must already exist in the computed facts.

## The portfolio

A euro account that may hold balances in other currencies. Long only, no leverage, no borrowing.

- **Universe:** USD, GBP, JPY, CHF, AUD, CAD, NZD, SEK, NOK, MXN (`universe.yml`).
- **Score (0–100):** half the percentile rank of the policy-rate gap with the euro (carry), half the average
  percentile rank of the 3-, 6- and 12-month return against holding euros, interest included.
- **Holdings:** at most 3 currencies of 33% (fully invested when three qualify; otherwise the rest stays in euros). A currency enters when it ranks best and
  its trend is up (excess-return index above its 200-day average); it stays while it ranks in the top 6 and its
  trend holds (exit after 2 weekly closes below). A newcomer replaces the weakest holding only with ≥ 20 points more.
  At most 2 changes a week; resize only when > 3 points off target. 5 bp cost per exchange.
- **Interest (carry):** every balance, including euro cash, is credited weekly with its currency's policy rate
  (balance × rate × days / 365, rate in force at the start of the week) and booked in `state/interest.csv`.
  So value = units × rate + cash holds to the cent, and every week can be replayed from the ledgers.
- **Benchmark:** 100% euro at the ECB rate. The rules do not promise to beat it.

## The weekly cycle (`run_weekly.py`)

1. **Data** – ECB reference rates (Wednesday) and BIS policy rates → `state/fx.csv`, `state/rates.csv`.
   No ECB rate for that Wednesday (outside TARGET holidays) or a stale policy rate **blocks** the run.
2. **Cross-check** – every ECB rate against Yahoo; > 2% apart **blocks** the run.
3. **Book** – interest since last week, scan, decide, trade (`book.step`, `engine.py`).
4. **Report** – facts → Kansenradar (`thesis.py`, information only) → commentary (AI or fixed fallback) → PDF ×2 → checks (incl. a full ledger replay).
5. **Deliver** – per `delivery.yml` (`off` / `trial` / `live`).
6. **Commit** – only if every step succeeded. A failed run changes nothing, alerts the owner and can be rerun.

## Files

| File | Role |
|---|---|
| `universe.yml`, `policy.yml`, `delivery.yml` | Currencies · rules and benchmark · delivery mode |
| `sources.py`, `market.py` | ECB, BIS and Yahoo fetchers · saved market data |
| `engine.py` | Scan, decision, interest and trade bookkeeping — pure functions |
| `book.py` | Saved state, one weekly step, and the ledger replay |
| `facts.py`, `narrate.py`, `render.py`, `mailer.py` | Report numbers · text · PDF · email |
| `run_weekly.py` | The weekly cycle above |
| `backfill.py` | (Re)start the portfolio from `track_record_start` with the same code |
| `simulate.py` | Historical test since 2007 → `evidence/simulation.json` |
| `expectations.py` | OECD 3-month money-market rates: what the market prices per central bank (report context, not a rule input) |
| `research.py` | Candidate rules chosen on 2007–2016, tested on 2017–2026 → `evidence/research_rules.json` |
| `thesis.py`, `thesis.yml` | Kansenradar (information only, since 2026-12-17): Claude (Opus, owner's subscription, 2 calls a week, no fallback model) writes a world view on central banks, terms of trade and risk appetite, gives every currency a chance to beat a euro deposit over 4 weeks, and proposes at most 2 theses (up or down; down = warning); a red team not told the analyst's chance argues against each. Logged in `state/theses.json`, `thesis_*.csv`, scored against momentum (pre-registered). Same `thesis.py` as weekly-etf and weekly-index. Reasoning: English PDF attached to the mail |
| `acceptance.py` | Checks against `OUTCOME.md` (`python -m v2.acceptance`) |

## Operating

- **Go live:** set `mode: live` in `delivery.yml` (owner's decision).
- **Check the email:** Actions → *Weekly FX Review (v2)* → *Run workflow* → `resend` (owner only).
- **Change a rule:** edit `policy.yml`, run `python -m v2.simulate`, compare `evidence/simulation.json`, then
  `python -m v2.backfill` to recompute the track record with the new rule (owner's decision).
- **A run failed:** the alert links the log; `RUN_BLOCKED` says why. Fix, then rerun the workflow.

## Known limits

- Policy rates approximate what a deposit or forward earns; a bank pays less, and negative rates are booked as charged.
- The ECB rate is a 14:15 CET fixing, not a close; Yahoo is taken at another time, hence the 2% tolerance.
- Weeks before the first weekly run (and the historical test) are computed with rules chosen in 2026: hindsight.
