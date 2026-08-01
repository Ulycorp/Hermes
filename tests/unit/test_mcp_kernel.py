"""Noyau MCP : catalogue, dispatch, erreurs, protocole.

L'ossature commune porte des garanties de securite (ordre des controles,
non-fuite de detail technique, timeout) : elles sont testees ici une fois
pour les sept serveurs.
"""

import asyncio

import pytest
from pydantic import BaseModel, ConfigDict

from mcp.common import (
    AccessLevel,
    MCPServer,
    Role,
    ToolError,
    ToolErrorCode,
    ToolRegistry,
    ToolSpec,
    tool_descriptor,
    tools_call,
    tools_list,
)


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    value: int = 1


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doubled: int


def _spec(name: str = "double", roles: frozenset[Role] | None = None) -> ToolSpec:
    return ToolSpec(
        name=name,
        server="test-server",
        description="double la valeur",
        access=AccessLevel.READ,
        input_model=Args,
        output_model=Result,
        allowed_roles=frozenset({Role.HERMES}) if roles is None else roles,
    )


async def _double(args: Args) -> Result:
    return Result(doubled=args.value * 2)


def build(**handlers: object) -> MCPServer:
    specs = tuple(_spec(name) for name in handlers)
    return MCPServer("test-server", specs, handlers)  # type: ignore[arg-type]


class TestToolSpec:
    def test_a_tool_without_role_is_refused(self) -> None:
        with pytest.raises(ValueError, match="outil mort"):
            _spec(roles=frozenset())

    def test_an_empty_description_is_refused(self) -> None:
        """Un outil sans description est inutilisable par un LLM."""
        with pytest.raises(ValueError, match="description"):
            ToolSpec(
                name="x",
                server="test-server",
                description="",
                access=AccessLevel.READ,
                input_model=Args,
                output_model=Result,
                allowed_roles=frozenset({Role.HERMES}),
            )

    def test_qualified_name_carries_the_server(self) -> None:
        assert _spec().qualified_name == "test-server.double"


class TestRegistry:
    def test_a_duplicate_tool_is_refused(self) -> None:
        with pytest.raises(ValueError, match="deux fois"):
            ToolRegistry([_spec(), _spec()])

    def test_visibility_follows_permissions(self) -> None:
        registry = ToolRegistry([_spec("a"), _spec("b", frozenset({Role.WATCHER}))])

        assert [spec.name for spec in registry.visible_to(Role.HERMES)] == ["a"]
        assert [spec.name for spec in registry.visible_to(Role.WATCHER)] == ["b"]
        assert registry.visible_to(Role.FUNDAMENTAL_AGENT) == ()

    def test_iteration_is_sorted_and_stable(self) -> None:
        registry = ToolRegistry([_spec("z"), _spec("a"), _spec("m")])

        assert [spec.name for spec in registry] == ["a", "m", "z"]


class TestServerWiring:
    def test_a_declared_tool_without_handler_is_refused(self) -> None:
        with pytest.raises(ValueError, match="sans handler"):
            MCPServer("test-server", (_spec("double"), _spec("triple")), {"double": _double})

    def test_a_handler_without_declaration_is_refused(self) -> None:
        with pytest.raises(ValueError, match="non declares"):
            MCPServer("test-server", (_spec("double"),), {"double": _double, "extra": _double})

    def test_a_tool_of_another_server_is_refused(self) -> None:
        foreign = ToolSpec(
            name="double",
            server="autre",
            description="x",
            access=AccessLevel.READ,
            input_model=Args,
            output_model=Result,
            allowed_roles=frozenset({Role.HERMES}),
        )
        with pytest.raises(ValueError, match="hors du serveur"):
            MCPServer("test-server", (foreign,), {"double": _double})


class TestDispatch:
    async def test_a_permitted_call_returns_the_typed_result(self) -> None:
        server = build(double=_double)

        result = await server.call_tool("double", {"value": 21}, role=Role.HERMES)

        assert isinstance(result, Result)
        assert result.doubled == 42

    async def test_an_unknown_tool_is_reported_as_such(self) -> None:
        server = build(double=_double)

        with pytest.raises(ToolError) as error:
            await server.call_tool("inconnu", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.UNKNOWN_TOOL

    async def test_permission_is_checked_before_arguments(self) -> None:
        """Un appel interdit ne doit meme pas faire analyser sa charge utile."""
        server = build(double=_double)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {"champ_invalide": 1}, role=Role.WATCHER)

        assert error.value.code is ToolErrorCode.PERMISSION_DENIED

    async def test_a_forbidden_call_never_reaches_the_handler(self) -> None:
        called = False

        async def spy(args: Args) -> Result:
            nonlocal called
            called = True
            return Result(doubled=0)

        server = build(double=spy)

        with pytest.raises(ToolError):
            await server.call_tool("double", {"value": 1}, role=Role.WATCHER)

        assert called is False

    async def test_invalid_arguments_are_rejected_with_details(self) -> None:
        server = build(double=_double)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {"value": "abc"}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.INVALID_ARGUMENTS
        assert error.value.details["errors"]

    async def test_extra_arguments_are_rejected(self) -> None:
        """`extra=forbid` : un argument inconnu est une erreur, pas un silence."""
        server = build(double=_double)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {"value": 1, "inconnu": 2}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.INVALID_ARGUMENTS

    async def test_a_business_refusal_keeps_its_code(self) -> None:
        async def refuses(args: Args) -> Result:
            raise ToolError(ToolErrorCode.SOURCE_UNAVAILABLE, "pas de source")

        server = build(double=refuses)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE

    async def test_a_dependency_failure_exposes_only_the_exception_type(self) -> None:
        """Le message d'un pilote contient la DSN, mot de passe inclus."""
        dsn = "postgresql://user:motdepasse@host/db"

        async def explodes(args: Args) -> Result:
            raise RuntimeError(f"connexion refusee : {dsn}")

        server = build(double=explodes)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.DEPENDENCY_UNAVAILABLE
        assert "RuntimeError" in error.value.message
        assert dsn not in str(error.value)

    async def test_a_slow_tool_times_out(self) -> None:
        async def sleeps(args: Args) -> Result:
            await asyncio.sleep(5)
            return Result(doubled=0)

        server = MCPServer(
            "test-server", (_spec("double"),), {"double": sleeps}, timeout_seconds=0.01
        )

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.DEPENDENCY_UNAVAILABLE
        assert "n'a pas repondu" in error.value.message

    async def test_a_result_off_contract_is_caught(self) -> None:
        async def wrong(args: Args) -> Result:
            return Args(value=1)  # type: ignore[return-value]

        server = build(double=wrong)

        with pytest.raises(ToolError) as error:
            await server.call_tool("double", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.INVALID_RESULT


class TestProtocolLayer:
    def test_descriptor_carries_both_schemas(self) -> None:
        descriptor = tool_descriptor(_spec())

        assert descriptor["name"] == "double"
        assert descriptor["inputSchema"]["properties"]["value"]
        assert descriptor["outputSchema"]["properties"]["doubled"]

    def test_tools_list_is_filtered_by_role(self) -> None:
        server = build(double=_double)

        listed = tools_list(server, role=Role.HERMES)["tools"]
        assert [tool["name"] for tool in listed] == ["double"]
        assert tools_list(server, role=Role.WATCHER)["tools"] == []

    async def test_a_failure_becomes_a_result_not_an_exception(self) -> None:
        """Le transport doit distinguer « l'outil a refuse » de « le transport est casse »."""
        server = build(double=_double)

        result = await tools_call(server, "double", {"value": "x"}, role=Role.HERMES)

        assert result["isError"] is True
        assert result["structuredContent"]["code"] == ToolErrorCode.INVALID_ARGUMENTS.value

    async def test_a_success_carries_structured_content(self) -> None:
        server = build(double=_double)

        result = await tools_call(server, "double", {"value": 4}, role=Role.HERMES)

        assert result["isError"] is False
        assert result["structuredContent"] == {"doubled": 8}
        assert result["content"][0]["type"] == "text"
