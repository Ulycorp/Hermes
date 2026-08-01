"""Daily Plan Review : le plan du matin contre la realite (plan section 16.3).

    « Comparer : driver prevu / reel, watchlist / paires actives, scenarios
      prevus / observes, niveaux, entrees manquees, refus utiles, erreurs de
      routine. » (section 16.3)

La question posee chaque soir entre 22h45 et 23h00 n'est pas « a-t-on
gagne ? » mais « **le brief etait-il bon ?** ». Les deux reponses sont
independantes : une journee gagnante sur un driver mal lu est un accident, une
journee blanche sur un driver bien lu est un travail correct.

Trois regles.

**Ce qui n'a pas ete observe n'est pas juge.** Une observation de plan porte
trois etats (`True`, `False`, `None`) ; le `None` ne compte ni comme reussite
ni comme echec, il sort la composante du score et se dit dans le recit. Sans
cette distinction, une journee mal instrumentee ressemblerait a une journee
mal jouee.

**Le score n'est pas une note de resultat.** `brief_accuracy` moyenne les
composantes **mesurees** du plan (driver, watchlist, scenarios, niveaux). Le
PnL n'y entre pas.

**Les erreurs de routine citent leur regle.** Un `ROUTINE-xxx` dans la trace
vaut mieux qu'une phrase : il se retrouve dans la matrice, il se compte sur un
mois, et il ne se discute pas.
"""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict

from domain.enums import DriverType, RoutineState, TradingDayStatus
from domain.models import (
    DailyPlanReview,
    DailyRoutineState,
    DailyWatchlist,
    DriverOfDay,
    FlatOperation,
    MorningBrief,
    Pair,
    TradingDay,
)
from engines.post_trade.no_trade import NoTradeJournal, describe_refusals

_FROZEN = ConfigDict(extra="forbid", frozen=True)

_SOURCE = "post-trade"


class PlanObservation(BaseModel):
    """Ce qu'un plan conditionnel a reellement donne (plan section 16.3).

    Les trois champs a trois etats portent toute la valeur du modele :
    `None` veut dire « pas observable » (donnee manquante, marche ferme,
    surveillance interrompue) et **jamais** « non ». Un declencheur non
    observe ne prouve pas qu'il n'a pas eu lieu.
    """

    model_config = _FROZEN

    pair: Pair
    scenario: str = ""
    #: Le declencheur du plan s'est-il produit ?
    trigger_observed: bool | None = None
    #: Le marche a-t-il reagi comme le scenario l'annoncait ?
    expected_reaction_observed: bool | None = None
    #: Les niveaux de la carte intraday ont-ils tenu leur role ?
    levels_respected: bool | None = None
    #: Une entree a-t-elle effectivement ete prise sur ce plan ?
    entered: bool = False
    note: str = ""


def _ratio(successes: int, total: int) -> Decimal | None:
    """Part de reussite, ou `None` quand rien n'etait mesurable."""
    if total == 0:
        return None
    return Decimal(successes) * Decimal(100) / total


def _routine_errors(
    *,
    trading_day: TradingDay,
    routine_state: DailyRoutineState | None,
    brief: MorningBrief | None,
    watchlist: DailyWatchlist | None,
    flat_operation: FlatOperation | None,
) -> tuple[str, ...]:
    """Ecarts de routine de la journee, chacun rattache a sa regle."""
    errors: list[str] = []

    if trading_day.status is TradingDayStatus.NO_TRADE_DEFAULT:
        errors.append(
            f"ROUTINE-003: journee ouverte en NO_TRADE par defaut "
            f"({trading_day.blocked_reason or 'motif non renseigne'})"
        )
    if brief is None:
        errors.append("ROUTINE-004: aucun Morning Brief pour la journee")
    elif not brief.is_validated:
        errors.append("ROUTINE-004: Morning Brief non valide par Hermes avant Londres")
    elif brief.degraded_sources:
        errors.append(
            "ROUTINE-036: brief produit avec des sources degradees "
            f"({', '.join(brief.degraded_sources)})"
        )

    if watchlist is None:
        errors.append("ROUTINE-005: aucune watchlist verrouillee")
    elif not watchlist.is_locked:
        errors.append("ROUTINE-005: watchlist jamais verrouillee")
    elif watchlist.changed_at is not None:
        errors.append(
            "ROUTINE-006: watchlist modifiee en journee "
            f"({watchlist.change_reason or 'sans motif'})"
        )

    if routine_state is None:
        errors.append("ROUTINE-004: etat de routine absent, deroulement inverifiable")
    else:
        if routine_state.state is RoutineState.FAILED:
            errors.append(
                f"ROUTINE-004: machine de routine en echec "
                f"({routine_state.failure_reason or 'motif non renseigne'})"
            )
        elif not routine_state.state.is_terminal:
            errors.append(
                f"ROUTINE-004: journee close alors que la routine en est a "
                f"{routine_state.state.value}"
            )

    if flat_operation is None:
        errors.append("ROUTINE-012: aucune operation de flat tracee")
    elif not flat_operation.is_clean:
        errors.append(
            f"ROUTINE-022: flat incomplet, {flat_operation.positions_after} position(s) "
            "restante(s) a la cloture"
        )

    return tuple(errors)


def _narrative(
    *,
    planned_driver: DriverType,
    observed_driver: DriverType,
    measured: Sequence[tuple[str, Decimal | None]],
    journal: NoTradeJournal | None,
) -> str:
    """Recit deterministe : memes donnees, meme texte, octet pour octet."""
    driver_line = f"Driver prevu {planned_driver.value}, observe {observed_driver.value} : " + (
        "confirme." if planned_driver is observed_driver else "infirme."
    )
    measured_parts = [
        f"{label} {value.quantize(Decimal('1'), rounding=ROUND_HALF_UP)}%"
        for label, value in measured
        if value is not None
    ]
    unmeasured = [label for label, value in measured if value is None]

    lines = [driver_line]
    if measured_parts:
        lines.append("Composantes mesurees : " + ", ".join(measured_parts) + ".")
    if unmeasured:
        lines.append(
            "Composantes non mesurables (exclues du score) : " + ", ".join(unmeasured) + "."
        )
    if journal is not None:
        lines.append(
            f"{journal.total} refus journalise(s), dont {journal.counterfactual_tracked} "
            "avec suivi contrefactuel."
        )
    return " ".join(lines)


def build_plan_review(
    *,
    trading_day: TradingDay,
    observed_driver: DriverType,
    planned_driver: DriverOfDay | None = None,
    watchlist: DailyWatchlist | None = None,
    observations: Sequence[PlanObservation] = (),
    traded_pairs: Sequence[Pair] = (),
    journal: NoTradeJournal | None = None,
    routine_state: DailyRoutineState | None = None,
    brief: MorningBrief | None = None,
    flat_operation: FlatOperation | None = None,
) -> DailyPlanReview:
    """Compare le plan du matin et la journee reellement vecue (section 16.3).

    Args:
        trading_day: journee logique revue.
        observed_driver: driver que le marche a effectivement trade, etabli
            apres coup par l'analyse fondamentale.
        planned_driver: driver du matin. `None` — donc `DriverType.NONE` dans
            la revue — signale une journee sans driver etabli, ce qui est en
            soi un ecart de routine.
        observations: sort de chaque plan conditionnel.
        traded_pairs: paires effectivement travaillees dans la journee.
        journal: agregat des refus, source des « refus utiles ».

    Les entrees manquees sont les plans dont le declencheur **a ete observe**
    sans qu'aucune entree ne suive. Un declencheur non observable ne produit
    jamais une entree manquee : ce serait accuser le systeme d'un rendez-vous
    dont personne ne sait s'il a eu lieu.
    """
    planned = planned_driver.driver_type if planned_driver is not None else DriverType.NONE

    watchlist_pairs = (
        tuple(entry.pair for entry in watchlist.entries) if watchlist is not None else ()
    )
    unique_traded = tuple(
        sorted({str(pair) for pair in traded_pairs}),
    )
    traded = tuple(Pair(code) for code in unique_traded)

    missed = tuple(
        f"{observation.pair}: declencheur observe, aucune entree"
        + (f" ({observation.note})" if observation.note else "")
        for observation in observations
        if observation.trigger_observed is True and not observation.entered
    )
    unobservable = tuple(
        f"{observation.pair}: declencheur non observable"
        for observation in observations
        if observation.trigger_observed is None
    )

    known_pairs = {str(pair) for pair in watchlist_pairs}
    in_watchlist = sum(1 for code in unique_traded if code in known_pairs)

    scenario_total = sum(1 for item in observations if item.expected_reaction_observed is not None)
    scenario_ok = sum(1 for item in observations if item.expected_reaction_observed is True)
    levels_total = sum(1 for item in observations if item.levels_respected is not None)
    levels_ok = sum(1 for item in observations if item.levels_respected is True)

    measured: list[tuple[str, Decimal | None]] = [
        ("driver", Decimal(100) if planned is observed_driver else Decimal(0)),
        (
            "watchlist",
            _ratio(in_watchlist, len(unique_traded)) if watchlist is not None else None,
        ),
        ("scenarios", _ratio(scenario_ok, scenario_total)),
        ("niveaux", _ratio(levels_ok, levels_total)),
    ]
    scored = [value for _, value in measured if value is not None]
    accuracy = int(
        (sum(scored, Decimal(0)) / len(scored)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )

    errors = list(
        _routine_errors(
            trading_day=trading_day,
            routine_state=routine_state,
            brief=brief,
            watchlist=watchlist,
            flat_operation=flat_operation,
        )
    )
    if planned_driver is None:
        errors.insert(0, "ROUTINE-004: aucun driver du jour etabli au brief")
    errors.extend(unobservable)

    return DailyPlanReview(
        source=_SOURCE,
        trading_day_id=trading_day.id,
        trading_date=trading_day.trading_date,
        planned_driver=planned,
        observed_driver=observed_driver,
        watchlist_pairs=watchlist_pairs,
        traded_pairs=traded,
        missed_entries=missed,
        useful_refusals=describe_refusals(journal) if journal is not None else (),
        routine_errors=tuple(errors),
        brief_accuracy=accuracy,
        narrative=_narrative(
            planned_driver=planned,
            observed_driver=observed_driver,
            measured=measured,
            journal=journal,
        ),
    )


__all__ = ["PlanObservation", "build_plan_review"]
