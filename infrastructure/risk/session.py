"""Faits persistes qui conditionnent une entree (plan enrichissement §11.7).

    « Comme pour le R/R, le Risk Engine doit recalculer les hard gates depuis
      les donnees persistees et ne pas faire confiance uniquement au contexte
      transmis par Hermes ou a un outil MCP accessible par le LLM. »

C'est la raison d'etre de ce module. Les controles de session ne peuvent pas
dependre de ce qu'un appelant veut bien declarer : la watchlist, le plan
conditionnel, le statut de la journee, le biais de fond et l'etat du
regulateur sont **relus en base** au moment de l'evaluation, et ils ecrasent
tout ce qui a pu etre transmis.

Trois categories de faits, qu'il faut distinguer pour savoir qui fait autorite
sur quoi :

1. **l'horloge** — phase, fenetre, blackout, temps restant. Recalculee par le
   calendrier dans `RiskService`, ne depend d'aucune source ;
2. **le persiste** — ce module. Watchlist, plan, journee, biais, regulateur,
   tier de liquidite. Autoritaire : ecrase le contexte transmis ;
3. **l'analyse** — triangulation, qualite A+, session et type du setup, devise
   porteuse. Ces faits n'existent que dans le rapport qui vient d'etre produit
   et n'ont aucune trace en base ; ils arrivent par le contexte de l'appelant
   et ne peuvent qu'**ajouter** un refus, jamais en lever un.

`NullSessionContextSource` existe pour les montages incomplets : il ne rend
rien, ce qui laisse les controles metier non evaluables plutot que faussement
verts.
"""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from domain.enums import Direction, RegulatorState, TradingDayStatus, VetoStrength
from domain.models import BackgroundBias, ConditionalPlan, Pair, WatchlistEntry
from engines.calendar import ScheduledEvent
from engines.fundamental import evaluate_veto, tier_of
from engines.risk.gates import SessionGateContext
from infrastructure.logging import get_logger

_logger = get_logger("risk-engine.session")


class SessionContextSource(Protocol):
    """Lecture seule des faits de journee. Aucune methode d'ecriture.

    Le protocole est etroit a dessein : le Risk Engine consulte, il ne modifie
    ni la watchlist, ni le plan, ni la journee. Le moindre privilege est ici
    verifie par le typage, comme pour les ports MCP.
    """

    async def trading_day_status(self, trading_date: date) -> TradingDayStatus | None: ...

    async def morning_brief_id(self, trading_date: date) -> UUID | None: ...

    async def watchlist_entry(self, trading_date: date, pair: Pair) -> WatchlistEntry | None: ...

    async def conditional_plan(
        self, trading_date: date, pair: Pair, at: datetime
    ) -> ConditionalPlan | None: ...

    async def background_bias(self, currency: str, at: datetime) -> BackgroundBias | None: ...

    async def regulator_state(self, trading_date: date) -> RegulatorState | None: ...

    async def scheduled_events(self, at: datetime) -> Sequence[ScheduledEvent]: ...


class NullSessionContextSource:
    """Source vide : rien n'est connu, donc rien n'est declare conforme."""

    async def trading_day_status(self, trading_date: date) -> TradingDayStatus | None:
        del trading_date
        return None

    async def morning_brief_id(self, trading_date: date) -> UUID | None:
        del trading_date
        return None

    async def watchlist_entry(self, trading_date: date, pair: Pair) -> WatchlistEntry | None:
        del trading_date, pair
        return None

    async def conditional_plan(
        self, trading_date: date, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        del trading_date, pair, at
        return None

    async def background_bias(self, currency: str, at: datetime) -> BackgroundBias | None:
        del currency, at
        return None

    async def regulator_state(self, trading_date: date) -> RegulatorState | None:
        del trading_date
        return None

    async def scheduled_events(self, at: datetime) -> Sequence[ScheduledEvent]:
        del at
        return ()


async def resolve_pair_veto(
    source: SessionContextSource, pair: Pair, direction: Direction, *, at: datetime
) -> VetoStrength:
    """Veto de fond de la paire, lu en base sur ses deux devises.

    Le veto le plus fort l'emporte : un HARD sur l'une des deux jambes suffit
    a refuser.

    Le sens se retourne sur la devise de cotation : un `LONG EUR/USD` est un
    **short** dollar, donc le biais du dollar se juge a l'envers. Sans cette
    inversion, un biais haussier sur le dollar freinerait exactement les
    trades qu'il devrait laisser passer.

    Une devise sans biais connu ne vaut pas un feu vert : elle ne contribue
    simplement aucun veto, et son absence se voit dans les avertissements du
    rapport fondamental, pas ici.
    """
    strengths = [VetoStrength.NONE]
    for currency in pair.currencies:
        bias = await source.background_bias(currency, at)
        if bias is None or not bias.is_valid_at(at):
            continue
        leg = direction.opposite if currency == pair.quote else direction
        strengths.append(evaluate_veto(bias, leg))
    if VetoStrength.HARD in strengths:
        return VetoStrength.HARD
    if VetoStrength.SOFT in strengths:
        return VetoStrength.SOFT
    return VetoStrength.NONE


async def persisted_overrides(
    source: SessionContextSource,
    *,
    pair: Pair,
    direction: Direction,
    trading_date: date,
    at: datetime,
    analysis: SessionGateContext | None,
) -> dict[str, object]:
    """Champs autoritaires a poser sur le contexte de session.

    Rend une surcharge plutot qu'un contexte complet : le verdict horaire
    vient du calendrier et l'analyse vient de l'appelant. Ce module ne produit
    que ce dont **la base** fait foi.
    """
    entry = await source.watchlist_entry(trading_date, pair)
    plan = await source.conditional_plan(trading_date, pair, at)
    regulator = await source.regulator_state(trading_date)

    if analysis is not None and analysis.allowed_setup_types and plan is None:
        # Le plan du matin fait foi. En son absence, une liste de setups
        # declaree par l'appelant ne peut pas en tenir lieu : elle est
        # ignoree, et l'absence de plan est deja sanctionnee par ROUTINE-007.
        _logger.warning(
            "types de setup declares sans plan conditionnel persiste",
            pair=str(pair),
            trading_date=trading_date.isoformat(),
        )

    return {
        "trading_day_status": await source.trading_day_status(trading_date),
        "morning_brief_id": await source.morning_brief_id(trading_date),
        "watchlist_entry_id": entry.entry_id if entry is not None else None,
        "conditional_plan_id": plan.id if plan is not None else None,
        "allowed_setup_types": plan.allowed_setup_types if plan is not None else (),
        "liquidity_tier": tier_of(pair),
        "background_veto": await resolve_pair_veto(source, pair, direction, at=at),
        "regulator": regulator if regulator is not None else RegulatorState.NORMAL,
        "business_context_known": True,
    }


__all__ = [
    "NullSessionContextSource",
    "SessionContextSource",
    "persisted_overrides",
    "resolve_pair_veto",
]
