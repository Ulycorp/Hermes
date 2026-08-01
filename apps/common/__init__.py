"""Ossature commune des services HTTP (sante, correlation, metriques)."""

from apps.common.app_factory import build_service_app
from apps.common.middleware import CORRELATION_HEADER

__all__ = ["CORRELATION_HEADER", "build_service_app"]
