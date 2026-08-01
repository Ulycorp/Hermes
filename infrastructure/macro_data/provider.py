"""Interface de la couche macro (MASTER section 8.2).

**Aucune source macro n'existe dans le systeme.** Ni le PLAN ni le MASTER ne
programment de phase pour en construire une : la phase 6 en definit le
contrat, pas l'alimentation.

Le fournisseur par defaut est `NullMacroDataProvider` : il leve
`MacroSourceUnavailable` pour toute demande. Ce choix est deliberement le
plus bruyant possible. L'alternative — un fournisseur « mock » rendant des
consensus et des surprises plausibles — serait dangereuse : Hermes ne peut
pas distinguer une donnee macro fabriquee d'une donnee reelle, et la
strategie fondamentale fait reposer toute sa lecture sur l'ecart au consensus
(strategie fondamentale section 10). Un chiffre invente deviendrait une these
de trade.

Les bougies mock de la phase 2 ne posent pas ce probleme : elles sont
declarees comme telles dans `Candle.source` et ne portent aucune semantique
economique.
"""

from datetime import datetime
from typing import Protocol

from domain.models import (
    CentralBankData,
    EconomicRelease,
    MacroSeriesPoint,
    RateObservation,
)


class MacroSourceUnavailable(Exception):
    """Aucune source macro n'est configuree pour cette demande."""

    def __init__(self, capability: str) -> None:
        super().__init__(f"aucune source macro configuree : {capability}")
        self.capability = capability


class MacroDataProvider(Protocol):
    """Source de donnees macro **point-in-time**.

    Contrat impose a toute implementation future :

    - `as_of` est une barriere : ne jamais rendre une donnee dont
      `published_at` est posterieur a `as_of` (invariant 10) ;
    - toute reponse porte sa `DataProvenance` complete ;
    - une revision est une **nouvelle** entree (`revision` incremente), jamais
      une mise a jour en place : le backtest doit pouvoir rejouer le millesime
      connu a l'instant simule.
    """

    @property
    def name(self) -> str: ...

    async def fetch_calendar(
        self,
        *,
        start: datetime,
        end: datetime,
        as_of: datetime,
        currencies: tuple[str, ...] = (),
    ) -> list[EconomicRelease]: ...

    async def fetch_release(
        self, release_id: str, *, as_of: datetime
    ) -> EconomicRelease | None: ...

    async def fetch_series(
        self, series_id: str, *, start: datetime, end: datetime, as_of: datetime
    ) -> list[MacroSeriesPoint]: ...

    async def fetch_rates(
        self, currency: str, *, curve: str, as_of: datetime
    ) -> list[RateObservation]: ...

    async def fetch_central_bank(
        self, currency: str, *, as_of: datetime
    ) -> CentralBankData | None: ...


class NullMacroDataProvider:
    """Fournisseur explicite « aucune source » (defaut du systeme)."""

    @property
    def name(self) -> str:
        return "none"

    async def fetch_calendar(
        self,
        *,
        start: datetime,
        end: datetime,
        as_of: datetime,
        currencies: tuple[str, ...] = (),
    ) -> list[EconomicRelease]:
        raise MacroSourceUnavailable("calendrier economique")

    async def fetch_release(self, release_id: str, *, as_of: datetime) -> EconomicRelease | None:
        raise MacroSourceUnavailable(f"publication {release_id}")

    async def fetch_series(
        self, series_id: str, *, start: datetime, end: datetime, as_of: datetime
    ) -> list[MacroSeriesPoint]:
        raise MacroSourceUnavailable(f"serie {series_id}")

    async def fetch_rates(
        self, currency: str, *, curve: str, as_of: datetime
    ) -> list[RateObservation]:
        raise MacroSourceUnavailable(f"courbe {curve} {currency}")

    async def fetch_central_bank(self, currency: str, *, as_of: datetime) -> CentralBankData | None:
        raise MacroSourceUnavailable(f"banque centrale {currency}")
