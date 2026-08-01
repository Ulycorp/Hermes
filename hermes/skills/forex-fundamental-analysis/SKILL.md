# Skill — forex-fundamental-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Construire le biais fondamental relatif d'une paire, par la méthode
« relative macro event-driven » (FUND-001 à FUND-021), et en dériver le
**driver du jour** exploitable en day trading.

## Entrées

Paire, horizon, déclencheur du réveil, dernière thèse fondamentale connue,
biais de fond hebdomadaire en vigueur, calendrier du jour.

## Procédure

1. Déléguer au Fundamental Agent (contexte étroit : paire, devises, données récentes).
2. Vérifier que le régime macro est identifié avant toute pondération (FUND-009, FUND-010).
3. Vérifier que chaque surprise est jugée face au consensus (FUND-004, FUND-005) et
   que la part déjà anticipée est traitée (FUND-008).
4. Exiger le contrôle croisé par le marché de taux (FUND-011, FUND-012).
5. Consigner biais, score, invalidations et déclencheurs de réanalyse (FUND-020).

### Couche day trading

6. Exiger un **score intraday par devise** et son **delta** depuis la veille :
   c'est le delta qui bouge le marché aujourd'hui, pas le niveau absolu
   (FUND-004). Le driver du jour en découle — skill `driver-of-the-day`.
7. Lire l'**écart de pricing** face au marché : sous le seuil, verdict
   `NO_EDGE`, score plafonné ou paire écartée (ROUTINE-027).
8. Appliquer le **veto de biais de fond** : `SOFT` plafonne le risque, `HARD`
   refuse ; le biais ne déclenche jamais un trade et ne change qu'en revue
   hebdomadaire (ROUTINE-025, ROUTINE-026, RISK-035).
9. Intégrer les contextes transverses — refuge, WTI, Chine — comme facteurs
   relatifs, jamais comme thèses autonomes (FUND-002, FUND-014).
10. Pour une croix, exiger la triangulation avec ses deux jambes (ROUTINE-024,
    RISK-044) — skill `cross-triangulation`.

## Outils

`macro-data.*`, `market-data.*` (lecture seule), dont `get_policy_pricing`,
`get_rate_repricing`, `get_two_year_yield`, `get_wti_context`,
`get_cnh_context`, `get_cross_legs`.

## Sortie

`FundamentalAnalysis` / `FundamentalReportV2` : `CurrencyIntradayScore`,
`DriverOfDay`, `BackgroundBias`, `PricingGap`, `CrossTriangulation`
(`schemas/fundamental_analysis.schema.json`).

## Conditions d'arrêt

Biais établi avec invalidations, ou donnée indispensable manquante — alors
le rapport le dit (FUND-017, ROUTINE-036) et le skill s'arrête.

## Actions interdites

Juger une devise isolément (FUND-002) ; inventer un consensus (FUND-017) ;
faire d'un biais de fond un signal d'entrée (ROUTINE-025) ; convertir ce biais
en décision — la décision appartient à Hermes (SYSTEM-001).

## Version de stratégie

`strategy_versions.fundamental` — document `strategie_fondamentale_forex_hermes.md`
(SHA256 dans `docs/architecture/source-documents.md`) ; couche day trading :
`strategy_versions.routine`.
