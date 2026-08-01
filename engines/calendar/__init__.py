"""Calendrier de trading : journee logique, phases, fenetres, blackouts.

Source de verite temporelle unique du systeme (plan section 3). Aucun autre
composant ne convertit vers l'heure de Paris ni ne calcule un jalon de
journee : ils passent tous par `TradingCalendarService`.
"""

from engines.calendar.blackouts import (
    BlackoutWindow,
    ScheduledEvent,
    active_blackouts,
    blackout_window,
    is_blacked_out,
    next_blackout,
    time_to_next_blackout,
)
from engines.calendar.config import (
    BUSINESS_TIMEZONE,
    CURRENCY_GROUPS,
    DEFAULT_BLACKOUTS,
    DEFAULT_CALENDAR_CONFIG,
    INTERNAL_TIMEZONE,
    BlackoutPolicy,
    SessionWindow,
    TradingCalendarConfig,
)
from engines.calendar.phases import (
    current_phase,
    current_session,
    next_boundary,
    phase_boundaries,
    session_end,
)
from engines.calendar.rules import ROUTINE_RULES, RoutineRule, routine_rule
from engines.calendar.service import TradingCalendarService
from engines.calendar.trading_day import (
    asia_range_bounds,
    at_local,
    business_zone,
    entry_lock_at,
    flat_deadline_at,
    is_friday,
    is_holiday,
    is_trading_day,
    is_weekend,
    pre_flat_at,
    previous_trading_day,
    to_business_time,
    trading_day_bounds,
    trading_day_id,
)
from engines.calendar.versions import (
    ALGORITHM_VERSIONS,
    CALENDAR_ENGINE_VERSION,
    ROUTINE_VERSION,
    algorithm_version,
)
from engines.calendar.windows import (
    allowed_entry_windows,
    currency_windows,
    entry_windows,
    group_of,
    is_currency_in_session,
    is_within_entry_window,
    local_time_of,
    next_window_open,
)

__all__ = [
    "ALGORITHM_VERSIONS",
    "BUSINESS_TIMEZONE",
    "CALENDAR_ENGINE_VERSION",
    "CURRENCY_GROUPS",
    "DEFAULT_BLACKOUTS",
    "DEFAULT_CALENDAR_CONFIG",
    "INTERNAL_TIMEZONE",
    "ROUTINE_RULES",
    "ROUTINE_VERSION",
    "BlackoutPolicy",
    "BlackoutWindow",
    "RoutineRule",
    "ScheduledEvent",
    "SessionWindow",
    "TradingCalendarConfig",
    "TradingCalendarService",
    "active_blackouts",
    "algorithm_version",
    "allowed_entry_windows",
    "asia_range_bounds",
    "at_local",
    "blackout_window",
    "business_zone",
    "currency_windows",
    "current_phase",
    "current_session",
    "entry_lock_at",
    "entry_windows",
    "flat_deadline_at",
    "group_of",
    "is_blacked_out",
    "is_currency_in_session",
    "is_friday",
    "is_holiday",
    "is_trading_day",
    "is_weekend",
    "is_within_entry_window",
    "local_time_of",
    "next_blackout",
    "next_boundary",
    "next_window_open",
    "phase_boundaries",
    "pre_flat_at",
    "previous_trading_day",
    "routine_rule",
    "session_end",
    "time_to_next_blackout",
    "to_business_time",
    "trading_day_bounds",
    "trading_day_id",
]
