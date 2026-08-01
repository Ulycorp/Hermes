# Inventaire des documents source

> Livrable de la phase 0, étape 0.1 (PLAN §6, MASTER §35).
> Objectif littéral du plan : *« pouvoir savoir exactement quelles règles
> étaient utilisées par une version du système »*.

Un tableau d'empreintes recopié à la main pourrit en silence. Celui-ci est
**vérifié par la CI** : `scripts/check_source_documents.py` recalcule les
SHA256 et échoue si un document a changé sans que cette page soit mise à
jour. Une modification d'une règle métier devient donc un événement visible,
jamais une dérive.

```bash
python scripts/check_source_documents.py          # vérifie
python scripts/check_source_documents.py --update # après un changement assumé
```

---

## Les six documents

| Rôle | Fichier | Autorité |
|---|---|---|
| Stratégie fondamentale | `docs/strategie/strategie_fondamentale_forex_hermes.md` | source de vérité métier |
| Stratégie technique | `docs/strategie/strategie_analyse_technique_forex_hermes.md` | source de vérité métier |
| Risk & money management | `docs/strategie/sheet.md` | source de vérité métier |
| Spécification d'implémentation | `docs/implementation/HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` | architecture et contrats |
| Plan d'implémentation détaillé | `docs/implementation/HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` | déroulé des phases |
| Fonctionnement complet | `docs/implementation/HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` | narratif d'exécution |

**Ordre de résolution des conflits** (PLAN §0, à appliquer littéralement) :

```text
règles de sécurité > documents métier validés > MASTER_IMPLEMENTATION_SPEC
> PLAN_IMPLEMENTATION_DETAILLE > choix d'implémentation local
```

Le nom `sheet.md` ne dit rien de son contenu : c'est **le document de risk**.
Piège signalé ici parce qu'il a déjà coûté du temps.

---

## Empreintes

Relevées le 2026-07-31, à la fin de la phase 6.

| Fichier | SHA256 | Lignes | Version déclarée |
|---|---|---|---|
| `strategie_fondamentale_forex_hermes.md` | `35fd3c437e7eb750c920176ad9995f0e2af7cac27c764edcf783e8b6055d3a4b` | 1517 | aucune |
| `strategie_analyse_technique_forex_hermes.md` | `8baf5cb852f1be04cb19e435ebe14b22fb5e144bd88bf38faeed1a0b33345349` | 869 | aucune |
| `sheet.md` | `2b6e057dd8e09ab051a56423ba79e5c510f3dab5ee555b8e8f6a65b306d2ab62` | 1166 | aucune |
| `HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` | `d42a80dc8674a58b883fe652b43243f37bcb1fa3a08573b84fc4952b0656bedf` | 1486 | aucune |
| `HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` | `0a76a4fbfa8ffc6fb0c17fd1f61b05bb3f7b26aa276d694900623e4b707e6eb6` | 2271 | aucune |
| `HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` | `73e70f56dadb01a4f3d1381db20bf9d65d546402e0ec93fef22624456ca95e49` | 1296 | aucune |

**Aucun des six documents ne porte de numéro de version ni de date interne.**
C'est un manque réel : le plan demande « nom, hash, version, date ». Le hash
et le rôle sont couverts, la version et la date ne le sont pas. À défaut, la
**référence de version est le SHA256** — l'empreinte est l'identité du
document, et `strategy_versions` (table de la phase 1) relie une décision de
trading à un jeu de règles daté.

Recommandation, non appliquée pour ne pas modifier des documents métier
validés sans mandat : ajouter un en-tête `version:` / `date:` à chaque
document. Suivi au backlog **P0-007**.

---

## Ce que chaque document apporte réellement

### Stratégie fondamentale
Relative macro event-driven. Score par paire = différence de scores de
devises. Surprise normalisée par rapport au consensus, détection du régime
macro (6 régimes), pondération dynamique des facteurs, contrôle croisé par le
marché de taux. Fixe aussi ce qu'Hermes **n'a pas le droit de faire** (§22) :
choisir le levier, modifier les limites de risque, envoyer un ordre
arbitraire, transformer une donnée non vérifiée en décision, inventer une
valeur manquante, maintenir une conviction après invalidation.

### Stratégie technique
Hiérarchie Dow > Zones > EMA. Quatre timeframes W1/D1/H4/H1. Zones comme
intervalles de prix, hiérarchisées Weekly > Daily > H4 > H1. Vérification
obligatoire de l'espace jusqu'au TP. Onze hard gates, jamais compensables par
un score de qualité. R/R ≥ 1,5.

### Risk & money management (`sheet.md`)
Budget journalier 2 %, risque par trade 0,5 / 0,75 / 1,0 % uniquement,
2 nouveaux trades par jour, 3 positions ouvertes, verrous journaliers, R/R
minimal 1,5, interdictions absolues (martingale, moyenne à la baisse,
pyramidage, grille, revenge sizing), sens du sizing
structure → stop → budget → taille.

### MASTER_IMPLEMENTATION_SPEC
Onze principes d'architecture non négociables (§1), composants, contrats,
listes d'outils MCP, phases 0-16, définition de done.

### PLAN_IMPLEMENTATION_DETAILLE
Comment construire chaque phase : stack, arborescence, schémas, tests,
critères de sortie, définitions de done par composant.

### FONCTIONNEMENT_COMPLET
Narratif d'exécution : qui appelle qui, quand Hermes se réveille, cycle de
vie complet d'un trade, modes opérationnels.

---

## Documents attendus mais absents

| Attendu par | Document | État |
|---|---|---|
| PLAN §5 | capacités du VPS | **absent** — aucun VPS n'est provisionné ; la phase 15 (hardening) le produira. Backlog P0-008. |
| MASTER §35 | inventaire d'un éventuel document de conformité / juridiction | absent, non exigé explicitement |

Aucun autre document métier n'existe dans le dépôt : les six ci-dessus sont
l'intégralité de la source de vérité.
