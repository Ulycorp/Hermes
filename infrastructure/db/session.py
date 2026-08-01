"""Moteur et sessions asynchrones."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from infrastructure.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Cree le moteur asynchrone.

    `pool_pre_ping` evite de servir une connexion morte apres une coupure
    reseau ou un redemarrage de PostgreSQL (PLAN section 27 : resilience VPS).
    """
    return create_async_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        pool_pre_ping=True,
        future=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
    )


@asynccontextmanager
async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Session transactionnelle : commit si succes, rollback si exception.

    C'est l'unite de travail des services en boucle (`apps/runtime.py`) : un
    tour de watcher, de scheduler ou de worker s'execute dans une transaction
    et une seule, donc un tour rate ne laisse jamais un demi-etat en base.
    """
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        else:
            await session.commit()
