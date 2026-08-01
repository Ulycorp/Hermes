"""Coherence des migrations (PLAN section 19 : migration check).

La verification complete (`alembic upgrade head` puis `alembic check` sur une
vraie base) tourne en CI avec un service PostgreSQL. Ces tests couvrent ce qui
peut l'etre hors ligne : les migrations s'executent, et elles couvrent
exactement les tables declarees dans les modeles.
"""

from pathlib import Path

import pytest
from alembic.command import upgrade
from alembic.config import Config

import infrastructure.db.models  # noqa: F401  - enregistre les tables
from infrastructure.db import Base

PROJECT_ROOT = Path(__file__).resolve().parents[2]
VERSIONS_DIR = PROJECT_ROOT / "db" / "migrations" / "versions"


def _all_migration_sources() -> str:
    sources = [path.read_text(encoding="utf-8") for path in sorted(VERSIONS_DIR.glob("*.py"))]
    assert sources, "aucune migration trouvee"
    return "\n".join(sources)


@pytest.fixture
def alembic_config() -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "db" / "migrations"))
    return config


def test_migrations_emit_valid_ddl_offline(
    alembic_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Genere le SQL sans base : detecte une migration cassee des le lint."""
    upgrade(alembic_config, "head", sql=True)

    sql = capsys.readouterr().out
    for table in (
        "strategy_versions",
        "events",
        "system_health",
        "audit_log",
        "market_candles",
        "zones",
        "orders",
        "positions",
    ):
        assert f"CREATE TABLE {table}" in sql


def test_every_declared_table_is_created_by_a_migration() -> None:
    source = _all_migration_sources()

    for table in Base.metadata.sorted_tables:
        assert f'"{table.name}"' in source, f"table sans migration : {table.name}"


def test_downgrades_drop_every_table() -> None:
    source = _all_migration_sources()
    downgrade_sections = "\n".join(
        part.split("def upgrade()")[0] for part in source.split("def downgrade()")[1:]
    )

    for table in Base.metadata.sorted_tables:
        assert f'op.drop_table("{table.name}")' in downgrade_sections


def _unique_column_sets(table_name: str) -> set[tuple[str, ...]]:
    table = Base.metadata.tables[table_name]
    return {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }


def test_event_deduplication_key_is_unique_in_database() -> None:
    """L'idempotence de l'Event Bus est garantie par la base, pas par le code."""
    assert ("deduplication_key",) in _unique_column_sets("events")


def test_candle_identity_is_unique_in_database() -> None:
    """Identite d'ingestion (PLAN section 22) : unique(pair, timeframe,
    open_time, source), garantie par la base."""
    assert ("pair", "timeframe", "open_time", "source") in _unique_column_sets("market_candles")
