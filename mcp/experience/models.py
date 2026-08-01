"""Contrats d'entree/sortie de l'Experience MCP (MASTER section 19)."""

from pydantic import BaseModel, ConfigDict, Field

from domain.models import SimilarTradesQuery, TradeFeatures


class TradeFeaturesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    criteria: SimilarTradesQuery


class TradeFeaturesList(BaseModel):
    """Vecteurs bruts, sans agregation.

    Utile a la relecture et au post-trade, qui veulent parfois voir les cas
    individuels plutot qu'une moyenne — une esperance peut cacher deux
    populations tres differentes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    criteria: SimilarTradesQuery
    trades: list[TradeFeatures] = Field(default_factory=list)

    @property
    def sample_size(self) -> int:
        return len(self.trades)


__all__ = ["TradeFeaturesList", "TradeFeaturesQuery"]
