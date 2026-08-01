# Matrice des règles métier

> Livrable de la phase 0, étape 0.2 (PLAN §7), étendu par l'enrichissement
> day trading. **Les six domaines sont renseignés.** Les IDs sont stables et destinés à être cités dans les logs,
> les refus, les tests, les audits et le dashboard.

Quatre domaines disposent d'un **registre exécutable**, tenu synchronisé avec
ce document par `tests/unit/test_business_rules_matrix.py` — un ID ajouté
d'un côté et pas de l'autre fait échouer la CI :

| Domaine | Registre | Appliqué par |
|---|---|---|
| `RISK-xxx` | `engines/risk/rules.py` | Risk Engine (code) |
| `EXEC-xxx` | `gateways/execution/rules.py` | Execution Gateway (code) |
| `TECH-xxx` | `engines/technical/rules.py` | Technical Engine **et Hermes** |
| `ROUTINE-xxx` | `engines/calendar/rules.py` | Calendrier, Risk Engine, Flat Manager |
| `FUND-xxx` | — | Hermes et agents (phases 7-8) |
| `SYSTEM-xxx` | — | transverse, plusieurs composants |

FUND et SYSTEM n'ont pas encore de registre : aucun composant ne les applique
en code aujourd'hui, et un registre que personne n'importe serait de la
cérémonie. La règle est explicite — **le premier composant qui applique une
de ces règles crée son registre**, sur le modèle des trois autres (backlog
P0-006).

Types :
- **HARD_GATE** — jamais compensable ; la configuration ne peut pas la modifier.
- **PRINCIPLE** — règle de raisonnement, interprétée par Hermes.
- **PROHIBITION** — interdiction explicite.
- **CONFIGURABLE** — mécanisme imposé, valeur initiale à calibrer par backtest.
- **PENDING** — règle imposée dont la valeur doit être fixée avant le réel ;
  appliquée seulement si configurée.

⚠️ Une règle marquée « appliquée par Hermes » ne bénéficie d'**aucune
garantie déterministe** : c'est un LLM qui l'interprète. Quand une telle
règle porte sur le risque, elle est systématiquement doublée d'un contrôle en
aval — c'est pourquoi les gates 8 à 11 (`TECH-038` à `TECH-041`) sont
recalculés par le Risk Engine, qui ne fait jamais confiance à ce qu'Hermes
lui transmet.

## RISK — money management (`docs/strategie/sheet.md`)

| ID | Règle | Type | Configurable | Source |
|---|---|---|---|---|
| RISK-001 | Risque journalier maximal = 2 % de l'equity de référence | HARD_GATE | non | sheet.md §2, §5 |
| RISK-002 | Risque par trade entre 0,5 % et 1,0 % maximum | HARD_GATE | non | sheet.md §2, §6 |
| RISK-003 | Trois niveaux de risque seulement : 0,5 / 0,75 / 1,0 % — aucun intermédiaire | HARD_GATE | non | sheet.md §7 ; PLAN §49 |
| RISK-004 | Maximum 2 nouveaux trades initiés par jour, indépendamment du budget restant | HARD_GATE | non | sheet.md §2, §12, §23 |
| RISK-005 | Maximum 3 positions ouvertes simultanément, positions héritées comprises | HARD_GATE | non | sheet.md §2, §13, §25 |
| RISK-006 | Tout trade clôturé gagnant verrouille la journée (aucune nouvelle position) | HARD_GATE | non | sheet.md §2, §14-15, §24 |
| RISK-007 | Après un premier stop-loss, un second trade reste possible | HARD_GATE | non | sheet.md §16 |
| RISK-008 | Deux pertes clôturées dans la journée verrouillent la journée | HARD_GATE | non | sheet.md §2, §17 |
| RISK-009 | Budget restant < risque minimal (0,5 %) → aucun nouveau trade | HARD_GATE | non | sheet.md §21, §46 |
| RISK-010 | R/R recalculé par le moteur ; R/R < 1,5 → refus immédiat ; géométrie incohérente → refus | HARD_GATE | non | sheet.md §40 ; PLAN §51 |
| RISK-011 | Le stop détermine la taille, jamais l'inverse ; taille arrondie vers le bas | HARD_GATE | non | sheet.md §11 ; MASTER §10 |
| RISK-012 | Sizing depuis l'equity de référence du début de journée, fixe jusqu'au reset | HARD_GATE | non | sheet.md §3 |
| RISK-013 | Ni martingale, ni averaging down, ni pyramiding, ni revenge sizing | HARD_GATE | non (Literal[False]) | sheet.md §35-37 |
| RISK-014 | Un stop ne peut jamais être déplacé dans le sens d'une augmentation du risque initial | HARD_GATE | non | sheet.md §34 |
| RISK-015 | Événement macro critique imminent → refus ou réduction, selon politique configurée | CONFIGURABLE | politique REJECT/CAP_MIN | sheet.md §33 |
| RISK-016 | Spread supérieur au seuil configuré de la paire → refus | CONFIGURABLE | seuil par paire | sheet.md §32 |
| RISK-017 | Marge de sécurité de slippage intégrée au sizing | CONFIGURABLE | ratio (défaut 0,05) | sheet.md §31 |
| RISK-018 | Exposition agrégée par devise ; concentration excessive → refus | PENDING | plafond % (Q-005) | sheet.md §28-29 ; PLAN §57 |
| RISK-019 | Plafond de risque portefeuille global, distinct du budget journalier | PENDING | plafond % (Q-002) | sheet.md §27 |
| RISK-020 | Un ordre pending réserve son risque dès le placement ; l'annulation le libère | HARD_GATE | non | sheet.md §30 |
| RISK-021 | Kill switch engagé → aucun nouveau trade jusqu'à validation explicite | HARD_GATE | non | sheet.md §57 |
| RISK-022 | Score de qualité → NO_TRADE / 0,5 / 0,75 / 1,0 selon bandes configurables | CONFIGURABLE | bandes (Q-003) | sheet.md §9 |
| RISK-023 | Aucun endpoint ni option de contournement des limites (override interdit) | HARD_GATE | non | sheet.md §1, §48, §58.20 ; PLAN §58 |
| RISK-024 | Événements dupliqués ignorés : compteurs et budget idempotents | HARD_GATE | non | PLAN §59 ; MASTER §30 |
| RISK-025 | Proposition expirée refusée | HARD_GATE | non | PLAN §156 |
| RISK-026 | Données d'analyse trop anciennes refusées lorsque l'âge maximal est configuré | CONFIGURABLE | âge max | PLAN §157 |
| RISK-027 | Incohérence entre l'état du moteur et le portefeuille déclaré → refus et kill switch | HARD_GATE | non | sheet.md §57 ; PLAN §59 |
| RISK-028 | Reset journalier déterministe à heure fixe UTC ; positions ouvertes préservées | CONFIGURABLE | heure (Q-001) | sheet.md §4 |
| RISK-029 | Toute clôture en gain compte pour le verrou, y compris une position héritée | HARD_GATE | non | sheet.md §14-15 |
| RISK-030 | Le budget journalier n'augmente jamais en cours de journée (gains latents ignorés) | HARD_GATE | non | sheet.md §3 |

**Ajouts de l'enrichissement day trading.** Ces règles ne remplacent aucune
des précédentes : elles s'y ajoutent. Les plafonds de `sheet.md` §58 restent
gelés à l'identique — ce qui change est le **risque final**, dérivé des
plafonds de base par des multiplicateurs, et la **journée** sur laquelle les
compteurs s'appuient.

| ID | Règle | Type | Configurable | Source |
|---|---|---|---|---|
| RISK-033 | Session asiatique : risque plafonne a 0,5 % | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.3 |
| RISK-034 | Vendredi : risque de base reduit d'un cran (1,0 -> 0,75 -> 0,5 -> 0,5) | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.4 |
| RISK-035 | Biais de fond oppose : veto SOFT plafonne a 0,5 %, veto HARD refuse le trade | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.5, §6.3 |
| RISK-036 | Regulateur : 30 trades et borne superieure de l'IC bootstrap < 0 -> risque divise par 2 | CONFIGURABLE | oui | PLAN-ENRICHISSEMENT §11.6, §17.2 |
| RISK-037 | Regulateur : 40 trades et borne superieure toujours < 0 -> arret et revue | CONFIGURABLE | oui | PLAN-ENRICHISSEMENT §11.6, §17.2 |
| RISK-038 | Sous l'echantillon minimal, le regulateur reste NORMAL : aucune conclusion sur trop peu de trades | HARD_GATE | non | PLAN-ENRICHISSEMENT §17.2 |
| RISK-039 | Le risque final garde sa valeur exacte (0,75 x 0,5 = 0,375 %) ; seule la taille de position est arrondie aux contraintes du broker | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.6 |
| RISK-040 | Passe l'echeance du flat, open_positions doit valoir 0 ; sinon FLAT_VIOLATION et kill switch | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.8 |
| RISK-041 | Onze controles de session evalues avant approbation ; tous les motifs de refus sont rendus, pas seulement le premier | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.7 |
| RISK-042 | Toute entree posterieure au Morning Brief cite morning_brief_id, watchlist_entry_id et conditional_plan_id ; seule exception, un evenement critique asiatique avant le brief | HARD_GATE | non | PLAN-ENRICHISSEMENT §7.8 |
| RISK-043 | Tier de liquidite 3 exclu ; un tier inconnu est traite comme non tradable | HARD_GATE | non | PLAN-ENRICHISSEMENT §6.12 |
| RISK-044 | Croix incoherente avec ses deux jambes -> refus | HARD_GATE | non | PLAN-ENRICHISSEMENT §6.11 |
| RISK-045 | Tous les compteurs journaliers utilisent la journee logique du calendrier (23h00 Europe/Paris), jamais une heure UTC propre au moteur | HARD_GATE | non | PLAN-ENRICHISSEMENT §11.2 |
| RISK-046 | Marge minimale exigee avant l'entry lock et avant le flat obligatoire | PENDING | à définir | PLAN-ENRICHISSEMENT §11.7, §14.1 |

### Hypothèses documentées (ambiguïtés du document source)

| Réf. | Hypothèse retenue | Justification |
|---|---|---|
| Q-006 | Un ordre annulé avant exécution libère son budget mais **conserve** son slot de « trade initié » | sheet §12 parle de trades *initiés* ; interprétation conservatrice, empêche de recycler les slots par annulations |
| — | Toute clôture en perte compte comme « perte » du jour, même sans stop touché | sheet §2 dit « stop-loss clôturés » mais §15 traite les gains symétriquement en « version initiale simple » ; conservateur |
| — | Score combiné = min(fondamental, technique) par défaut | non spécifié ; le maillon faible décide (configurable en moyenne) |

| RISK-031 | Une modification ou une clôture ne porte que sur une position existante et ouverte | HARD_GATE | non | PLAN §97-98 |
| RISK-032 | Une position de quantité incohérente ne peut être ni modifiée ni clôturée | HARD_GATE | non | PLAN §98 |

## EXEC — exécution et Gateway (`MASTER §9`, `PLAN §60-66`)

Registre exécutable : `gateways/execution/rules.py`.

| ID | Règle | Type | Configurable | Source |
|---|---|---|---|---|
| EXEC-001 | Aucune exécution sans jeton d'approbation valide et signé | HARD_GATE | non | MASTER §9 ; PLAN §62 |
| EXEC-002 | Le jeton lie décision, paire, direction, entrée, stop, target, taille max, expiration | HARD_GATE | non | MASTER §9 ; PLAN §62 |
| EXEC-003 | Jeton expiré → refus | HARD_GATE | TTL configurable | MASTER §9 ; PLAN §156 |
| EXEC-004 | Jeton à usage unique : une approbation ne finance qu'un seul ordre | HARD_GATE | non | MASTER §9 ; PLAN §64 |
| EXEC-005 | Quantité supérieure à la taille maximale approuvée → refus | HARD_GATE | non | PLAN §62 |
| EXEC-006 | Prix d'entrée hors des contraintes du jeton → refus | HARD_GATE | tolérance configurable | PLAN §62 |
| EXEC-007 | `execution_request_id` unique : un rejeu ne crée jamais un second ordre | HARD_GATE | non | PLAN §64 ; MASTER §30 |
| EXEC-008 | `client_order_id` unique, transmis au broker | HARD_GATE | non | PLAN §64 |
| EXEC-009 | Seul l'Execution Gateway appelle les outils broker d'écriture | HARD_GATE | non | MASTER §22, §8.6 |
| EXEC-010 | Aucune écriture broker si le mode ne l'autorise pas (OBSERVE, SHADOW) | HARD_GATE | non | FONCTIONNEMENT §42 |
| EXEC-011 | En DEMO_MANUAL_APPROVAL, confirmation humaine explicite exigée | HARD_GATE | non | FONCTIONNEMENT §42 ; PLAN §132 |
| EXEC-012 | Réponse broker perdue : aucun rejeu, marquage pour réconciliation | HARD_GATE | non | PLAN §64-65 |
| EXEC-013 | Incohérence local/broker à la réconciliation → kill switch | HARD_GATE | non | PLAN §65, §136 ; MASTER §24 |
| EXEC-014 | Un stop ne peut jamais être éloigné via une modification | HARD_GATE | non | sheet §34 (RISK-014) ; PLAN §97 |
| EXEC-015 | Aucune augmentation de taille : pas de pyramiding via le Gateway | HARD_GATE | non | sheet §35 (RISK-013) |
| EXEC-016 | Clôture idempotente : aucune double clôture | HARD_GATE | non | PLAN §98 |
| EXEC-017 | Slippage au-delà de la bande approuvée → kill switch | HARD_GATE | non | MASTER §24 ; sheet §31 |
| EXEC-018 | Clé de signature absente → aucune exécution possible | HARD_GATE | non | MASTER §9, §23 |
| EXEC-019 | Broker en environnement non DEMO → aucune exécution | HARD_GATE | non | MASTER §1.5 ; PLAN §150 |
| EXEC-020 | Toute exécution et tout refus sont journalisés et persistés | HARD_GATE | non | MASTER §25, §30 |

## TECH — analyse technique (`docs/strategie/strategie_analyse_technique_forex_hermes.md`)

Registre exécutable : `engines/technical/rules.py`. La colonne **Appliquée
par** est la plus importante de ce tableau : `HERMES` signale une règle
*interprétée*, sans garantie déterministe.

| ID | Règle | Type | Appliquée par | Source |
|---|---|---|---|---|
| TECH-001 | Les timeframes de référence sont Weekly, Daily, H4 et H1 | PRINCIPLE | ENGINE | technique §3 |
| TECH-002 | Un timeframe inférieur ne sert qu'à améliorer l'exécution, jamais à modifier la thèse | PRINCIPLE | HERMES | technique §3 |
| TECH-003 | La structure du prix est prioritaire sur les indicateurs (Dow > zones > EMA) | PRINCIPLE | HERMES | technique §4, §8 |
| TECH-004 | Un swing est détecté par une règle déterministe : extremum sur N bougies avant et après | PRINCIPLE | ENGINE | technique §4 |
| TECH-005 | Un swing ne peut pas être utilisé avant son `confirmed_at` | HARD_GATE | ENGINE | technique §4 ; MASTER §34 |
| TECH-006 | HH+HL = structure haussière, LH+LL = baissière, absence de progression = range | PRINCIPLE | ENGINE | technique §4 |
| TECH-007 | Une zone est un intervalle de prix, jamais une ligne exacte | PRINCIPLE | ENGINE | technique §5 |
| TECH-008 | La largeur d'une zone est normalisée par l'ATR du timeframe | CONFIGURABLE | ENGINE | technique §5 |
| TECH-009 | Hiérarchie des zones : Weekly > Daily > H4 > H1 | PRINCIPLE | ENGINE | technique §5 |
| TECH-010 | Une zone Weekly peut bloquer un objectif pourtant valide en Daily ou H4 | PRINCIPLE | HERMES | technique §5, §6 |
| TECH-011 | Une cassure de zone se définit sur la clôture, jamais sur une mèche | PRINCIPLE | ENGINE | technique §14.2 |
| TECH-012 | Avant toute prise de position, vérifier s'il existe une zone majeure entre entrée et objectif | HARD_GATE | HERMES | technique §6 |
| TECH-013 | Une zone bloquante impose : TP réduit, attente de cassure, WAIT, ou NO_TRADE si le R/R devient insuffisant | HARD_GATE | HERMES | technique §6 |
| TECH-014 | Les EMA ne remplacent jamais Dow | PRINCIPLE | HERMES | technique §7 |
| TECH-015 | L'ATR mesure la volatilité et ne donne jamais la direction | PRINCIPLE | HERMES | technique §7, §9 |
| TECH-016 | Le RSI n'est pas une stratégie autonome : filtre secondaire uniquement | PRINCIPLE | HERMES | technique §7 |
| TECH-017 | Les règles « RSI<30 = BUY » et « RSI>70 = SELL » sont interdites comme logique autonome | PROHIBITION | HERMES | technique §7 |
| TECH-018 | Une divergence RSI seule ne peut pas inverser une thèse fondamentale et structurelle forte | PROHIBITION | HERMES | technique §7 |
| TECH-019 | Les bandes de Bollinger sont un filtre contextuel optionnel, jamais obligatoire | PRINCIPLE | HERMES | technique §7, §11 |
| TECH-020 | Le MACD est secondaire et doit être supprimé si les tests d'ablation le montrent redondant | CONFIGURABLE | ENGINE | technique §7 |
| TECH-021 | Le tick volume ne peut pas devenir un hard gate sans validation préalable | PROHIBITION | HERMES | technique §7 |
| TECH-022 | Les figures de chandelier sont une couche d'exécution, jamais une thèse | PRINCIPLE | HERMES | technique §12 |
| TECH-023 | Une figure sur une zone pertinente vaut davantage qu'une figure isolée | PRINCIPLE | HERMES | technique §12 |
| TECH-024 | Une figure ne déclenche jamais un trade seule : une bougie de confirmation est exigée | HARD_GATE | ENGINE | technique §13 |
| TECH-025 | Si la bougie suivante détruit la figure : WAIT ou NO_TRADE selon le contexte | HARD_GATE | HERMES | technique §13 |
| TECH-026 | La confirmation n'utilise que des bougies clôturées | HARD_GATE | ENGINE | technique §13 ; MASTER §34 |
| TECH-027 | Le stop répond à « où le scénario devient-il faux » : invalidation structurelle + buffer ATR | HARD_GATE | HERMES | technique §17 |
| TECH-028 | Le TP s'appuie sur les zones structurelles et l'espace disponible, jamais sur un chiffre arbitraire | HARD_GATE | HERMES | technique §18 |
| TECH-029 | Un TP n'est normalement pas placé derrière une grosse zone Weekly si elle est le premier obstacle sérieux | PRINCIPLE | HERMES | technique §18 |
| TECH-030 | R/R = distance entrée→TP / distance entrée→stop ; le minimum de 1,5 est absolu | HARD_GATE | RISK_ENGINE | technique §8, §16 ; sheet §21 |
| TECH-031 | Gate 1 — Fondamental : le biais fondamental est toujours valide | HARD_GATE | HERMES | technique §15 |
| TECH-032 | Gate 2 — Structure : Dow n'est pas clairement contraire au scénario | HARD_GATE | HERMES | technique §15 |
| TECH-033 | Gate 3 — Zones : les zones Weekly, Daily, H4 et H1 pertinentes ont été vérifiées | HARD_GATE | HERMES | technique §15 |
| TECH-034 | Gate 4 — Espace : aucune zone majeure ne rend le TP irréaliste | HARD_GATE | HERMES | technique §15 |
| TECH-035 | Gate 5 — Setup : un setup reconnu existe réellement | HARD_GATE | HERMES | technique §15 |
| TECH-036 | Gate 6 — Stop : le stop correspond à une invalidation structurelle | HARD_GATE | HERMES | technique §15 |
| TECH-037 | Gate 7 — TP : le TP correspond à un niveau techniquement crédible | HARD_GATE | HERMES | technique §15 |
| TECH-038 | Gate 8 — R/R : R/R ≥ 1,5 obligatoire | HARD_GATE | RISK_ENGINE | technique §15 ; sheet §21 |
| TECH-039 | Gate 9 — Événement macro : pas d'événement critique imminent incompatible | HARD_GATE | RISK_ENGINE | technique §15 ; sheet §31 |
| TECH-040 | Gate 10 — Liquidité : spread et liquidité acceptables | HARD_GATE | RISK_ENGINE | technique §15 ; sheet §31 |
| TECH-041 | Gate 11 — Portefeuille : exposition totale et corrélations acceptables | HARD_GATE | RISK_ENGINE | technique §15 ; sheet §28 |
| TECH-042 | Un hard gate ne peut jamais être compensé par un score de qualité élevé | HARD_GATE | HERMES | technique §15, §21 |
| TECH-043 | TRADE exige que toutes les conditions bloquantes soient validées et le signal confirmé | HARD_GATE | HERMES | technique §20 |
| TECH-044 | WAIT signifie thèse valide mais condition manquante ; c'est un état actif, pas un échec | PRINCIPLE | HERMES | technique §20 ; MASTER §1.4 |
| TECH-045 | Données insuffisantes → NO_TRADE, jamais une estimation | HARD_GATE | HERMES | technique §20 ; PLAN §151 |

## FUND — analyse fondamentale (`docs/strategie/strategie_fondamentale_forex_hermes.md`)

Aucun registre exécutable : aucune de ces règles n'est appliquée par du code
aujourd'hui. Elles cadrent le raisonnement d'Hermes et des agents
fondamentaux (phases 7-8), et seront citées dans leurs prompts et leurs
sorties.

| ID | Règle | Type | Source |
|---|---|---|---|
| FUND-001 | Une paire est toujours une relation entre deux devises : `Score(A/B) = Score(A) − Score(B)` | PRINCIPLE | fondamentale §2 |
| FUND-002 | Ne jamais juger une devise isolément (« l'euro est fort ») | PROHIBITION | fondamentale §2 |
| FUND-003 | Le canal principal est l'anticipation de politique monétaire future, pas la donnée brute | PRINCIPLE | fondamentale §3 |
| FUND-004 | Une donnée économique ne s'interprète presque jamais par sa valeur absolue | PROHIBITION | fondamentale §10 |
| FUND-005 | `Surprise = Publié − Consensus`, normalisée par l'écart-type historique des surprises de l'indicateur | PRINCIPLE | fondamentale §10 |
| FUND-006 | Intégrer dispersion du consensus, crédibilité, révisions, importance de l'indicateur et contexte | PRINCIPLE | fondamentale §10 |
| FUND-007 | Le sens économique d'une surprise dépend du régime | PRINCIPLE | fondamentale §10, §19 |
| FUND-008 | Toujours se demander quelle part de l'information n'était pas déjà anticipée | HARD_GATE | fondamentale §11 |
| FUND-009 | Détecter le régime macro dominant avant de pondérer les facteurs (6 régimes) | HARD_GATE | fondamentale §19 |
| FUND-010 | Le régime modifie les pondérations : pondération dynamique, jamais fixe | PRINCIPLE | fondamentale §20 |
| FUND-011 | Contrôler l'interprétation avec le marché de taux (OIS, rendements courts, futures) | HARD_GATE | fondamentale §11, §2 |
| FUND-012 | Une réaction du marché de taux contredisant la lecture est un signal de mauvaise interprétation | HARD_GATE | fondamentale §2 |
| FUND-013 | Scores multi-horizons distincts : structurel, tactique, événementiel | PRINCIPLE | fondamentale §18 |
| FUND-014 | Le régime de stress / risk-off est traité comme un régime distinct | PRINCIPLE | fondamentale §14, §19 |
| FUND-015 | Un positionnement extrême crée une vulnérabilité à la surprise inverse | PRINCIPLE | fondamentale §15 |
| FUND-016 | Vérifier la provenance de toute donnée : horodatage, source, valeur, consensus, révision, fraîcheur, doublons | HARD_GATE | fondamentale §22, §24 |
| FUND-017 | Ne jamais inventer une valeur manquante | PROHIBITION | fondamentale §22 |
| FUND-018 | Une donnée non vérifiée ne devient jamais une décision | PROHIBITION | fondamentale §22 |
| FUND-019 | Ne jamais maintenir une conviction lorsque l'invalidation est atteinte | PROHIBITION | fondamentale §22 |
| FUND-020 | Enregistrer les conditions d'invalidation et les événements justifiant une réanalyse | HARD_GATE | fondamentale §22 |
| FUND-021 | `NO_TRADE` et une journée à zéro trade sont des résultats valides ; ne jamais remplir un quota | PRINCIPLE | fondamentale §22 ; sheet §54 |

## SYSTEM — invariants transverses (`MASTER`, `PLAN`, `FONCTIONNEMENT`)

Pas de registre exécutable non plus, mais **plusieurs de ces règles sont déjà
appliquées par du code** (colonne « État »). Le premier composant qui en
formalise une doit créer son registre (P0-006).

| ID | Règle | Type | État | Source |
|---|---|---|---|---|
| SYSTEM-001 | Hermes est l'unique décideur métier | HARD_GATE | architecture | MASTER §1.1 |
| SYSTEM-002 | Tout agent est un analyste : il n'ouvre, ne ferme et ne modifie jamais une position | HARD_GATE | appliqué (MCP, phase 6) | MASTER §1.1 |
| SYSTEM-003 | Tous les résultats d'agents reviennent à Hermes | PRINCIPLE | architecture | MASTER §1.1 |
| SYSTEM-004 | Le Risk Engine a un veto absolu : aucun endpoint d'override, aucun contournement | HARD_GATE | appliqué (phase 4) | MASTER §1.2 ; sheet §58 |
| SYSTEM-005 | Le Risk Engine ne crée pas d'opportunité et ne choisit pas de direction | HARD_GATE | appliqué (phase 4) | MASTER §1.2 |
| SYSTEM-006 | Aucun LLM dans les chemins déterministes (indicateurs, swings, Dow, zones, ratios, sizing, exposition, corrélations, limites, spread, états d'ordre, triggers) | HARD_GATE | appliqué (phases 2-6) | MASTER §1.3 |
| SYSTEM-007 | Le LLM interprète les résultats ; il n'invente jamais les données | HARD_GATE | appliqué (`SOURCE_UNAVAILABLE`, phase 6) | MASTER §1.3 |
| SYSTEM-008 | L'Execution Gateway est le seul composant avec un accès broker en écriture | HARD_GATE | appliqué (phases 5-6) | MASTER §1.1, §22, §8.6 |
| SYSTEM-009 | Hermes ne détient jamais les identifiants broker | HARD_GATE | appliqué | MASTER §9, §23 |
| SYSTEM-010 | Démo uniquement ; le réel exige une procédure explicite et multi-contrôles | HARD_GATE | appliqué (phase 1) | MASTER §1.5 ; PLAN §150 |
| SYSTEM-011 | Le réel n'est jamais activé implicitement | HARD_GATE | appliqué (phase 1) | MASTER §1.5 |
| SYSTEM-012 | Autonomie événementielle : Hermes ne scrute jamais le marché en continu | HARD_GATE | à venir (phase 9) | MASTER §1.4 |
| SYSTEM-013 | `WAIT` est un état actif : il crée une `WatchCondition` et laisse Hermes dormir | PRINCIPLE | contrat prêt | MASTER §1.4 ; PLAN §90 |
| SYSTEM-014 | Persister avant d'agir : décision → validation → écriture DB → appel risk | HARD_GATE | appliqué (phase 5) | MASTER §30 ; PLAN §79 |
| SYSTEM-015 | Idempotence partout : `decision_id`, `execution_request_id`, `client_order_id`, `event_id`, `deduplication_key` | HARD_GATE | appliqué (phases 1, 5) | MASTER §30 |
| SYSTEM-016 | Aucune stratégie auto-modifiante : `OBSERVATION → HYPOTHESIS → UNDER_TEST → VALIDATED/REJECTED` puis nouvelle `strategy_version` | HARD_GATE | contrat prêt | MASTER §18, §20 |
| SYSTEM-017 | Un trade isolé ne change jamais une règle | HARD_GATE | — | MASTER §18 |
| SYSTEM-018 | Les leçons sont un contexte, jamais une autorité | HARD_GATE | — | MASTER §18 |
| SYSTEM-019 | Point-in-time : `published_at`, `effective_at`, `retrieved_at`, `source`, `revision` sur chaque donnée | HARD_GATE | appliqué (phase 6, macro) | MASTER §34 ; §8.2 |
| SYSTEM-020 | Les backtests macro utilisent le millésime disponible à l'instant simulé | HARD_GATE | contrat prêt | MASTER §34 |
| SYSTEM-021 | Le kill switch est indépendant d'Hermes ; effet par défaut `NO_NEW_ORDERS` | HARD_GATE | appliqué (phase 4) | MASTER §24 |
| SYSTEM-022 | Les règles de fermeture d'urgence sont séparées et explicites | HARD_GATE | appliqué (phase 4) | MASTER §24 |
| SYSTEM-023 | Les secrets n'apparaissent jamais dans les logs | HARD_GATE | appliqué (phase 1) | MASTER §23 |
| SYSTEM-024 | Chaque trade enregistre les versions de stratégie utilisées | HARD_GATE | appliqué (contrats) | MASTER §20 |
| SYSTEM-025 | Contrats JSON versionnés, validés strictement en entrée et en sortie | HARD_GATE | appliqué (phase 1) | MASTER §29 |
| SYSTEM-026 | Échec d'agent (timeout, JSON invalide, contradiction) → `ANALYSIS_INCOMPLETE` → WAIT / NO_TRADE | HARD_GATE | à venir (phase 8) | PLAN §151 |
| SYSTEM-027 | Ne jamais inventer une règle métier pour combler un vide : identifier, rendre configurable, documenter | HARD_GATE | appliqué (pratique) | PLAN §0 |
| SYSTEM-028 | Ordre de priorité : sécurité > intégrité des données > Risk Engine > stratégies > traçabilité > autonomie > performance > coût | PRINCIPLE | — | MASTER §55 |
| SYSTEM-029 | Ordre de résolution des conflits documentaires (sécurité > docs métier > MASTER > PLAN > local) | PRINCIPLE | — | PLAN §0 |
| SYSTEM-030 | Ne jamais coder contre une API supposée : vérifier la version réellement installée | HARD_GATE | appliqué (phase 0) | MASTER §53 ; PLAN §8-9 |

## ROUTINE — journée de trading day trading

> Sources : `docs/strategie/routine_quotidienne_daytrading.md` (« routine »),
> `docs/strategie/ameliorations_daytrading.md` (« ameliorations »),
> `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md` (« plan »).

Sixième domaine, ajouté avec l'enrichissement day trading. Il existe parce que
ces règles ne sont ni fondamentales, ni techniques, ni des plafonds de risque :
ce sont des contraintes **d'horloge et de discipline**. Les ranger dans un
domaine existant les rendrait introuvables — et une règle introuvable finit
par être réécrite ailleurs, différemment.

Registre exécutable : `engines/calendar/rules.py`, synchronisé avec ce tableau
dans les deux sens par `tests/unit/test_business_rules_matrix.py`.

| ID | Règle | Type | Configurable | Source |
|---|---|---|---|---|
| ROUTINE-001 | La journee de trading court de 23h00 Europe/Paris a 22h59:59 le lendemain | HARD_GATE | non | routine §23h00 ; plan §3.4 |
| ROUTINE-002 | Les horaires se calculent avec le fuseau Europe/Paris, jamais un offset UTC fixe | HARD_GATE | non | plan §3.8 |
| ROUTINE-003 | Une anomalie constatee au reset de 23h00 place la journee suivante en NO_TRADE par defaut | HARD_GATE | non | routine §23h00 |
| ROUTINE-004 | Le Morning Brief est produit entre 07h00 et 08h00 et valide par Hermes avant Londres | HARD_GATE | non | routine §07h00 ; plan §7.2 |
| ROUTINE-005 | La watchlist du jour contient 3 a 6 paires maximum | HARD_GATE | non | routine §07h00 point 7 ; plan §4.6 |
| ROUTINE-006 | La watchlist ne change en journee que si un evenement majeur change le driver du jour | HARD_GATE | non | routine §07h00 ; plan §7.6 |
| ROUTINE-007 | Toute entree posterieure a 08h00 cite son morning_brief_id, watchlist_entry_id et conditional_plan_id | HARD_GATE | non | plan §7.8 |
| ROUTINE-008 | Aucune entree entre 08h00 et 09h00 : le premier mouvement de l'open est un piege | HARD_GATE | non | routine §08h00 ; plan §3.6 |
| ROUTINE-009 | Fenetres d'entree EUR/GBP/CHF 09h00-17h30, USD/CAD 14h00-21h30, JPY/AUD/NZD 01h00-09h00 puis 09h00-17h00 | HARD_GATE | non | ameliorations §II.5 ; plan §3.7 |
| ROUTINE-010 | Une paire n'est tradable que dans l'intersection des fenetres de ses deux devises, plus l'overlap 14h30-17h30 | HARD_GATE | non | plan §3.7 |
| ROUTINE-011 | Aucune nouvelle entree apres 21h30 (entry lock global) | HARD_GATE | non | routine §21h30 ; plan §12.13 |
| ROUTINE-012 | Flat obligatoire a 22h45 : toutes positions et ordres en attente fermes, sans exception | HARD_GATE | non | routine §21h30-22h45 ; plan §12.14 |
| ROUTINE-013 | Le vendredi, entry lock a 17h00 et flat a 21h00 | HARD_GATE | non | routine §regles transversales ; plan §12.16 |
| ROUTINE-014 | Le vendredi, le risque de base est reduit d'un cran (1,0 -> 0,75 -> 0,5 -> 0,5) | HARD_GATE | non | plan §11.4 |
| ROUTINE-015 | Session asiatique : risque plafonne a 0,5 % et setups de qualite maximale uniquement | HARD_GATE | non | ameliorations §I.4 ; plan §11.3 |
| ROUTINE-016 | Blackout autour de chaque publication : aucune entree sur les devises concernees, meme sur un setup parfait | HARD_GATE | non | ameliorations §I.2 ; plan §10.3 |
| ROUTINE-017 | Le blackout se calcule depuis le timestamp reel du calendrier, jamais un horaire typique | HARD_GATE | non | plan §5.3, §10.2 |
| ROUTINE-018 | Hermes ne trade jamais le spike : l'entree post-news se fait sur pullback ou retest | HARD_GATE | non | ameliorations §I.2 ; plan §10.1 |
| ROUTINE-019 | Un jour de FOMC, aucune nouvelle entree USD apres 19h00 et aucune execution le soir meme | CONFIGURABLE | oui | routine §20h00-21h30 ; plan §10.7 |
| ROUTINE-020 | Time stop : echeance = min(ouverture + 6-8 h, fin de session du setup, flat obligatoire) | CONFIGURABLE | oui | ameliorations §II.6 ; plan §14.1 |
| ROUTINE-021 | Aucune prolongation d'une position au-dela du flat obligatoire | HARD_GATE | non | plan §14.2 |
| ROUTINE-022 | A 23h00, open_positions doit valoir 0 ; sinon FLAT_VIOLATION et kill switch | HARD_GATE | non | plan §11.8 |
| ROUTINE-023 | Les exotiques (tier 3) sont exclues : seuls les tiers 1 et 2 sont tradables | HARD_GATE | non | ameliorations §I.5a ; plan §6.12 |
| ROUTINE-024 | Une croix incoherente avec ses deux jambes produit un warning fort ou un NO_TRADE | HARD_GATE | non | ameliorations §I.5b ; plan §6.11 |
| ROUTINE-025 | Le biais de fond ne declenche jamais un trade : veto SOFT plafonne a 0,5 %, veto HARD refuse | HARD_GATE | non | ameliorations §I.3 ; plan §6.3 |
| ROUTINE-026 | Le biais de fond est mis a jour hebdomadairement, jamais en cours de semaine | HARD_GATE | non | ameliorations §I.3 ; plan §17.5 |
| ROUTINE-027 | Ecart de pricing sous le seuil (~10 pb) : NO_EDGE, score plafonne ou NO_TRADE | CONFIGURABLE | oui | ameliorations §I.6 ; plan §6.6 |
| ROUTINE-028 | Regulateur statistique : esperance sur 30 trades significativement negative -> risque divise par 2 | CONFIGURABLE | oui | ameliorations §III.2 ; plan §17.2 |
| ROUTINE-029 | Regulateur statistique : esperance sur 40 trades toujours negative -> arret et revue | CONFIGURABLE | oui | ameliorations §III.2 ; plan §17.2 |
| ROUTINE-030 | Le risque final peut descendre a 0,25 % apres application des multiplicateurs | HARD_GATE | non | plan §11.6 |
| ROUTINE-031 | Tout refus d'entree est journalise avec son code (NO_TRADE journalise) | HARD_GATE | non | routine §22h45 ; plan §4.9, §16.2 |
| ROUTINE-032 | La revue hebdomadaire du vendredi met a jour le biais de fond et les statistiques segmentees | HARD_GATE | non | routine §variation hebdo ; plan §17.5 |
| ROUTINE-033 | Une session ou une paire n'est coupee qu'apres un echantillon suffisant | PENDING | à définir | plan §17.4 |
| ROUTINE-034 | Le range asiatique se calcule de 01h00 a 08h00 Paris et se finalise a 08h00 | HARD_GATE | non | ameliorations §II.2 ; plan §9.3 |
| ROUTINE-035 | Le PDH/PDL se calcule sur la journee ouvree precedente, week-end saute | HARD_GATE | non | ameliorations §II.2 ; plan §9.2 |
| ROUTINE-036 | Une donnee critique absente produit ANALYSIS_DEGRADED, jamais une valeur plausible | HARD_GATE | non | plan §5.6 |

**Permissions d'outils.** Les règles d'accès MCP (MASTER §8, §41 ; PLAN §74)
ne sont pas recopiées ici : elles sont **gelées sous forme exécutable** dans
`schemas/mcp-tools.json`, généré depuis les `ToolSpec` et vérifié en CI. Une
permission élargie y apparaît en diff. Recopier une matrice de 52 outils dans
un document Markdown créerait une seconde vérité qui dériverait.
