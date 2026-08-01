# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

`hermes-forex`: an autonomous Forex trading system meant to run for weeks/months on a **demo account** on a VPS, orchestrated by Hermes (the LLM) as the single business decision-maker. Six French-language specification documents under `docs/` define it; the code implements them phase by phase.

**Phases 0-15 sont faites, puis l'enrichissement day trading (20 etapes) : l'implementation logicielle est complete.** Phase 16 (long demo burn-in) reste **hors perimetre** — the owner runs it himself; do not build `apps/burn_in/` unless he asks. Le socle vient de l'audit phase 0 : runtime **Claude Code 2.1.220** (`docs/architecture/hermes-framework-audit.md`), broker **Capital.com** REST v1 (`docs/architecture/broker-audit.md`).

**Il n'existe qu'une strategie active : `hermes_forex_daytrading@v2`** (`infrastructure/config/strategy.py`). La v1 n'est pas executable — elle survit en tag Git (`pre-enrichissement-daytrading`), en migrations et en `strategy_versions` sur les anciens trades. **Aucun drapeau d'activation metier** (`enabled`, `use_v2`, `fallback_to_v1`) ne doit apparaitre : le plan l'interdit et un test structurel le verifie.

La journee de trading court de **23h00 a 22h59:59 heure de Paris** avec **flat obligatoire chaque soir** : plus de position heritee en fonctionnement normal, une survivante est un incident (`FLAT_VIOLATION` -> kill switch). Deux fenetres prime concentrent la prise de risque (09h-11h30, 15h15-17h30) ; le reste est observation. Le vendredi, entry lock a 17h00 et flat a 21h00.

What exists end to end: watcher -> outbox events -> routing policy -> analysis cycle -> Hermes -> persistence -> Risk Engine -> signed approval token -> Execution Gateway -> broker, puis dossier post-trade, base d'experience et cycle de lecons, sous cockpit de supervision, derriere une sequence de demarrage qui verifie l'etat avant d'autoriser quoi que ce soit. Concretement : 45 tables (migrations `0001`-`0014`), cinq services HTTP (`control-api` :8000, `technical-engine` :8001, `zone-engine` :8002, `risk-engine` :8003, `execution-gateway` :8004), **quatre** processus de fond (`python -m apps.watcher | apps.scheduler | apps.event_worker | apps.daily_routine`, composes dans `apps/runtime.py`), sept serveurs MCP (**72 outils**, role-restricted, stdio), **onze** moteurs deterministes (`calendar`, `technical`, `zones`, `risk`, `portfolio`, `fundamental`, `intraday`, `postnews`, `post_trade`, `experience`, `learning`), le profil Hermes (SOUL, **22 skills**, configs MCP par role), cinq agents analystes, et un `deploy/` complet. **1922 tests**, `make ci` vert.

**The system starts in `TRADING_DISABLED`, and that is correct.** Trois dependances externes manquent, aucune n'est du code a ecrire ici : connecteur demo Capital.com (P5-006), premiere invocation reelle du binaire Claude Code (P7-001), source macro (P6-005) — a laquelle l'enrichissement ajoute les **taux 2 ans** (PE-001). Rien n'est masque : aucun `MockBroker` en exploitation, aucun chiffre macro invente. Une source absente repond `SOURCE_UNAVAILABLE` / `MISSING` / `SKIPPED` — jamais une valeur plausible. `docs/architecture/current-state.md` fait foi sur ce qui existe ; `docs/implementation/enrichissement-daytrading-report.md` sur ce que l'enrichissement a change ; `docs/runbooks/vps-operations.md` sur l'exploitation.

Engine invariants to preserve: the anti-look-ahead barrier lives in `engines/technical/series.py::prepare_series` (closed candles with `close_time <= as_of` only) and is enforced by a prefix-stability property test — the zone engine reuses it rather than re-implementing; indicators are pure-Python `Decimal` (no pandas/float — reproducibility over performance); every algorithm change must bump the matching version in `engines/*/versions.py`; both engines embed a `config_fingerprint` in their output; shared service scaffolding (demo lock, health, correlation, metrics) lives in `apps/common/app_factory.py` — never reimplement it per service. Zone-specific: a break is defined on the **close** only (a wick through the zone is a reaction); zones from different timeframes are **linked by confluence, never merged**; `find_obstacles` returns geometry (`suggested_target`) but never a TRADE/WAIT/NO_TRADE verdict — that arbitration belongs to Hermes. Risk-specific: every rejection carries `RISK-xxx` rule IDs from `engines/risk/rules.py` (kept in sync with the matrix doc by test); the hard caps of sheet §58 are frozen by config validation — never make them configurable; `TradeProposal` has no size field and the claimed `rr` is never read; state transitions are id-idempotent; the public API surface is exactly the six §58 endpoints. Execution-specific: **nothing writes to the broker without a valid signed `ApprovalToken`** — issued by the Risk Engine, verified by the gateway, single-use (enforced by `unique(approval_id)`); the HMAC covers an explicit canonical string in `domain/services/approval.py` — never replace it with automatic serialisation; a lost broker response becomes `OrderStatus.UNKNOWN` + `needs_reconciliation` and is **never replayed**; any reconciliation discrepancy engages the kill switch; `HERMES_EXECUTION_SIGNING_KEY` has no default and its absence blocks all execution. MCP-specific: permissions live **inside** each `ToolSpec` and `__post_init__` refuses at import any WRITE tool granted to anyone but `EXECUTION_GATEWAY`; `list_tools(role)` filters, so visibility and call rights are the same thing; servers receive narrow ports (`BrokerReadPort` has no write method) so least privilege is type-checked; a missing data source returns `SOURCE_UNAVAILABLE` and never a plausible value; `evaluate_trade` strips the approval token from its verdict; `schemas/mcp-tools.json` freezes the 72 tools and the permission matrix and CI fails when it drifts — run `make schemas` after touching `mcp/` (it also regenerates `hermes/config/mcp/*.json`). Orchestrator-specific: the pipeline order (validate → persist → risk → gateway, PLAN §79) is frozen and tested; `execution_request_id` is UUID5-derived from `decision_id` so decision replay is idempotent end-to-end; a TRADE on `ANALYSIS_INCOMPLETE` is refused deterministically, never converted into WAIT (the pipeline applies, only Hermes decides); agents are declarative `AgentSpec`s whose MCP servers derive from their role (no field to widen) and whose runner assigns identity and turns any failure into `ANALYSIS_INCOMPLETE`; a `FACT` without a source is rejected by schema; review must have run before any autonomous TRADE (cycle-enforced) but never blocks mechanically; the MCP `risk` process holds no signing key, so an LLM channel can never carry an executable approval. Watcher/event-specific: the watcher is LLM-free and its source must never mention `AnalysisCycle` or `HermesInvoker` (a test enforces this); an evaluator returns `TriggerResult | Unevaluable | None` and **`Unevaluable` is not `None`** — conflating "cannot judge" with "did not trigger" would make a dead source invisible; the `ROUTING` table is exhaustive over `EventType` and an unrouted type fails loudly rather than being guessed; `BROKER_DISCONNECTED` reconciles, it never liquidates. Position/post-trade-specific: `update_excursion` is monotone (hypothesis-proven — a late snapshot never erases an observed extreme); the position monitor emits **no** events, because "stop approached" is in neither MASTER §14's closed catalogue nor PLAN §95; MODIFY/CLOSE go through the Risk Engine before the gateway, and stop-widening is refused in **both** layers; the post-trade dossier is frozen **before** the agent runs, and `build_price_path` returns `None` + warnings rather than interpolating. Learning-specific: `summarize` returns `None`, never 0, on an empty sample; the lesson state machine has no shortcut and `StrategyProposal.approved` defaults to `False` — a single trade never changes a rule. Startup-specific (`apps/bootstrap/`): four outcomes, not a boolean — `OK` / `SKIPPED` / `UNAVAILABLE` / `INCOHERENT`; all but `OK` block trading, but **only `INCOHERENT` engages the kill switch**, because ignoring is not observing; a down database yields `halted` **without** claiming a kill switch (the risk state lives in that database); each background tick is exactly one transaction; never wire a `MockBroker` into `apps/runtime.py`. Day-trading-specific (l'enrichissement) : **le calendrier est la seule source d'heure de Paris** — `engines/calendar/` porte la journee logique, les 16 phases, les fenetres par groupe de devises et les blackouts, et un test structurel verifie qu'aucun autre module n'importe `zoneinfo` ni ne nomme `Europe/Paris` ; `tzdata` est une dependance de production obligatoire (sans elle, `ZoneInfo` sur Paris leve sur Windows et toute la journee de trading devient incalculable) ; une paire est tradable dans l'**union** des fenetres de ses deux devises (`pair_window_mode`, choix documente : l'intersection rendrait EUR/USD intradable a l'open de Londres et contredirait le setup phare) ; le **risque final** est quantifie **vers le bas** sur une echelle gelee `(0,25 / 0,5 / 0,75 / 1,0)` — les paliers de base restent ceux de sheet §58, seul le derive descend a 0,25 ; le Risk Engine **recalcule lui-meme** phase et fenetre au lieu de croire ce qu'on lui transmet (meme raison qu'il recalcule le R/R), et la couche metier absente est rapportee `business_context_known=False` — non evaluable, jamais verte ; la machine post-news n'autorise l'execution que sur `READY`, donc « Hermes ne trade jamais le spike » est structurel ; le VWAP repond `VWAP_UNAVAILABLE` plutot que de calculer sur un volume absent ; une cassure de niveau intraday se juge sur la **cloture**, comme au Zone Engine ; la watchlist tient 3 a 6 paires et se verrouille (`DailyWatchlist` refuse a la construction hors de ces bornes, un doublon, un rang manquant ou une modification sans justification) ; le domaine de regles **`ROUTINE-001..036`** a son registre executable dans `engines/calendar/rules.py`, synchronise avec la matrice par test bidirectionnel comme RISK/EXEC/TECH.

## The nine documents and their authority

Business rules (source of truth — never reinvent these in code):
- `docs/strategie/strategie_fondamentale_forex_hermes.md` — fundamental strategy: relative macro, event-driven.
- `docs/strategie/strategie_analyse_technique_forex_hermes.md` — technical strategy: Dow + multi-timeframe zones.
- `docs/strategie/sheet.md` — **risk & money management** (the filename gives no hint; this is the risk document).

Implementation guidance:
- `docs/implementation/HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` — architecture, responsibilities, component contracts, phases 0–16.
- `docs/implementation/HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` — how to build each phase: stack, tree, schemas, tests, exit criteria.
- `docs/implementation/HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` — runtime narrative: who calls whom, when Hermes wakes, full trade lifecycle.

Trois documents s'y sont ajoutes avec l'enrichissement day trading, et ce sont des sources de verite metier de plein exercice : `docs/strategie/ameliorations_daytrading.md`, `docs/strategie/routine_quotidienne_daytrading.md`, `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`. Les neuf documents sont hash-verifies en CI.

**Conflict resolution order** (from PLAN §0 — apply it literally):

```
safety rules > validated business docs > MASTER_IMPLEMENTATION_SPEC > PLAN_IMPLEMENTATION_DETAILLE > local implementation choice
```

Entre deux documents metier valides, **le plus recent l'emporte sur le point qu'il traite explicitement**, et seulement sur celui-la : `sheet.md` reste la reference du budget journalier et des paliers de base, `ameliorations_daytrading.md` la surcharge sur la journee logique, le flat, les tiers de liquidite et les fenetres. Chaque ecart est trace dans `docs/migrations/enrichissement-daytrading/impact-matrix.md`.

Never invent a business rule to silently fill a gap. When a rule is ambiguous: identify it, make it configurable, document the choice, and do not "optimize" the behaviour on your own.

All documents are written in French; keep new docs and rule text in French, and use the English enum vocabulary the docs already use (`TRADE`, `WAIT`, `NO_TRADE`, `LOCKED_WIN`, …) for code identifiers.

## Non-negotiable architectural invariants

These cut across every component; violating one is a defect regardless of what else works.

1. **Hermes is the only business decider.** Every agent and sub-agent is an *analyst*: it collects, computes, analyses, criticises, recommends. No agent may open, close, or modify a position, or decide alone that a trade happens. All reports return to Hermes.
2. **Risk Engine has absolute veto.** Hermes decides `TRADE`; the Risk Engine answers `APPROVED`/`REJECTED`. There is no override endpoint, no bypass, no LLM in the loop. The Risk Engine never creates opportunity and never picks direction.
3. **No LLM in deterministic paths.** Indicators, swings, Dow structure, zones, ratios, sizing, exposure, correlations, daily limits, spread, order state, and watcher triggers are all code. The LLM interprets results; it never invents data. Watcher, Risk Engine, and sizing are strictly LLM-free.
4. **Execution Gateway is the only component with broker write access.** Pipeline: `Hermes decision → persist → Risk Engine → approval token → Execution Gateway → Broker MCP → broker`. An execution request without a valid, unexpired `approval_token` bound to `decision_id`/pair/direction/stop/target/max size is refused. Hermes never holds broker credentials.
5. **Demo only.** `demo_mode = true` by default; assert `broker_environment == DEMO` at startup or the system comes up `TRADING_DISABLED`. Live requires a separate, explicit, multi-control procedure — never enable it implicitly.
6. **Event-driven autonomy.** Hermes must not poll the market. A lightweight 24/7 watcher emits events; a routing policy decides `IGNORE` / `UPDATE_STATE` / `DETERMINISTIC_CHECK` / `WAKE_HERMES` / `KILL_SWITCH`. `WAIT` is an active state that creates a `WatchCondition` and lets Hermes sleep.
7. **Persist before acting.** Decision → schema validation → DB write → risk call. Never decision → broker → persist later.
8. **Idempotence everywhere.** `decision_id`, `execution_request_id`, `client_order_id`, `event_id`, event `deduplication_key`. A retry must never open a second identical position or produce a second post-trade report.
9. **No self-modifying strategy.** Lessons flow `OBSERVATION → HYPOTHESIS → UNDER_TEST → VALIDATED/REJECTED`, then backtest → walk-forward → demo shadow → approval → **new** `strategy_version`. A single trade never changes a rule. Hermes may use lessons as context, never as authority.
10. **Point-in-time, no look-ahead.** Every data point carries `published_at` / `effective_at` / `retrieved_at` (plus `source`, `revision`); swings carry `confirmed_at` and cannot be used before it; confirmation uses **closed** candles only. Macro backtests must use the vintage available at simulated time.
11. **Kill switch independent of Hermes.** Default effect is `NO_NEW_ORDERS`; emergency position-closing rules are separate and explicit so a technical incident cannot trigger liquidation.

Priority when goals conflict: `safety > data integrity > Risk Engine > strategies > traceability > autonomy > performance > cost`.

## Hard business rules to encode exactly

**Risk (`docs/strategie/sheet.md`)** — these belong in versioned code/config, never in a prompt:

```
daily risk budget       = 2 % of start-of-day reference equity (fixed until next reset)
risk per trade          = 0.5 % / 0.75 % / 1.0 % only — no intermediate values
max new trades per day  = 2   (independent of leftover budget)
max open positions      = 3   (includes positions inherited from previous days)
any closed win          → LOCKED_WIN, no new trade that day
first SL                → one more trade allowed
second SL               → LOCKED_TWO_LOSSES
min R/R                 = 1.5 (hard reject below), target ≈ 2 when structurally possible
no martingale, no averaging down, no pyramiding, no grid, no revenge sizing
a stop may never be moved in the direction that increases initial risk
```

Sizing direction is always `structure → stop → risk budget → position size`, never the reverse. The Risk Engine **recomputes R/R itself** (`|target-entry| / |entry-stop|`) and never trusts the value Hermes supplies. Open and pending orders *reserve* risk; if remaining budget < 0.5 % there is no new trade even with trade slots left. Correlation for the MVP is per-currency exposure aggregation (`LONG EUR/USD` = EUR+ / USD−), not a correlation matrix. Daily states: `ACTIVE`, `LOCKED_WIN`, `LOCKED_TWO_LOSSES`, `LOCKED_MAX_TRADES`, `LOCKED_MAX_OPEN_POSITIONS`, `LOCKED_RISK_BUDGET`, `LOCKED_PORTFOLIO_RISK`, `KILL_SWITCH`; the daily reset is atomic, UTC, and tested.

**Technical** — hierarchy is `Dow > Zones > EMA`. ATR gives volatility, never direction. RSI is a secondary filter; `RSI<30 = BUY` style rules are forbidden. Bollinger is optional context/catalyst. A candlestick pattern requires a **confirmation candle** on a relevant zone before entry. Before validating any TP, run the obstacle check: a Weekly/Daily zone between entry and target forces a reduced TP, `WAIT`, or `NO_TRADE` if R/R falls below 1.5. Eleven hard gates exist (fundamental, structure, zones, space, setup, stop, TP, R/R, macro event, liquidity, portfolio) and **a hard gate can never be compensated by a high quality score**.

**Fundamental** — always relative: `PairScore(A/B) = Score(A) − Score(B)`. Judge releases by surprise vs consensus (z-scored), not absolute value; ask what was *not* already priced. Detect the macro regime first (monetary divergence, growth desynchronisation, inflation-dominant, slowdown, stagflation, risk-off) because it changes factor weights. Cross-check with the rates market: if the yield/OIS reaction contradicts the reading, treat that as a signal of misinterpretation. `NO_TRADE` and zero trades in a day are normal, valid outcomes — never fill a quota.

## Stack, layout, commands

Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.x (async, asyncpg), Alembic, structlog, prometheus-client, httpx; PostgreSQL as operational source of truth; Docker Compose — **no Kafka, no Kubernetes for the MVP**. Tests: pytest + pytest-asyncio (`asyncio_mode=auto`) + hypothesis. Computation (phase 2+): pandas/numpy/scipy, with `Decimal` wherever monetary rounding matters.

```bash
make setup      # venv + deps + pre-commit          make migrate    # alembic upgrade head
make ci         # lint + typecheck + schemas + test make up/down    # docker stack
make safety     # print the demo-mode lock          make schemas    # regenerate schemas/*.json
```
No `make` on Windows: `.\scripts\make.ps1 <target>`. Single test: `.venv/Scripts/python -m pytest tests/unit/test_x.py::test_y`. `make ci` must be green before any commit.

Layout (PLAN §3): `domain/` (enums, models — no infrastructure, no secrets), `infrastructure/` (config, db, logging, metrics, repositories, broker, hermes, routine, intraday, statistics), `apps/` (bootstrap, runtime, control_api, technical_engine, zone_engine, risk_engine, execution_gateway, watcher, scheduler, event_worker, daily_routine, morning_brief, flat_manager, position_monitor, post_trade, orchestrator, common), `engines/` (calendar, technical, zones, risk, portfolio, fundamental, intraday, postnews, post_trade, experience, learning), `gateways/execution/`, `mcp/`, `agents/`, `schemas/`, `db/migrations/`, `tests/{unit,integration,simulation,regression,fixtures}`, `deploy/` (docker, systemd, backup, logrotate, secrets), `hermes/`. Le plan d'enrichissement propose `services/trading_calendar|daily_routine|flat_manager` : ils sont mappes sur `engines/calendar/`, `apps/daily_routine/` et `apps/flat_manager/`, parce que l'arborescence de PLAN §3 est appliquee par l'outillage (isort, mypy, Dockerfile).

Conventions the code already enforces — follow them rather than re-deciding:
- **UTC only.** `domain/clock.py` provides `utc_now()`/`ensure_utc()`; the `UtcDatetime` type *rejects* naive datetimes, and ruff's `DTZ` rules ban `datetime.utcnow()`.
- **`Decimal`, never `float`, for prices and money.** `Price` and `Money` in `domain/models/common.py` are the only way in. Decimals serialise as JSON strings to preserve precision.
- **Strict contracts.** Domain models are Pydantic with `extra="forbid"`. `schemas/*.json` is generated from them by `scripts/export_schemas.py`; CI and pre-commit fail if desynchronised — run `make schemas` after touching `domain/models/`.
- **Metadata on every entity** (`DomainEntity`): id, created_at, updated_at, version, source, correlation_id, schema_version.
- **Logs never carry secrets.** `infrastructure/logging` redacts by key name and by `SecretStr` type in a processor, so it does not depend on caller discipline. Config secrets are `SecretStr`.
- **Health probes never raise.** Any dependency failure becomes `DOWN`, and only the exception *type* is exposed — driver messages contain the DSN with its password.
- Enum values are copied verbatim from the specs and guarded by `tests/unit/test_enums_match_specification.py`: renaming a state in code without changing the document fails CI.

## What the phase-0 audit settled (read before assuming anything)

- **The runtime is Claude Code 2.1.220.** Fifteen primitives were checked against the real CLI. `SUPPORTED`: MCP, sub-agents, sessions, skills, hooks, permissions, headless (`-p`, `--output-format json`, `--json-schema`), model config. `CUSTOM_REQUIRED`: profiles, SOUL (assemble them from `--settings`/`--agents`/`--append-system-prompt`). **`NOT_SUPPORTED`: cron/scheduler** — so `apps/watcher/` and `apps/scheduler/` are standalone Python services under systemd, never a framework primitive. Per-role tool isolation is `--mcp-config` + `--strict-mcp-config` on top of `ToolSpec.allowed_roles` (ADR 004).
- **The broker is Capital.com** (REST v1, demo separated by URL). All eight `BrokerAdapter` methods map cleanly. **It accepts no client idempotency key** — `dealReference` is server-generated — so EXEC-008 holds only locally and a lost response is resolved by time-window reconciliation, never by replay. `POST /accounts/topUp` must never be called: it would falsify the reference equity. Eight things still need a real demo account before writing the connector (`broker-audit.md` §8).
- **146 business rules carry stable IDs** across five domains in `docs/architecture/business-rules-matrix.md`. Three have executable registries kept in sync by `tests/unit/test_business_rules_matrix.py`: `engines/risk/rules.py`, `gateways/execution/rules.py`, `engines/technical/rules.py`. FUND and SYSTEM stay documentary until a component enforces them. TECH rules carry an `enforced_by` column: `HERMES` means *interpreted by an LLM, no deterministic guarantee* — which is why gates 8-11 are marked `RISK_ENGINE` and re-checked there.
- **Source documents are hash-verified in CI** (`scripts/check_source_documents.py`, `make docs-check`). Editing a strategy document fails the build on purpose: re-read the extracted rules, then `--update`.
- ADRs 001-006 record the database, event bus, broker adapter, Hermes integration, time-series storage and Risk Engine boundary decisions, with the alternatives actually rejected.

The demo lock is implemented in `infrastructure/config/safety.py`: `demo_mode=true` by default, live requires five simultaneous controls **and** is refused unconditionally until a live-migration procedure is built and validated. Do not weaken it; extend it.

These interfaces are stable and prompts depend on their schemas rather than free text: `TechnicalSnapshot`, `Zone`, `TradeProposal`, `RiskEvaluation`, `ExecutionRequest`, `EventEnvelope`, `Position`, `WatchCondition`. Changing one is a contract break — regenerate `schemas/` and expect CI to say so.

## Working rules for coding here

- **Never invent a Hermes or broker API.** Verify against the version actually installed; the docs explicitly forbid coding against an assumed primitive.
- The phased build **and** the day-trading enrichment are finished; the next real work is unblocking P5-006 (Capital.com demo connector), P7-001 (first real Claude Code invocation), P6-005 (macro source) and PE-001 (2-year yields), each of which needs an external credential or account rather than more code. PE-002 (cabler le contexte metier de session dans `DecisionPipeline`) est la seule dette de code notable. Keep the project runnable and the test suite green at every step.
- At the end of a phase report: files changed, migrations, unit + integration tests, run commands, required config, limitations, known risks, validated exit criteria, next phase. Keep `docs/architecture/current-state.md` describing what *exists*, not what is planned, and track TODOs in `docs/implementation/backlog.md` with ID/priority/phase/dependency/reason/status.
- Business regression scenarios live as readable fixtures (`scenario_win_lock.yaml`, `scenario_two_losses.yaml`, `scenario_weekly_zone_blocks_tp.yaml`, `scenario_rr_below_1_5.yaml`, …) and run in CI on every strategy change.
- When an agent fails (timeout, invalid JSON, tool failure, internal contradiction), Hermes must not guess — the outcome is `ANALYSIS_INCOMPLETE → WAIT / NO_TRADE`.
