"""Persistance du post-trade (PLAN sections 99 et 103-104).

Deux tables :

- `trade_closure_snapshots` : le dossier **fige** a la cloture. Une position
  n'en a qu'un (`unique(position_id)`) — c'est ce qui rend l'analyse
  rejouable sans risquer de figer deux etats differents ;
- `post_trade_reports` : le jugement de processus, plus son rendu Markdown.
  Une position n'en a qu'un aussi : l'idempotence de MASTER section 30
  s'applique au post-trade comme au reste.
"""

from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models import PostTradeReport, TradeClosureSnapshot
from infrastructure.db.models import PostTradeReportRow, TradeClosureSnapshotRow


class DuplicatePostTradeReport(Exception):
    """Un rapport existe deja pour cette position (MASTER section 30)."""


class PostTradeRepository(Protocol):
    async def save_snapshot(self, snapshot: TradeClosureSnapshot) -> None: ...

    async def save_report(self, report: PostTradeReport, *, markdown: str) -> None: ...

    async def exists_for_position(self, position_id: str) -> bool: ...

    async def get_report(self, position_id: str) -> PostTradeReport | None: ...

    async def get_markdown(self, position_id: str) -> str | None: ...

    async def list_reports(self, *, limit: int = 100) -> list[PostTradeReport]: ...


def _report_values(report: PostTradeReport, markdown: str) -> dict[str, Any]:
    return {
        "id": report.id,
        "position_id": str(report.position_id),
        "setup_id": report.setup_id,
        "decision_id": report.decision_id,
        "correlation_id": report.correlation_id,
        "outcome": report.outcome.value,
        "decision_quality": report.decision_quality,
        "fundamental": report.fundamental.value,
        "technical": report.technical.value,
        "entry_timing": report.entry_timing.value,
        "stop_quality": report.stop_quality.value,
        "target_quality": report.target_quality.value,
        "sizing_quality": report.sizing_quality.value,
        "execution_quality": report.execution_quality.value,
        "mae": report.mae,
        "mfe": report.mfe,
        "time_in_trade_seconds": report.time_in_trade_seconds,
        "payload": report.model_dump(mode="json"),
        "markdown": markdown,
    }


class PostgresPostTradeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_snapshot(self, snapshot: TradeClosureSnapshot) -> None:
        self._session.add(
            TradeClosureSnapshotRow(
                id=snapshot.id,
                position_id=snapshot.position_id,
                correlation_id=snapshot.correlation_id,
                pair=str(snapshot.pair),
                direction=snapshot.direction.value,
                outcome=snapshot.outcome.value,
                opened_at=snapshot.opened_at,
                closed_at=snapshot.closed_at,
                payload=snapshot.model_dump(mode="json"),
            )
        )
        try:
            await self._session.commit()
        except IntegrityError:
            # Le figeage est deja fait : ne jamais l'ecraser, c'est une piece.
            await self._session.rollback()

    async def save_report(self, report: PostTradeReport, *, markdown: str) -> None:
        self._session.add(PostTradeReportRow(**_report_values(report, markdown)))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise DuplicatePostTradeReport(str(report.position_id)) from exc

    async def exists_for_position(self, position_id: str) -> bool:
        statement = select(PostTradeReportRow.id).where(
            PostTradeReportRow.position_id == position_id
        )
        return (await self._session.scalars(statement)).first() is not None

    async def get_report(self, position_id: str) -> PostTradeReport | None:
        statement = select(PostTradeReportRow).where(PostTradeReportRow.position_id == position_id)
        row = (await self._session.scalars(statement)).first()
        return PostTradeReport.model_validate(row.payload) if row is not None else None

    async def get_markdown(self, position_id: str) -> str | None:
        statement = select(PostTradeReportRow.markdown).where(
            PostTradeReportRow.position_id == position_id
        )
        return (await self._session.scalars(statement)).first()

    async def list_reports(self, *, limit: int = 100) -> list[PostTradeReport]:
        statement = (
            select(PostTradeReportRow).order_by(PostTradeReportRow.created_at.desc()).limit(limit)
        )
        rows = (await self._session.scalars(statement)).all()
        return [PostTradeReport.model_validate(row.payload) for row in rows]


class InMemoryPostTradeRepository:
    def __init__(self) -> None:
        self._snapshots: dict[str, TradeClosureSnapshot] = {}
        self._reports: dict[str, PostTradeReport] = {}
        self._markdown: dict[str, str] = {}

    async def save_snapshot(self, snapshot: TradeClosureSnapshot) -> None:
        self._snapshots.setdefault(snapshot.position_id, snapshot)

    async def save_report(self, report: PostTradeReport, *, markdown: str) -> None:
        key = str(report.position_id)
        if key in self._reports:
            raise DuplicatePostTradeReport(key)
        self._reports[key] = report
        self._markdown[key] = markdown

    async def exists_for_position(self, position_id: str) -> bool:
        return position_id in self._reports

    async def get_report(self, position_id: str) -> PostTradeReport | None:
        return self._reports.get(position_id)

    async def get_markdown(self, position_id: str) -> str | None:
        return self._markdown.get(position_id)

    async def list_reports(self, *, limit: int = 100) -> list[PostTradeReport]:
        return list(self._reports.values())[:limit]

    def snapshot_for(self, position_id: str) -> TradeClosureSnapshot | None:
        return self._snapshots.get(position_id)

    def __len__(self) -> int:
        return len(self._reports)


__all__ = [
    "DuplicatePostTradeReport",
    "InMemoryPostTradeRepository",
    "PostTradeRepository",
    "PostgresPostTradeRepository",
]
