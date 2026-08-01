"""Intégrité de la matrice des règles métier (phase 0, étape 0.2).

PLAN §7 : les IDs `FUND-/TECH-/RISK-/EXEC-/SYSTEM-` sont destinés aux logs,
aux refus, aux audits, aux tests et au dashboard. Un identifiant n'a de valeur
que s'il est **stable** : ces tests interdisent qu'il change, disparaisse ou
se dédouble sans que la CI le voie.

Quatre domaines ont un registre exécutable ; la synchronisation document ↔ code
est vérifiée dans les deux sens. FUND et SYSTEM sont documentaires : seule
leur bonne formation est vérifiée.
"""

import re
from pathlib import Path
from typing import Final

import pytest

from engines.calendar.rules import ROUTINE_RULES
from engines.risk.rules import RULES as RISK_RULES
from engines.technical.rules import HARD_GATES
from engines.technical.rules import RULES as TECH_RULES
from gateways.execution.rules import RULES as EXEC_RULES

MATRIX: Final = (
    Path(__file__).resolve().parents[2] / "docs" / "architecture" / "business-rules-matrix.md"
)
INVENTORY: Final = (
    Path(__file__).resolve().parents[2] / "docs" / "architecture" / "source-documents.md"
)

DOMAINS: Final = ("FUND", "TECH", "RISK", "EXEC", "SYSTEM", "ROUTINE")

#: Les quatre domaines dont une implémentation applique les règles.
EXECUTABLE: Final = {
    "RISK": RISK_RULES,
    "EXEC": EXEC_RULES,
    "TECH": TECH_RULES,
    "ROUTINE": ROUTINE_RULES,
}


@pytest.fixture(scope="module")
def matrix() -> str:
    return MATRIX.read_text(encoding="utf-8")


def ids_in(content: str, domain: str) -> list[str]:
    """IDs d'un domaine, dans l'ordre d'apparition."""
    return re.findall(rf"\b{domain}-\d{{3}}\b", content)


class TestMatrixIntegrity:
    def test_every_domain_is_present_and_populated(self, matrix: str) -> None:
        """Le critère de sortie de la phase 0 exige cinq domaines ; ROUTINE en ajoute un."""
        for domain in DOMAINS:
            assert ids_in(matrix, domain), f"aucune règle {domain} dans la matrice"

    @pytest.mark.parametrize("domain", DOMAINS)
    def test_ids_are_unique(self, matrix: str, domain: str) -> None:
        """Un ID réutilisé rendrait tout refus ambigu."""
        rows = [
            line for line in matrix.splitlines() if re.match(rf"^\|\s*{domain}-\d{{3}}\s*\|", line)
        ]
        declared = [re.findall(rf"{domain}-\d{{3}}", line)[0] for line in rows]

        assert len(declared) == len(set(declared)), f"IDs {domain} dupliqués"

    @pytest.mark.parametrize("domain", DOMAINS)
    def test_numbering_has_no_gap(self, matrix: str, domain: str) -> None:
        """Un trou signale une règle supprimée : elle doit être marquée, pas effacée."""
        numbers = sorted(
            {
                int(rule_id.split("-")[1])
                for line in matrix.splitlines()
                if re.match(rf"^\|\s*{domain}-\d{{3}}\s*\|", line)
                for rule_id in re.findall(rf"{domain}-\d{{3}}", line)
            }
        )

        assert numbers == list(range(1, len(numbers) + 1)), (
            f"numérotation {domain} discontinue : {numbers}"
        )

    @pytest.mark.parametrize("domain", DOMAINS)
    def test_every_row_cites_a_source(self, matrix: str, domain: str) -> None:
        """Une règle sans source est une règle inventée (SYSTEM-027)."""
        for line in matrix.splitlines():
            if not re.match(rf"^\|\s*{domain}-\d{{3}}\s*\|", line):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            assert cells[-1], f"{cells[0]} : colonne source vide"
            assert re.search(r"§\d+", cells[-1]), f"{cells[0]} : source sans référence de section"


class TestExecutableRegistries:
    @pytest.mark.parametrize("domain", sorted(EXECUTABLE))
    def test_registry_and_document_agree(self, matrix: str, domain: str) -> None:
        """Dans les deux sens : rien dans le code qui manque au document, et l'inverse."""
        documented = {
            rule_id
            for line in matrix.splitlines()
            if re.match(rf"^\|\s*{domain}-\d{{3}}\s*\|", line)
            for rule_id in re.findall(rf"{domain}-\d{{3}}", line)
        }

        assert documented == set(EXECUTABLE[domain])

    @pytest.mark.parametrize("domain", sorted(EXECUTABLE))
    def test_rules_are_well_formed(self, domain: str) -> None:
        for rule_id, entry in EXECUTABLE[domain].items():
            assert rule_id == entry.rule_id
            assert rule_id.startswith(f"{domain}-")
            assert entry.statement
            assert entry.source


class TestTechnicalRegistry:
    def test_the_eleven_hard_gates_are_declared(self) -> None:
        """Stratégie technique §15 : onze gates, ni plus ni moins."""
        assert len(HARD_GATES) == 11
        for rule_id in HARD_GATES:
            assert TECH_RULES[rule_id].kind == "HARD_GATE"
            assert TECH_RULES[rule_id].statement.startswith("Gate ")

    def test_gates_are_numbered_in_document_order(self) -> None:
        for index, rule_id in enumerate(HARD_GATES, start=1):
            assert TECH_RULES[rule_id].statement.startswith(f"Gate {index} ")

    def test_risk_bearing_gates_are_rechecked_by_the_risk_engine(self) -> None:
        """Gates 8 à 11 portent sur le risque : ils ne peuvent pas rester au LLM.

        Le Risk Engine recalcule le R/R, l'événement macro, le spread et
        l'exposition, et ne fait jamais confiance à ce qu'Hermes transmet
        (RISK-010, invariant 2).
        """
        for rule_id in HARD_GATES[7:]:
            assert TECH_RULES[rule_id].enforced_by == "RISK_ENGINE", rule_id

    def test_no_technical_rule_claims_to_be_enforced_by_the_gateway(self) -> None:
        """Le Gateway exécute ; il n'arbitre aucune règle d'analyse."""
        assert all(entry.enforced_by != "GATEWAY" for entry in TECH_RULES.values())

    def test_interpreted_rules_are_declared_as_such(self) -> None:
        """Une règle appliquée par Hermes n'a aucune garantie déterministe.

        Le document doit le dire : ce test empêche qu'une règle bascule
        silencieusement de HERMES à ENGINE sans que personne l'implémente.
        """
        interpreted = {rid for rid, entry in TECH_RULES.items() if entry.enforced_by == "HERMES"}
        computed = {rid for rid, entry in TECH_RULES.items() if entry.enforced_by == "ENGINE"}

        assert interpreted
        assert computed
        assert interpreted.isdisjoint(computed)


class TestSourceTraceability:
    def test_the_inventory_matches_the_documents_on_disk(self) -> None:
        """PLAN §6 : savoir quelles règles s'appliquaient à une version donnée."""
        from scripts.check_source_documents import drifted

        assert drifted() == []

    def test_the_inventory_lists_the_nine_documents(self) -> None:
        content = INVENTORY.read_text(encoding="utf-8")

        for name in (
            "strategie_fondamentale_forex_hermes.md",
            "strategie_analyse_technique_forex_hermes.md",
            "sheet.md",
            "HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md",
            "HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md",
            "HERMES_FOREX_FONCTIONNEMENT_COMPLET.md",
            "ameliorations_daytrading.md",
            "routine_quotidienne_daytrading.md",
            "HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md",
        ):
            assert name in content
