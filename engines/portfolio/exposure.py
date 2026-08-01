"""Exposition par devise et proximite entre paires (sheet section 28).

    « Les correlations doivent etre agregees. » (sheet section 58, regle 19)

Le MVP ne construit **pas** de matrice de correlation statistique : il agrege
l'exposition par devise, comme le document l'impose —

    LONG EUR/USD  =>  EUR +poids, USD -poids

Deux positions sont dites proches lorsqu'elles partagent une devise dont
l'exposition va dans le meme sens : le risque s'additionne alors, meme si
les paires different. C'est une mesure, jamais un verdict : le Risk Engine
applique ses plafonds, Hermes arbitre.

Fonctions pures, `Decimal` uniquement, aucun etat.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from domain.enums import Direction
from domain.models import Pair


class ExposureRelation(StrEnum):
    """Relation entre deux positions, vue par les devises partagees."""

    #: Aucune devise commune.
    INDEPENDENT = "INDEPENDENT"
    #: Toutes les devises communes vont dans le meme sens : risque cumule.
    REINFORCING = "REINFORCING"
    #: Toutes les devises communes s'opposent : risque partiellement neutralise.
    OFFSETTING = "OFFSETTING"
    #: Devises communes de sens contraires selon la devise.
    MIXED = "MIXED"


@dataclass(frozen=True)
class ExposureLeg:
    """Une jambe d'exposition : une paire, un sens, un poids.

    Le poids reste au choix de l'appelant — pourcentage de risque cote Risk
    Engine, quantite cote portefeuille — car agreger des grandeurs
    heterogenes n'aurait pas de sens.
    """

    pair: Pair
    direction: Direction
    weight: Decimal


def leg_exposure(leg: ExposureLeg) -> dict[str, Decimal]:
    """Exposition signee d'une seule jambe."""
    sign = Decimal(1) if leg.direction is Direction.LONG else Decimal(-1)
    return {
        leg.pair.base: sign * leg.weight,
        leg.pair.quote: -sign * leg.weight,
    }


def net_currency_exposure(legs: Iterable[ExposureLeg]) -> dict[str, Decimal]:
    """Exposition nette par devise, toutes jambes confondues.

    Les devises sont rendues triees : le resultat est reproductible, donc
    comparable d'une execution a l'autre.
    """
    totals: dict[str, Decimal] = {}
    for leg in legs:
        for currency, amount in leg_exposure(leg).items():
            totals[currency] = totals.get(currency, Decimal(0)) + amount
    return {currency: totals[currency] for currency in sorted(totals)}


def gross_currency_exposure(legs: Iterable[ExposureLeg]) -> dict[str, Decimal]:
    """Exposition brute (valeurs absolues), utile pour lire la concentration."""
    totals: dict[str, Decimal] = {}
    for leg in legs:
        for currency, amount in leg_exposure(leg).items():
            totals[currency] = totals.get(currency, Decimal(0)) + abs(amount)
    return {currency: totals[currency] for currency in sorted(totals)}


@dataclass(frozen=True)
class NotionalLeg:
    """Exposition en unites de devise, a un prix donne.

    A la difference d'`ExposureLeg` — symetrique et sans dimension, comme
    l'exige sheet section 28 pour le budget de risque — cette jambe est
    **asymetrique** : acheter 100 000 EUR/USD a 1,08 expose long 100 000 EUR
    et short 108 000 USD. Confondre les deux surestimerait ou sous-estimerait
    la jambe de cotation.
    """

    pair: Pair
    direction: Direction
    quantity: Decimal
    price: Decimal


def notional_leg_exposure(leg: NotionalLeg) -> dict[str, Decimal]:
    """Exposition en unites de chaque devise pour une jambe notionnelle."""
    if leg.price <= 0:
        msg = f"prix invalide pour l'exposition notionnelle : {leg.price}"
        raise ValueError(msg)
    sign = Decimal(1) if leg.direction is Direction.LONG else Decimal(-1)
    return {
        leg.pair.base: sign * leg.quantity,
        leg.pair.quote: -sign * leg.quantity * leg.price,
    }


def notional_exposure(legs: Iterable[NotionalLeg]) -> dict[str, Decimal]:
    """Exposition notionnelle nette par devise, en unites de cette devise."""
    totals: dict[str, Decimal] = {}
    for leg in legs:
        for currency, amount in notional_leg_exposure(leg).items():
            totals[currency] = totals.get(currency, Decimal(0)) + amount
    return {currency: totals[currency] for currency in sorted(totals)}


def shared_currencies(left: Pair, right: Pair) -> tuple[str, ...]:
    """Devises communes a deux paires, triees."""
    return tuple(sorted(set(left.currencies) & set(right.currencies)))


def relation_between(left: ExposureLeg, right: ExposureLeg) -> ExposureRelation:
    """Relation d'exposition entre deux jambes (proxy de correlation du MVP)."""
    common = shared_currencies(left.pair, right.pair)
    if not common:
        return ExposureRelation.INDEPENDENT

    left_signs = leg_exposure(left)
    right_signs = leg_exposure(right)
    same = [
        (left_signs[currency] > 0) == (right_signs[currency] > 0)
        for currency in common
        # Un poids nul ne dit rien du sens : on ne l'interprete pas.
        if left_signs[currency] != 0 and right_signs[currency] != 0
    ]
    if not same:
        return ExposureRelation.INDEPENDENT
    if all(same):
        return ExposureRelation.REINFORCING
    if not any(same):
        return ExposureRelation.OFFSETTING
    return ExposureRelation.MIXED
