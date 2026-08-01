"""Invocation headless (ADR 004) : la commande se teste sans processus."""

import json

import pytest

from domain.models import HermesDecision
from infrastructure.hermes import (
    HermesInvocation,
    HermesProfile,
    build_headless_command,
    parse_headless_output,
)

PROFILE = HermesProfile(
    model="opus",
    fallback_model="sonnet",
    effort="high",
    max_budget_usd=3.0,
    persist_session=True,
)


def invocation(**overrides: object) -> HermesInvocation:
    base: dict[str, object] = {
        "role": "HERMES",
        "prompt": '{"pair": "EUR_USD"}',
        "output_schema": HermesDecision.model_json_schema(),
        "system_prompt": "SOUL",
        "mcp_config_path": "hermes/config/mcp/HERMES.json",
    }
    base.update(overrides)
    return HermesInvocation.model_validate(base)


class TestCommand:
    def test_the_command_matches_the_audited_cli(self) -> None:
        """Chaque drapeau a ete observe dans claude --help 2.1.220 — aucun suppose."""
        command = build_headless_command(invocation(), profile=PROFILE)

        assert command[0] == "claude"
        assert command[1] == "-p"
        assert "--output-format" in command
        assert command[command.index("--output-format") + 1] == "json"
        assert "--json-schema" in command
        assert "--append-system-prompt" in command
        assert "--mcp-config" in command
        assert "--model" in command
        assert "--fallback-model" in command
        assert "--effort" in command
        assert "--max-budget-usd" in command

    def test_strict_mcp_config_always_accompanies_mcp_config(self) -> None:
        """Sans --strict-mcp-config, le processus verrait les serveurs globaux."""
        command = build_headless_command(invocation(), profile=PROFILE)

        assert "--strict-mcp-config" in command

    def test_no_builtin_tool_is_ever_available(self) -> None:
        """--tools "" : ni Bash, ni Edit — MASTER section 22."""
        command = build_headless_command(invocation(), profile=PROFILE)

        index = command.index("--tools")
        assert command[index + 1] == ""

    def test_the_json_schema_is_the_decision_contract(self) -> None:
        command = build_headless_command(invocation(), profile=PROFILE)

        embedded = json.loads(command[command.index("--json-schema") + 1])
        assert embedded == json.loads(
            json.dumps(HermesDecision.model_json_schema(), sort_keys=True)
        )

    def test_an_ephemeral_profile_disables_session_persistence(self) -> None:
        ephemeral = PROFILE.model_copy(update={"persist_session": False})

        command = build_headless_command(invocation(), profile=ephemeral)

        assert "--no-session-persistence" in command

    def test_a_persistent_profile_keeps_sessions(self) -> None:
        command = build_headless_command(invocation(), profile=PROFILE)

        assert "--no-session-persistence" not in command

    def test_resume_reuses_the_session(self) -> None:
        command = build_headless_command(
            invocation(session_id="abc-123", resume=True), profile=PROFILE
        )

        assert "--resume" in command
        assert command[command.index("--resume") + 1] == "abc-123"
        assert "--session-id" not in command

    def test_without_mcp_config_no_mcp_flags_appear(self) -> None:
        command = build_headless_command(invocation(mcp_config_path=None), profile=PROFILE)

        assert "--mcp-config" not in command
        assert "--strict-mcp-config" not in command


class TestOutputParsing:
    def test_a_direct_object_is_accepted(self) -> None:
        assert parse_headless_output('{"decision": "WAIT"}') == {"decision": "WAIT"}

    def test_a_result_envelope_is_unwrapped(self) -> None:
        assert parse_headless_output('{"result": {"decision": "WAIT"}}') == {"decision": "WAIT"}

    def test_a_string_encoded_result_is_decoded(self) -> None:
        document = json.dumps({"result": json.dumps({"decision": "WAIT"})})

        assert parse_headless_output(document) == {"decision": "WAIT"}

    def test_free_text_is_an_error_never_a_guess(self) -> None:
        """PLAN section 78 : Hermes ne repond jamais en texte libre."""
        with pytest.raises(ValueError):  # noqa: PT011 - json.JSONDecodeError
            parse_headless_output("j'achete EUR_USD")

    def test_a_non_object_result_is_an_error(self) -> None:
        with pytest.raises(ValueError, match="inattendu"):
            parse_headless_output('{"result": 42}')
