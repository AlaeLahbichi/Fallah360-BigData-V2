"""Exporte le contrat OpenAPI de l'API dans api/openapi.json (phase 6, étape 9).

Ce fichier sert à générer les clients de la plateforme web et de l'application mobile (phase 7). Il est versionné :
un changement de l'API se voit dans le diff, et la CI vérifie qu'il est à jour (make openapi après une modification).
Usage : python -m api.exporter_openapi [--verifier]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from api.main import app

SORTIE = Path(__file__).with_name("openapi.json")


def contrat() -> str:
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--verifier", action="store_true", help="échoue si api/openapi.json n'est pas à jour")
    if p.parse_args().verifier:
        if not SORTIE.exists() or SORTIE.read_text() != contrat():
            sys.exit("api/openapi.json n'est pas à jour : lancer make openapi")
        print("api/openapi.json à jour")
        return
    SORTIE.write_text(contrat())
    print(f"écrit : {SORTIE} ({len(app.openapi()['paths'])} chemins)")


if __name__ == "__main__":
    main()
