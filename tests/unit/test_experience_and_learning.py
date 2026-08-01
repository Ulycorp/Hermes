"""Retrieval et apprentissage (phases 12-13 — PLAN sections 105-115).

Deux criteres de sortie :

- phase 12 : « Hermes peut consulter les performances historiques de
  configurations comparables avant decision » ;
- phase 13 : « apprentissage sans derive autonome des regles ».

Le second est le plus important : il s'agit de prouver qu'aucun chemin ne
mene d'une observation a une modification de production.
"""

from datetime import timedelta
from decimal import Decimal

from domain.enums import (
    Direction,
    DowRegime,
    LessonStatus,
    StrategyArea,
    TradeOutcome,
    VolatilityState,
)
from domain.models import (
    Lesson,
    LessonEvidence,
    LessonHypothesis,
    SimilarTradesQuery,
    TradeFeatures,
    ValidationRun,
)
from domain.models.experience import MIN_RELIABLE_SAMPLE
from engines.experience import matches, max_drawdown_r, summarize
from engines.learning import (
    add_evidence,
    aggregate,
    bump_version,
    conclude,
    evaluate_walk_forward,
    promote_to_hypothesis,
    propose_strategy_version,
    record_run,
    start_testing,
    update_confidence,
)
from infrastructure.experience import InMemoryFeatureRepository
from mcp.common import Role
from mcp.experience import build_experience_server
from tests.fixtures.execution import NOW, PAIR

D = Decimal


def features(
    *,
    index: int = 0,
    outcome: TradeOutcome = TradeOutcome.WIN,
    realized_r: str | None = "1.5",
    setup: str = "pullback_h4",
    regime: DowRegime = DowRegime.BULLISH,
) -> TradeFeatures:
    return TradeFeatures(
        source="test",
        position_id=f"pos-{index}",
        pair=PAIR,
        direction=Direction.LONG,
        closed_at=NOW + timedelta(days=index),
        setup_type=setup,
        technical_regime=regime,
        volatility_state=VolatilityState.NORMAL,
        fundamental_score=80,
        outcome=outcome,
        realized_r=D(realized_r) if realized_r is not None else None,
    )


class TestStatistics:
    def test_an_empty_sample_yields_no_numbers(self) -> None:
        """Une esperance de 0 sur zero trade est un mensonge arithmetique."""
        response = summarize([])

        assert response.sample_size == 0
        assert response.expectancy_r is None
        assert response.win_rate is None
        assert "EMPTY_SAMPLE" in response.warnings[0]

    def test_win_rate_and_expectancy_are_computed(self) -> None:
        sample = [
            features(index=0, outcome=TradeOutcome.WIN, realized_r="2"),
            features(index=1, outcome=TradeOutcome.LOSS, realized_r="-1"),
            features(index=2, outcome=TradeOutcome.WIN, realized_r="2"),
            features(index=3, outcome=TradeOutcome.LOSS, realized_r="-1"),
        ]

        response = summarize(sample)

        assert response.sample_size == 4
        assert response.win_rate == D("0.5")
        assert response.expectancy_r == D("0.5")

    def test_a_small_sample_is_flagged(self) -> None:
        """PLAN section 108 : « si sample_size faible, inclure warning »."""
        response = summarize([features(index=i) for i in range(3)])

        assert response.reliable is False
        assert any("SMALL_SAMPLE" in warning for warning in response.warnings)

    def test_a_large_sample_is_not_flagged(self) -> None:
        response = summarize([features(index=i) for i in range(MIN_RELIABLE_SAMPLE)])

        assert response.reliable is True
        assert not any("SMALL_SAMPLE" in warning for warning in response.warnings)

    def test_trades_without_r_are_excluded_and_declared(self) -> None:
        """Les inclure a zero biaiserait l'esperance vers le neutre."""
        sample = [
            features(index=0, realized_r="2"),
            features(index=1, realized_r=None),
        ]

        response = summarize(sample)

        assert response.expectancy_r == 2
        assert any("MISSING_R" in warning for warning in response.warnings)

    def test_flat_trades_do_not_count_in_the_win_rate(self) -> None:
        sample = [
            features(index=0, outcome=TradeOutcome.WIN, realized_r="1"),
            features(index=1, outcome=TradeOutcome.FLAT, realized_r="0"),
        ]

        response = summarize(sample)

        assert response.win_rate == 1

    def test_max_drawdown_is_the_worst_cumulative_dip(self) -> None:
        # +2, -1, -1, +3 : le creux depuis le sommet est -2R.
        assert max_drawdown_r([D(2), D(-1), D(-1), D(3)]) == D(-2)

    def test_max_drawdown_of_a_winning_streak_is_zero(self) -> None:
        assert max_drawdown_r([D(1), D(1), D(1)]) == 0

    def test_failure_modes_are_ordered_by_frequency(self) -> None:
        response = summarize([features(index=0)], failure_modes=[("a", 2), ("b", 5)])

        assert [mode.label for mode in response.common_failure_modes] == ["b", "a"]


class TestFilters:
    def test_a_criterion_absent_from_the_query_filters_nothing(self) -> None:
        assert matches(features(), SimilarTradesQuery()) is True

    def test_a_matching_criterion_keeps_the_trade(self) -> None:
        query = SimilarTradesQuery(setup_type="pullback_h4", direction=Direction.LONG)

        assert matches(features(), query) is True

    def test_a_non_matching_criterion_excludes(self) -> None:
        query = SimilarTradesQuery(setup_type="breakout")

        assert matches(features(), query) is False

    def test_a_missing_field_excludes_when_the_criterion_is_present(self) -> None:
        """On ne devine pas une correspondance sur une donnee absente."""
        trade = features().model_copy(update={"setup_type": None})

        assert matches(trade, SimilarTradesQuery(setup_type="pullback_h4")) is False

    def test_the_fundamental_score_is_matched_with_tolerance(self) -> None:
        query = SimilarTradesQuery(fundamental_score=70, fundamental_score_tolerance=15)

        assert matches(features(), query) is True  # 80 est a 10 de 70
        assert matches(features(), query.model_copy(update={"fundamental_score": 40})) is False


class TestExperienceMcp:
    async def test_hermes_can_consult_comparable_history(self) -> None:
        """Critere de sortie de la phase 12."""
        repository = InMemoryFeatureRepository()
        for index in range(25):
            await repository.index(features(index=index, realized_r="1.2"))
        server = build_experience_server(repository)

        response = await server.call_tool(
            "find_similar_trades", {"setup_type": "pullback_h4"}, role=Role.HERMES
        )

        assert response.sample_size == 25
        assert response.reliable is True
        assert response.expectancy_r == D("1.2")

    async def test_indexing_the_same_trade_twice_is_ignored(self) -> None:
        repository = InMemoryFeatureRepository()

        assert await repository.index(features(index=1)) is True
        assert await repository.index(features(index=1)) is False
        assert len(repository) == 1

    async def test_only_validated_lessons_are_returned(self) -> None:
        """Une observation n'est pas une preuve (invariant 9)."""
        server = build_experience_server(
            InMemoryFeatureRepository(), validated_lessons=("elargir le buffer ATR",)
        )

        response = await server.call_tool("find_similar_trades", {}, role=Role.HERMES)

        assert response.validated_lessons == ["elargir le buffer ATR"]

    async def test_analysts_of_the_present_do_not_see_history(self) -> None:
        """Leur donner l'historique biaiserait leur lecture du present."""
        server = build_experience_server(InMemoryFeatureRepository())

        assert server.list_tools(Role.TECHNICAL_AGENT) == ()
        assert server.list_tools(Role.FUNDAMENTAL_AGENT) == ()
        assert len(server.list_tools(Role.HERMES)) == 2


class TestLessonLifecycle:
    def _lesson(self, **overrides: object) -> Lesson:
        base: dict[str, object] = {
            "source": "test",
            "strategy_area": StrategyArea.TECHNICAL,
            "pattern": "les pullbacks entres avant confirmation ont un MAE plus eleve",
        }
        base.update(overrides)
        return Lesson.model_validate(base)

    def _with_evidence(self, count: int) -> Lesson:
        lesson = self._lesson()
        for index in range(count):
            lesson = add_evidence(
                lesson,
                LessonEvidence(kind="TRADE", reference_id=f"pos-{index}", observed_at=NOW),
            )
        return lesson

    def _hypothesis(self) -> LessonHypothesis:
        return LessonHypothesis(
            statement="Attendre la confirmation reduit le MAE moyen",
            target_metric="expectancy_r",
            minimum_effect=D("0.2"),
            minimum_sample=5,
            dataset="trades EUR_USD 2025-2026, setup pullback_h4",
        )

    def test_evidence_alone_never_promotes(self) -> None:
        """PLAN section 109 : « enregistree sans changer production »."""
        lesson = self._with_evidence(50)

        assert lesson.status is LessonStatus.OBSERVATION

    def test_the_same_evidence_counts_once(self) -> None:
        lesson = self._lesson()
        evidence = LessonEvidence(kind="TRADE", reference_id="pos-1", observed_at=NOW)

        lesson = add_evidence(add_evidence(lesson, evidence), evidence)

        assert lesson.sample_size == 1

    def test_promotion_requires_enough_evidence(self) -> None:
        result = promote_to_hypothesis(self._with_evidence(2))

        assert result.changed is False
        assert "PREUVES_INSUFFISANTES" in result.reason

    def test_promotion_requires_a_written_hypothesis(self) -> None:
        result = promote_to_hypothesis(self._with_evidence(10))

        assert result.changed is False
        assert result.reason == "HYPOTHESE_ABSENTE"

    def test_promotion_succeeds_with_both(self) -> None:
        lesson = self._with_evidence(10).model_copy(update={"hypothesis": self._hypothesis()})

        result = promote_to_hypothesis(lesson)

        assert result.changed is True
        assert result.lesson.status is LessonStatus.HYPOTHESIS

    def test_a_stage_cannot_be_skipped(self) -> None:
        """Passer d'OBSERVATION a VALIDATED n'est pas exprimable."""
        observation = self._with_evidence(50).model_copy(update={"hypothesis": self._hypothesis()})

        assert conclude(observation).changed is False
        assert start_testing(observation).changed is False

    def test_confidence_is_capped_below_certainty_until_validated(self) -> None:
        """Accumuler des observations ne produit jamais une certitude."""
        lesson = update_confidence(self._with_evidence(500))

        assert lesson.confidence == 0.9

    def _under_test(self) -> Lesson:
        lesson = self._with_evidence(10).model_copy(update={"hypothesis": self._hypothesis()})
        lesson = promote_to_hypothesis(lesson).lesson
        return start_testing(lesson).lesson

    def _run(self, stage: str, **overrides: object) -> ValidationRun:
        base: dict[str, object] = {
            "stage": stage,
            "at": NOW,
            "sample_size": 40,
            "baseline_metric": D("0.3"),
            "candidate_metric": D("0.8"),
            "passed": True,
            "windows": 5,
            "favourable_windows": 4,
        }
        base.update(overrides)
        return ValidationRun.model_validate(base)

    def test_a_missing_stage_prevents_validation(self) -> None:
        """Une etape manquante n'est pas une etape reussie."""
        lesson = record_run(self._under_test(), self._run("BACKTEST"))

        result = conclude(lesson)

        assert result.changed is False
        assert "ETAPES_MANQUANTES" in result.reason
        assert "WALK_FORWARD" in result.reason

    def test_all_three_stages_passing_validates(self) -> None:
        lesson = self._under_test()
        for stage in ("BACKTEST", "WALK_FORWARD", "DEMO_SHADOW"):
            lesson = record_run(lesson, self._run(stage))

        result = conclude(lesson)

        assert result.changed is True
        assert result.lesson.status is LessonStatus.VALIDATED

    def test_an_unstable_walk_forward_rejects(self) -> None:
        """PLAN section 113 : stabilite exigee sur plusieurs fenetres."""
        lesson = self._under_test()
        lesson = record_run(lesson, self._run("BACKTEST"))
        lesson = record_run(lesson, self._run("WALK_FORWARD", windows=5, favourable_windows=2))
        lesson = record_run(lesson, self._run("DEMO_SHADOW"))

        result = conclude(lesson)

        assert result.lesson.status is LessonStatus.REJECTED
        assert "WALK_FORWARD" in (result.lesson.rejection_reason or "")

    def test_a_single_window_is_not_a_walk_forward(self) -> None:
        assert evaluate_walk_forward(self._run("WALK_FORWARD", windows=1)) is False

    def test_an_insufficient_effect_rejects(self) -> None:
        lesson = self._under_test()
        lesson = record_run(
            lesson,
            self._run("BACKTEST", baseline_metric=D("0.3"), candidate_metric=D("0.35")),
        )
        lesson = record_run(lesson, self._run("WALK_FORWARD"))
        lesson = record_run(lesson, self._run("DEMO_SHADOW"))

        result = conclude(lesson)

        assert result.lesson.status is LessonStatus.REJECTED
        assert "EFFET_INSUFFISANT" in (result.lesson.rejection_reason or "")


class TestNoAutonomousDrift:
    """Critere de sortie de la phase 13, teste sous plusieurs angles."""

    def test_an_unvalidated_lesson_produces_no_proposal(self) -> None:
        for status in (
            LessonStatus.OBSERVATION,
            LessonStatus.HYPOTHESIS,
            LessonStatus.UNDER_TEST,
            LessonStatus.REJECTED,
        ):
            lesson = Lesson(
                source="test",
                strategy_area=StrategyArea.TECHNICAL,
                pattern="motif",
                status=status,
            )

            assert propose_strategy_version(lesson, current_version="1.2.0") is None

    def test_a_validated_lesson_only_proposes(self) -> None:
        """PLAN section 115 : jamais de modification silencieuse."""
        lesson = Lesson(
            source="test",
            strategy_area=StrategyArea.TECHNICAL,
            pattern="motif",
            status=LessonStatus.VALIDATED,
        )

        proposal = propose_strategy_version(lesson, current_version="1.2.0")

        assert proposal is not None
        assert proposal.proposed_version == "1.3.0"
        # Le point central : rien n'est applique.
        assert proposal.approved is False

    def test_the_version_is_always_incremented(self) -> None:
        assert bump_version("1.2.0") == "1.3.0"
        assert bump_version("0.9.3") == "0.10.0"

    def test_aggregation_counts_without_promoting(self) -> None:
        """PLAN section 110 : compter les preuves, pas changer les etats."""
        lessons = [
            Lesson(
                source="test",
                strategy_area=StrategyArea.TECHNICAL,
                pattern="motif A",
                evidence=[
                    LessonEvidence(kind="TRADE", reference_id="p1", observed_at=NOW),
                    LessonEvidence(kind="TRADE", reference_id="p2", observed_at=NOW),
                ],
            ),
            Lesson(
                source="test",
                strategy_area=StrategyArea.TECHNICAL,
                pattern="motif A",
                evidence=[LessonEvidence(kind="TRADE", reference_id="p3", observed_at=NOW)],
            ),
        ]

        counts = aggregate(lessons, at=NOW)

        assert counts["motif A"] == 3
        assert all(lesson.status is LessonStatus.OBSERVATION for lesson in lessons)

    def test_a_proposal_is_never_approved_at_creation(self) -> None:
        from domain.models import StrategyProposal

        proposal = StrategyProposal(
            lesson_id="l1",
            strategy_area=StrategyArea.RISK,
            current_version="1.0.0",
            proposed_version="1.1.0",
            rationale="motif",
            evidence_count=30,
        )

        assert proposal.approved is False
