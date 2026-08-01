# Skill — forex-fundamental-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Construire le biais fondamental relatif d'une paire, par la méthode
« relative macro event-driven » (FUND-001 à FUND-021).

## Entrées

Paire, horizon, déclencheur du réveil, dernière thèse fondamentale connue.

## Procédure

1. Déléguer au Fundamental Agent (contexte étroit : paire, devises, données récentes).
2. Vérifier que le régime macro est identifié avant toute pondération (FUND-009, FUND-010).
3. Vérifier que chaque surprise est jugée face au consensus (FUND-004, FUND-005) et
   que la part déjà anticipée est traitée (FUND-008).
4. Exiger le contrôle croisé par le marché de taux (FUND-011, FUND-012).
5. Consigner biais, score, invalidations et déclencheurs de réanalyse (FUND-020).

## Outils

`macro-data.*`, `market-data.*` (lecture seule).

## Sortie

`FundamentalAnalysis` (`schemas/fundamental_analysis.schema.json`).

## Conditions d'arrêt

Biais établi avec invalidations, ou donnée indispensable manquante — alors
le rapport le dit (FUND-017) et le skill s'arrête.

## Actions interdites

Juger une devise isolément (FUND-002) ; inventer un consensus (FUND-017) ;
convertir ce biais en décision — la décision appartient à Hermes (SYSTEM-001).

## Version de stratégie

`strategy_versions.fundamental` — document `strategie_fondamentale_forex_hermes.md`
(SHA256 dans `docs/architecture/source-documents.md`).
