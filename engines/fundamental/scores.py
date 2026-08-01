"""Scores par devise, decroissance et scores relatifs (plan sections 6.3 a 6.5).

    decayed = initial_score * exp(-decay_lambda * elapsed_hours)
    decay_lambda = ln(2) / demi-vie

Tout est calcule en `Decimal` — `Decimal.ln()` et `Decimal.exp()`, jamais
`math.exp()`. Ce n'est pas un exces de zele : la decroissance est appliquee a
chaque reveil d'Hermes sur des scores persistes, et une derive de flottant
rendrait un score legerement different selon la machine qui l'a recalcule.
Deux journees ne seraient plus comparables statistiquement.

Trois regles de fond, toutes issues du document :

- le score relatif est la seule lecture valable : `PairScore(A/B) = Score(A) -
  Score(B)` (fondamentale section 17). Un score absolu eleve ne dit rien ;
- le **delta** est ce qui est tradable, pas le niveau (section 6.4) : « un
  PairScore inchange depuis 3 jours n'est plus une information » ;
- un delta inconnu vaut `None`, jamais zero. Zero affirmerait « le score n'a
  pas bouge », ce qui est une information ; l'absence de mesure precedente
  n'en est pas une.

Aucune horloge murale : l'instant d'evaluation est toujours un parametre.
"""

from datetime import datetime
from decimal import Decimal, localcontext

from domain.clock import ensure_utc
from domain.models.fundamental import CurrencyIntradayScore
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

#: Precision de travail de la decroissance. Fixee explicitement pour que le
#: resultat ne depende pas du contexte decimal ambiant du processus appelant.
_DECAY_PRECISION = 28

#: Quantum du resultat. Arrondir a un pas connu rend les scores decrus
#: comparables et stockables sans surprise ; la precision reste tres au-dela de
#: ce qu'un score borne a 100 exige.
_DECAY_QUANTUM = Decimal("1E-12")

_SECONDS_PER_HOUR = Decimal(3600)
_MICROSECONDS_PER_HOUR = Decimal(3_600_000_000)


def elapsed_hours(since: datetime, until: datetime) -> Decimal:
    """Duree en heures entre deux instants, en `Decimal` exact.

    Passe par les composantes du `timedelta` plutot que par `total_seconds()`,
    qui rend un `float` : reconvertir ce flottant en `Decimal` reintroduirait
    exactement l'imprecision que le reste du module evite.
    """
    delta = ensure_utc(until) - ensure_utc(since)
    return (
        Decimal(delta.days) * 24
        + Decimal(delta.seconds) / _SECONDS_PER_HOUR
        + Decimal(delta.microseconds) / _MICROSECONDS_PER_HOUR
    )


def decay(initial: Decimal, *, half_life_hours: Decimal, elapsed_hours: Decimal) -> Decimal:
    """Decroissance exponentielle d'un score (section 6.5).

    Un `elapsed_hours` negatif est refuse : il signifierait qu'on evalue un
    score avant qu'il n'ait ete calcule, c'est-a-dire un look-ahead (invariant
    10 du systeme). Mieux vaut echouer bruyamment que rendre un score gonfle.
    """
    if half_life_hours <= 0:
        msg = f"demi-vie invalide : {half_life_hours} (doit etre strictement positive)"
        raise ValueError(msg)
    if elapsed_hours < 0:
        msg = f"duree ecoulee negative : {elapsed_hours} (look-ahead refuse)"
        raise ValueError(msg)
    if initial == 0 or elapsed_hours == 0:
        return initial

    with localcontext() as ctx:
        ctx.prec = _DECAY_PRECISION
        decay_lambda = Decimal(2).ln() / half_life_hours
        factor = (-decay_lambda * elapsed_hours).exp()
        return (initial * factor).quantize(_DECAY_QUANTUM)


def apply_decay(
    score: CurrencyIntradayScore,
    *,
    at: datetime,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> CurrencyIntradayScore:
    """Applique la decroissance des deux horizons a l'instant `at`.

    Toujours recalculee depuis `computed_at` et les valeurs **brutes**, jamais
    depuis un score deja decru : appeler cette fonction deux fois de suite rend
    le meme resultat au lieu de decroitre deux fois.

    Les deltas ne sont pas touches. Un delta est l'observation d'une variation
    entre deux mesures, pas un stock qui s'evapore : le faire decroitre
    effacerait progressivement la seule information que la section 6.4 declare
    tradable.
    """
    hours = elapsed_hours(score.computed_at, at)
    return score.model_copy(
        update={
            "decayed_at": ensure_utc(at),
            "event_score_decayed": decay(
                score.event_score,
                half_life_hours=config.event_half_life_hours,
                elapsed_hours=hours,
            ),
            "tactical_score_decayed": decay(
                score.tactical_score,
                half_life_hours=config.tactical_half_life_hours,
                elapsed_hours=hours,
            ),
        }
    )


def effective_score(
    score: CurrencyIntradayScore,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> Decimal:
    """Score utilisable d'une devise : moteur principal + modulateur.

    Le tactique entre pondere, jamais a parite : la section 6.3 en fait un
    modulateur et non un moteur. Le poids est configurable et documente comme
    un point de depart, pas comme une regle metier.
    """
    return (
        score.current_event_score + config.tactical_modulation_weight * score.current_tactical_score
    )


def _assert_distinct(base: CurrencyIntradayScore, quote: CurrencyIntradayScore) -> None:
    if base.currency == quote.currency:
        msg = f"score relatif impossible : deux fois la meme devise ({base.currency})"
        raise ValueError(msg)


def pair_score(
    base: CurrencyIntradayScore,
    quote: CurrencyIntradayScore,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> Decimal:
    """Score relatif de la paire : `Score(base) - Score(quote)`.

    Regle fondamentale du document (section 17) : l'analyse fondamentale du
    Forex est toujours relative. Un EUR fort face a un USD tout aussi fort ne
    produit aucune divergence, donc aucun trade.
    """
    _assert_distinct(base, quote)
    return effective_score(base, config=config) - effective_score(quote, config=config)


def pair_event_score(base: CurrencyIntradayScore, quote: CurrencyIntradayScore) -> Decimal:
    """Score relatif evenementiel seul : le moteur principal du jour."""
    _assert_distinct(base, quote)
    return base.current_event_score - quote.current_event_score


def pair_tactical_score(base: CurrencyIntradayScore, quote: CurrencyIntradayScore) -> Decimal:
    """Score relatif tactique seul : le modulateur, sur une semaine."""
    _assert_distinct(base, quote)
    return base.current_tactical_score - quote.current_tactical_score


def delta(previous: Decimal | None, current: Decimal | None) -> Decimal | None:
    """Variation entre deux mesures, `None` si l'une des deux manque.

    Ne jamais rendre zero faute de mesure precedente : zero signifie « le score
    n'a pas bouge », ce qui est precisement le verdict de la section 6.4 sur
    une information perimee. Confondre les deux ferait passer une donnee
    absente pour une donnee stable.
    """
    if previous is None or current is None:
        return None
    return current - previous


def pair_score_delta(
    previous_base: CurrencyIntradayScore | None,
    previous_quote: CurrencyIntradayScore | None,
    current_base: CurrencyIntradayScore,
    current_quote: CurrencyIntradayScore,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> Decimal | None:
    """Variation du score relatif depuis la veille (`pair_score_delta`).

    `None` des qu'une des deux mesures precedentes manque : un delta relatif
    calcule sur une seule jambe serait faux, pas approximatif.
    """
    if previous_base is None or previous_quote is None:
        return None
    return delta(
        pair_score(previous_base, previous_quote, config=config),
        pair_score(current_base, current_quote, config=config),
    )


def with_deltas(
    previous: CurrencyIntradayScore | None,
    current: CurrencyIntradayScore,
) -> CurrencyIntradayScore:
    """Renseigne les deltas de `current` a partir de la mesure precedente.

    Compare les valeurs **brutes** a `computed_at`, pas les valeurs decrues :
    sinon le delta melangerait deux effets, l'arrivee d'information nouvelle et
    le simple ecoulement du temps.
    """
    if previous is None:
        return current
    if previous.currency != current.currency:
        msg = f"deltas impossibles : {previous.currency} puis {current.currency}"
        raise ValueError(msg)
    return current.model_copy(
        update={
            "event_score_delta": delta(previous.event_score, current.event_score),
            "tactical_score_delta": delta(previous.tactical_score, current.tactical_score),
        }
    )


def is_stale_information(value: Decimal | None, *, threshold: Decimal) -> bool | None:
    """Le score a-t-il cesse de porter une information ? (section 6.4)

    > un score eleve mais inchange depuis plusieurs jours
    > -> pas d'information nouvelle

    Trois reponses, pas deux : `True` (variation sous le seuil, donc rien de
    neuf), `False` (variation significative, potentiellement tradable) et
    `None` quand le delta est inconnu. `None` n'est pas `False` : repondre
    « information fraiche » sans mesure precedente serait exactement le genre
    d'affirmation inventee que le systeme interdit.
    """
    if value is None:
        return None
    if threshold < 0:
        msg = f"seuil de delta negatif : {threshold}"
        raise ValueError(msg)
    return abs(value) < threshold


__all__ = [
    "apply_decay",
    "decay",
    "delta",
    "effective_score",
    "elapsed_hours",
    "is_stale_information",
    "pair_event_score",
    "pair_score",
    "pair_score_delta",
    "pair_tactical_score",
    "with_deltas",
]
