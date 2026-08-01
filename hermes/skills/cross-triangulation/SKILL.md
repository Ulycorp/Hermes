# Skill — cross-triangulation

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Vérifier qu'une **croix** est cohérente avec ses deux jambes. Une croix n'est
jamais un marché indépendant : c'est un produit. Verdict `COHERENT`, `MIXED`
ou incohérent (ROUTINE-024, RISK-044).

## Entrées

Croix envisagée (p. ex. EUR/GBP), ses deux jambes contre la devise pivot,
scores fondamentaux intraday des trois devises.

## Procédure

1. `market-data.get_cross_legs` : les deux jambes et le pivot. La
   décomposition vient de l'outil, pas d'un raisonnement de tête.
2. Raisonner en relatif sur chaque jambe (FUND-001) ; ne juger aucune devise
   isolément (FUND-002).
3. Comparer le sens de la croix à celui de ses jambes : `COHERENT` quand les
   jambes poussent dans le même sens, `MIXED` quand elles se compensent — un
   `MIXED` n'interdit pas, il dégrade la conviction.
4. Une incohérence franche produit un avertissement fort ou un `NO_TRADE`
   (ROUTINE-024) ; le Risk Engine refuse de son côté (RISK-044).
5. Vérifier le tier de liquidité de la croix **et** des jambes : tier 3 exclu,
   tier inconnu non tradable (ROUTINE-023, RISK-043) — beaucoup de croix
   coûtent en spread ce qu'elles promettent en amplitude (TECH-040).

## Outils

`market-data.get_cross_legs`, `market-data.get_quote`,
`market-data.get_spread`, `macro-data.get_two_year_yield` (lecture seule).

## Sortie

`CrossTriangulation` (verdict, jambes, écart), reprise dans les `risks` de la
proposition et dans le rapport fondamental.

## Conditions d'arrêt

Verdict rendu. Jambe indisponible → triangulation impossible, donc pas de
trade sur la croix (ROUTINE-036, TECH-045) : l'absence de contrôle n'est pas
un contrôle réussi.

## Actions interdites

Traiter une croix comme un marché autonome ; reconstruire une jambe par calcul
mental ; ignorer un verdict incohérent au motif d'un beau setup (TECH-042) ;
inclure une croix exotique dans la watchlist (ROUTINE-023).

## Version de stratégie

`strategy_versions.fundamental` et `strategy_versions.routine` —
`ameliorations_daytrading.md` §I.5b.
