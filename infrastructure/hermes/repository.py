"""Persistance de l'orchestrateur : decisions, setups, conditions de veille.

La regle de PLAN section 79 (« decision -> validation -> persistance -> risk »)
n'est defendable que si la persistance est idempotente : `decisions.id` est
la cle primaire, et rejouer une decision leve `DuplicateDecision` — c'est la
base qui tranche, jamais du code applicatif (MASTER section 30).

`outcome` est renseigne **apres** traitement : une decision persistee sans
issue est la trace normale d'un pipeline interrompu, que la recuperation
apres panne saura reprendre (PLAN section 155).
"""

from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import DecisionType, Direction, SetupState, WatchConditionType
from domain.models import (
    HermesDecision,
    Pair,
    Price,
    Setup,
    StrategyVersionSet,
    WatchCondition,
)
from infrastructure.db.models import DecisionRow, SetupRow, WatchConditionRow


class DuplicateDecision(Exception):
    """`decision_id` deja persiste : rejeu (MASTER section 30)."""


class DecisionRepository(Protocol):
    """Contrat de persistance des decisions."""

    async def insert(self, decision: HermesDecision) -> None:
        """Persiste la decision.

        Raises:
            DuplicateDecision: la decision existe deja (rejeu).
        """
        ...

    async def get(self, decision_id: UUID) -> HermesDecision | None: ...

    async def outcome_of(self, decision_id: UUID) -> tuple[str, str | None] | None:
        """Issue enregistree du pipeline, ou None si pas encore traitee."""
        ...

    async def set_outcome(self, decision_id: UUID, outcome: str, detail: str | None) -> None: ...

    async def list_recent(self, *, limit: int = 50) -> list[HermesDecision]:
        """Decisions les plus recentes, pour la supervision (PLAN section 116)."""
        ...


class WatchConditionRepository(Protocol):
    async def insert(
        self, condition: WatchCondition, *, decision_id: UUID | None = None
    ) -> None: ...

    async def list_active(self, *, pair: Pair | None = None) -> list[WatchCondition]: ...

    async def deactivate_for_setup(self, setup_id: UUID) -> int:
        """Desactive les conditions d'un setup (CANCEL) ; retourne le nombre."""
        ...


class SetupRepository(Protocol):
    async def save(self, setup: Setup) -> None:
        """Insere ou met a jour (les transitions d'etat sont journalisees ailleurs)."""
        ...

    async def get(self, setup_id: UUID) -> Setup | None: ...

    async def list_by_state(self, state: SetupState) -> list[Setup]: ...


# ---------------------------------------------------------------------------
# Conversions
# ---------------------------------------------------------------------------


def _decision_values(decision: HermesDecision) -> dict[str, Any]:
    return {
        "id": decision.id,
        "decision": decision.decision.value,
        "pair": str(decision.pair) if decision.pair else None,
        "direction": decision.direction.value if decision.direction else None,
        "setup_id": decision.setup_id,
        "position_id": decision.position_id,
        "correlation_id": decision.correlation_id,
        "entry": decision.entry.value if decision.entry else None,
        "stop": decision.stop.value if decision.stop else None,
        "target": decision.target.value if decision.target else None,
        "quality_score": decision.quality_score,
        "summary": decision.summary,
        "payload": decision.model_dump(mode="json"),
        "decided_at": decision.created_at,
    }


def _watch_values(condition: WatchCondition, decision_id: UUID | None) -> dict[str, Any]:
    return {
        "id": condition.id,
        "setup_id": condition.setup_id,
        "decision_id": decision_id,
        "type": condition.type.value,
        "pair": str(condition.pair) if condition.pair else None,
        "condition_payload": dict(condition.condition_payload),
        "expires_at": condition.expires_at,
        "last_evaluated_at": condition.last_evaluated_at,
        "active": condition.active,
    }


def _watch_to_domain(row: WatchConditionRow) -> WatchCondition:
    return WatchCondition(
        id=row.id,
        source="hermes-orchestrator",
        created_at=row.created_at,
        updated_at=row.updated_at,
        setup_id=row.setup_id,
        type=WatchConditionType(row.type),
        pair=Pair(row.pair) if row.pair else None,
        condition_payload=dict(row.condition_payload),
        expires_at=row.expires_at,
        last_evaluated_at=row.last_evaluated_at,
        active=row.active,
    )


def _setup_values(setup: Setup) -> dict[str, Any]:
    return {
        "id": setup.id,
        "pair": str(setup.pair),
        "direction": setup.direction.value,
        "state": setup.state.value,
        "correlation_id": setup.correlation_id,
        "fundamental_thesis_id": setup.fundamental_thesis_id,
        "technical_setup_type": setup.technical_setup_type,
        "entry": setup.entry.value if setup.entry else None,
        "stop": setup.stop.value if setup.stop else None,
        "target": setup.target.value if setup.target else None,
        "rr": setup.rr,
        "strategy_fundamental": setup.strategy_versions.fundamental,
        "strategy_technical": setup.strategy_versions.technical,
        "strategy_risk": setup.strategy_versions.risk,
        "invalidation_conditions": {"items": list(setup.invalidation_conditions)},
        "expires_at": setup.expires_at,
    }


def _setup_to_domain(row: SetupRow) -> Setup:
    return Setup(
        id=row.id,
        source="hermes-orchestrator",
        created_at=row.created_at,
        updated_at=row.updated_at,
        correlation_id=row.correlation_id,
        pair=Pair(row.pair),
        direction=Direction(row.direction),
        state=SetupState(row.state),
        strategy_versions=StrategyVersionSet(
            fundamental=row.strategy_fundamental,
            technical=row.strategy_technical,
            risk=row.strategy_risk,
        ),
        fundamental_thesis_id=row.fundamental_thesis_id,
        technical_setup_type=row.technical_setup_type,
        entry=Price(row.entry) if row.entry else None,
        stop=Price(row.stop) if row.stop else None,
        target=Price(row.target) if row.target else None,
        rr=row.rr,
        invalidation_conditions=list(row.invalidation_conditions.get("items", [])),
        expires_at=row.expires_at,
    )


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------


class PostgresDecisionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, decision: HermesDecision) -> None:
        self._session.add(DecisionRow(**_decision_values(decision)))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise DuplicateDecision(str(decision.id)) from exc

    async def get(self, decision_id: UUID) -> HermesDecision | None:
        row = await self._session.get(DecisionRow, decision_id)
        return HermesDecision.model_validate(row.payload) if row is not None else None

    async def outcome_of(self, decision_id: UUID) -> tuple[str, str | None] | None:
        row = await self._session.get(DecisionRow, decision_id)
        if row is None or row.outcome is None:
            return None
        return (row.outcome, row.outcome_detail)

    async def set_outcome(self, decision_id: UUID, outcome: str, detail: str | None) -> None:
        row = await self._session.get(DecisionRow, decision_id)
        if row is None:  # pragma: no cover - garde-fou
            msg = f"decision introuvable : {decision_id}"
            raise LookupError(msg)
        row.outcome = outcome
        row.outcome_detail = detail
        row.updated_at = datetime.now(tz=UTC)
        await self._session.commit()

    async def list_recent(self, *, limit: int = 50) -> list[HermesDecision]:
        statement = select(DecisionRow).order_by(DecisionRow.decided_at.desc()).limit(limit)
        rows = (await self._session.scalars(statement)).all()
        return [HermesDecision.model_validate(row.payload) for row in rows]


class PostgresWatchConditionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, condition: WatchCondition, *, decision_id: UUID | None = None) -> None:
        self._session.add(WatchConditionRow(**_watch_values(condition, decision_id)))
        await self._session.commit()

    async def list_active(self, *, pair: Pair | None = None) -> list[WatchCondition]:
        statement = select(WatchConditionRow).where(WatchConditionRow.active.is_(True))
        if pair is not None:
            statement = statement.where(WatchConditionRow.pair == str(pair))
        rows = (await self._session.scalars(statement.order_by(WatchConditionRow.created_at))).all()
        return [_watch_to_domain(row) for row in rows]

    async def deactivate_for_setup(self, setup_id: UUID) -> int:
        statement = select(WatchConditionRow).where(
            WatchConditionRow.setup_id == setup_id, WatchConditionRow.active.is_(True)
        )
        rows = (await self._session.scalars(statement)).all()
        for row in rows:
            row.active = False
        await self._session.commit()
        return len(rows)


class PostgresSetupRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, setup: Setup) -> None:
        row = await self._session.get(SetupRow, setup.id)
        values = _setup_values(setup)
        if row is None:
            self._session.add(SetupRow(**values))
        else:
            for key, value in values.items():
                setattr(row, key, value)
        await self._session.commit()

    async def get(self, setup_id: UUID) -> Setup | None:
        row = await self._session.get(SetupRow, setup_id)
        return _setup_to_domain(row) if row is not None else None

    async def list_by_state(self, state: SetupState) -> list[Setup]:
        statement = (
            select(SetupRow).where(SetupRow.state == state.value).order_by(SetupRow.created_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_setup_to_domain(row) for row in rows]


# ---------------------------------------------------------------------------
# Memoire
# ---------------------------------------------------------------------------


class InMemoryDecisionRepository:
    """Memes garanties d'unicite que la version PostgreSQL."""

    def __init__(self) -> None:
        self._decisions: dict[UUID, HermesDecision] = {}
        self._outcomes: dict[UUID, tuple[str, str | None]] = {}

    async def insert(self, decision: HermesDecision) -> None:
        if decision.id in self._decisions:
            raise DuplicateDecision(str(decision.id))
        self._decisions[decision.id] = decision

    async def get(self, decision_id: UUID) -> HermesDecision | None:
        return self._decisions.get(decision_id)

    async def outcome_of(self, decision_id: UUID) -> tuple[str, str | None] | None:
        return self._outcomes.get(decision_id)

    async def set_outcome(self, decision_id: UUID, outcome: str, detail: str | None) -> None:
        self._outcomes[decision_id] = (outcome, detail)

    async def list_recent(self, *, limit: int = 50) -> list[HermesDecision]:
        return sorted(self._decisions.values(), key=lambda item: item.created_at, reverse=True)[
            :limit
        ]

    def __len__(self) -> int:
        return len(self._decisions)

    def by_type(self, decision: DecisionType) -> list[HermesDecision]:
        return [d for d in self._decisions.values() if d.decision is decision]


class InMemoryWatchConditionRepository:
    def __init__(self) -> None:
        self._conditions: dict[UUID, WatchCondition] = {}
        self._decision_ids: dict[UUID, UUID | None] = {}

    async def insert(self, condition: WatchCondition, *, decision_id: UUID | None = None) -> None:
        self._conditions[condition.id] = condition
        self._decision_ids[condition.id] = decision_id

    async def list_active(self, *, pair: Pair | None = None) -> list[WatchCondition]:
        return [
            condition
            for condition in self._conditions.values()
            if condition.active and (pair is None or condition.pair == pair)
        ]

    async def deactivate_for_setup(self, setup_id: UUID) -> int:
        count = 0
        for condition_id, condition in list(self._conditions.items()):
            if condition.setup_id == setup_id and condition.active:
                self._conditions[condition_id] = condition.model_copy(update={"active": False})
                count += 1
        return count


class InMemorySetupRepository:
    def __init__(self) -> None:
        self._setups: dict[UUID, Setup] = {}

    async def save(self, setup: Setup) -> None:
        self._setups[setup.id] = setup

    async def get(self, setup_id: UUID) -> Setup | None:
        return self._setups.get(setup_id)

    async def list_by_state(self, state: SetupState) -> list[Setup]:
        return [setup for setup in self._setups.values() if setup.state is state]


__all__ = [
    "DecisionRepository",
    "DuplicateDecision",
    "InMemoryDecisionRepository",
    "InMemorySetupRepository",
    "InMemoryWatchConditionRepository",
    "PostgresDecisionRepository",
    "PostgresSetupRepository",
    "PostgresWatchConditionRepository",
    "SetupRepository",
    "WatchConditionRepository",
]
