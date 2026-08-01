"""Machine d'etat de la journee de trading (plan section 12.2).

    CREATED -> RESET_CHECKS -> ASIA_SENTINEL -> BRIEF_BUILDING
    -> BRIEF_VALIDATED -> WATCHLIST_LOCKED -> LONDON_PREOPEN -> LONDON_PRIME
    -> MIDDAY -> US_BLACKOUT -> OVERLAP -> NY_AFTERNOON -> FOMC_OBSERVATION
    -> ENTRY_CLOSED -> FLATTENING -> JOURNALING -> [WEEKLY_REVIEW]
    -> COMPLETED

Trois regles gouvernent les transitions, calquees sur la machine post-news
de `engines/postnews/state_machine.py` :

1. **Un pas a la fois, jamais de raccourci.** `advance` leve `ValueError`
   plutot que d'ignorer une transition interdite. Une journee qui passerait
   de `BRIEF_BUILDING` a `LONDON_PRIME` aurait saute la validation du brief
   et le verrou de watchlist, c'est-a-dire exactement les deux garde-fous de
   la section 7 ;
2. **`FAILED` est atteignable depuis partout, et exige un motif.** Une
   journee qui echoue sans raison enregistree ne s'analyse pas le soir ;
3. **l'horloge est un parametre.** Aucune fonction n'appelle `utc_now()` :
   rejouer une journee doit rendre exactement le meme parcours.

Deux embranchements seulement, et ils viennent du calendrier :

- le vendredi, l'entry lock tombe a 17h00, en pleine fenetre d'overlap :
  `OVERLAP -> ENTRY_CLOSED` est donc legitime, comme
  `NY_AFTERNOON -> ENTRY_CLOSED` si la journee y est deja parvenue ;
- la revue hebdomadaire ne suit le journal que le vendredi, d'ou
  `JOURNALING -> {WEEKLY_REVIEW, COMPLETED}`.

`expected_state_for` fait le pont avec `TradingPhase`, qui est une lecture de
l'horloge et non un etat : comparer les deux est le seul moyen de voir qu'une
journee a pris du retard sur elle-meme.
"""

from datetime import date, datetime
from typing import Any, Final
from uuid import UUID

from domain.enums import RoutineState, TradingPhase
from domain.models import DailyRoutineState

#: Provenance inscrite sur les entites produites par la routine.
SOURCE: Final = "daily-routine"

#: Parcours nominal, dans l'ordre du document. `FAILED` n'y figure pas : ce
#: n'est pas une etape de la journee mais sa sortie de route.
NOMINAL_PATH: Final[tuple[RoutineState, ...]] = (
    RoutineState.CREATED,
    RoutineState.RESET_CHECKS,
    RoutineState.ASIA_SENTINEL,
    RoutineState.BRIEF_BUILDING,
    RoutineState.BRIEF_VALIDATED,
    RoutineState.WATCHLIST_LOCKED,
    RoutineState.LONDON_PREOPEN,
    RoutineState.LONDON_PRIME,
    RoutineState.MIDDAY,
    RoutineState.US_BLACKOUT,
    RoutineState.OVERLAP,
    RoutineState.NY_AFTERNOON,
    RoutineState.FOMC_OBSERVATION,
    RoutineState.ENTRY_CLOSED,
    RoutineState.FLATTENING,
    RoutineState.JOURNALING,
    RoutineState.WEEKLY_REVIEW,
    RoutineState.COMPLETED,
)

#: Etats dont Hermes est le seul auteur (sections 7.4 et 7.6) : valider le
#: brief et verrouiller la watchlist sont des actes de decision, pas des
#: consequences de l'heure. L'orchestrateur ne les franchit pas de lui-meme.
HERMES_OWNED: Final[frozenset[RoutineState]] = frozenset(
    {RoutineState.BRIEF_VALIDATED, RoutineState.WATCHLIST_LOCKED}
)

_TRANSITIONS: Final[dict[RoutineState, frozenset[RoutineState]]] = {
    RoutineState.CREATED: frozenset({RoutineState.RESET_CHECKS}),
    RoutineState.RESET_CHECKS: frozenset({RoutineState.ASIA_SENTINEL}),
    RoutineState.ASIA_SENTINEL: frozenset({RoutineState.BRIEF_BUILDING}),
    RoutineState.BRIEF_BUILDING: frozenset({RoutineState.BRIEF_VALIDATED}),
    RoutineState.BRIEF_VALIDATED: frozenset({RoutineState.WATCHLIST_LOCKED}),
    RoutineState.WATCHLIST_LOCKED: frozenset({RoutineState.LONDON_PREOPEN}),
    RoutineState.LONDON_PREOPEN: frozenset({RoutineState.LONDON_PRIME}),
    RoutineState.LONDON_PRIME: frozenset({RoutineState.MIDDAY}),
    RoutineState.MIDDAY: frozenset({RoutineState.US_BLACKOUT}),
    RoutineState.US_BLACKOUT: frozenset({RoutineState.OVERLAP}),
    # Vendredi : l'entry lock de 17h00 tombe dans la fenetre d'overlap.
    RoutineState.OVERLAP: frozenset({RoutineState.NY_AFTERNOON, RoutineState.ENTRY_CLOSED}),
    RoutineState.NY_AFTERNOON: frozenset(
        {RoutineState.FOMC_OBSERVATION, RoutineState.ENTRY_CLOSED}
    ),
    RoutineState.FOMC_OBSERVATION: frozenset({RoutineState.ENTRY_CLOSED}),
    RoutineState.ENTRY_CLOSED: frozenset({RoutineState.FLATTENING}),
    RoutineState.FLATTENING: frozenset({RoutineState.JOURNALING}),
    # La revue hebdomadaire n'existe que le vendredi (section 12.16).
    RoutineState.JOURNALING: frozenset({RoutineState.WEEKLY_REVIEW, RoutineState.COMPLETED}),
    RoutineState.WEEKLY_REVIEW: frozenset({RoutineState.COMPLETED}),
    RoutineState.COMPLETED: frozenset(),
    RoutineState.FAILED: frozenset(),
}

_MISSING_STATES = frozenset(RoutineState) - frozenset(_TRANSITIONS)
if _MISSING_STATES:
    _msg = f"machine de routine incomplete : {sorted(state.value for state in _MISSING_STATES)}"
    raise RuntimeError(_msg)

#: Etat minimal attendu quand l'horloge annonce cette phase. `MORNING_BRIEF`
#: n'exige que `BRIEF_BUILDING` : la validation et le verrou qui suivent
#: appartiennent a Hermes et n'ont pas d'heure propre. `PRE_FLAT` et
#: `MANDATORY_FLAT` pointent tous deux `FLATTENING` — la sequence de flat
#: commence a la pre-reconciliation de 22h30 (section 14.4).
_EXPECTED_STATE: Final[dict[TradingPhase, RoutineState]] = {
    TradingPhase.RESET: RoutineState.RESET_CHECKS,
    TradingPhase.ASIA_SENTINEL: RoutineState.ASIA_SENTINEL,
    TradingPhase.MORNING_BRIEF: RoutineState.BRIEF_BUILDING,
    TradingPhase.LONDON_PREOPEN: RoutineState.LONDON_PREOPEN,
    TradingPhase.LONDON_PRIME: RoutineState.LONDON_PRIME,
    TradingPhase.MIDDAY: RoutineState.MIDDAY,
    TradingPhase.US_NEWS_BLACKOUT: RoutineState.US_BLACKOUT,
    TradingPhase.LONDON_NY_OVERLAP: RoutineState.OVERLAP,
    TradingPhase.NY_AFTERNOON: RoutineState.NY_AFTERNOON,
    TradingPhase.FOMC_OBSERVATION: RoutineState.FOMC_OBSERVATION,
    TradingPhase.ENTRY_CLOSED: RoutineState.ENTRY_CLOSED,
    TradingPhase.PRE_FLAT: RoutineState.FLATTENING,
    TradingPhase.MANDATORY_FLAT: RoutineState.FLATTENING,
    TradingPhase.JOURNAL: RoutineState.JOURNALING,
    TradingPhase.WEEKLY_REVIEW: RoutineState.WEEKLY_REVIEW,
    TradingPhase.CLOSED: RoutineState.COMPLETED,
}

_MISSING_PHASES = frozenset(TradingPhase) - frozenset(_EXPECTED_STATE)
if _MISSING_PHASES:
    _msg = f"phases sans etat attendu : {sorted(phase.value for phase in _MISSING_PHASES)}"
    raise RuntimeError(_msg)

_RANK: Final[dict[RoutineState, int]] = {state: index for index, state in enumerate(NOMINAL_PATH)}


def rank(state: RoutineState) -> int:
    """Position sur le parcours nominal. `FAILED` n'en a pas et leve.

    Sert uniquement a comparer une avance a une autre ; ce n'est pas un
    identifiant stable et il ne doit jamais etre persiste.
    """
    try:
        return _RANK[state]
    except KeyError:
        msg = f"{state.value} est hors du parcours nominal : aucun rang comparable"
        raise ValueError(msg) from None


def expected_state_for(phase: TradingPhase) -> RoutineState:
    """Etat minimal qu'une journee devrait avoir atteint dans cette phase.

    C'est le point de comparaison de la derive : `TradingPhase` se recalcule
    a chaque appel depuis l'horloge, `RoutineState` se persiste. Quand la
    phase dit `LONDON_PRIME` et que la machine dit encore `BRIEF_BUILDING`,
    la journee a pris du retard et cela doit se voir.
    """
    return _EXPECTED_STATE[phase]


def is_behind(state: DailyRoutineState, phase: TradingPhase) -> bool:
    """La machine est-elle en retard sur l'horloge ?

    Un etat terminal n'est jamais « en retard » : une journee terminee ou
    echouee ne rattrapera rien, et la signaler en derive noierait l'alerte
    utile sous une alerte permanente.
    """
    if state.state.is_terminal:
        return False
    return rank(state.state) < rank(expected_state_for(phase))


def can_advance(state: RoutineState, to: RoutineState) -> bool:
    """Transition permise ? `FAILED` l'est depuis partout, y compris `FAILED`."""
    if to is RoutineState.FAILED or to is state:
        return True
    return to in _TRANSITIONS[state]


def start_routine(
    *,
    trading_day_id: UUID,
    trading_date: date,
    at: datetime,
    phase: TradingPhase = TradingPhase.RESET,
    correlation_id: UUID | None = None,
) -> DailyRoutineState:
    """Ouvre une journee de routine en `CREATED`.

    La journee de trading (`TradingDay`) doit exister avant : c'est elle qui
    porte le statut `NO_TRADE_DEFAULT` decide au reset, et une routine sans
    journee ne saurait pas si elle a le droit de trader.
    """
    return DailyRoutineState(
        source=SOURCE,
        correlation_id=correlation_id,
        trading_day_id=trading_day_id,
        trading_date=trading_date,
        state=RoutineState.CREATED,
        phase=phase,
        entered_at=at,
    )


def advance(
    state: DailyRoutineState,
    to: RoutineState,
    *,
    at: datetime,
    reason: str | None = None,
) -> DailyRoutineState:
    """Fait avancer la journee d'un etat, ou leve `ValueError`.

    Idempotent : demander l'etat courant rend la journee inchangee, ce qui
    permet de rejouer un tick sans gonfler l'historique.

    `reason` est **obligatoire pour `FAILED`** : une journee qui echoue sans
    motif enregistre ne s'analyse pas le soir, et le motif est justement ce
    que la revue de plan (section 16.3) vient chercher.
    """
    if to is state.state:
        return state
    if not can_advance(state.state, to):
        msg = (
            f"transition de routine interdite : {state.state.value} -> {to.value} ; "
            "la machine de la section 12.2 se parcourt un etat a la fois"
        )
        raise ValueError(msg)
    if to is RoutineState.FAILED and not (reason or "").strip():
        msg = "FAILED refuse : une journee ne peut pas echouer sans motif enregistre"
        raise ValueError(msg)

    updates: dict[str, Any] = {
        "state": to,
        "entered_at": at,
        "history": (*state.history, state.state),
    }
    if to is RoutineState.FAILED:
        updates["failure_reason"] = reason
    return _rebuild(state, at=at, updates=updates)


def record_phase(
    state: DailyRoutineState, phase: TradingPhase, *, at: datetime
) -> DailyRoutineState:
    """Inscrit la phase lue sur l'horloge, sans toucher a l'etat.

    Separee d'`advance` a dessein : la phase est une observation, l'etat une
    progression. Les melanger permettrait de faire avancer la journee en
    changeant simplement de lecture de l'heure.
    """
    if state.phase is phase:
        return state
    return _rebuild(state, at=at, updates={"phase": phase})


def path(state: DailyRoutineState) -> tuple[RoutineState, ...]:
    """Parcours complet, etat courant compris."""
    return (*state.history, state.state)


def _rebuild(
    state: DailyRoutineState, *, at: datetime, updates: dict[str, Any]
) -> DailyRoutineState:
    """Reconstruit l'etat en **rejouant tous ses validateurs**.

    `model_copy` ne revalide rien : une journee incoherente y passerait sans
    bruit et le contrat cesserait d'etre une garantie.
    """
    data = state.model_dump()
    data.update(updates)
    data["updated_at"] = at
    data["version"] = state.version + 1
    return DailyRoutineState.model_validate(data)


__all__ = [
    "HERMES_OWNED",
    "NOMINAL_PATH",
    "SOURCE",
    "advance",
    "can_advance",
    "expected_state_for",
    "is_behind",
    "path",
    "rank",
    "record_phase",
    "start_routine",
]
