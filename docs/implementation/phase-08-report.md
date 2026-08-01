# Rapport de fin de phase 8 — Agents et sous-agents

> Format imposé par PLAN §141.
> Date : 2026-08-01. Livrée avec la phase 7 (le cycle a besoin des agents,
> les agents n'ont de sens que dans le cycle).

---

## 1. Fichiers créés / modifiés

### `agents/`
- **`spec.py`** — `AgentSpec` : un agent est de la **donnée** (rôle, mission,
  contrat de sortie, timeout, budget), pas du code. Garde-fous à la
  construction : le rôle doit être un rôle analyste, et les serveurs MCP ne
  se déclarent pas — ils **découlent** du rôle via le catalogue de la
  phase 6. Il n'existe aucun champ à élargir par erreur.
- **`catalogue.py`** — les **quatre agents principaux** (PLAN §81 : « ne pas
  commencer par 20 agents ») : fundamental, technical, portfolio, review.
  Les sous-agents de MASTER §5-6 sont en `planned_subagents`, documentaires
  tant que la mesure coût/valeur n'existe pas (PLAN §87). Le Post-Trade
  Agent arrive en phase 11 avec son déclencheur.
- **`runner.py`** — exécution unique pour tous : mission en instructions
  système, contexte **étroit** en prompt (PLAN §82), contrat imposé par
  `--json-schema`. Timeout, JSON invalide, schéma non respecté →
  `ANALYSIS_INCOMPLETE` (PLAN §151), jamais un rapport deviné. L'identité de
  l'agent est **attribuée par le runner**, jamais auto-déclarée.
- **`*/PROMPT.md`** — quatre missions en français citant les règles par ID :
  le Technical Agent ne recalcule jamais un indicateur (PLAN §84), le
  Portfolio Agent ne raisonne jamais de mémoire (PLAN §85), le Review Agent
  est adversarial sans inventer d'objections (PLAN §86).

### Domaine — `domain/models/analysis.py` (PLAN §83)
Sorties normalisées : `summary`, `facts`, `interpretations`, `risks`,
`confidence`, `recommendation`, `sources` — et la distinction obligatoire
`FACT` / `INFERENCE` / `HYPOTHESIS`, **imposée par le schéma** : un `FACT`
sans source est rejeté à la validation (une hypothèse mal étiquetée).
Contrats spécialisés : `FundamentalAnalysis` (MASTER §4.1),
`TechnicalAnalysis` (MASTER §4.2, verdict `TRADE_CANDIDATE`/`WAIT`/`INVALID`
avec `gates_checked`), `PortfolioAssessment` (§4.3), `ReviewReport` (§4.4,
sévérités BLOCKING/WARNING/INFO). `TechnicalVerdict.VALID` a été renommé
`TRADE_CANDIDATE` — MASTER §4.2 prime sur le choix local antérieur, et rien
ne l'utilisait encore.

### Cycle — `apps/orchestrator/cycle.py` (FONCTIONNEMENT §13-19)
Fundamental + Technical + Portfolio → Hermes esquisse → si TRADE : **le
Review Agent tourne obligatoirement** (PLAN §86), puis Hermes décide en
connaissance du rapport — le contradicteur objecte, il ne bloque pas
mécaniquement (MASTER §4.4 : « le rapport revient à Hermes. Hermes
décide »). Tout échec d'agent rend l'analyse incomplète : le pipeline
refusera TRADE et MODIFY.

## 2. Architecture réalisée

```text
          AnalysisCycle
   ┌────────┼─────────┐
   v        v         v
Fundamental Technical Portfolio      (analystes : lecture seule, contexte étroit)
   └────────┼─────────┘
            v
      Hermes (décide)── TRADE ?──> Review Agent ──> Hermes (décision finale)
            v
      DecisionPipeline
```

## 3. Migrations

Aucune (celle de la phase 7 couvre les deux).

## 4-5. Tests

**Critère de sortie (MASTER §43)** — *« chaque rapport arrive à Hermes et
aucune délégation ne possède de capacité d'exécution »* :

- tous les rapports transitent par le cycle vers le dossier d'Hermes (testé
  sur le scénario §80) ;
- chaque rôle d'agent est analyste, aucun ne voit un seul outil `WRITE`,
  aucun n'atteint `broker-write` ; déclarer un agent avec le rôle HERMES,
  GATEWAY ou WATCHER **casse à la construction** ;
- les serveurs sont dérivés du rôle (`technical` → market-data +
  technical-analysis exactement).

**Runner** : sortie valide → rapport typé ; identité imposée (un agent qui
se déclare « imposteur » est renommé) ; TIMEOUT / INVALID_JSON /
NONZERO_EXIT / SCHEMA_MISMATCH → `ANALYSIS_INCOMPLETE` ; un FACT sans source
est rejeté ; le contexte transmis est étroit et le schéma envoyé est le
contrat exact de l'agent.

**Cycle** : la revue précède tout TRADE et jamais un WAIT ; Hermes peut
retirer son TRADE après une objection BLOCKING (testé) ; un agent en échec
laisse passer WAIT mais fait refuser TRADE ; la contrainte
`ANALYSIS_INCOMPLETE` est écrite dans le dossier transmis à Hermes.

**Missions** : chaque PROMPT.md cite des règles, et uniquement des règles
existantes de la matrice.

## 6. Commandes

```bash
python scripts/hermes_demo.py     # les agents dans le scenario complet
make hermes
```

## 7. Configuration nécessaire

Aucune nouvelle. Les profils par rôle viennent de `hermes/config/models.json`.

## 8. Limitations

1. **Aucun sous-agent** (MASTER §5-6) : listés dans `planned_subagents`,
   à ajouter un par un quand une responsabilité le justifie, avec mesure de
   coût (PLAN §87) — P8-001.
2. **Prompts jamais confrontés à un vrai LLM** : la mécanique (contrats,
   refus, cycle) est testée ; la qualité des missions se calibrera aux
   premières invocations réelles (P7-001) — P8-002.
3. Le Post-Trade Agent attend la phase 11 (déclencheur post-clôture).
4. Pas de mesure de coût par agent (PLAN §87) au-delà du plafond par
   invocation — P8-003.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Un agent exécute quelque chose | rôles analystes uniquement (cassure à l'import), 0 outil WRITE visible, configs strictes |
| Un rapport inventé passe pour une analyse | contrat imposé par la CLI + validation ; FACT sans source rejeté |
| Hermes décide sur une analyse en échec | `ANALYSIS_INCOMPLETE` de première classe, refus déterministe du pipeline |
| Un agent s'attribue une autre identité | identité écrasée par le runner |
| Dérive de prompts vs règles | IDs de règles vérifiés contre la matrice en CI |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Les quatre agents principaux (MASTER §43) | fait |
| Sorties normalisées + fact/inference/hypothesis (§83) | fait, imposé par schéma |
| Technical Agent : jamais de recalcul hors MCP (§84) | mission + outils du rôle |
| Portfolio Agent : jamais de mémoire conversationnelle (§85) | mission + outils du rôle |
| Review avant tout trade autonome (§86) | fait, appliqué par le cycle |
| Sous-agents progressifs (§87) | déclarés, non construits — voulu |
| **Chaque rapport arrive à Hermes ; aucune délégation n'exécute** | **vérifié** |

## 11. Phase suivante

**Phase 9 — Watcher + Event Bus** (PLAN §88-92) : consommer la table
`events` (outbox), évaluer les `watch_conditions` persistées, router
IGNORE / UPDATE_STATE / DETERMINISTIC_CHECK / WAKE_HERMES / KILL_SWITCH, et
réveiller le cycle — le seul maillon manquant entre le système actuel et
l'autonomie événementielle (invariant 6).
