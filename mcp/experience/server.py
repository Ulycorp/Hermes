"""Experience MCP (MASTER section 19, FONCTIONNEMENT section 17).

    « Hermes peut demander : find_similar_trades() » (FONCTIONNEMENT §17)
    « Hermes peut consulter les performances historiques de configurations
      comparables avant decision. » (MASTER section 47)

**Pourquoi un septieme domaine et non un ajout au Portfolio MCP.** MASTER
section 8 fige les listes d'outils de six MCP, et `find_similar_trades` n'y
figure dans aucune. Mais l'ouverture de cette meme section pose le principe :
« MCP separes par domaine et principe du moindre privilege ». L'historique
des trades est un domaine distinct du portefeuille courant — ajouter l'outil
a `portfolio` aurait viole la liste §8.4 *et* melange deux domaines. Creer
un serveur respecte le principe et laisse les listes intactes.

Deux garde-fous propres a ce domaine :

- **les statistiques ne remplacent jamais la strategie** : la reponse porte
  `sample_size` et un avertissement explicite en dessous du seuil de
  fiabilite. « 42 trades similaires, esperance +0,38R » n'autorise rien par
  soi-meme (FONCTIONNEMENT section 17) ;
- **seules les lecons `VALIDATED` sont rendues** : une observation n'est pas
  une preuve, et la faire circuler comme telle serait exactement la derive
  que l'invariant 9 interdit.
"""

from collections.abc import Sequence

from pydantic import BaseModel

from domain.enums import TradeOutcome
from domain.models import (
    SimilarTradesQuery,
    SimilarTradesResponse,
    TradeFeatures,
)
from engines.experience import summarize
from infrastructure.experience import FeatureRepository
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec
from mcp.experience.models import (
    TradeFeaturesList,
    TradeFeaturesQuery,
)

SERVER_NAME = "experience"

#: L'historique eclaire une decision et une relecture. Ni le Technical Agent
#: ni le Fundamental Agent n'en ont besoin : leur travail porte sur le
#: present, et leur donner l'historique risquerait de biaiser leur lecture.
_READERS: frozenset[Role] = frozenset({Role.HERMES, Role.REVIEW_AGENT, Role.POST_TRADE_AGENT})


def _tool(
    name: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
) -> ToolSpec:
    return ToolSpec(
        name=name,
        server=SERVER_NAME,
        description=description,
        access=AccessLevel.READ,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=_READERS,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _tool(
        "find_similar_trades",
        "Statistiques des trades comparables : taille d'echantillon, win rate, "
        "esperance en R, pire serie, modes d'echec, lecons validees.",
        SimilarTradesQuery,
        SimilarTradesResponse,
    ),
    _tool(
        "get_trade_features",
        "Vecteurs structures des trades comparables, sans agregation.",
        TradeFeaturesQuery,
        TradeFeaturesList,
    ),
)


def build_experience_server(
    features: FeatureRepository,
    *,
    validated_lessons: tuple[str, ...] = (),
) -> MCPServer:
    """Assemble le serveur au-dessus de l'index de trades."""

    async def find_similar_trades(args: SimilarTradesQuery) -> SimilarTradesResponse:
        trades = await features.search(args)
        modes = _failure_modes(trades)
        return summarize(trades, failure_modes=modes, validated_lessons=validated_lessons)

    async def get_trade_features(args: TradeFeaturesQuery) -> TradeFeaturesList:
        trades = await features.search(args.criteria)
        return TradeFeaturesList(criteria=args.criteria, trades=trades)

    handlers: dict[str, Handler] = {
        "find_similar_trades": find_similar_trades,
        "get_trade_features": get_trade_features,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _failure_modes(trades: Sequence[TradeFeatures]) -> list[tuple[str, int]]:
    """Modes d'echec recurrents : agregation simple sur le type de setup.

    Deliberement grossier : un regroupement plus fin demanderait une analyse
    semantique, que MASTER section 47 interdit comme base statistique.
    """
    counts: dict[str, int] = {}
    for trade in trades:
        if trade.outcome is not TradeOutcome.LOSS:
            continue
        label = trade.setup_type or "setup inconnu"
        counts[label] = counts.get(label, 0) + 1
    return list(counts.items())


__all__ = ["SERVER_NAME", "TOOLS", "build_experience_server"]
