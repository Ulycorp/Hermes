"""Exporte les contrats JSON versionnes depuis les modeles Pydantic.

MASTER section 29 : les echanges importants reposent sur des schemas
versionnes, valides strictement en entree et en sortie. Les modeles Pydantic
en sont la source unique ; ce script en derive les fichiers `schemas/*.json`.

Usage :
    python scripts/export_schemas.py           # (re)genere schemas/
    python scripts/export_schemas.py --check   # echoue si desynchronise (CI)
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Final

from pydantic import BaseModel

from domain.models import (
    AgentRunResult,
    ApprovalToken,
    BrokerPosition,
    Candle,
    CentralBankData,
    ComponentHealth,
    DataProvenance,
    EconomicRelease,
    EventEnvelope,
    ExecutionRequest,
    ExecutionResult,
    FundamentalAnalysis,
    HealthStatus,
    HermesDecision,
    InstrumentMetadata,
    Lesson,
    MacroSeriesPoint,
    Money,
    ObstacleReport,
    Order,
    PortfolioAssessment,
    Position,
    PostTradeReport,
    RateObservation,
    ReconciliationReport,
    ReviewReport,
    RiskEvaluation,
    RiskState,
    Setup,
    StrategyVersion,
    TechnicalAnalysis,
    TechnicalSnapshot,
    TradeProposal,
    TradingSafety,
    WatchCondition,
    Zone,
    ZoneMap,
)

SCHEMA_DIR: Final = Path(__file__).resolve().parent.parent / "schemas"

#: Contrats exportes. Ajouter ici tout nouveau contrat d'echange.
EXPORTED_MODELS: Final[dict[str, type[BaseModel]]] = {
    "agent_run_result": AgentRunResult,
    "approval_token": ApprovalToken,
    "broker_position": BrokerPosition,
    "candle": Candle,
    "central_bank_data": CentralBankData,
    "component_health": ComponentHealth,
    "data_provenance": DataProvenance,
    "economic_release": EconomicRelease,
    "event_envelope": EventEnvelope,
    "execution_request": ExecutionRequest,
    "execution_result": ExecutionResult,
    "fundamental_analysis": FundamentalAnalysis,
    "health_status": HealthStatus,
    "hermes_decision": HermesDecision,
    "instrument_metadata": InstrumentMetadata,
    "lesson": Lesson,
    "macro_series_point": MacroSeriesPoint,
    "money": Money,
    "obstacle_report": ObstacleReport,
    "order": Order,
    "portfolio_assessment": PortfolioAssessment,
    "position": Position,
    "post_trade_report": PostTradeReport,
    "rate_observation": RateObservation,
    "reconciliation_report": ReconciliationReport,
    "review_report": ReviewReport,
    "risk_evaluation": RiskEvaluation,
    "risk_state": RiskState,
    "setup": Setup,
    "trade_proposal": TradeProposal,
    "strategy_version": StrategyVersion,
    "technical_analysis": TechnicalAnalysis,
    "technical_snapshot": TechnicalSnapshot,
    "trading_safety": TradingSafety,
    "watch_condition": WatchCondition,
    "zone": Zone,
    "zone_map": ZoneMap,
}


def render(model: type[BaseModel]) -> str:
    """Rend un schema JSON stable (indente, cles triees, saut de ligne final)."""
    schema = model.model_json_schema()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_all(target_dir: Path) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, model in EXPORTED_MODELS.items():
        path = target_dir / f"{name}.schema.json"
        path.write_text(render(model), encoding="utf-8")
        written.append(path)
    return written


def find_outdated(target_dir: Path) -> list[str]:
    """Retourne les noms de contrats absents ou desynchronises."""
    outdated: list[str] = []
    for name, model in EXPORTED_MODELS.items():
        path = target_dir / f"{name}.schema.json"
        if not path.exists() or path.read_text(encoding="utf-8") != render(model):
            outdated.append(name)
    return outdated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verifie que schemas/ est a jour sans rien ecrire",
    )
    args = parser.parse_args()

    if args.check:
        outdated = find_outdated(SCHEMA_DIR)
        if outdated:
            print("Schemas desynchronises :", ", ".join(sorted(outdated)))
            print("Executer : python scripts/export_schemas.py")
            return 1
        print(f"{len(EXPORTED_MODELS)} schemas a jour.")
        return 0

    written = write_all(SCHEMA_DIR)
    print(f"{len(written)} schemas ecrits dans {SCHEMA_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
