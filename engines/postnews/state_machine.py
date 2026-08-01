"""Machine d'etat post-news (plan section 10.4).

    PRE_EVENT_BLACKOUT -> EVENT_RELEASED -> SPIKE_OBSERVATION
    -> REACTION_ANALYSIS -> PLAN_UPDATED -> WAIT_TECHNICAL_RETEST
    -> READY -> EXPIRED

**Aucun etat intermediaire n'autorise l'execution.** `can_execute` ne repond
`True` que sur `READY`, et `READY` ne s'atteint qu'apres avoir traverse, dans
l'ordre, l'observation du spike, la lecture de la reaction, la mise a jour du
plan, l'attente du retest, puis le constat deterministe de ce retest. C'est la
forme executable du critere de fin 10.8 : « aucun spike ne peut etre execute ».

Trois regles gouvernent les transitions :

1. **Un pas a la fois, jamais de raccourci.** Passer de `EVENT_RELEASED` a
   `READY` est refuse par `ValueError`, pas ignore : un raccourci silencieux
   se serait deja transforme en ordre.
2. **On peut toujours perdre le droit d'executer, jamais le gagner d'un
   bond.** `EXPIRED` est atteignable depuis n'importe quel etat, et `READY`
   peut retomber en `WAIT_TECHNICAL_RETEST` quand le retest cesse d'etre
   valable — refuser ce retour figerait un `READY` perime, ce qui est
   strictement pire.
3. **L'horloge est un parametre.** Aucune fonction n'appelle `utc_now()` :
   rejouer une soiree de publication doit rendre exactement le meme plan.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

from domain.enums import DataQualityStatus, DriverType, IntradaySetupType, PostNewsState
from domain.models import Pair
from domain.models.postnews import MarketReaction, PostNewsLevels, PostNewsPlan
from engines.calendar import ScheduledEvent
from engines.postnews.config import DEFAULT_POSTNEWS_CONFIG, PostNewsEngineConfig
from engines.postnews.reaction import ENGINE_SOURCE, is_significant_reaction

#: Transitions autorisees. La table est exhaustive sur `PostNewsState` : un
#: etat absent leve `KeyError` a la premiere transition plutot que de laisser
#: deviner une destination.
_TRANSITIONS: Final[dict[PostNewsState, frozenset[PostNewsState]]] = {
    PostNewsState.PRE_EVENT_BLACKOUT: frozenset({PostNewsState.EVENT_RELEASED}),
    PostNewsState.EVENT_RELEASED: frozenset({PostNewsState.SPIKE_OBSERVATION}),
    PostNewsState.SPIKE_OBSERVATION: frozenset({PostNewsState.REACTION_ANALYSIS}),
    PostNewsState.REACTION_ANALYSIS: frozenset({PostNewsState.PLAN_UPDATED}),
    PostNewsState.PLAN_UPDATED: frozenset({PostNewsState.WAIT_TECHNICAL_RETEST}),
    PostNewsState.WAIT_TECHNICAL_RETEST: frozenset({PostNewsState.READY}),
    PostNewsState.READY: frozenset({PostNewsState.WAIT_TECHNICAL_RETEST}),
    PostNewsState.EXPIRED: frozenset(),
}

_MISSING_STATES = frozenset(PostNewsState) - frozenset(_TRANSITIONS)
if _MISSING_STATES:
    _msg = f"machine post-news incomplete : {sorted(state.value for state in _MISSING_STATES)}"
    raise RuntimeError(_msg)


def can_execute(state: PostNewsState) -> bool:
    """Cet etat autorise-t-il une entree ?

    **Uniquement `READY`.** Ni `PLAN_UPDATED`, ni `WAIT_TECHNICAL_RETEST`, ni
    aucun autre etat intermediaire n'ouvre le droit d'executer : c'est ce qui
    rend structurellement impossible l'execution d'un spike (section 10.8).
    """
    return state is PostNewsState.READY


def can_advance(state: PostNewsState, to: PostNewsState) -> bool:
    """Transition permise ? `EXPIRED` l'est depuis partout, y compris `EXPIRED`."""
    if to is PostNewsState.EXPIRED or to is state:
        return True
    return to in _TRANSITIONS[state]


def start_plan(
    event: ScheduledEvent,
    *,
    pair: Pair,
    at: datetime,
    config: PostNewsEngineConfig = DEFAULT_POSTNEWS_CONFIG,
    correlation_id: UUID | None = None,
) -> PostNewsPlan:
    """Ouvre un plan en `PRE_EVENT_BLACKOUT` pour une paire concernee.

    Leve `ValueError` si la devise de l'evenement n'est ni la base ni la
    cotation : un plan post-news sur une paire que la publication ne touche
    pas n'a pas de sens, et le fabriquer masquerait une erreur de routage.
    """
    currency = event.currency.upper()
    if currency not in pair.currencies:
        msg = f"plan post-news impossible : {currency} ne concerne pas {pair}"
        raise ValueError(msg)
    return PostNewsPlan(
        source=ENGINE_SOURCE,
        correlation_id=correlation_id,
        event_id=event.event_id,
        pair=pair,
        event_at=event.scheduled_at_utc,
        state=PostNewsState.PRE_EVENT_BLACKOUT,
        valid_until=event.scheduled_at_utc + timedelta(hours=config.plan_validity_hours),
        created_at=at,
        updated_at=at,
    )


def advance(
    plan: PostNewsPlan,
    *,
    to: PostNewsState,
    at: datetime,
    config: PostNewsEngineConfig = DEFAULT_POSTNEWS_CONFIG,
    reaction: MarketReaction | None = None,
    levels: PostNewsLevels | None = None,
    updated_driver: DriverType | None = None,
    allowed_setups: Sequence[IntradaySetupType] | None = None,
    invalidation: str | None = None,
    retest_confirmed: bool = False,
    note: str | None = None,
) -> PostNewsPlan:
    """Fait avancer le plan d'un etat, ou leve `ValueError`.

    Idempotent : demander l'etat courant rend le plan inchange, ce qui permet
    de rejouer un evenement sans creer une seconde version.

    Les arguments optionnels completent le plan au passage ; ceux laisses a
    `None` conservent la valeur deja portee. `retest_confirmed` doit venir
    d'un constat deterministe (`levels.is_retest_reached`), jamais d'une
    appreciation : c'est la derniere porte avant l'execution.
    """
    if to is plan.state:
        return plan
    if not can_advance(plan.state, to):
        msg = (
            f"transition post-news interdite : {plan.state.value} -> {to.value} ; "
            "la machine de la section 10.4 se parcourt un etat a la fois"
        )
        raise ValueError(msg)
    if to is not PostNewsState.EXPIRED and plan.is_expired(at):
        msg = (
            f"plan post-news echu le {plan.valid_until.isoformat()} : "
            "seule l'expiration reste possible"
        )
        raise ValueError(msg)

    merged_reaction = reaction if reaction is not None else plan.reaction
    merged_levels = levels if levels is not None else plan.levels
    merged_setups = tuple(allowed_setups) if allowed_setups is not None else plan.allowed_setups
    merged_invalidation = invalidation if invalidation is not None else plan.invalidation
    _guard_target(
        to,
        plan=plan,
        at=at,
        reaction=merged_reaction,
        levels=merged_levels,
        allowed_setups=merged_setups,
        invalidation=merged_invalidation,
        retest_confirmed=retest_confirmed,
        config=config,
    )

    updates: dict[str, Any] = {
        "state": to,
        "reaction": merged_reaction,
        "levels": merged_levels,
        "allowed_setups": merged_setups,
        "invalidation": merged_invalidation,
        "notes": (*plan.notes, note) if note else plan.notes,
    }
    if updated_driver is not None:
        updates["updated_driver"] = updated_driver
    return _rebuild(plan, at=at, updates=updates)


def expire_if_due(
    plan: PostNewsPlan, *, at: datetime, note: str = "validite du plan post-news depassee"
) -> PostNewsPlan:
    """Expire le plan dont la validite est passee ; sinon le rend inchange.

    Un plan post-news qui survit a son contexte n'explique plus rien : la
    publication a ete digeree, les niveaux ont vieilli, et le retest attendu
    n'est plus le meme evenement.
    """
    if plan.state is PostNewsState.EXPIRED or at < plan.valid_until:
        return plan
    return advance(plan, to=PostNewsState.EXPIRED, at=at, note=note)


def _guard_target(
    to: PostNewsState,
    *,
    plan: PostNewsPlan,
    at: datetime,
    reaction: MarketReaction | None,
    levels: PostNewsLevels | None,
    allowed_setups: tuple[IntradaySetupType, ...],
    invalidation: str,
    retest_confirmed: bool,
    config: PostNewsEngineConfig,
) -> None:
    """Conditions de fond de chaque destination. Leve `ValueError` sinon."""
    if to is PostNewsState.REACTION_ANALYSIS:
        readable_at = plan.event_at + timedelta(minutes=config.spike_observation_minutes)
        if at < readable_at:
            msg = (
                f"lecture prematuree : la reaction ne se lit qu'a partir de "
                f"{readable_at.isoformat()} (T+{config.spike_observation_minutes} min)"
            )
            raise ValueError(msg)

    if to is PostNewsState.PLAN_UPDATED:
        _guard_plan_update(reaction, config=config)

    if to in (PostNewsState.WAIT_TECHNICAL_RETEST, PostNewsState.READY):
        _guard_retest(
            to,
            reaction=reaction,
            levels=levels,
            allowed_setups=allowed_setups,
            invalidation=invalidation,
            retest_confirmed=retest_confirmed,
        )


def _guard_plan_update(reaction: MarketReaction | None, *, config: PostNewsEngineConfig) -> None:
    """Le plan ne se met a jour que sur une reaction reellement lue."""
    if reaction is None:
        msg = "mise a jour du plan refusee : aucune reaction lue"
        raise ValueError(msg)
    if reaction.quality is DataQualityStatus.MISSING:
        msg = (
            "mise a jour du plan refusee : reaction non observee ; "
            "le plan doit expirer, pas avancer sur une lecture absente"
        )
        raise ValueError(msg)
    if is_significant_reaction(reaction, config=config) is False:
        msg = (
            "mise a jour du plan refusee : amplitude sous "
            f"{config.min_amplitude_atr} ATR, le marche n'a pas reagi"
        )
        raise ValueError(msg)


def _guard_retest(
    to: PostNewsState,
    *,
    reaction: MarketReaction | None,
    levels: PostNewsLevels | None,
    allowed_setups: tuple[IntradaySetupType, ...],
    invalidation: str,
    retest_confirmed: bool,
) -> None:
    """Conditions communes a l'attente du retest et a l'etat executable."""
    if reaction is None:
        msg = f"{to.value} refuse : aucune reaction lue"
        raise ValueError(msg)
    if reaction.contradiction is True:
        msg = (
            f"{to.value} refuse : le taux 2 ans contredit la lecture du prix, "
            "ce qui signale une mauvaise interpretation (section 10.5)"
        )
        raise ValueError(msg)
    if levels is None:
        msg = f"{to.value} refuse : aucun niveau post-news a retester"
        raise ValueError(msg)
    if not allowed_setups:
        msg = f"{to.value} refuse : aucun setup autorise"
        raise ValueError(msg)
    if not invalidation.strip():
        msg = f"{to.value} refuse : un plan sans invalidation n'est pas un plan"
        raise ValueError(msg)
    if to is PostNewsState.READY and not retest_confirmed:
        msg = (
            "READY refuse : l'entree post-news se prend uniquement sur "
            "pullback/retest technique constate (section 10.1)"
        )
        raise ValueError(msg)


def _rebuild(plan: PostNewsPlan, *, at: datetime, updates: dict[str, Any]) -> PostNewsPlan:
    """Reconstruit le plan en **rejouant tous ses validateurs**.

    `model_copy` ne revalide rien : un `READY` sans niveaux ni invalidation y
    passerait sans bruit et le contrat cesserait d'etre une garantie. La
    revalidation complete est le prix de « aucun spike ne peut etre execute ».
    """
    data = plan.model_dump()
    data.update(updates)
    data["updated_at"] = at
    data["version"] = plan.version + 1
    return PostNewsPlan.model_validate(data)


__all__ = [
    "advance",
    "can_advance",
    "can_execute",
    "expire_if_due",
    "start_plan",
]
