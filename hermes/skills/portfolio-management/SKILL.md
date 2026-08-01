# Skill — portfolio-management

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Obtenir la vue portefeuille avant décision : exposition, corrélations,
concentration, positions du jour (MASTER §4.3, TECH-041).

## Entrées

Paire envisagée, direction envisagée, journée de trading courante.

## Procédure

1. Déléguer au Portfolio Agent (qui lit `portfolio.*` et `broker-read.*`).
2. Croiser l'opportunité avec l'exposition existante : deux positions
   renforçantes sur la même devise s'additionnent (TECH-041).
3. Compter les positions ouvertes dans le plafond (RISK-005).
4. Signaler tout écart local/broker comme un risque (EXEC-013).

### Couche day trading

5. **Le portefeuille est intra-journalier.** Le flat obligatoire ferme tout à
   la fin de la journée (ROUTINE-012, ROUTINE-021) : il n'existe plus de
   position héritée, et une position encore ouverte au reset est une
   `FLAT_VIOLATION` (ROUTINE-022, RISK-040). Toute position vue le matin
   appartient donc à la journée en cours.
6. Rapporter le **temps restant** de chaque position : entry lock, fin de
   session du setup, échéance de time stop, flat (ROUTINE-011, ROUTINE-020).
   Une position sans marge de temps est un risque, même en gain latent.
7. Croiser l'exposition avec le **driver du jour** : trois positions portées
   par le même driver ne sont pas trois paris, c'en est un seul (TECH-041).
8. Signaler les paires hors watchlist et les tiers de liquidité non tradables
   (ROUTINE-005, ROUTINE-023, RISK-043).

## Outils

Via le Portfolio Agent : `portfolio.*`, `risk.get_daily_state`,
`risk.get_trading_day_state`, `broker-read.*`.

## Sortie

`PortfolioAssessment` (`schemas/portfolio_assessment.schema.json`).

## Conditions d'arrêt

Vue rendue, ou incomplète avec la liste de ce qui manque.

## Actions interdites

Raisonner sur des positions mémorisées (PLAN §85) ; supposer qu'une position
peut passer la nuit (ROUTINE-021) ; décider à la place d'Hermes (SYSTEM-001).

## Version de stratégie

`strategy_versions.risk`, §28 de `sheet.md` pour l'agrégation par devise ;
couche day trading : `strategy_versions.routine`.
