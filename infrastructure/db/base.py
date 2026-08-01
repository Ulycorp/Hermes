"""Base declarative SQLAlchemy et conventions de tables.

Conventions (MASTER section 16, PLAN section 15) : toute table porte
`id` (UUID), `created_at` et `updated_at` en timestamptz.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, MetaData, Numeric, String, func
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

#: Convention de nommage explicite : indispensable pour qu'Alembic sache
#: nommer et retrouver les contraintes lors des migrations futures.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base commune a tous les modeles persistes."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map = {  # noqa: RUF012 - attendu par SQLAlchemy
        UUID: postgresql.UUID(as_uuid=True),
        datetime: DateTime(timezone=True),
        Decimal: Numeric(28, 10),
        dict[str, Any]: postgresql.JSONB,
        str: String(255),
    }


class TimestampedTable:
    """Colonnes obligatoires de toute table du systeme."""

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
