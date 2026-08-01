"""Definition de deploiement (phase 15 — PLAN sections 120-127).

Un fichier de deploiement derive en silence : personne ne relit un compose
de production tant que la pile monte. Ces tests figent ce qui, s'il
disparaissait, ne se verrait qu'apres coup — un port ouvert sur Internet,
une rotation de journaux perdue, un service qui ne redemarre plus.

Ils ne remplacent pas un `docker compose config` sur le VPS : ils verifient
les invariants du depot, pas la validite au sens de Docker.
"""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
PROD_COMPOSE = DEPLOY / "docker" / "docker-compose.prod.yml"

#: Les services applicatifs de la pile (PLAN section 120), hors PostgreSQL et
#: hors tache de migration ponctuelle.
HTTP_SERVICES = frozenset(
    {"control-api", "technical-engine", "zone-engine", "risk-engine", "execution-gateway"}
)
BACKGROUND_SERVICES = frozenset({"watcher", "scheduler", "event-worker"})

SHELL_SCRIPTS = (
    DEPLOY / "backup" / "backup.sh",
    DEPLOY / "backup" / "restore-test.sh",
    DEPLOY / "secrets" / "check-permissions.sh",
    DEPLOY / "systemd" / "clock-check.sh",
)

UNITS = tuple(sorted(DEPLOY.glob("systemd/hermes-*.service")))
TIMERS = tuple(sorted(DEPLOY.glob("systemd/hermes-*.timer")))


def _directives(unit: Path) -> set[tuple[str, str]]:
    """Couples (section, cle) d'une unite systemd, commentaires ignores."""
    section = ""
    found: set[tuple[str, str]] = set()
    for raw in unit.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif "=" in line:
            found.add((section, line.split("=", 1)[0]))
    return found


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(PROD_COMPOSE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def services(compose: dict) -> dict:
    return compose["services"]


class TestServiceInventory:
    """PLAN section 120 : la pile contient ce qu'elle doit contenir."""

    def test_every_declared_service_is_present(self, services: dict) -> None:
        expected = HTTP_SERVICES | BACKGROUND_SERVICES | {"postgres", "migrations"}

        assert expected <= set(services)

    def test_the_absent_services_are_explained_not_forgotten(self) -> None:
        """broker-mcp, other-mcp et hermes ne sont pas des demons."""
        text = PROD_COMPOSE.read_text(encoding="utf-8")

        for absent in ("broker-mcp", "other-mcp", "hermes :"):
            assert absent in text, f"{absent} disparait sans justification"
        assert "stdio" in text
        assert "P7-001" in text


class TestRestartPolicy:
    """PLAN section 121 : `restart: unless-stopped`, sauf les taches ponctuelles."""

    @pytest.mark.parametrize("name", sorted(HTTP_SERVICES | BACKGROUND_SERVICES))
    def test_long_running_services_restart(self, services: dict, name: str) -> None:
        assert services[name]["restart"] == "unless-stopped"

    def test_a_one_shot_task_does_not_restart(self, services: dict) -> None:
        """Une migration relancee en boucle masquerait son propre echec."""
        assert services["migrations"]["restart"] == "no"

    def test_the_policy_is_not_always(self) -> None:
        """« unless-stopped » : un service arrete apres incident le reste."""
        text = PROD_COMPOSE.read_text(encoding="utf-8")

        assert "restart: always" not in text


class TestStartupOrder:
    """PLAN section 122 : attendre la sante, pas seulement le demarrage."""

    def test_postgres_declares_a_health_probe(self, services: dict) -> None:
        assert "healthcheck" in services["postgres"]
        assert "pg_isready" in str(services["postgres"]["healthcheck"]["test"])

    @pytest.mark.parametrize("name", sorted(HTTP_SERVICES | BACKGROUND_SERVICES))
    def test_services_wait_for_a_healthy_database(self, services: dict, name: str) -> None:
        depends = services[name]["depends_on"]

        assert depends["postgres"]["condition"] == "service_healthy"

    @pytest.mark.parametrize("name", sorted(HTTP_SERVICES | BACKGROUND_SERVICES))
    def test_services_wait_for_the_migrations(self, services: dict, name: str) -> None:
        depends = services[name]["depends_on"]

        assert depends["migrations"]["condition"] == "service_completed_successfully"

    @pytest.mark.parametrize("name", sorted(BACKGROUND_SERVICES))
    def test_background_services_disable_the_http_probe(self, services: dict, name: str) -> None:
        """Ils n'exposent aucun HTTP : la sonde de l'image les dirait morts."""
        assert services[name]["healthcheck"] == {"disable": True}

    @pytest.mark.parametrize("name", sorted(BACKGROUND_SERVICES))
    def test_background_services_run_their_own_module(self, services: dict, name: str) -> None:
        module = services[name]["command"][-1]

        assert (ROOT / module.replace(".", "/") / "__main__.py").exists()


class TestExposure:
    """Un moteur de trading n'a rien a exposer a Internet."""

    def test_only_the_supervision_api_publishes_a_port(self, services: dict) -> None:
        publishing = {name for name, spec in services.items() if spec.get("ports")}

        assert publishing == {"control-api"}

    def test_that_port_is_bound_to_the_loopback(self, services: dict) -> None:
        published = services["control-api"]["ports"]

        assert all(binding.startswith("127.0.0.1:") for binding in published)

    def test_the_database_is_never_published(self, services: dict) -> None:
        assert "ports" not in services["postgres"]


class TestLogRotation:
    """PLAN section 125 : un disque plein tue le systeme sans rapport au trading."""

    @pytest.mark.parametrize(
        "name", sorted(HTTP_SERVICES | BACKGROUND_SERVICES | {"postgres", "migrations"})
    )
    def test_every_service_caps_its_logs(self, services: dict, name: str) -> None:
        logging = services[name]["logging"]

        assert logging["driver"] == "json-file"
        assert logging["options"]["max-size"]
        assert int(logging["options"]["max-file"]) >= 1

    def test_a_logrotate_configuration_exists_for_operational_scripts(self) -> None:
        config = (DEPLOY / "logrotate" / "hermes-forex").read_text(encoding="utf-8")

        assert "rotate" in config
        assert "maxsize" in config


class TestSecrets:
    """PLAN section 127 : jamais dans l'image, permissions strictes."""

    def test_no_secret_value_appears_in_the_compose_file(self) -> None:
        text = PROD_COMPOSE.read_text(encoding="utf-8")

        assert "HERMES_EXECUTION_SIGNING_KEY:" not in text
        assert "HERMES_BROKER_API_KEY:" not in text

    def test_secrets_come_from_a_file_outside_the_image(self, services: dict) -> None:
        for name in sorted(HTTP_SERVICES | BACKGROUND_SERVICES):
            assert services[name]["env_file"] == [".env"]

    def test_the_dockerfile_copies_no_environment_file(self) -> None:
        dockerfile = (DEPLOY / "docker" / "Dockerfile").read_text(encoding="utf-8")

        assert not re.search(r"^COPY\s+.*\.env", dockerfile, re.MULTILINE)

    def test_a_permission_check_exists(self) -> None:
        script = (DEPLOY / "secrets" / "check-permissions.sh").read_text(encoding="utf-8")

        assert "HERMES_EXECUTION_SIGNING_KEY" in script
        assert "stat -c" in script


class TestBackups:
    """PLAN section 124 : quotidienne, chiffree, avec retention et test."""

    def test_the_timer_fires_daily(self) -> None:
        timer = (DEPLOY / "systemd" / "hermes-backup.timer").read_text(encoding="utf-8")

        assert "OnCalendar=*-*-* 02:15:00 UTC" in timer
        # Un VPS eteint a l'heure dite ne doit pas sauter sa sauvegarde.
        assert "Persistent=true" in timer

    def test_the_backup_is_encrypted(self) -> None:
        script = (DEPLOY / "backup" / "backup.sh").read_text(encoding="utf-8")

        assert "openssl enc -aes-256-cbc" in script
        assert "-pbkdf2" in script

    def test_the_retention_is_applied_after_the_dump(self) -> None:
        """Purger avant un dump rate laisse un VPS sans aucune sauvegarde."""
        script = (DEPLOY / "backup" / "backup.sh").read_text(encoding="utf-8")

        assert script.index("pg_dump") < script.index("-delete")

    def test_a_restore_test_exists_and_protects_production(self) -> None:
        script = (DEPLOY / "backup" / "restore-test.sh").read_text(encoding="utf-8")

        assert "pg_restore" in script
        assert "alembic_version" in script
        # Garde-fou : un bug de nommage ne doit jamais viser la production.
        assert "PRODUCTION_DB" in script
        assert "DROP DATABASE IF EXISTS $SCRATCH_DB" in script


class TestSystemdUnits:
    """PLAN sections 121-122 et 126, version hors Docker."""

    def test_there_is_a_unit_per_background_service(self) -> None:
        names = {unit.stem.removeprefix("hermes-") for unit in UNITS}

        assert {"watcher", "scheduler", "event-worker"} <= names

    @pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
    def test_each_unit_reads_its_secrets_from_a_file(self, unit: Path) -> None:
        text = unit.read_text(encoding="utf-8")

        if "ExecStart=/opt/hermes-forex/.venv/bin/python" in text:
            assert "EnvironmentFile=" in text
        # `Environment=` inline apparait dans `systemctl show` : aucun secret
        # ne doit y transiter.
        for line in text.splitlines():
            if line.startswith("Environment="):
                assert not re.search(r"KEY|PASSWORD|SECRET", line) or "FILE" in line

    @pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
    def test_each_unit_runs_unprivileged(self, unit: Path) -> None:
        text = unit.read_text(encoding="utf-8")

        assert "NoNewPrivileges=true" in text
        assert "ProtectSystem=strict" in text

    @pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
    def test_the_restart_limit_is_declared_in_the_unit_section(self, unit: Path) -> None:
        """Depuis systemd 229, `StartLimit*` est ignore dans la section Service."""
        directives = _directives(unit)
        if "StartLimitBurst" not in {key for _, key in directives}:
            return

        assert ("Unit", "StartLimitBurst") in directives
        assert ("Service", "StartLimitBurst") not in directives

    def test_the_long_running_units_stop_gracefully(self) -> None:
        """SIGTERM laisse le tour en cours valider sa transaction."""
        for name in ("watcher", "scheduler", "event-worker"):
            text = (DEPLOY / "systemd" / f"hermes-{name}.service").read_text(encoding="utf-8")

            assert "KillSignal=SIGTERM" in text
            assert "TimeoutStopSec=" in text

    def test_the_clock_is_checked_periodically(self) -> None:
        """PLAN section 126 : horloge systeme fiable obligatoire."""
        timer = (DEPLOY / "systemd" / "hermes-clock-check.timer").read_text(encoding="utf-8")
        script = (DEPLOY / "systemd" / "clock-check.sh").read_text(encoding="utf-8")

        assert "OnUnitActiveSec=" in timer
        assert "NTPSynchronized" in script


class TestShellScripts:
    @pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
    def test_scripts_fail_loudly(self, script: Path) -> None:
        """Sans `set -euo pipefail`, un dump rate produit un fichier vide."""
        text = script.read_text(encoding="utf-8")

        assert text.startswith("#!/usr/bin/env bash")
        assert "set -euo pipefail" in text

    @pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda p: p.name)
    def test_no_password_is_passed_on_a_command_line(self, script: Path) -> None:
        """Un mot de passe en argument est visible dans `ps` pour tout l'hote."""
        text = script.read_text(encoding="utf-8")

        assert "--password=" not in text
        assert "-pass pass:" not in text
