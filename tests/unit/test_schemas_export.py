"""Les schemas JSON versionnes doivent rester synchronises (MASTER section 29)."""

from scripts.export_schemas import EXPORTED_MODELS, SCHEMA_DIR, find_outdated


def test_exported_schemas_are_up_to_date() -> None:
    outdated = find_outdated(SCHEMA_DIR)

    assert not outdated, (
        "schemas desynchronises : "
        + ", ".join(sorted(outdated))
        + " - executer `python scripts/export_schemas.py`"
    )


def test_every_exported_schema_declares_a_title() -> None:
    for name, model in EXPORTED_MODELS.items():
        schema = model.model_json_schema()
        assert schema.get("title"), f"schema sans titre : {name}"


def test_critical_contracts_are_exported() -> None:
    """PLAN section 139 : interfaces a stabiliser tot."""
    for contract in (
        "candle",
        "event_envelope",
        "hermes_decision",
        "position",
        "technical_snapshot",
        "watch_condition",
        "zone",
        "zone_map",
        "obstacle_report",
        "approval_token",
        "execution_request",
        "order",
    ):
        assert contract in EXPORTED_MODELS
