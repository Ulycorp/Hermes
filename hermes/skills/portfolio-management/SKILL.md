# Skill — portfolio-management

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Obtenir la vue portefeuille avant décision : exposition, corrélations,
concentration, positions héritées (MASTER §4.3, TECH-041).

## Entrées

Paire envisagée, direction envisagée.

## Procédure

1. Déléguer au Portfolio Agent (qui lit `portfolio.*` et `broker-read.*`).
2. Croiser l'opportunité avec l'exposition existante : deux positions
   renforçantes sur la même devise s'additionnent (TECH-041).
3. Compter les positions héritées dans le plafond (RISK-005).
4. Signaler tout écart local/broker comme un risque (EXEC-013).

## Outils

Via le Portfolio Agent : `portfolio.*`, `risk.get_daily_state`, `broker-read.*`.

## Sortie

`PortfolioAssessment` (`schemas/portfolio_assessment.schema.json`).

## Conditions d'arrêt

Vue rendue, ou incomplète avec la liste de ce qui manque.

## Actions interdites

Raisonner sur des positions mémorisées (PLAN §85) ; décider à la place
d'Hermes (SYSTEM-001).

## Version de stratégie

`strategy_versions.risk`, §28 de `sheet.md` pour l'agrégation par devise.
