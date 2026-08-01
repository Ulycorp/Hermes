"""Persistance des statistiques segmentees et des revues (plan section 17)."""

from infrastructure.statistics.repository import (
    CalibrationRecord,
    CalibrationRepository,
    InMemoryCalibrationRepository,
    InMemoryRegulatorRepository,
    InMemorySegmentStatisticsRepository,
    InMemoryWeeklyReviewRepository,
    PostgresCalibrationRepository,
    PostgresRegulatorRepository,
    PostgresSegmentStatisticsRepository,
    PostgresWeeklyReviewRepository,
    RegulatorRepository,
    SegmentStatisticsRepository,
    StatisticsDimension,
    WeeklyReviewRepository,
)

__all__ = [
    "CalibrationRecord",
    "CalibrationRepository",
    "InMemoryCalibrationRepository",
    "InMemoryRegulatorRepository",
    "InMemorySegmentStatisticsRepository",
    "InMemoryWeeklyReviewRepository",
    "PostgresCalibrationRepository",
    "PostgresRegulatorRepository",
    "PostgresSegmentStatisticsRepository",
    "PostgresWeeklyReviewRepository",
    "RegulatorRepository",
    "SegmentStatisticsRepository",
    "StatisticsDimension",
    "WeeklyReviewRepository",
]
