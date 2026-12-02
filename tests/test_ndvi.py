"""Tests du module NDVI : construction de la requête (sans réseau) et qualité du fichier téléchargé."""
from pathlib import Path

import pandas as pd
import pytest

from src.ingest.ndvi import EVALSCRIPT, requete

FICHIER = Path(__file__).resolve().parents[1] / "data" / "raw" / "sentinel2_ndvi" / "ndvi_mensuel.csv"


def test_requete_mensuelle_et_masque_nuages():
    r = requete([-9.5, 30.0, -9.2, 30.2], "2020-09-01", "2021-09-01", 0.0005)
    assert r["aggregation"]["aggregationInterval"]["of"] == "P1M"
    assert r["aggregation"]["timeRange"]["from"] == "2020-09-01T00:00:00Z"
    assert r["input"]["data"][0]["type"] == "sentinel-2-l2a"
    assert "SCL" in EVALSCRIPT and "[0, 1, 3, 8, 9, 10]" in EVALSCRIPT


@pytest.mark.skipif(not FICHIER.exists(), reason="NDVI absent : lancer make ingest ou dvc pull")
def test_ndvi_plausible():
    d = pd.read_csv(FICHIER)
    assert d.ndvi_moyen.between(-1, 1).all()
    assert not d.duplicated(["zone", "mois"]).any()
    assert (d.groupby("zone").size() >= 90).all()
