"""Contrats de sortie des agents analystes (PLAN section 83, MASTER section 4).

    « Tous les analystes retournent : summary, facts, interpretations, risks,
      confidence, recommendation, sources. Distinction obligatoire :
      fact / inference / hypothesis. »

Ces schemas sont la frontiere entre les LLM et le reste du systeme : un agent
repond dans ce format ou son execution est `ANALYSIS_INCOMPLETE` — jamais un
texte libre interprete au juge (PLAN section 151). Les prompts d'agents
dependent de ces schemas, pas de texte informel (PLAN section 139).

Aucun de ces objets n'est une decision : ce sont des recommandations, et
elles reviennent toutes a Hermes (invariant 1).
"""

from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import (
    AgentRunStatus,
    AnalysisQuality,
    Direction,
    EntryTimingQuality,
    ExecutionQuality,
    FundamentalBias,
    ReviewSeverity,
    SizingQuality,
    StatementKind,
    StopQuality,
    TargetQuality,
    TechnicalVerdict,
    TradeOutcome,
)
from domain.models.common import (
    SCHEMA_VERSION,
    Confidence,
    FiniteDecimal,
    Pair,
    Price,
    Score,
    SemVer,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class AnalystStatement(BaseModel):
    """Enonce type d'un rapport : sa nature est obligatoire (PLAN section 83)."""

    model_config = _FROZEN

    kind: StatementKind
    text: str = Field(min_length=1)
    #: Provenance de l'enonce (outil MCP, publication, calcul). Obligatoire
    #: pour un FACT : un fait sans source est une hypothese mal etiquetee.
    source: str | None = None

    @model_validator(mode="after")
    def _fact_requires_source(self) -> Self:
        if self.kind is StatementKind.FACT and not self.source:
            msg = "un FACT sans source est une hypothese mal etiquetee (PLAN section 83)"
            raise ValueError(msg)
        return self


class AnalystReport(BaseModel):
    """Socle commun des rapports d'analystes (PLAN section 83)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: SemVer = SCHEMA_VERSION
    report_id: UUID = Field(default_factory=uuid4)
    agent: str = Field(min_length=1)
    pair: Pair | None = None
    as_of: UtcDatetime
    summary: str = Field(min_length=1)
    facts: list[AnalystStatement] = Field(default_factory=list)
    interpretations: list[AnalystStatement] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    confidence: Confidence
    recommendation: str = Field(min_length=1)
    #: Outils et donnees consultes (tracabilite, MASTER section 25).
    sources: list[str] = Field(default_factory=list)


class FundamentalAnalysis(AnalystReport):
    """Sortie du Fundamental Agent (MASTER section 4.1)."""

    bias: FundamentalBias
    #: Score fondamental relatif de la paire, 0-100 (fondamentale section 17).
    score: Score
    drivers: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    next_refresh_triggers: list[str] = Field(default_factory=list)


class TechnicalAnalysis(AnalystReport):
    """Sortie du Technical Agent (MASTER section 4.2).

    Les valeurs chiffrees proviennent du Technical MCP, jamais d'un calcul
    du LLM (TECH : « il appelle le MCP technique », PLAN section 84).
    """

    verdict: TechnicalVerdict
    direction: Direction | None = None
    entry: Price | None = None
    stop: Price | None = None
    target: Price | None = None
    rr: FiniteDecimal | None = None
    #: Score technique 0-100 (strategie technique section 21).
    score: Score | None = None
    #: IDs des hard gates verifies (TECH-031..041) et leur verdict.
    gates_checked: dict[str, bool] = Field(default_factory=dict)
    setup_type: str | None = None


class PortfolioAssessment(AnalystReport):
    """Sortie du Portfolio Agent (MASTER section 4.3).

    Les chiffres proviennent du Portfolio MCP — « ne raisonne pas sur des
    positions memorisees conversationnellement » (PLAN section 85).
    """

    open_positions: int = Field(ge=0)
    #: Exposition nette par devise, telle que lue du Portfolio MCP.
    currency_exposure: dict[str, FiniteDecimal] = Field(default_factory=dict)
    concentration_notes: list[str] = Field(default_factory=list)
    competing_opportunities: list[str] = Field(default_factory=list)


class ReviewFinding(BaseModel):
    """Objection du Review Agent (MASTER section 4.4)."""

    model_config = _FROZEN

    severity: ReviewSeverity
    topic: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    #: Regle metier concernee, si identifiable (TECH-xxx, RISK-xxx...).
    rule_id: str | None = None


class ReviewReport(AnalystReport):
    """Sortie du Review Agent : adversarial sans inventer d'objections."""

    findings: list[ReviewFinding] = Field(default_factory=list)

    @property
    def blocking(self) -> list[ReviewFinding]:
        return [f for f in self.findings if f.severity is ReviewSeverity.BLOCKING]


class PostTradeAnalysis(AnalystReport):
    """Sortie du Post-Trade Agent (MASTER section 4.5, PLAN section 103).

    Juge le **processus**, pas le resultat : un bon trade peut perdre. Les
    lecons candidates restent des observations — un trade isole ne modifie
    jamais une regle (SYSTEM-017).
    """

    outcome: TradeOutcome
    decision_quality: Score
    fundamental: AnalysisQuality
    technical: AnalysisQuality
    entry_timing: EntryTimingQuality
    stop_quality: StopQuality
    target_quality: TargetQuality
    sizing_quality: SizingQuality
    execution_quality: ExecutionQuality
    what_worked: list[str] = Field(default_factory=list)
    what_failed: list[str] = Field(default_factory=list)
    unpredictable_factors: list[str] = Field(default_factory=list)
    candidate_lessons: list[str] = Field(default_factory=list)


class AgentFailure(BaseModel):
    """Echec d'execution d'un agent (PLAN section 151)."""

    model_config = _FROZEN

    #: TIMEOUT, INVALID_JSON, SCHEMA_MISMATCH, TOOL_FAILURE, INVOKER_ERROR...
    reason: str = Field(min_length=1)
    detail: str | None = None


class AgentRunResult(BaseModel):
    """Issue d'une execution d'agent, rapport ou echec — jamais les deux.

    `ANALYSIS_INCOMPLETE` est un resultat de premiere classe : Hermes ne doit
    pas deviner (PLAN section 151), et le pipeline refuse un TRADE fonde sur
    une analyse incomplete.
    """

    model_config = ConfigDict(extra="forbid")

    agent: str = Field(min_length=1)
    status: AgentRunStatus
    report: (
        FundamentalAnalysis
        | TechnicalAnalysis
        | PortfolioAssessment
        | ReviewReport
        | PostTradeAnalysis
        | None
    ) = None
    failure: AgentFailure | None = None

    @property
    def is_complete(self) -> bool:
        return self.status is AgentRunStatus.COMPLETED and self.report is not None


__all__ = [
    "AgentFailure",
    "AgentRunResult",
    "AnalystReport",
    "AnalystStatement",
    "FundamentalAnalysis",
    "PortfolioAssessment",
    "PostTradeAnalysis",
    "ReviewFinding",
    "ReviewReport",
    "TechnicalAnalysis",
]
