"""Actifs du profil Hermes : SOUL, skills, configurations (PLAN sections 75-77).

Les prompts dependent des schemas et des regles versionnees, pas de texte
informel (PLAN section 139) : ces tests verifient que chaque actif reste
structure, reference des regles existantes, et que les configurations MCP
par role restent derivees du catalogue.
"""

import json
import re
from pathlib import Path
from typing import Final

import pytest

from infrastructure.hermes import load_profiles
from scripts.export_hermes_config import LLM_ROLES, config_for, outdated

ROOT: Final = Path(__file__).resolve().parents[2]
SOUL: Final = ROOT / "hermes" / "SOUL.md"
SKILLS_DIR: Final = ROOT / "hermes" / "skills"
MATRIX: Final = ROOT / "docs" / "architecture" / "business-rules-matrix.md"

#: Les douze skills exiges par MASTER section 7.
REQUIRED_SKILLS: Final = (
    "forex-fundamental-analysis",
    "forex-technical-analysis",
    "dow-theory",
    "multitimeframe-zones",
    "bollinger-context",
    "candlestick-entry",
    "forex-risk-management",
    "portfolio-management",
    "event-risk",
    "trade-review",
    "post-trade-analysis",
    "trade-journal",
)

#: Sections imposees par PLAN section 77 (purpose, inputs, procedure, tools,
#: output schema, stop conditions, forbidden actions, strategy version).
REQUIRED_SECTIONS: Final = (
    "## Objet",
    "## Entrées",
    "## Procédure",
    "## Outils",
    "## Sortie",
    "## Conditions d'arrêt",
    "## Actions interdites",
    "## Version de stratégie",
)

_RULE_ID = re.compile(r"\b(?:FUND|TECH|RISK|EXEC|SYSTEM)-\d{3}\b")


def known_rule_ids() -> set[str]:
    return set(_RULE_ID.findall(MATRIX.read_text(encoding="utf-8")))


class TestSoul:
    def test_the_soul_exists_and_carries_the_master_21_invariants(self) -> None:
        content = SOUL.read_text(encoding="utf-8")

        for fragment in (
            "unique décideur",  # MASTER §21 : unique decideur metier
            "n'inventes jamais une donnée",
            "fait, estimation et hypothèse",
            "raisons de ne pas trader",
            "`WAIT` et `NO_TRADE` sont des résultats normaux",
            "veto",
            "persistée",
            "leçons",
            "stratégie",
        ):
            assert fragment in content, f"SOUL sans invariant : {fragment}"

    def test_the_soul_cites_only_existing_rules(self) -> None:
        cited = set(_RULE_ID.findall(SOUL.read_text(encoding="utf-8")))

        assert cited, "le SOUL doit pointer vers la couche de regles versionnees"
        assert cited <= known_rule_ids()


class TestSkills:
    def test_the_twelve_required_skills_exist(self) -> None:
        """MASTER section 7 : creer au minimum ces douze skills."""
        present = {path.name for path in SKILLS_DIR.iterdir() if path.is_dir()}

        assert set(REQUIRED_SKILLS) <= present

    @pytest.mark.parametrize("name", REQUIRED_SKILLS)
    def test_every_skill_has_the_required_sections(self, name: str) -> None:
        """PLAN section 77 : chaque skill declare ses huit rubriques."""
        content = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")

        for section in REQUIRED_SECTIONS:
            assert section in content, f"{name} : rubrique manquante {section}"

    @pytest.mark.parametrize("name", REQUIRED_SKILLS)
    def test_every_skill_points_to_versioned_rules(self, name: str) -> None:
        """MASTER section 7 : pointer vers les regles, ne pas les dupliquer."""
        content = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
        cited = set(_RULE_ID.findall(content))

        assert cited, f"{name} : aucune reference de regle"
        unknown = cited - known_rule_ids()
        assert not unknown, f"{name} : regles inexistantes citees : {sorted(unknown)}"

    @pytest.mark.parametrize("name", REQUIRED_SKILLS)
    def test_no_skill_duplicates_the_business_documents(self, name: str) -> None:
        """Un skill reste un pointeur : jamais un document metier recopie."""
        content = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")

        assert len(content) < 4000, f"{name} : trop long pour un pointeur"


class TestMcpConfigs:
    def test_the_generated_configs_are_in_sync(self) -> None:
        assert outdated() == []

    def test_each_llm_role_has_exactly_its_visible_servers(self) -> None:
        from mcp.catalogue import CATALOGUE

        for role in LLM_ROLES:
            config = config_for(role)
            served = set(config["mcpServers"])
            visible = {spec.server for spec in CATALOGUE.visible_to(role)}
            # Restriction possible (broker non servi), elargissement jamais.
            assert served <= visible, role.value
            assert "broker-write" not in served

    def test_no_config_exists_for_llm_free_components(self) -> None:
        """Watcher et Gateway sont du code (invariant 3) : pas de session LLM."""
        names = {path.stem for path in (ROOT / "hermes" / "config" / "mcp").glob("*.json")}

        assert "WATCHER" not in names
        assert "EXECUTION_GATEWAY" not in names

    def test_every_config_launches_the_stdio_server_with_the_right_role(self) -> None:
        for role in LLM_ROLES:
            path = ROOT / "hermes" / "config" / "mcp" / f"{role.value}.json"
            document = json.loads(path.read_text(encoding="utf-8"))
            for name, entry in document["mcpServers"].items():
                assert entry["args"][:3] == ["scripts/serve_mcp.py", "--server", name]
                assert entry["args"][4] == role.value


class TestModelProfiles:
    def test_profiles_load_for_every_llm_role(self) -> None:
        profiles = load_profiles(ROOT / "hermes" / "config" / "models.json")

        for role in LLM_ROLES:
            assert role.value in profiles, role.value

    def test_hermes_keeps_its_session_analysts_stay_ephemeral(self) -> None:
        """PLAN section 75 : persistance de session pour Hermes seulement."""
        profiles = load_profiles(ROOT / "hermes" / "config" / "models.json")

        assert profiles["HERMES"].persist_session is True
        for role in LLM_ROLES:
            if role.value != "HERMES":
                assert profiles[role.value].persist_session is False, role.value

    def test_every_profile_has_a_budget_and_a_fallback(self) -> None:
        """PLAN sections 152-153 : cout borne, repli d'analyse defini."""
        profiles = load_profiles(ROOT / "hermes" / "config" / "models.json")

        for role in LLM_ROLES:
            profile = profiles[role.value]
            assert profile.max_budget_usd > 0
            assert profile.fallback_model, role.value
