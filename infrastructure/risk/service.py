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

from pydantic import SecretStr

from domain.clock import utc_now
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
from engines.risk import (
    RiskEngineConfig,
    business_date_for,
    engage_kill_switch,
    evaluate_closure,
    evaluate_modification,
    evaluate_trade,
    register_order_cancelled,
    register_order_filled,
    register_order_placed,
    register_position_closed,
    release_kill_switch,
    start_business_day,
)
from infrastructure.logging import get_logger
from infrastructure.risk.repository import RiskEvaluationRepository, RiskStateRepository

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
    ) -> None:
        self._states = states
        self._evaluations = evaluations
        self._config = config
        self._reference_equity = reference_equity
        self._signing_key = signing_key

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
        now: datetime | None = None,
    ) -> RiskEvaluation:
        """Evalue une proposition, persiste le verdict, escalade si besoin."""
        at = now or utc_now()
        state = await self.current_state(now=at)
        evaluation = evaluate_trade(
            state,
            proposal,
            config=self._config,
            as_of=at,
            portfolio=portfolio,
            instrument=instrument,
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
