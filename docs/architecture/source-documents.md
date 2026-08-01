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

## Les neuf documents

### Socle initial (phase 0)

| Rôle | Fichier | Autorité |
|---|---|---|
| Stratégie fondamentale | `docs/strategie/strategie_fondamentale_forex_hermes.md` | source de vérité métier |
| Stratégie technique | `docs/strategie/strategie_analyse_technique_forex_hermes.md` | source de vérité métier |
| Risk & money management | `docs/strategie/sheet.md` | source de vérité métier |
| Spécification d'implémentation | `docs/implementation/HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` | architecture et contrats |
| Plan d'implémentation détaillé | `docs/implementation/HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` | déroulé des phases |
| Fonctionnement complet | `docs/implementation/HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` | narratif d'exécution |

### Enrichissement day trading

| Rôle | Fichier | Autorité |
|---|---|---|
| Améliorations des stratégies | `docs/strategie/ameliorations_daytrading.md` | source de vérité métier |
| Routine quotidienne | `docs/strategie/routine_quotidienne_daytrading.md` | source de vérité métier |
| Plan d'enrichissement | `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md` | déroulé de l'enrichissement |

Ces trois documents sont arrivés après le socle et **modifient des règles que
le socle avait figées** : la journée logique passe de la date UTC à
`23h00 Europe/Paris`, les positions héritées disparaissent au profit d'un flat
quotidien, le risque final peut descendre à 0,25 %, le Weekly cesse d'être un
timeframe de setup. Ils ne sont donc pas des notes complémentaires mais des
sources de vérité de plein exercice, versionnées comme les six autres.

**Ordre de résolution des conflits** (PLAN §0, à appliquer littéralement) :

```text
règles de sécurité > documents métier validés > MASTER_IMPLEMENTATION_SPEC
> PLAN_IMPLEMENTATION_DETAILLE > choix d'implémentation local
```

Entre deux documents métier validés, **le plus récent l'emporte sur le point
qu'il traite explicitement**, et seulement sur celui-là. `sheet.md` reste la
référence du budget journalier, des paliers de risque de base et des verrous ;
`ameliorations_daytrading.md` la surcharge sur la journée logique, le flat, les
tiers de liquidité et les fenêtres de session. Chaque écart est tracé dans
`business-rules-matrix.md`.

Le nom `sheet.md` ne dit rien de son contenu : c'est **le document de risk**.
Piège signalé ici parce qu'il a déjà coûté du temps.

---

## Empreintes

Socle relevé le 2026-07-31 (fin de phase 6), enrichissement le 2026-08-01.

| Fichier | SHA256 | Lignes | Version déclarée |
|---|---|---|---|
| `strategie_fondamentale_forex_hermes.md` | `35fd3c437e7eb750c920176ad9995f0e2af7cac27c764edcf783e8b6055d3a4b` | 2088 | aucune |
| `strategie_analyse_technique_forex_hermes.md` | `8baf5cb852f1be04cb19e435ebe14b22fb5e144bd88bf38faeed1a0b33345349` | 1217 | aucune |
| `sheet.md` | `2b6e057dd8e09ab051a56423ba79e5c510f3dab5ee555b8e8f6a65b306d2ab62` | 1669 | aucune |
| `HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` | `d42a80dc8674a58b883fe652b43243f37bcb1fa3a08573b84fc4952b0656bedf` | 1952 | aucune |
| `HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` | `0a76a4fbfa8ffc6fb0c17fd1f61b05bb3f7b26aa276d694900623e4b707e6eb6` | 3206 | aucune |
| `HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` | `73e70f56dadb01a4f3d1381db20bf9d65d546402e0ec93fef22624456ca95e49` | 1836 | aucune |
| `ameliorations_daytrading.md` | `22f70a48322c69fcca77e48ec95b7071b0543d5e046f336bca0b75b80f53d284` | 239 | aucune |
| `routine_quotidienne_daytrading.md` | `a80817e7b097935c89e74045ab9e1416e147fdcdae874d6c22a432cc05fb1d2c` | 214 | aucune |
| `HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md` | `436ad6264e72e5d8ebaefd0e40df042549f92d41105a262e167488ce5f4c828d` | 3234 | aucune |

**Aucun des neuf documents ne porte de numéro de version ni de date interne.**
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

### Améliorations day trading (`ameliorations_daytrading.md`)
Ce que la version day trading **retire** (Value/REER, carry, score structurel
multi-semaines, conservation overnight) et ce qu'elle **promeut** : brief du
matin, protocole post-news qui trade la digestion et jamais le spike, deux
scores plus un veto de fond, hiérarchie de liquidité en trois tiers,
triangulation des crosses, module refuge, niveaux intraday, range asiatique,
VWAP de session, fenêtres horaires par devise, flat quotidien, time stop,
régulateur statistique.

### Routine quotidienne (`routine_quotidienne_daytrading.md`)
La journée heure par heure, de 23h00 à 23h00, en heure de Paris. Principe
directeur : *« un grand trader passe 80 % de sa journée à ne pas trader »* —
deux fenêtres prime (09h-11h30 et 15h15-17h30), tout le reste est observation.

### PLAN_ENRICHISSEMENT_DAYTRADING
Les vingt étapes d'implémentation de l'enrichissement, avec les contrats, les
tables, les seuils de départ et la définition de done. Interdit explicitement
tout drapeau d'activation : la stratégie enrichie **est** la stratégie active.

---

## Documents attendus mais absents

| Attendu par | Document | État |
|---|---|---|
| PLAN §5 | capacités du VPS | **absent** — aucun VPS n'est provisionné ; la phase 15 (hardening) le produira. Backlog P0-008. |
| MASTER §35 | inventaire d'un éventuel document de conformité / juridiction | absent, non exigé explicitement |

Aucun autre document métier n'existe dans le dépôt : les neuf ci-dessus sont
l'intégralité de la source de vérité.

---

## Note sur les nombres de lignes

L'ajout des trois documents a fait passer `--update` sur toute la table pour la
première fois : les nombres de lignes des six documents d'origine ont changé
alors que **leurs SHA256 sont identiques**, donc leur contenu aussi, octet pour
octet. Les valeurs publiées en phase 0 avaient été comptées à la main ;
celles-ci viennent de `str.splitlines()`, qui coupe aussi sur les séparateurs
Unicode présents dans ces documents. Seule l'empreinte fait foi.
