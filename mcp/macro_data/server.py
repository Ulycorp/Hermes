"""Macro Data MCP (MASTER section 8.2, PLAN section 69).

Treize outils en lecture seule, tous **point-in-time** : chaque appel porte une
barriere `as_of` et chaque reponse porte sa `DataProvenance` (source,
published_at, effective_at, retrieved_at, revision). C'est l'invariant 10
applique a la macro — un backtest doit voir le millesime connu a l'instant
simule, pas la valeur revisee.

Les quatre derniers outils (rendement 2 ans, repricing de courbes, pricing de
politique monetaire, calendrier tiere) servent le day trading : ils repondent
aux questions « le marche obligataire confirme-t-il ce que fait le prix ? » et
« que reste-t-il a pricer ? ». Le calendrier alimente en plus les fenetres de
silence, dont depend le hard gate de blackout.

Etat reel : **aucune source n'est branchee** (`NullMacroDataProvider`). Tous
les outils repondent `SOURCE_UNAVAILABLE`. C'est volontaire — voir
`infrastructure/macro_data/provider.py` : un consensus invente deviendrait
une these de trade, et un rendement 2 ans invente deviendrait une fausse
confirmation. Le contrat existe pour que la source, le jour ou elle sera
choisie, se branche sans toucher aux agents (backlog P6-005).
"""

from datetime import datetime, timedelta

from pydantic import BaseModel

from domain.clock import utc_now
from domain.models import (
    CentralBankData,
    EconomicRelease,
    MacroSeriesPoint,
    RateObservation,
)
from infrastructure.macro_data import MacroDataProvider, MacroSourceUnavailable
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec, source_unavailable
from mcp.macro_data.models import (
    CalendarQuery,
    CalendarWindow,
    CentralBankQuery,
    EventCalendarQuery,
    EventCalendarWindow,
    PolicyPricing,
    PolicyPricingQuery,
    RateCurve,
    RateQuery,
    RateRepricing,
    RateRepricingQuery,
    ReleaseField,
    ReleaseQuery,
    ReleaseValue,
    SeriesQuery,
    SeriesWindow,
    TwoYearYield,
    TwoYearYieldQuery,
)

SERVER_NAME = "macro-data"

#: La macro nourrit l'analyse fondamentale et la relecture ; ni le Technical
#: Agent ni l'Execution Gateway n'en ont besoin (moindre privilege).
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.FUNDAMENTAL_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
        Role.WATCHER,
    }
)


def _spec(
    name: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
) -> ToolSpec:
    return ToolSpec(
        name=name,
        server=SERVER_NAME,
        description=description,
        access=AccessLevel.READ,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=_READERS,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _spec(
        "get_economic_calendar",
        "Publications economiques prevues ou parues sur un intervalle, telles que connues a as_of.",
        CalendarQuery,
        CalendarWindow,
    ),
    _spec(
        "get_release",
        "Publication economique complete, dans son millesime connu a as_of.",
        ReleaseQuery,
        EconomicRelease,
    ),
    _spec(
        "get_consensus",
        "Consensus de marche avant publication.",
        ReleaseField,
        ReleaseValue,
    ),
    _spec(
        "get_previous",
        "Valeur precedente de l'indicateur.",
        ReleaseField,
        ReleaseValue,
    ),
    _spec(
        "get_actual",
        "Valeur publiee de l'indicateur.",
        ReleaseField,
        ReleaseValue,
    ),
    _spec(
        "get_revision",
        "Revision apportee a la valeur precedente.",
        ReleaseField,
        ReleaseValue,
    ),
    _spec(
        "get_rate_data",
        "Points de courbe de taux ou d'OIS d'une devise.",
        RateQuery,
        RateCurve,
    ),
    _spec(
        "get_central_bank_data",
        "Taux directeur, orientation et prochaine reunion d'une banque centrale.",
        CentralBankQuery,
        CentralBankData,
    ),
    _spec(
        "get_macro_series",
        "Serie macroeconomique sur un intervalle, en millesime point-in-time.",
        SeriesQuery,
        SeriesWindow,
    ),
    _spec(
        "get_two_year_yield",
        "Rendement souverain 2 ans d'une devise et son deplacement. "
        "Aucune source de taux n'est branchee.",
        TwoYearYieldQuery,
        TwoYearYield,
    ),
    _spec(
        "get_rate_repricing",
        "Deplacement des courbes de taux par devise sur une fenetre. "
        "Aucune source de taux n'est branchee.",
        RateRepricingQuery,
        RateRepricing,
    ),
    _spec(
        "get_policy_pricing",
        "Trajectoire de politique monetaire pricee par le marche. "
        "Aucune source de taux n'est branchee.",
        PolicyPricingQuery,
        PolicyPricing,
    ),
    _spec(
        "get_event_calendar",
        "Publications datees et tierees, dans la forme attendue par les blackouts. "
        "Aucune source de calendrier n'est branchee.",
        EventCalendarQuery,
        EventCalendarWindow,
    ),
)


def build_macro_data_server(provider: MacroDataProvider) -> MCPServer:
    """Assemble le serveur au-dessus d'un fournisseur macro."""

    async def get_economic_calendar(args: CalendarQuery) -> CalendarWindow:
        as_of = args.as_of or utc_now()
        try:
            releases = await provider.fetch_calendar(
                start=args.start,
                end=args.end,
                as_of=as_of,
                currencies=tuple(args.currencies),
            )
        except MacroSourceUnavailable as exc:
            raise _no_source(exc) from exc
        return CalendarWindow(start=args.start, end=args.end, as_of=as_of, releases=releases)

    async def _release_or_missing(release_id: str, as_of: datetime) -> EconomicRelease:
        try:
            release = await provider.fetch_release(release_id, as_of=as_of)
        except MacroSourceUnavailable as exc:
            raise _no_source(exc) from exc
        if release is None:
            raise source_unavailable(
                f"publication {release_id}",
                reason="publication inconnue de la source a cette date",
            )
        return release

    async def get_release(args: ReleaseQuery) -> EconomicRelease:
        return await _release_or_missing(args.release_id, args.as_of or utc_now())

    async def _field(args: ReleaseField, attribute: str) -> ReleaseValue:
        release = await _release_or_missing(args.release_id, args.as_of or utc_now())
        return ReleaseValue(
            release_id=release.release_id,
            indicator=release.indicator,
            field=attribute,
            value=getattr(release, attribute),
            unit=release.unit,
            provenance=release.provenance,
        )

    async def get_consensus(args: ReleaseField) -> ReleaseValue:
        return await _field(args, "consensus")

    async def get_previous(args: ReleaseField) -> ReleaseValue:
        return await _field(args, "previous")

    async def get_actual(args: ReleaseField) -> ReleaseValue:
        return await _field(args, "actual")

    async def get_revision(args: ReleaseField) -> ReleaseValue:
        return await _field(args, "previous_revision")

    async def get_rate_data(args: RateQuery) -> RateCurve:
        as_of = args.as_of or utc_now()
        try:
            points: list[RateObservation] = await provider.fetch_rates(
                args.currency, curve=args.curve, as_of=as_of
            )
        except MacroSourceUnavailable as exc:
            raise _no_source(exc) from exc
        return RateCurve(currency=args.currency, curve=args.curve, as_of=as_of, points=points)

    async def get_central_bank_data(args: CentralBankQuery) -> CentralBankData:
        as_of = args.as_of or utc_now()
        try:
            data = await provider.fetch_central_bank(args.currency, as_of=as_of)
        except MacroSourceUnavailable as exc:
            raise _no_source(exc) from exc
        if data is None:
            raise source_unavailable(
                f"banque centrale {args.currency}",
                reason="devise inconnue de la source",
            )
        return data

    async def get_macro_series(args: SeriesQuery) -> SeriesWindow:
        as_of = args.as_of or utc_now()
        start = args.start or (as_of - timedelta(days=365))
        try:
            points: list[MacroSeriesPoint] = await provider.fetch_series(
                args.series_id, start=start, end=args.end or as_of, as_of=as_of
            )
        except MacroSourceUnavailable as exc:
            raise _no_source(exc) from exc
        return SeriesWindow(series_id=args.series_id, as_of=as_of, points=points)

    async def get_two_year_yield(args: TwoYearYieldQuery) -> TwoYearYield:
        raise _unwired(f"rendement 2 ans {args.currency}")

    async def get_rate_repricing(args: RateRepricingQuery) -> RateRepricing:
        scope = ", ".join(args.currencies) if args.currencies else "toutes devises"
        raise _unwired(f"repricing de taux ({scope})")

    async def get_policy_pricing(args: PolicyPricingQuery) -> PolicyPricing:
        raise _unwired(f"pricing de politique monetaire {args.currency}")

    async def get_event_calendar(args: EventCalendarQuery) -> EventCalendarWindow:
        raise _unwired(f"calendrier d'evenements du {args.start.date()} au {args.end.date()}")

    handlers: dict[str, Handler] = {
        "get_economic_calendar": get_economic_calendar,
        "get_release": get_release,
        "get_consensus": get_consensus,
        "get_previous": get_previous,
        "get_actual": get_actual,
        "get_revision": get_revision,
        "get_rate_data": get_rate_data,
        "get_central_bank_data": get_central_bank_data,
        "get_macro_series": get_macro_series,
        "get_two_year_yield": get_two_year_yield,
        "get_rate_repricing": get_rate_repricing,
        "get_policy_pricing": get_policy_pricing,
        "get_event_calendar": get_event_calendar,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _no_source(exc: MacroSourceUnavailable) -> Exception:
    return source_unavailable(
        exc.capability,
        reason=(
            "aucune source macro n'est branchee ; le contrat existe, "
            "l'alimentation reste a choisir (backlog P6-005)"
        ),
    )


def _unwired(capability: str) -> Exception:
    """Capacite pour laquelle il n'existe meme pas de methode de fournisseur.

    Les neuf outils historiques passent par `MacroDataProvider`, dont
    l'implementation nulle refuse. Les quatre capacites taux et calendrier
    n'ont pas encore de methode du tout : le refus est donc prononce ici, au
    plus pres de l'outil. La difference est invisible de l'appelant — meme
    code, meme absence de valeur inventee — et disparaitra le jour ou une
    source sera choisie.

    Fabriquer un rendement 2 ans plausible serait la faute la plus couteuse du
    systeme : la strategie s'en sert precisement pour detecter qu'elle a mal
    interprete une publication.
    """
    return source_unavailable(
        capability,
        reason=(
            "aucune source de taux ni de calendrier macro n'est branchee ; "
            "le contrat existe pour que la source se branche sans toucher aux "
            "agents (backlog P6-005)"
        ),
    )
