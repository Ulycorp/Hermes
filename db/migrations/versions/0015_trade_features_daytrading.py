"""Contexte day trading des trades clos (plan enrichissement section 16.2).

Treize champs existaient dans `TradeFeatures` sans exister dans la table :
ils etaient donc **perdus a l'ecriture**, en silence, et chaque trade relu
revenait avec `day_of_week = None`. La consequence n'etait pas cosmetique —
`by_weekday` segmente sur ce champ, si bien que la segmentation par jour de
semaine retombait entierement sur `UNKNOWN` alors que les statistiques
paraissaient se calculer normalement.

Des colonnes reelles, pas un JSON, conformement au parti pris de la table
(PLAN section 106) : ces champs sont des cles de filtrage SQL exact, pas des
metadonnees d'accompagnement.

Toutes nullables : les trades deja indexes n'ont pas ce contexte, et le
fabriquer apres coup inventerait une phase de journee et un rang de watchlist
qui n'ont jamais ete observes. Ils resteront segmentes `UNKNOWN`, ce qui est
la description exacte de leur situation.

Revision ID: 0015_trade_features_daytrading
Revises: 0014_statistics
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_trade_features_daytrading"
down_revision: str | None = "0014_statistics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "trade_features"

#: `(nom, type)` dans l'ordre du modele de domaine, pour que la table se lise
#: comme `TradeFeatures`.
_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[object]], ...] = (
    ("trading_day_id", sa.Uuid()),
    ("trading_phase", sa.String(24)),
    ("day_of_week", sa.Integer()),
    ("driver_of_day", sa.String(32)),
    ("watchlist_rank", sa.Integer()),
    ("entry_window", sa.String(16)),
    ("time_to_flat", sa.Integer()),
    ("blackout_distance", sa.Integer()),
    ("vwap_context", sa.String(24)),
    ("pdh_pdl_context", sa.String(24)),
    ("asia_range_context", sa.String(24)),
    ("post_news_context", sa.String(32)),
    ("time_stop_result", sa.String(24)),
)

_INDEX = "ix_trade_features_daytrading"


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.add_column(_TABLE, sa.Column(name, kind, nullable=True))
    op.create_index(_INDEX, _TABLE, ["day_of_week", "trading_phase", "entry_window"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    for name, _kind in reversed(_COLUMNS):
        op.drop_column(_TABLE, name)
