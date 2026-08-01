"""Configuration du moteur post-news (plan sections 10.1, 10.5 a 10.7).

Le cycle de la section 10.1 se lit directement dans les deux premiers
parametres :

    T+0  -> T+15   observation du spike, aucune lecture
    T+15 -> T+45   lecture de la reaction (devise + taux 2 ans)

Ce module ne contient **aucune duree de blackout** : le silence qui precede la
publication appartient au calendrier (`engines/calendar/config.py`), qui en
est la source de verite unique. Ici commence ce qui vient apres.

Les heures FOMC de lecture (decision, conference, reanalyse) sont en revanche
des jalons du protocole post-news et vivent donc ici — mais leur conversion
vers l'heure de Paris passe toujours par le calendrier, jamais par un
`ZoneInfo` local (critere de fin de la section 3.10). Le verrou d'entree USD
de 19h00 reste, lui, dans `TradingCalendarConfig` : c'est une interdiction
horaire, pas une etape de lecture.
"""

import hashlib
from datetime import time
from decimal import Decimal
from itertools import pairwise
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class PostNewsEngineConfig(BaseModel):
    """Parametres de lecture de la reaction et de construction du plan."""

    model_config = _FROZEN

    # --- Cycle d'observation (section 10.1) ------------------------------
    #: Duree pendant laquelle on regarde sans rien conclure. La premiere
    #: impulsion melange execution algorithmique et carnet vide : elle ne dit
    #: rien de l'interpretation du chiffre.
    spike_observation_minutes: int = Field(default=15, ge=1, le=240)
    #: Fin de la fenetre de lecture, comptee depuis la publication.
    reaction_window_minutes: int = Field(default=45, ge=2, le=480)

    # --- Lecture de la reaction (section 10.5) ---------------------------
    #: En deca de cette amplitude (en ATR d'avant publication), le marche n'a
    #: pas reagi : il n'y a pas de plan post-news a construire.
    min_amplitude_atr: Decimal = Field(default=Decimal("0.5"), gt=0)
    #: Mouvement de taux 2 ans en deca duquel on ne conclut rien. Sous ce
    #: seuil, le taux n'a pas bouge : ce n'est ni une confirmation ni une
    #: contradiction.
    contradiction_threshold_bp: Decimal = Field(default=Decimal("2"), gt=0)
    #: Part maximale du mouvement rendue pour parler d'un mouvement « tenu ».
    held_max_retracement_pct: Decimal = Field(default=Decimal("50"), gt=0, le=100)
    #: Periode de l'ATR de reference, calcule sur les bougies **anterieures**
    #: a la publication : mesurer le spike avec un ATR qu'il a lui-meme
    #: gonfle rendrait toute publication « normale ».
    atr_period: int = Field(default=14, ge=2, le=200)
    #: Nombre de bougies posterieures a l'evenement en dessous duquel la
    #: lecture est declaree degradee, puis absente.
    min_post_event_candles: int = Field(default=3, ge=1, le=100)

    # --- Niveaux et retest (section 10.6) --------------------------------
    #: Position du premier retest sur l'impulsion (0,5 = la moitie rendue).
    retest_retracement_ratio: Decimal = Field(default=Decimal("0.5"), gt=0, lt=1)
    #: Tolerance d'atteinte du retest, en ATR : un retest au pip pres
    #: n'existe pas, mais une tolerance large transformerait le niveau en zone
    #: molle.
    retest_tolerance_atr: Decimal = Field(default=Decimal("0.25"), gt=0)

    # --- Duree de vie du plan --------------------------------------------
    #: Au-dela, la publication n'explique plus le marche : le plan meurt
    #: plutot que de survivre a son contexte.
    plan_validity_hours: int = Field(default=6, ge=1, le=48)

    # --- Jalons FOMC (section 10.7), en heure de la place ------------------
    fomc_decision_local: time = time(20, 0)
    fomc_press_conference_local: time = time(20, 30)
    fomc_reanalysis_local: time = time(21, 0)

    @model_validator(mode="after")
    def _check_windows(self) -> Self:
        if self.spike_observation_minutes >= self.reaction_window_minutes:
            msg = (
                "fenetres post-news incoherentes : l'observation du spike "
                f"({self.spike_observation_minutes} min) doit preceder la fin de lecture "
                f"({self.reaction_window_minutes} min)"
            )
            raise ValueError(msg)
        milestones = (
            ("fomc_decision_local", self.fomc_decision_local),
            ("fomc_press_conference_local", self.fomc_press_conference_local),
            ("fomc_reanalysis_local", self.fomc_reanalysis_local),
        )
        for (left_name, left), (right_name, right) in pairwise(milestones):
            if left >= right:
                msg = f"jalons FOMC incoherents : {left_name} >= {right_name}"
                raise ValueError(msg)
        return self

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique, embarque dans les lectures."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_POSTNEWS_CONFIG = PostNewsEngineConfig()


__all__ = [
    "DEFAULT_POSTNEWS_CONFIG",
    "PostNewsEngineConfig",
]
