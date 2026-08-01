"""Couche macro : contrat point-in-time, sans source branchee (MASTER section 8.2)."""

from infrastructure.macro_data.provider import (
    MacroDataProvider,
    MacroSourceUnavailable,
    NullMacroDataProvider,
)

__all__ = [
    "MacroDataProvider",
    "MacroSourceUnavailable",
    "NullMacroDataProvider",
]
