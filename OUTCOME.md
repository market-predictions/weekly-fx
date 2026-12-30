# OUTCOME — weekly-fx (wekelijks FX-rapport)

**Doel:** elke donderdag vóór 08:00 (NL-tijd) een correct, helder NL/EN-rapport over een regelgebaseerde
valuta-modelportefeuille in euro bij de lezers. Opbouw zoals `weekly-etf-eu`, met wat FX eigen maakt:
renteverschillen (carry), centrale banken, valuta's in plaats van fondsen.

**Klaar als** (automatisch getoetst):
- de wekelijkse run is geslaagd en het rapport verzonden, of de eigenaar kreeg een waarschuwing (`weekly.yml`);
- elke week in de historie is uit de grootboeken (transacties + rente) na te rekenen, en waarde = eenheden × koers + kas, tot op de cent (`acceptance.yml`);
- het rapport is maximaal 4 pagina's, zonder interne termen, en elk getal in de tekst staat in de berekende feiten (`acceptance.yml`);
- de portefeuille houdt zich aan `v2/policy.yml`: alleen long, geen hefboom, ≤ 36% per valuta (3 × 33% + 3 punt marge), ≤ 2 wissels per week (`acceptance.yml`);
- geen koers ouder dan de woensdag van het rapport; geen e-mailadressen in de repo.

**Alleen met akkoord van de eigenaar:** naar lezers versturen (`v2/delivery.yml` → `live`) · ontvangers wijzigen ·
beslisregels of benchmark wijzigen (`v2/policy.yml`) · valuta's toevoegen of verwijderen (`v2/universe.yml`).

**Status:** zie de laatste run van *Weekly FX Review (v2)*.

## Open vraag aan de eigenaar
- Hoe voert een lezer dit uit (multi-valutarekening, termijncontracten, valuta-ETF's)? Het model gaat nu uit van een
  rekening met tegoeden in vreemde valuta die de beleidsrente opleveren; het antwoord kan de kosten en de rente veranderen.

## Besluiten
- 2026-12-30 — Verhalen van de week (alleen informatie; eigenaar: "goede lengte en toon, laten we beginnen met 3, voor alle vier, maar kijk goed naar de differentiatie"). Max. 3 korte verhalen bij de Kansenradar; hoek voor dit rapport: centrale banken, renteverschil met de euro en het risico bij paniek; waarschuwingen op valuta in bezit eerst. Status door code (nieuw/sterker/zwakker/afgesloten), dossier in `v2/state/stories.json`, geschreven door Sonnet nadat de kansen vastliggen (geen extra Opus-aanroep, geen terugkoppeling naar de radar). Proef op echte data: `v2/evidence/story_probe_20261223/`.
- 2026-12-17 — Kansenradar ingebouwd (alleen informatie; eigenaar: "Bouw hem alvast ... FX is wat anders dan indexen"). Eigen verhaal voor FX: centrale banken tegen wat de geldmarkt prijst, ruilvoet, risicosentiment, interventie en politiek; maatstaf = euro-deposito tegen de ECB-rente; regime = VIX (rust/onrust) × dollar. Elke week een kans per valuta (4 weken) en max. 2 theses, omhoog of omlaag (omlaag = waarschuwing; de portefeuille blijft alleen long). Vooraf vastgelegd in `v2/thesis.yml`, eerste oordeel na 52 weken.
- 2026-12-14 — Herbouw v2 op het model van `weekly-etf-eu`; oude opzet verwijderd (staat in de git-historie van `main` vóór deze wijziging). Eigenaar: "ga verder op basis van jouw aanbevelingen". Daarmee vastgesteld: basisvaluta EUR · alleen long, geen hefboom · universum G10 + MXN · benchmark 100% euro tegen de ECB-rente · donderdag, NL + EN · nieuwe start per 7 januari 2026, eerdere weken met dezelfde regels berekend · dagelijkse `prediction.py` en technische overlay gestopt (horen niet bij dit product).
- 2026-12-14 — Eigenaar wil meer dynamiek en streven naar alpha, met redelijke demping. Regels naar 3 valuta's × 33% (gekozen op 2007–2016, getoetst op 2017–2026: +2,49%/jaar tegen 1,30% voor euro's, volatiliteit 5,5%, grootste daling −14%; `v2/evidence/research_rules.json`). Geen aantoonbare alpha: het verschil valt binnen de statistische ruis.
- 2026-12-14 — Long-short onderzocht op verzoek van de eigenaar (5 varianten, max. 2x bruto, zelfde train/test): geen enkele variant beter dan long-only; beste test +1,68%/jaar bij −11% daling, momentum long-short −0,68%/jaar. Niet ingevoerd; de engine kan het wel (`shorts` in policy, standaard uit).
- 2026-12-14 — Vooruitlopen op rentebeleid onderzocht (eigenaar): geldmarktverwachtingen (OECD 3-maandsrente − beleidsrente) als scorecomponent, 4 varianten. Gekozen op 2007–2016 (+3,03%/jaar) zakte in 2017–2026 naar +1,18%/jaar, onder euro's (1,30%): niet ingevoerd. Wel in het rapport: wat de markt per centrale bank prijst en een vooruitblik op de drempels van de regels.
- 2026-12-14 — Bronnen: ECB-referentiekoersen (primair), Yahoo (controle), BIS-beleidsrentes. Twelve Data niet meer nodig.
- 2026-11-15 — Overgestapt op het outcome-first model (control-plane).
- 2026-11-15 — Eigen product, los van `daily-fx` (dagelijks). Niet samenvoegen.
