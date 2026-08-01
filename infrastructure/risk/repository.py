"""Persistance du Risk Engine (etats journaliers et evaluations).

L'etat journalier est reconstructible apres redemarrage (PLAN section 155) :
une ligne par `business_date`, mise a jour a chaque transition. Chaque
evaluation est inseree telle quelle, approbation ou refus (sheet section 52).
"""

from datetime import date
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import RiskLockState
from domain.models import Money, RiskEvaluation, RiskState
from infrastructure.db.models import RiskEvaluationRow, RiskStateRow


class RiskStateRepository(Protocol):
    """Contrat de persistance de l'etat journalier."""

    async def load(self, business_date: date) -> RiskState | None: ...

    async def load_latest_before(self, business_date: date) -> RiskState | None:
        """Etat de la journee precedente la plus recente (reprise des
        positions heritees au reset)."""
        ...

    async def save(self, state: RiskState) -> None:
        """Upsert sur `business_date`."""
        ...


class RiskEvaluationRepository(Protocol):
    async def insert(self, evaluation: RiskEvaluation) -> None: ...


def _state_to_values(state: RiskState) -> dict[str, Any]:
    return {
        "id": state.id,
        "business_date": state.business_date,
        "currency": state.reference_equity.currency,
        "reference_equity": state.reference_equity.amount,
        "daily_risk_limit": state.daily_risk_limit.amount,
        "daily_risk_reserved": state.daily_risk_reserved.amount,
        "daily_realized_loss": state.daily_realized_loss.amount,
        "new_trades_today": state.new_trades_today,
        "closed_wins_today": state.closed_wins_today,
        "closed_losses_today": state.closed_losses_today,
        "open_positions": state.open_positions,
        "lock_state": state.lock_state.value,
        "lock_reason": state.lock_reason,
        "reset_at": state.reset_at,
        "reservations": {key: str(value) for key, value in state.reservations.items()},
        "registered_trade_ids": {"values": state.registered_trade_ids},
        "open_position_ids": {"values": state.open_position_ids},
        "processed_closure_ids": {"values": state.processed_closure_ids},
        "kill_switch_engaged": state.kill_switch_engaged,
        "state_version": state.version,
    }


def _state_to_domain(row: RiskStateRow) -> RiskState:
    currency = row.currency
    return RiskState(
        id=row.id,
        source="risk-engine",
        version=row.state_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
        business_date=row.business_date,
        reference_equity=Money(amount=row.reference_equity, currency=currency),
        daily_risk_limit=Money(amount=row.daily_risk_limit, currency=currency),
        daily_risk_reserved=Money(amount=row.daily_risk_reserved, currency=currency),
        daily_realized_loss=Money(amount=row.daily_realized_loss, currency=currency),
        new_trades_today=row.new_trades_today,
        closed_wins_today=row.closed_wins_today,
        closed_losses_today=row.closed_losses_today,
        open_positions=row.open_positions,
        lock_state=RiskLockState(row.lock_state),
        lock_reason=row.lock_reason,
        reset_at=row.reset_at,
        reservations={key: Decimal(value) for key, value in row.reservations.items()},
        registered_trade_ids=list(row.registered_trade_ids.get("values", [])),
        open_position_ids=list(row.open_position_ids.get("values", [])),
        processed_closure_ids=list(row.processed_closure_ids.get("values", [])),
        kill_switch_engaged=row.kill_switch_engaged,
    )


class PostgresRiskStateRepository:
    """Implementation PostgreSQL de `RiskStateRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load(self, business_date: date) -> RiskState | None:
        statement = (
            select(RiskStateRow)
            .where(RiskStateRow.business_date == business_date)
            .with_for_update()
        )
        row = (await self._session.scalars(statement)).first()
        return _state_to_domain(row) if row is not None else None

    async def load_latest_before(self, business_date: date) -> RiskState | None:
        statement = (
            select(RiskStateRow)
            .where(RiskStateRow.business_date < business_date)
            .order_by(RiskStateRow.business_date.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return _state_to_domain(row) if row is not None else None

    async def save(self, state: RiskState) -> None:
        values = _state_to_values(state)
        statement = pg_insert(RiskStateRow).values(values)
        updatable: dict[str, Any] = {
            column: statement.excluded[column]
            for column in values
            if column not in {"id", "business_date"}
        }
        updatable["updated_at"] = func.now()
        statement = statement.on_conflict_do_update(
            constraint="uq_risk_states_business_date", set_=updatable
        )
        await self._session.execute(statement)
        await self._session.commit()


class PostgresRiskEvaluationRepository:
    """Implementation PostgreSQL de `RiskEvaluationRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, evaluation: RiskEvaluation) -> None:
        row = RiskEvaluationRow(
            id=evaluation.id,
            business_date=evaluation.business_date,
            proposal_id=evaluation.proposal.proposal_id,
            decision_id=evaluation.proposal.decision_id,
            correlation_id=evaluation.correlation_id,
            pair=str(evaluation.proposal.pair),
            direction=evaluation.proposal.direction.value,
            approved=evaluation.approved,
            risk_pct=evaluation.risk_pct,
            risk_amount=evaluation.risk_amount.amount if evaluation.risk_amount else None,
            currency=evaluation.risk_amount.currency if evaluation.risk_amount else None,
            position_size=evaluation.position_size,
            computed_rr=evaluation.computed_rr,
            reason=evaluation.reason,
            rejected_codes={"values": evaluation.rejected_codes},
            failed_rules={"values": evaluation.failed_rules},
            checks=dict(evaluation.checks),
            lock_state_before=evaluation.lock_state_before.value,
            proposal=evaluation.proposal.model_dump(mode="json"),
            sizing=evaluation.sizing.model_dump(mode="json") if evaluation.sizing else None,
            config_fingerprint=evaluation.config_fingerprint,
            engine_version=evaluation.engine_version,
        )
        self._session.add(row)
        await self._session.commit()


class InMemoryRiskStateRepository:
    """Implementation en memoire, meme contrat (tests, demonstration)."""

    def __init__(self) -> None:
        self._states: dict[date, RiskState] = {}

    async def load(self, business_date: date) -> RiskState | None:
        return self._states.get(business_date)

    async def load_latest_before(self, business_date: date) -> RiskState | None:
        earlier = [d for d in self._states if d < business_date]
        if not earlier:
            return None
        return self._states[max(earlier)]

    async def save(self, state: RiskState) -> None:
        self._states[state.business_date] = state

    def __len__(self) -> int:
        return len(self._states)


class InMemoryRiskEvaluationRepository:
    """Implementation en memoire de `RiskEvaluationRepository`."""

    def __init__(self) -> None:
        self.evaluations: list[RiskEvaluation] = []

    async def insert(self, evaluation: RiskEvaluation) -> None:
        self.evaluations.append(evaluation)
