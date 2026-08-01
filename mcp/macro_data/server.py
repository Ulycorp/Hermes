"""Macro Data MCP (MASTER section 8.2, PLAN section 69).

Neuf outils en lecture seule, tous **point-in-time** : chaque appel porte une
barriere `as_of` et chaque reponse porte sa `DataProvenance` (source,
published_at, effective_at, retrieved_at, revision). C'est l'invariant 10
applique a la macro — un backtest doit voir le millesime connu a l'instant
simule, pas la valeur revisee.

Etat reel : **aucune source n'est branchee** (`NullMacroDataProvider`). Tous
les outils repondent `SOURCE_UNAVAILABLE`. C'est volontaire — voir
`infrastructure/macro_data/provider.py` : un consensus invente deviendrait
une these de trade. Le contrat existe pour que la source, le jour ou elle
sera choisie, se branche sans toucher aux agents (backlog P6-005).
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
    RateCurve,
    RateQuery,
    ReleaseField,
    ReleaseQuery,
    ReleaseValue,
    SeriesQuery,
    SeriesWindow,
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
