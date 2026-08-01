"""Invocation headless d'Hermes et des agents (ADR 004).

L'audit de la phase 0 a fixe le mode d'integration : **Claude Code 2.1.220
invoque par processus** (`claude -p`), jamais en boucle. Ce module en est la
seule implementation ; tout le reste du systeme passe par le protocole
`HermesInvoker`, remplacable par un `ScriptedInvoker` dans les tests.

Trois proprietes de securite sont posees ici, dans la construction meme de la
commande :

- `--strict-mcp-config` : le processus ne voit que les serveurs MCP de son
  role — premiere couche du moindre privilege (la seconde est
  `ToolSpec.allowed_roles`, phase 6) ;
- `--tools ""` : aucun outil integre (Bash, Edit, Write...) — un analyste ou
  Hermes n'a aucun besoin d'un shell, et lui en laisser un violerait
  MASTER section 22 (« system shell unrestricted : interdit ») ;
- `--json-schema` : la decision est validee par la CLI elle-meme, un texte
  libre n'atteint jamais le pipeline (PLAN section 78).

Le cout est borne par `--max-budget-usd` (PLAN section 153) et le modele de
repli par `--fallback-model` (PLAN section 152) — un repli d'analyse, jamais
un contournement d'indisponibilite de donnees.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from infrastructure.logging import get_logger

_logger = get_logger("hermes.invoker")


class HermesProfile(BaseModel):
    """Parametres d'invocation d'un role (PLAN section 75, FONCTIONNEMENT section 45).

    Charges depuis `hermes/config/models.json` ; toutes les valeurs sont
    configurables, aucune n'est cablee dans le code.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str = Field(min_length=1)
    fallback_model: str | None = None
    effort: str | None = None
    max_budget_usd: float = Field(gt=0)
    timeout_seconds: float = Field(default=120.0, gt=0)
    #: Persistance de session (PLAN section 75) : Hermes reprend son contexte
    #: entre deux reveils ; les analystes restent ephemeres.
    persist_session: bool = False


class HermesInvocation(BaseModel):
    """Une invocation : un prompt, un role, un contrat de sortie."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    #: JSON Schema impose a la sortie (`--json-schema`).
    output_schema: dict[str, Any]
    #: Instructions systeme (SOUL pour Hermes, mission pour un agent).
    system_prompt: str | None = None
    #: Fichier de configuration MCP du role (`--mcp-config`).
    mcp_config_path: str | None = None
    #: Session a reprendre (`--resume`) ou a creer (`--session-id`).
    session_id: str | None = None
    resume: bool = False


class InvocationFailure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    #: TIMEOUT, NONZERO_EXIT, INVALID_JSON, INVOKER_ERROR.
    reason: str
    detail: str | None = None


class InvocationResult(BaseModel):
    """Sortie brute d'une invocation : un objet JSON ou un echec, jamais du texte."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    payload: dict[str, Any] | None = None
    failure: InvocationFailure | None = None

    @property
    def ok(self) -> bool:
        return self.payload is not None


class HermesInvoker(Protocol):
    """Contrat d'invocation ; `ScriptedInvoker` le remplace dans les tests."""

    async def invoke(
        self, invocation: HermesInvocation, *, profile: HermesProfile
    ) -> InvocationResult: ...


def build_headless_command(
    invocation: HermesInvocation,
    *,
    profile: HermesProfile,
    binary: str = "claude",
) -> list[str]:
    """Construit la commande CLI exacte, verifiee contre l'audit (ADR 004).

    Fonction pure : la commande se teste sans lancer aucun processus. Chaque
    drapeau utilise ici a ete observe dans `claude --help` en 2.1.220 —
    aucun n'est suppose.
    """
    command = [
        binary,
        "-p",
        invocation.prompt,
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(invocation.output_schema, ensure_ascii=False, sort_keys=True),
        # Aucun outil integre : les capacites viennent exclusivement du MCP.
        "--tools",
        "",
        "--model",
        profile.model,
        "--max-budget-usd",
        str(profile.max_budget_usd),
    ]
    if invocation.system_prompt:
        command += ["--append-system-prompt", invocation.system_prompt]
    if invocation.mcp_config_path:
        command += ["--mcp-config", invocation.mcp_config_path, "--strict-mcp-config"]
    if profile.fallback_model:
        command += ["--fallback-model", profile.fallback_model]
    if profile.effort:
        command += ["--effort", profile.effort]
    if invocation.session_id and invocation.resume:
        command += ["--resume", invocation.session_id]
    elif invocation.session_id:
        command += ["--session-id", invocation.session_id]
    if not profile.persist_session:
        command += ["--no-session-persistence"]
    return command


def parse_headless_output(stdout: str) -> dict[str, Any]:
    """Extrait l'objet JSON de la sortie `--output-format json`.

    L'enveloppe exacte (`{"result": ...}`) est un detail de la CLI : on
    accepte l'objet direct, l'enveloppe, et un `result` encode en chaine.

    Raises:
        ValueError: sortie non-JSON ou enveloppe sans objet exploitable.
    """
    document = json.loads(stdout)
    if not isinstance(document, dict):
        msg = f"sortie headless inattendue : {type(document).__name__}"
        raise ValueError(msg)
    result: Any = document.get("result", document)
    if isinstance(result, str):
        result = json.loads(result)
    if not isinstance(result, dict):
        msg = f"resultat headless inattendu : {type(result).__name__}"
        raise ValueError(msg)
    return result


class ClaudeCodeInvoker:
    """Invocation reelle par sous-processus.

    Couche volontairement mince : tout ce qui est testable sans processus
    (commande, parsing, validation de contrat) vit ailleurs. Son comportement
    face au binaire reel sera valide sur le VPS (P0-008).
    """

    def __init__(self, *, binary: str = "claude", cwd: Path | None = None) -> None:
        self._binary = binary
        self._cwd = cwd

    async def invoke(
        self, invocation: HermesInvocation, *, profile: HermesProfile
    ) -> InvocationResult:
        command = build_headless_command(invocation, profile=profile, binary=self._binary)
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._cwd,
            )
            try:
                async with asyncio.timeout(profile.timeout_seconds):
                    stdout, stderr = await process.communicate()
            except TimeoutError:
                process.kill()
                await process.wait()
                _logger.error("invocation expiree", role=invocation.role)
                return InvocationResult(
                    failure=InvocationFailure(
                        reason="TIMEOUT", detail=f"{profile.timeout_seconds}s"
                    )
                )
        except Exception as exc:  # noqa: BLE001
            # Capture large volontaire : un echec de spawn ne doit jamais
            # remonter en trace vers un appelant LLM.
            _logger.error(
                "invocation impossible", role=invocation.role, error_type=type(exc).__name__
            )
            return InvocationResult(
                failure=InvocationFailure(reason="INVOKER_ERROR", detail=type(exc).__name__)
            )

        if process.returncode != 0:
            _logger.error(
                "invocation en echec",
                role=invocation.role,
                returncode=process.returncode,
                stderr_size=len(stderr),
            )
            return InvocationResult(
                failure=InvocationFailure(reason="NONZERO_EXIT", detail=str(process.returncode))
            )
        try:
            return InvocationResult(payload=parse_headless_output(stdout.decode("utf-8")))
        except ValueError as exc:
            return InvocationResult(
                failure=InvocationFailure(reason="INVALID_JSON", detail=str(exc))
            )


class ScriptedInvoker:
    """Invocateur deterministe pour les tests et les demonstrations.

    Rend les reponses dans l'ordre programme, par role. Enregistre chaque
    invocation : les tests verifient ce qui a ete demande, pas seulement ce
    qui a ete rendu.
    """

    def __init__(self) -> None:
        self._responses: dict[str, list[InvocationResult]] = {}
        self.invocations: list[HermesInvocation] = []

    def enqueue(self, role: str, result: InvocationResult) -> None:
        self._responses.setdefault(role, []).append(result)

    def enqueue_payload(self, role: str, payload: dict[str, Any]) -> None:
        self.enqueue(role, InvocationResult(payload=payload))

    def enqueue_failure(self, role: str, reason: str, detail: str | None = None) -> None:
        self.enqueue(
            role, InvocationResult(failure=InvocationFailure(reason=reason, detail=detail))
        )

    async def invoke(
        self, invocation: HermesInvocation, *, profile: HermesProfile
    ) -> InvocationResult:
        self.invocations.append(invocation)
        queue = self._responses.get(invocation.role, [])
        if not queue:
            return InvocationResult(
                failure=InvocationFailure(
                    reason="INVOKER_ERROR",
                    detail=f"aucune reponse programmee pour {invocation.role}",
                )
            )
        return queue.pop(0)


__all__ = [
    "ClaudeCodeInvoker",
    "HermesInvocation",
    "HermesInvoker",
    "HermesProfile",
    "InvocationFailure",
    "InvocationResult",
    "ScriptedInvoker",
    "build_headless_command",
    "parse_headless_output",
]


def load_profiles(path: Path) -> dict[str, HermesProfile]:
    """Charge `hermes/config/models.json` : un profil par role.

    La cle `defaults` fournit les valeurs communes ; chaque role peut les
    surcharger (FONCTIONNEMENT section 45 : gouvernance des modeles).
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    defaults: dict[str, Any] = document.get("defaults", {})
    profiles: dict[str, HermesProfile] = {}
    for role, overrides in document.get("roles", {}).items():
        profiles[role] = HermesProfile.model_validate({**defaults, **overrides})
    return profiles
