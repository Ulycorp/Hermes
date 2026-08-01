# Skill — multitimeframe-zones

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Lire la carte des zones W1/D1/H4/H1 et son incidence sur entrée et objectif
(TECH-007 à TECH-013).

## Entrées

Paire, `as_of`, scénario envisagé (direction, entrée, TP).

## Procédure

1. `get_zones` : carte complète, confluence et scores calculés par le moteur.
2. Hiérarchiser : Weekly > Daily > H4 > H1 (TECH-009) ; une zone Weekly peut
   bloquer un TP valide ailleurs (TECH-010).
3. Vérifier l'espace jusqu'au TP via `evaluate_setup_metrics` (TECH-012) ;
   zone bloquante → TP réduit, attente de cassure, WAIT ou abandon (TECH-013).
4. Se souvenir qu'une cassure se juge en clôture (TECH-011).

## Outils

`technical-analysis.get_zones`, `technical-analysis.evaluate_setup_metrics`.

## Sortie

Contribution aux `facts` / `gates_checked` (gates 3 et 4) d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Espace validé ou obstacle identifié avec l'alternative retenue.

## Actions interdites

Tracer une zone à l'œil (les zones viennent du moteur) ; ignorer un obstacle
Weekly au motif d'un bon score (TECH-042).

## Version de stratégie

`strategy_versions.technical`, §5-6 du document technique.
