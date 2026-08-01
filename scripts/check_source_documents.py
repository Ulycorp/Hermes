"""Verifie que les documents metier n'ont pas change a l'insu du systeme.

PLAN section 6 : l'inventaire documentaire doit permettre de savoir « quelles
regles etaient utilisees par une version du systeme ». Un tableau d'empreintes
recopie a la main ne le garantit pas : il pourrit en silence.

Ce script recalcule les SHA256 des six documents source et les compare a ceux
publies dans `docs/architecture/source-documents.md`. Toute divergence fait
echouer la CI — modifier une regle metier devient un evenement visible.

Usage :
    python scripts/check_source_documents.py            # verifie
    python scripts/check_source_documents.py --update   # apres un changement assume
"""

import argparse
import hashlib
import re
import sys
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parent.parent
INVENTORY: Final = ROOT / "docs" / "architecture" / "source-documents.md"

#: Les six documents de PLAN section 6, puis les trois documents de
#: l'enrichissement day trading, dans l'ordre de l'inventaire.
#:
#: Les trois derniers sont arrives apres coup et **modifient des regles
#: figees** par les six premiers (journee logique Paris, flat quotidien,
#: risque final a 0,25 %). Ils sont donc des sources de verite metier a part
#: entiere, pas des notes : les omettre laisserait la CI valider un systeme
#: dont la moitie des regles n'est plus tracee.
SOURCE_DOCUMENTS: Final[tuple[Path, ...]] = (
    ROOT / "docs" / "strategie" / "strategie_fondamentale_forex_hermes.md",
    ROOT / "docs" / "strategie" / "strategie_analyse_technique_forex_hermes.md",
    ROOT / "docs" / "strategie" / "sheet.md",
    ROOT / "docs" / "implementation" / "HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md",
    ROOT / "docs" / "implementation" / "HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md",
    ROOT / "docs" / "implementation" / "HERMES_FOREX_FONCTIONNEMENT_COMPLET.md",
    ROOT / "docs" / "strategie" / "ameliorations_daytrading.md",
    ROOT / "docs" / "strategie" / "routine_quotidienne_daytrading.md",
    ROOT / "docs" / "implementation" / "HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md",
)

_ROW = re.compile(r"^\|\s*`(?P<name>[^`]+\.md)`\s*\|\s*`(?P<sha>[0-9a-f]{64})`\s*\|", re.MULTILINE)


def sha256_of(path: Path) -> str:
    """Empreinte du contenu **binaire** : une fin de ligne modifiee compte."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def published_hashes() -> dict[str, str]:
    """Empreintes publiees dans l'inventaire, par nom de fichier."""
    content = INVENTORY.read_text(encoding="utf-8")
    return {match["name"]: match["sha"] for match in _ROW.finditer(content)}


def actual_hashes() -> dict[str, str]:
    return {path.name: sha256_of(path) for path in SOURCE_DOCUMENTS}


def drifted() -> list[str]:
    """Documents absents de l'inventaire, manquants sur disque, ou modifies."""
    published = published_hashes()
    problems: list[str] = []

    for path in SOURCE_DOCUMENTS:
        if not path.exists():
            problems.append(f"{path.name} : document source introuvable")
            continue
        if path.name not in published:
            problems.append(f"{path.name} : absent de l'inventaire")
            continue
        current = sha256_of(path)
        if current != published[path.name]:
            problems.append(
                f"{path.name} : empreinte modifiee\n"
                f"    publiee : {published[path.name]}\n"
                f"    actuelle: {current}"
            )

    known = {path.name for path in SOURCE_DOCUMENTS}
    for name in published:
        if name not in known:
            problems.append(f"{name} : inventorie mais absent de la liste des sources")
    return problems


def update_inventory() -> int:
    """Reecrit les empreintes et les nombres de lignes dans l'inventaire."""
    content = INVENTORY.read_text(encoding="utf-8")
    replaced = 0

    for path in SOURCE_DOCUMENTS:
        pattern = re.compile(
            rf"(\|\s*`{re.escape(path.name)}`\s*\|\s*`)[0-9a-f]{{64}}(`\s*\|\s*)\d+(\s*\|)"
        )
        content, count = pattern.subn(
            rf"\g<1>{sha256_of(path)}\g<2>{line_count(path)}\g<3>", content
        )
        replaced += count

    INVENTORY.write_text(content, encoding="utf-8")
    print(f"{replaced} empreinte(s) mise(s) a jour dans {INVENTORY.name}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update",
        action="store_true",
        help="reecrit les empreintes apres un changement assume des documents",
    )
    args = parser.parse_args()

    if args.update:
        return update_inventory()

    problems = drifted()
    if problems:
        print("Documents metier desynchronises de l'inventaire :")
        for problem in problems:
            print(f"  - {problem}")
        print()
        print("Un document metier a change. Verifier que les regles extraites dans")
        print("docs/architecture/business-rules-matrix.md restent exactes, puis :")
        print("    python scripts/check_source_documents.py --update")
        return 1

    print(f"{len(SOURCE_DOCUMENTS)} documents source conformes a l'inventaire.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
