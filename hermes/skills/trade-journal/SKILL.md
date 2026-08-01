# Skill — trade-journal

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Tenir la trace lisible de chaque décision : ce qui a été décidé, pourquoi,
avec quelles données et quelles versions (SYSTEM-014, SYSTEM-024).

## Entrées

Décision (tout type), analyses associées, issue du pipeline.

## Procédure

1. Vérifier que la décision porte `summary`, `reasons`, `risks`,
   `invalidation_conditions` et `data_as_of` renseignés.
2. Vérifier que la persistance a précédé toute action (SYSTEM-014) — le
   pipeline le garantit, le journal le constate.
3. Consigner l'issue : exécutée, veto risk (avec IDs), en surveillance,
   refusée.

## Outils

Aucun outil d'écriture : le journal EST la table `decisions`, alimentée par
le pipeline. Ce skill est une discipline de contenu, pas un canal d'écriture.

## Sortie

Champs de `HermesDecision` complets ; rien d'autre.

## Conditions d'arrêt

Décision persistée avec son issue.

## Actions interdites

Décider sans résumé ni raisons ; post-dater ou amender une décision
persistée (l'audit est immuable, SYSTEM-015).

## Version de stratégie

`strategy_versions.*` de chaque décision.
