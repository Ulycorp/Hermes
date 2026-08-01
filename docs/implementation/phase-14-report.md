# Rapport de fin de phase 14 — Cockpit de supervision

> Format imposé par PLAN §141. Date : 2026-08-01.

La contrainte qui gouverne toute la phase vient de MASTER §49 : « le dashboard
n'est pas requis pour faire fonctionner le moteur autonome ». Il **observe**,
il ne pilote pas. Ce service peut tomber sans arrêter le trading, et il ne peut
rien faire que les autres composants n'autorisent déjà.

---

## 1. Fichiers créés / modifiés

### `apps/control_api/routes.py`
Les onze endpoints de lecture de PLAN §116, les six actions de §117, plus
`/charts/{pair}` (§118) et `/decisions/{id}/dossier` (§119). Toute panne de
dépendance devient un `503` sans fuite de détail — mieux vaut une
indisponibilité franche que des données vides prises pour un système sain.

### `apps/control_api/context.py`
Conteneur de dépendances, séparé des routes pour que les routes restent
testables sans base. Il porte la garantie centrale de la phase :

- `kill_switch` appelle le **Risk Engine**, qui reste souverain ;
- `request_close` passe par la ré-évaluation Risk **puis** le Gateway, comme
  une décision d'Hermes ;
- `RELEASE_PHRASE = "RELEASE_KILL_SWITCH"` : la libération exige la même
  confirmation que par l'API risk. Il n'existe pas de chemin plus court par la
  supervision (RISK-021).

Le drapeau `paused` est volontairement **local** : il suspend le déclenchement
de nouvelles analyses sans toucher au Risk Engine ni aux positions ouvertes.
Une pause n'est pas un kill switch, et confondre les deux serait dangereux dans
les deux sens.

Trois ports (`ChartBuilder`, `LessonReader`, `AnalysisTrigger`) ont reçu un
contrat typé lors du durcissement de la phase 15 : ils étaient déclarés `Any`,
ce qui laissait passer n'importe quoi.

## 2. Architecture réalisée

```text
       lecture (11)                     actions (6)
            │                                │
            v                                v
      ControlContext  ──────> Risk Engine ──> Gateway ──> broker
            │                    (veto)      (seul écrivain)
            v
   aucun accès broker direct — vérifié structurellement
```

## 3. Migrations

Aucune.

## 4-5. Tests — 32

Les onze endpoints répondent ; une lecture ne mute jamais l'état du Risk Engine
(comparaison avant/après sur l'ensemble des routes) ; les plafonds de sheet §58
sont **visibles et non modifiables** ; aucune route ne contient `limit`,
`override`, `broker` ou `/orders` ; libérer le kill switch sans la phrase de
confirmation est refusé ; une action sans motif réel (moins de 3 caractères)
est rejetée en `422` — un audit sans motif est illisible six mois plus tard ;
toutes les actions sont auditées ; **test structurel** : la source du conteneur
ne contient ni `BrokerAdapter` ni `place_order`.

## 6. Commandes

```bash
uvicorn apps.control_api.main:app --port 8000
curl -s localhost:8000/status | python -m json.tool
```

## 7. Configuration nécessaire

Aucune nouvelle. Sans `ControlContext` injecté, toutes les routes répondent
`503`.

## 8. Limitations

1. Pas de frontend : l'API est consommée en HTTP brut.
2. `/charts/{pair}` renvoie `AUCUN_MOTEUR_DE_GRAPHIQUE_CONFIGURE` tant qu'un
   constructeur n'est pas branché — les zones viennent du Zone Engine, le
   frontend ne les recalcule jamais (§118).
3. Aucune authentification : l'accès passe par un tunnel SSH sur la boucle
   locale (runbook VPS). À revoir avant tout accès distant direct.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| La supervision contourne le Risk Engine | toutes les actions passent par lui, vérifié |
| Le dashboard atteint le broker | aucune importation broker, vérifié structurellement |
| Une limite modifiée par API | aucune route ne l'expose en écriture |
| Un kill switch libéré par erreur | phrase de confirmation exigée |
| Une action non tracée | motif obligatoire + audit systématique |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Onze endpoints de lecture (§116) | fait |
| Six actions auditées (§117) | fait |
| Aucun override de risque (MASTER §22) | fait, vérifié |
| Le moteur tourne sans le dashboard (§49) | fait |

## 11. Phase suivante

**Phase 15 — Hardening VPS** (PLAN §120-128, MASTER §50).
