"""Sizing deterministe (PLAN section 50, sheet sections 10-11, 31).

Sens unique impose (RISK-011) :

    structure -> stop -> distance au stop -> budget de risque -> taille

La fonction recoit un stop et en deduit une taille ; il n'existe aucune
fonction inverse (taille souhaitee -> stop) dans ce module, et il n'y en
aura jamais.

Details :
- calculs exclusivement en `Decimal` (MASTER §52) ;
- marge de slippage : la distance au stop est majoree de
  `slippage_buffer_ratio` avant division (sheet §31) ;
- conversion deterministe quote -> compte via `quote_to_account_rate` ;
- arrondi **vers le bas** au pas de l'instrument : la perte nominale au stop
  ne depasse jamais le budget alloue.
"""

from decimal import Decimal

from domain.enums import Direction
from domain.models import InstrumentMetadata, Money, PositionSize, Price
from engines.risk.versions import algorithm_version

_VERSION = algorithm_version("sizing")
_HUNDRED = Decimal(100)


def calculate_position_size(
    *,
    equity: Money,
    risk_pct: Decimal,
    entry: Price,
    stop: Price,
    instrument: InstrumentMetadata,
    slippage_buffer_ratio: Decimal,
) -> PositionSize:
    """Taille de position pour risquer `risk_pct` % de l'equity de reference.

    Raises:
        ValueError: stop egal a l'entree, devise de compte incompatible, ou
            taille sous le minimum de l'instrument. Erreurs explicites :
            l'appelant (evaluation) les convertit en refus audite.
    """
    if equity.currency != instrument.account_currency:
        msg = (
            "devise du compte incompatible avec l'instrument : "
            f"{equity.currency} vs {instrument.account_currency}"
        )
        raise ValueError(msg)

    stop_distance = entry.distance_to(stop)
    if stop_distance <= 0:
        msg = "sizing impossible : stop egal a l'entree"
        raise ValueError(msg)

    effective_distance = stop_distance * (1 + slippage_buffer_ratio)
    risk_amount = Money(amount=equity.amount * risk_pct / _HUNDRED, currency=equity.currency)

    # Perte par unite de base si le stop (+ marge) est touche, en devise du compte.
    loss_per_unit = effective_distance * instrument.quote_to_account_rate
    raw_units = risk_amount.amount / loss_per_unit

    # Arrondi vers le bas au pas de l'instrument : jamais au-dela du budget.
    units = (raw_units // instrument.unit_step) * instrument.unit_step
    if instrument.max_units is not None and units > instrument.max_units:
        units = instrument.max_units
    if units < instrument.min_units:
        msg = (
            f"taille {units} sous le minimum {instrument.min_units} "
            f"de l'instrument {instrument.pair}"
        )
        raise ValueError(msg)

    estimated_loss = Money(
        amount=units * stop_distance * instrument.quote_to_account_rate,
        currency=equity.currency,
    )
    return PositionSize(
        units=units,
        risk_pct=risk_pct,
        risk_amount=risk_amount,
        stop_distance=stop_distance,
        effective_stop_distance=effective_distance,
        estimated_loss_at_stop=estimated_loss,
        slippage_buffer_ratio=slippage_buffer_ratio,
        algorithm_version=_VERSION,
    )


def stop_modification_allowed(
    *,
    direction: Direction,
    initial_stop: Price,
    new_stop: Price,
) -> bool:
    """Un stop ne peut jamais s'eloigner de l'entree (RISK-014, sheet §34).

    LONG : le stop est sous l'entree ; l'abaisser augmente le risque -> refus.
    SHORT : le stop est au-dessus ; le monter augmente le risque -> refus.
    Maintien, rapprochement, break-even ou trailing restent permis.
    """
    if direction is Direction.LONG:
        return new_stop.value >= initial_stop.value
    return new_stop.value <= initial_stop.value
