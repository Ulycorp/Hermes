"""Service du Risk Engine : orchestration etat + moteur pur + persistance.

Responsabilites :
- bascule de journee paresseuse : au premier appel d'une nouvelle journee de
  trading, l'etat est reinitialise (reset atomique, PLAN section 48) ;
- evaluation : moteur pur + persistance systematique du verdict (sheet §52) ;
- escalade : un `STATE_MISMATCH` engage le kill switch (sheet §57), audite ;
- transitions d'etat (placement, annulation, execution, cloture) : methodes
  de service **sans endpoint HTTP** — seuls le Gateway (phase 5) et le
  Watcher (phase 9) les appelleront. L'API publique ne peut pas muter les
  compteurs (MASTER section 39 : aucune violation possible via API publique).

L'equity de reference provient de la configuration tant que le broker n'est
pas branche (audit phase 0) — backlog P4-001.
"""

from datetime import datetime
from decimal import Decimal
from typing import cast

from pydantic import SecretStr

from domain.clock import utc_now
from domain.enums import LiquidityTier, VetoStrength
from domain.models import (
    CloseProposal,
    InstrumentMetadata,
    ModificationProposal,
    Money,
    PortfolioContext,
    Position,
    PositionVerdict,
    RiskEvaluation,
    RiskState,
    TradeProposal,
)
from domain.services.approval import issue_approval
from engines.calendar import TradingCalendarService, is_currency_in_session
from engines.risk import (
    AnalysisFacts,
    RiskEngineConfig,
    SessionGateContext,
    business_date_for,
    engage_kill_switch,
    evaluate_closure,
    evaluate_modification,
    evaluate_trade,
    is_a_plus_setup_from,
    register_order_cancelled,
    register_order_filled,
    register_order_placed,
    register_position_closed,
    release_kill_switch,
    start_business_day,
)
from engines.technical.metrics import reward_risk_ratio
from infrastructure.logging import get_logger
from infrastructure.risk.repository import RiskEvaluationRepository, RiskStateRepository
from infrastructure.risk.session import (
    NullSessionContextSource,
    SessionContextSource,
    persisted_overrides,
)

_logger = get_logger("risk-engine.service")


class RiskService:
    """Facade du Risk Engine au-dessus des depots."""

    def __init__(
        self,
        states: RiskStateRepository,
        evaluations: RiskEvaluationRepository,
        *,
        config: RiskEngineConfig,
        reference_equity: Money,
        signing_key: SecretStr | None = None,
        calendar: TradingCalendarService | None = None,
        session_source: SessionContextSource | None = None,
    ) -> None:
        self._states = states
        self._evaluations = evaluations
        self._config = config
        self._reference_equity = reference_equity
        self._signing_key = signing_key
        #: Toujours present : le defaut est construit depuis la configuration
        #: du moteur. Un appelant ne peut donc pas desactiver un hard gate
        #: horaire en oubliant un parametre.
        self._calendar = calendar or TradingCalendarService(config.calendar)
        #: Faits persistes qui conditionnent une entree. Le defaut ne desactive
        #: rien : `NullSessionContextSource` rend `None` partout, donc aucune
        #: journee ouverte et aucune watchlist, donc un refus. Ne pas pouvoir
        #: verifier n'est pas une raison d'autoriser. Voir
        #: `infrastructure/risk/session.py`.
        self._session_source = session_source or NullSessionContextSource()

    @property
    def config(self) -> RiskEngineConfig:
        return self._config

    async def current_state(self, *, now: datetime | None = None) -> RiskState:
        """Etat de la journee courante ; reset journalier paresseux (§48).

        Le kill switch et les positions ouvertes traversent le reset ; les
        compteurs et le budget repartent a zero.
        """
        at = now or utc_now()
        business_date = business_date_for(at, config=self._config)
        state = await self._states.load(business_date)
        if state is not None:
            return state

        previous = await self._states.load_latest_before(business_date)
        state = start_business_day(
            previous,
            business_date=business_date,
            equity=self._reference_equity,
            config=self._config,
        )
        await self._states.save(state)
        _logger.info(
            "reset journalier",
            business_date=business_date.isoformat(),
            open_positions=state.open_positions,
            kill_switch=state.kill_switch_engaged,
        )
        return state

    async def evaluate(
        self,
        proposal: TradeProposal,
        *,
        portfolio: PortfolioContext | None = None,
        instrument: InstrumentMetadata | None = None,
        analysis: AnalysisFacts | None = None,
        now: datetime | None = None,
    ) -> RiskEvaluation:
        """Evalue une proposition, persiste le verdict, escalade si besoin.

        **C'est ici, et nulle part ailleurs, que les onze controles de
        session du plan §11.7 sont opposables** — parce que c'est ici que le
        jeton signe est emis. Les memes controles existent dans l'outil MCP
        `evaluate_session_gate`, mais celui-la *informe* Hermes : il passe par
        un canal LLM, donc il n'offre aucune garantie. Un hard gate ne peut pas
        dependre d'un jugement (invariant 2).

        La methode n'accepte volontairement **pas** de `SessionGateContext` :
        un appelant capable de fournir un `gate`, un `watchlist_entry_id` ou
        un `is_a_plus_setup` pourrait s'auto-autoriser. Il ne transmet que des
        `AnalysisFacts`, dont chaque champ ne peut qu'ajouter un refus ; tout
        le reste est relu en base ou recalcule ici.
        """
        at = now or utc_now()
        state = await self.current_state(now=at)
        evaluation = evaluate_trade(
            state,
            proposal,
            config=self._config,
            as_of=at,
            portfolio=portfolio,
            instrument=instrument,
            session_context=await self._session_context(proposal, analysis, at=at),
        )
        evaluation = self._attach_approval(evaluation, at=at)
        await self._evaluations.insert(evaluation)

        if "STATE_MISMATCH" in evaluation.rejected_codes:
            # Incoherence d'etat : arret des nouvelles prises de position
            # jusqu'a validation (sheet section 57).
            await self.set_kill_switch(
                engaged=True,
                reason=f"STATE_MISMATCH sur proposition {proposal.proposal_id}",
                now=at,
            )

        _logger.info(
            "evaluation risk",
            pair=str(proposal.pair),
            approved=evaluation.approved,
            reason=evaluation.reason,
            risk_pct=str(evaluation.risk_pct) if evaluation.risk_pct is not None else None,
            failed_rules=evaluation.failed_rules,
        )
        return evaluation

    async def _session_context(
        self, proposal: TradeProposal, analysis: AnalysisFacts | None, *, at: datetime
    ) -> SessionGateContext:
        """Assemble le contexte de session reellement evalue.

        Trois moities, de trois natures differentes, et l'ordre dans lequel
        elles se superposent est ce qui rend les hard gates opposables :

        1. **l'horaire** — phase, fenetre de la paire, blackout, temps restant
           avant l'entry lock et le flat. Ne depend que de l'horloge et de la
           paire ; le Risk Engine le **recalcule lui-meme** plutot que de
           croire ce qu'on lui transmet, exactement comme il recalcule le R/R
           au lieu de lire le `rr` declare par Hermes (RISK-010) ;
        2. **le persiste** — watchlist, plan conditionnel, statut de la
           journee, biais de fond, regulateur, tier de liquidite. **Relu en
           base** et applique **par-dessus** ce que l'appelant a fourni : un
           contexte transmis ne peut donc jamais desserrer un controle. C'est
           l'exigence explicite du plan §11.7 ;
        3. **l'analyse** — triangulation, qualite A+, session et type du setup,
           devise porteuse. Ces faits n'ont aucune trace en base : ils
           viennent du rapport qui vient d'etre produit. Ils ne peuvent
           qu'ajouter un refus.

        **Sur ce chemin, « non evaluable » n'existe pas.** La lecture est
        toujours faite : sans source branchee, `NullSessionContextSource` rend
        `None` partout, donc aucune journee ouverte, aucune watchlist, aucun
        plan — et les controles refusent. C'est voulu. Un Risk Engine qui ne
        peut pas lire ce qu'il doit verifier n'est pas un Risk Engine
        permissif, c'est un Risk Engine en panne, et un composant en panne ne
        signe pas. `business_context_known=False` reste utile ailleurs — dans
        l'outil MCP qui *informe* Hermes, ou distinguer « pas verifie » de
        « en faute » a un sens — mais pas ici, ou la seule question est de
        savoir si l'on autorise.
        """
        events = tuple(await self._session_source.scheduled_events(at))
        gate = self._calendar.evaluate_entry_time(
            proposal.pair,
            at,
            events=events,
            min_seconds_before_flat=self._config.min_seconds_before_flat,
        )
        base = SessionGateContext(gate=gate).model_copy(
            update=(analysis or AnalysisFacts()).as_overrides()
        )
        overrides: dict[str, object] = {
            "gate": gate,
            "min_seconds_before_entry_lock": self._config.min_seconds_before_entry_lock,
            "min_seconds_before_flat": self._config.min_seconds_before_flat,
        }
        overrides.update(
            await persisted_overrides(
                self._session_source,
                pair=proposal.pair,
                direction=proposal.direction,
                trading_date=gate.trading_date,
                at=at,
                analysis=base,
            )
        )
        driver_in_session = self._driver_in_session(base, at=at)
        overrides["driver_currency_in_session"] = driver_in_session
        # La qualite A+ est le seul champ qui *desserre* une porte : elle ouvre
        # le creux de midi, l'apres-midi new-yorkaise et la session asiatique.
        # Elle se calcule donc ici, sur des faits persistes, et jamais sur une
        # declaration.
        overrides["is_a_plus_setup"] = is_a_plus_setup_from(
            quality_score=proposal.quality_score,
            reward_risk_ratio=self._declared_geometry_rr(proposal),
            liquidity_tier=cast("LiquidityTier | None", overrides["liquidity_tier"]),
            background_veto=cast("VetoStrength", overrides["background_veto"]),
            triangulation=base.triangulation,
            driver_currency_in_session=driver_in_session,
            config=self._config,
        )

        return base.model_copy(update=overrides)

    @staticmethod
    def _declared_geometry_rr(proposal: TradeProposal) -> Decimal | None:
        """R/R recalcule sur la geometrie, jamais lu dans la proposition.

        Meme formule que `evaluate_trade` (RISK-010) : la qualite A+ ne
        peut pas s'appuyer sur un ratio que l'appelant aurait choisi.
        """
        return reward_risk_ratio(
            entry=proposal.entry.value,
            stop=proposal.stop.value,
            target=proposal.target.value,
        )

    def _driver_in_session(self, context: SessionGateContext, *, at: datetime) -> bool | None:
        """La devise porteuse est-elle dans sa propre fenetre ?

        Calcule par le calendrier, jamais accepte de l'appelant : c'est le
        controle qui empeche un setup dollar d'emprunter, a 09h30, la fenetre
        ouverte par l'euro.
        """
        if context.driver_currency is None:
            return None
        return is_currency_in_session(context.driver_currency, at, config=self._calendar.config)

    def _attach_approval(self, evaluation: RiskEvaluation, *, at: datetime) -> RiskEvaluation:
        """Emet le jeton d'approbation signe (MASTER section 9, PLAN §62).

        Sans cle de signature, aucun jeton n'est emis : l'evaluation reste
        approuvee mais rien ne pourra l'executer (EXEC-018). Le refus est
        alors explicite du cote du Gateway, jamais silencieux.
        """
        if not evaluation.approved or self._signing_key is None:
            if evaluation.approved and self._signing_key is None:
                _logger.critical(
                    "aucune cle de signature : approbation non executable",
                    proposal_id=str(evaluation.proposal.proposal_id),
                )
            return evaluation

        proposal = evaluation.proposal
        if (
            evaluation.risk_pct is None or evaluation.position_size is None
        ):  # pragma: no cover - garanti par `approved`
            return evaluation

        tolerance = (
            abs(proposal.entry.value - proposal.stop.value) * self._config.entry_tolerance_ratio
        )
        approval = issue_approval(
            decision_id=proposal.decision_id or proposal.proposal_id,
            evaluation_id=evaluation.id,
            pair=proposal.pair,
            direction=proposal.direction,
            max_quantity=evaluation.position_size,
            entry=proposal.entry,
            stop=proposal.stop,
            target=proposal.target,
            risk_pct=evaluation.risk_pct,
            issued_at=at,
            ttl_seconds=self._config.approval_ttl_seconds,
            entry_tolerance=tolerance,
            secret=self._signing_key,
        )
        return evaluation.model_copy(update={"approval": approval})

    def evaluate_modification(
        self, proposal: ModificationProposal, position: Position | None
    ) -> PositionVerdict:
        """Re-evaluation Risk d'une modification (PLAN section 97).

        Le Gateway refera le meme controle de son cote (EXEC-014) : la regle
        « un stop ne s'eloigne jamais » est verifiee a deux endroits
        independants, comme les deux couches de permissions MCP.
        """
        verdict = evaluate_modification(proposal, position)
        if not verdict.approved:
            _logger.warning(
                "modification refusee par le Risk Engine",
                position_id=str(proposal.position_id),
                reason=verdict.reason,
                failed_rules=verdict.failed_rules,
            )
        return verdict

    def evaluate_closure(
        self, proposal: CloseProposal, position: Position | None
    ) -> PositionVerdict:
        """Re-evaluation Risk d'une cloture (PLAN section 98).

        Aucune contrainte de budget : fermer reduit toujours le risque. Seules
        l'existence, la coherence de quantite et l'absence de duplication sont
        verifiees.
        """
        verdict = evaluate_closure(proposal, position)
        if not verdict.approved:
            _logger.warning(
                "cloture refusee par le Risk Engine",
                position_id=str(proposal.position_id),
                reason=verdict.reason,
                failed_rules=verdict.failed_rules,
            )
        return verdict

    async def set_kill_switch(
        self, *, engaged: bool, reason: str, now: datetime | None = None
    ) -> RiskState:
        """Engage ou leve le kill switch (RISK-021). Toujours journalise."""
        at = now or utc_now()
        state = await self.current_state(now=at)
        if engaged:
            state = engage_kill_switch(state, reason=reason, config=self._config, at=at)
            _logger.critical("kill switch engage", reason=reason)
        else:
            state = release_kill_switch(state, config=self._config, at=at)
            _logger.warning("kill switch leve", reason=reason)
        await self._states.save(state)
        return state

    # -- Transitions appelees par le Gateway / Watcher (pas d'endpoint) ----

    async def order_placed(
        self, *, order_id: str, risk_pct: Decimal, now: datetime | None = None
    ) -> RiskState:
        at = now or utc_now()
        state = await self.current_state(now=at)
        state = register_order_placed(
            state, order_id=order_id, risk_pct=risk_pct, config=self._config, at=at
        )
        await self._states.save(state)
        return state

    async def order_cancelled(self, *, order_id: str, now: datetime | None = None) -> RiskState:
        at = now or utc_now()
        state = await self.current_state(now=at)
        state = register_order_cancelled(state, order_id=order_id, config=self._config, at=at)
        await self._states.save(state)
        return state

    async def order_filled(self, *, order_id: str, now: datetime | None = None) -> RiskState:
        at = now or utc_now()
        state = await self.current_state(now=at)
        state = register_order_filled(state, order_id=order_id, config=self._config, at=at)
        await self._states.save(state)
        return state

    async def position_closed(
        self, *, position_id: str, realized_pnl: Money, now: datetime | None = None
    ) -> RiskState:
        at = now or utc_now()
        state = await self.current_state(now=at)
        state = register_position_closed(
            state,
            position_id=position_id,
            realized_pnl=realized_pnl,
            config=self._config,
            at=at,
        )
        await self._states.save(state)
        return state
