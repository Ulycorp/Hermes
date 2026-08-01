"""Contrats du protocole post-news (plan sections 10.4, 10.5 et 10.6).

    « Hermes ne trade jamais le spike. » (section 10.1)

Le calendrier possede deja le silence qui precede la publication ; ces
contrats portent ce qui vient **apres** : ce que le marche a repondu, quels
niveaux la publication a laisses, et ce que le plan devient.

Trois proprietes structurelles :

1. **Une reaction non observee n'affirme rien.** `amplitude`, `held`,
   `retracement_pct` et `contradiction` sont optionnels : `None` signifie
   « non mesurable », jamais « zero » ni « non ». Une source de taux absente
   rend `contradiction = None` — traiter cette absence comme « pas de
   contradiction » reviendrait a fabriquer une confirmation.
2. **`READY` est le seul etat executable, et il est contraint a la
   construction.** Un plan `READY` sans reaction, sans niveaux, sans setup
   autorise ou sans invalidation est refuse par le modele. La garantie
   « aucun spike ne peut etre execute » (critere de fin 10.8) ne repose donc
   pas seulement sur la machine d'etat.
3. **`direction_currency` se deduit de `direction_pair`** et du cote de la
   devise dans la paire ; l'incoherence est refusee plutot que corrigee, elle
   ne peut venir que d'un cablage faux.
"""

from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import Field, model_validator

from domain.enums import (
    DataQualityStatus,
    Direction,
    DriverType,
    IntradaySetupType,
    PostNewsState,
)
from domain.models.common import (
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Pair,
    Price,
    UtcDatetime,
)

#: Etats dans lesquels le plan promet un retest a surveiller : ils exigent
#: donc un niveau, un setup autorise et une invalidation.
_PLANNED_STATES = frozenset({PostNewsState.WAIT_TECHNICAL_RETEST, PostNewsState.READY})


class MarketReaction(DomainEntity):
    """Lecture de la reaction du marche a une publication (section 10.5).

    Mesuree sur la fenetre T+15 -> T+45, jamais sur le spike lui-meme : la
    premiere impulsion melange execution algorithmique et liquidite absente,
    elle ne dit rien de l'interpretation.

    `contradiction` porte la regle centrale du document : « si la reaction du
    taux contredit la lecture du prix, traiter cela comme un signal de mauvaise
    interpretation ». Le taux **infirme**, il ne confirme pas : c'est pourquoi
    son absence (`None`) n'est pas une contradiction, alors que son opposition
    (`True`) suffit a bloquer le plan.

    `surprise_proxy` implemente « la reaction sert d'estimation de surprise si
    le consensus fiable manque » : la reaction observee devient l'estimateur,
    exprimee en unites d'ATR pour etre comparable d'une paire a l'autre. Elle
    n'est jamais presentee comme un consensus — `quality` dit a quel point la
    lecture est degradee.
    """

    event_id: str = Field(min_length=1)
    currency: CurrencyCode
    pair: Pair
    #: Sens du mouvement de la devise impactee (`LONG` = elle s'apprecie).
    direction_currency: Direction | None = None
    direction_pair: Direction | None = None
    #: Variation du rendement 2 ans de `currency`, en points de base.
    #: `None` = source de taux indisponible, ce qui n'est pas « pas de
    #: mouvement » (invariant central : jamais 0 a la place d'inconnu).
    two_year_yield_move_bp: FiniteDecimal | None = None
    #: Amplitude du mouvement en unites de cotation, depuis le dernier prix
    #: connu avant la publication. `None` = rien d'observable.
    amplitude: FiniteDecimal | None = Field(default=None, ge=0)
    #: Amplitude rapportee a l'ATR d'avant publication (voir `surprise_proxy`).
    amplitude_atr: FiniteDecimal | None = Field(default=None, ge=0)
    #: Le mouvement tient-il en fin de fenetre ? `None` = indeterminable.
    held: bool | None = None
    #: Part du mouvement rendue, en pourcentage. Au-dela de 100, le marche a
    #: efface l'impulsion et l'a prolongee en sens inverse.
    retracement_pct: FiniteDecimal | None = Field(default=None, ge=0)
    #: `True` = le taux contredit le prix, `False` = pas de contradiction
    #: constatee, `None` = non jugeable faute de donnee de taux.
    contradiction: bool | None = None
    #: Estimateur de surprise signe (positif = devise appreciee), en ATR.
    surprise_proxy: FiniteDecimal | None = None
    observed_from: UtcDatetime
    observed_to: UtcDatetime
    quality: DataQualityStatus = DataQualityStatus.FRESH

    @model_validator(mode="after")
    def _check_observation(self) -> Self:
        if self.currency not in self.pair.currencies:
            msg = f"reaction invalide : {self.currency} n'appartient pas a {self.pair}"
            raise ValueError(msg)
        if self.observed_to <= self.observed_from:
            msg = "reaction invalide : la fin d'observation doit suivre le debut"
            raise ValueError(msg)
        if (self.amplitude is None) is not (self.quality is DataQualityStatus.MISSING):
            msg = "reaction invalide : amplitude absente si et seulement si quality=MISSING"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_directions(self) -> Self:
        """Une lecture directionnelle sans direction est un mensonge poli."""
        if self.amplitude is None and self.direction_pair is not None:
            msg = "reaction invalide : direction annoncee sans amplitude mesuree"
            raise ValueError(msg)
        if self.direction_pair is None:
            derived = (
                self.direction_currency,
                self.held,
                self.retracement_pct,
                self.surprise_proxy,
            )
            if any(value is not None for value in derived):
                msg = "reaction invalide : mesures directionnelles sans direction de paire"
                raise ValueError(msg)
            return self
        expected = (
            self.direction_pair if self.currency == self.pair.base else self.direction_pair.opposite
        )
        if self.direction_currency is not expected:
            msg = (
                f"reaction incoherente : {self.currency} devrait etre {expected.value} "
                f"quand {self.pair} va {self.direction_pair.value}"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_contradiction(self) -> Self:
        if self.two_year_yield_move_bp is None and self.contradiction is not None:
            msg = "reaction invalide : contradiction jugee sans mouvement de taux"
            raise ValueError(msg)
        if self.surprise_proxy is not None and self.direction_currency is not None:
            positive = self.surprise_proxy > 0
            appreciating = self.direction_currency is Direction.LONG
            if self.surprise_proxy != 0 and positive is not appreciating:
                msg = "reaction invalide : signe de la surprise oppose a la direction devise"
                raise ValueError(msg)
        return self

    @property
    def is_observed(self) -> bool:
        """Vrai si quelque chose a reellement ete mesure."""
        return self.quality is not DataQualityStatus.MISSING

    @property
    def contradicts_price(self) -> bool:
        """Contradiction **constatee**. `None` (non jugeable) repond `False`.

        A n'utiliser que la ou l'inconnu ne doit pas bloquer ; la ou il doit
        bloquer, tester `reaction.contradiction is not False`.
        """
        return self.contradiction is True


class PostNewsLevels(DomainEntity):
    """Niveaux laisses par la publication (section 10.6).

    `impulse_origin` est le dernier prix connu **avant** la publication : c'est
    lui qui donne son sens a l'impulsion, et c'est autour de son retracement
    que se situe le retest exploitable. Les extremes sont mesures sur la
    fenetre d'observation, jamais extrapoles : sans bougies posterieures a
    l'evenement, le moteur ne rend aucun niveau.
    """

    event_id: str = Field(min_length=1)
    pair: Pair
    post_news_high: Price
    post_news_low: Price
    impulse_origin: Price
    #: Retracement de l'impulsion ou un retest est exploitable. `None` quand
    #: l'impulsion n'a pas de sens net (mouvement symetrique).
    first_retest_level: Price | None = None
    computed_at: UtcDatetime

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.post_news_low.value > self.post_news_high.value:
            msg = "niveaux invalides : le plus bas depasse le plus haut"
            raise ValueError(msg)
        if self.first_retest_level is None:
            return self
        # L'origine peut sortir du range post-news sur un gap : les bornes du
        # retest se prennent donc sur l'union range + origine.
        low = min(self.post_news_low.value, self.impulse_origin.value)
        high = max(self.post_news_high.value, self.impulse_origin.value)
        if not low <= self.first_retest_level.value <= high:
            msg = "niveaux invalides : le retest tombe hors de l'impulsion"
            raise ValueError(msg)
        return self

    @property
    def range_size(self) -> Decimal:
        return self.post_news_high.value - self.post_news_low.value


class PostNewsPlan(DomainEntity):
    """Plan post-news et son etat (sections 10.4 et 10.7).

    Le plan est l'objet qui porte le droit d'executer, et il ne l'accorde que
    dans l'etat `READY`. Les invariants ci-dessous rendent un `READY` creux
    impossible a construire : sans reaction lue, sans niveaux, sans setup
    autorise et sans invalidation, l'objet est refuse.

    `notes` accumule la trace des transitions : c'est ce qui permet, des mois
    plus tard, de savoir pourquoi un plan est mort sans jamais devenir
    executable.
    """

    event_id: str = Field(min_length=1)
    pair: Pair
    event_at: UtcDatetime
    state: PostNewsState = PostNewsState.PRE_EVENT_BLACKOUT
    reaction: MarketReaction | None = None
    levels: PostNewsLevels | None = None
    #: Driver du jour revise a la lumiere de la publication (section 10.1).
    updated_driver: DriverType | None = None
    allowed_setups: tuple[IntradaySetupType, ...] = ()
    invalidation: str = ""
    valid_until: UtcDatetime
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_scope(self) -> Self:
        if self.valid_until <= self.event_at:
            msg = "plan post-news invalide : validite expiree avant la publication"
            raise ValueError(msg)
        for label, attached in (("reaction", self.reaction), ("niveaux", self.levels)):
            if attached is None:
                continue
            if attached.event_id != self.event_id or attached.pair != self.pair:
                msg = (
                    f"plan post-news incoherent : {label} rattache a un autre "
                    "evenement ou a une autre paire"
                )
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_executability(self) -> Self:
        """Un plan qui promet un retest doit dire lequel, et ou il meurt."""
        if self.state not in _PLANNED_STATES:
            return self
        if self.levels is None:
            msg = f"plan {self.state.value} invalide : aucun niveau a retester"
            raise ValueError(msg)
        if not self.allowed_setups:
            msg = f"plan {self.state.value} invalide : aucun setup autorise"
            raise ValueError(msg)
        if not self.invalidation.strip():
            msg = f"plan {self.state.value} invalide : invalidation absente"
            raise ValueError(msg)
        if self.state is PostNewsState.READY and self.reaction is None:
            msg = "plan READY invalide : aucune reaction lue"
            raise ValueError(msg)
        return self

    @property
    def is_executable(self) -> bool:
        """Seul `READY` autorise une entree — voir `engines.postnews.can_execute`."""
        return self.state is PostNewsState.READY

    def is_expired(self, at: datetime) -> bool:
        return self.state is PostNewsState.EXPIRED or at >= self.valid_until


__all__ = [
    "MarketReaction",
    "PostNewsLevels",
    "PostNewsPlan",
]
