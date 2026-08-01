"""Rendu Markdown lisible d'un rapport post-trade (PLAN section 104).

    « Generer en parallele un Markdown lisible pour dashboard. »

Rendu **deterministe** : memes donnees = meme texte, octet pour octet. Ce
n'est pas un detail de confort — c'est ce qui permet de diffuser deux
rapports pour voir ce qui a change, et de ne pas confondre une reformulation
avec une reevaluation.

Le rendu n'ajoute **aucun jugement** : il met en forme ce que l'agent
post-trade a produit et ce que les moteurs ont calcule.
"""

from decimal import Decimal

from domain.models import PostTradeReport, TradeClosureSnapshot


def _duration(seconds: int | None) -> str:
    if seconds is None:
        return "inconnue"
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min"


def _decimal(value: Decimal | None, *, suffix: str = "") -> str:
    return f"{value}{suffix}" if value is not None else "n/d"


def _bullets(title: str, items: list[str]) -> str:
    if not items:
        return f"**{title}** : rien de notable.\n"
    lines = "\n".join(f"- {item}" for item in items)
    return f"**{title}**\n\n{lines}\n"


def render_markdown(snapshot: TradeClosureSnapshot, report: PostTradeReport) -> str:
    """Rapport lisible d'un trade clos."""
    path = snapshot.price_path
    pnl = snapshot.realized_pnl

    header = (
        f"# Post-trade — {snapshot.pair} {snapshot.direction.value}\n\n"
        f"**{report.outcome.value}** · qualite de decision **{report.decision_quality}/100** · "
        f"R realise **{_decimal(path.realized_r)}**\n\n"
        f"| | |\n|---|---|\n"
        f"| Position | `{snapshot.position_id}` |\n"
        f"| Entree | {snapshot.entry} |\n"
        f"| Stop | {snapshot.stop or 'aucun'} |\n"
        f"| Objectif | {snapshot.target or 'aucun'} |\n"
        f"| Sortie | {snapshot.exit_price or 'n/d'} |\n"
        f"| PnL realise | {pnl if pnl else 'n/d'} |\n"
        f"| Duree | {_duration(path.time_in_trade_seconds)} |\n"
        f"| Motif de cloture | {snapshot.close_reason or 'n/d'} |\n"
        f"| Versions de strategie | F {snapshot.strategy_versions.fundamental} · "
        f"T {snapshot.strategy_versions.technical} · R {snapshot.strategy_versions.risk} |\n\n"
    )

    quality = (
        "## Qualite du processus\n\n"
        "Le resultat n'est pas le critere : un bon trade peut perdre.\n\n"
        f"| Dimension | Verdict |\n|---|---|\n"
        f"| Fondamental | {report.fundamental.value} |\n"
        f"| Technique | {report.technical.value} |\n"
        f"| Timing d'entree | {report.entry_timing.value} |\n"
        f"| Placement du stop | {report.stop_quality.value} |\n"
        f"| Placement de l'objectif | {report.target_quality.value} |\n"
        f"| Sizing | {report.sizing_quality.value} |\n"
        f"| Execution | {report.execution_quality.value} |\n\n"
    )

    excursions = (
        "## Chemin de prix\n\n"
        f"| | Valeur | En R | Atteint apres |\n|---|---|---|---|\n"
        f"| MAE | {_decimal(path.mae)} | {_decimal(path.mae_r)} | "
        f"{_duration(path.time_to_mae_seconds)} |\n"
        f"| MFE | {_decimal(path.mfe)} | {_decimal(path.mfe_r)} | "
        f"{_duration(path.time_to_mfe_seconds)} |\n\n"
    )
    if path.warnings:
        excursions += "> Reserves sur le chemin de prix : " + ", ".join(path.warnings) + "\n\n"

    timeline_rows = "\n".join(
        f"| {event.at.strftime('%Y-%m-%d %H:%M:%SZ')} | {event.kind} | {event.detail} |"
        for event in snapshot.timeline.events
    )
    timeline = f"## Chronologie\n\n| Instant | Jalon | Detail |\n|---|---|---|\n{timeline_rows}\n\n"
    if snapshot.timeline.warnings:
        timeline += "> Jalons manquants : " + ", ".join(snapshot.timeline.warnings) + "\n\n"

    analysis = (
        "## Analyse\n\n"
        + _bullets("Ce qui a fonctionne", report.what_worked)
        + "\n"
        + _bullets("Ce qui a echoue", report.what_failed)
        + "\n"
        + _bullets("Ce qui etait imprevisible", report.unpredictable_factors)
        + "\n"
        + _bullets("Lecons candidates", report.candidate_lessons)
    )

    footer = (
        "\n---\n\n"
        "> Une lecon candidate est une **observation**, jamais une regle : "
        "un trade isole ne modifie aucune strategie (SYSTEM-017).\n"
    )

    return header + quality + excursions + timeline + analysis + footer


__all__ = ["render_markdown"]
