"""NDVI mensuel des zones agricoles (Sentinel-2 L2A) via l'API Statistiques de Copernicus Data Space.

Le NDVI mesure la vigueur de la végétation (−1 à 1 ; > 0,3 : végétation bien verte).
Pour chaque zone et chaque mois : mosaïque des pixels les moins nuageux, nuages et ombres masqués.

Identifiants : CDSE_CLIENT_ID et CDSE_CLIENT_SECRET dans .env (compte gratuit + « OAuth client »).
Sortie      : data/raw/sentinel2_ndvi/ndvi_mensuel.csv
Usage       : python -m src.ingest.ndvi
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import pandas as pd
import yaml

from src.ingest.datagov import session_http

log = logging.getLogger("ingest.ndvi")

URL_JETON = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
URL_STATS = "https://sh.dataspace.copernicus.eu/api/v1/statistics"

EVALSCRIPT = """//VERSION=3
function setup() {
  return {input: [{bands: ["B04", "B08", "SCL", "dataMask"]}],
          output: [{id: "ndvi", bands: 1, sampleType: "FLOAT32"}, {id: "dataMask", bands: 1}]};
}
function evaluatePixel(s) {
  // Pixels exclus : sans donnée, saturés, ombres, nuages, cirrus (classes SCL 0, 1, 3, 8, 9, 10)
  const clair = ![0, 1, 3, 8, 9, 10].includes(s.SCL);
  const ndvi = (s.B08 - s.B04) / (s.B08 + s.B04);
  return {ndvi: [ndvi], dataMask: [s.dataMask && clair && isFinite(ndvi) ? 1 : 0]};
}"""


def jeton(session) -> str:
    cid, secret = os.environ.get("CDSE_CLIENT_ID"), os.environ.get("CDSE_CLIENT_SECRET")
    if not cid or not secret:
        raise SystemExit("CDSE_CLIENT_ID / CDSE_CLIENT_SECRET absents de l'environnement (voir .env.example)")
    r = session.post(URL_JETON, data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret},
                     timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def requete(bbox: list[float], debut: str, fin: str, res: float) -> dict:
    return {
        "input": {
            "bounds": {"bbox": bbox, "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {"mosaickingOrder": "leastCC"}}],
        },
        "aggregation": {
            "timeRange": {"from": f"{debut}T00:00:00Z", "to": f"{fin}T00:00:00Z"},
            "aggregationInterval": {"of": "P1M"},
            "evalscript": EVALSCRIPT, "resx": res, "resy": res,
        },
        "calculations": {"ndvi": {"statistics": {"default": {"percentiles": {"k": [25, 50, 75]}}}}},
    }


def ingerer(params: dict) -> pd.DataFrame:
    conf = params["sentinel2"]
    s = session_http(("GET", "POST"))  # ces POST ne font que lire des statistiques : on peut les réessayer
    entetes = {"Authorization": f"Bearer {jeton(s)}"}
    lignes, unites = [], 0.0
    for zone, bbox in conf["zones"].items():
        r = s.post(URL_STATS, json=requete(bbox, conf["debut"], conf["fin"], conf["resolution_deg"]),
                   headers=entetes, timeout=600)
        if not r.ok:
            raise RuntimeError(f"{zone} : HTTP {r.status_code} {r.text[:300]}")
        unites += float(r.headers.get("x-processingunits-spent", 0))
        for d in r.json()["data"]:
            st = d["outputs"]["ndvi"]["bands"]["B0"]["stats"]
            n, vides = st.get("sampleCount", 0), st.get("noDataCount", 0)
            pct = st.get("percentiles", {})
            lignes.append({
                "zone": zone, "mois": d["interval"]["from"][:7],
                "ndvi_moyen": st.get("mean"), "ndvi_p25": pct.get("25.0"), "ndvi_median": pct.get("50.0"),
                "ndvi_p75": pct.get("75.0"), "ndvi_ecart_type": st.get("stDev"),
                "part_pixels_valides": round((n - vides) / n, 4) if n else 0.0,
            })
        log.info("%s : %d mois", zone, sum(1 for x in lignes if x["zone"] == zone))
    df = pd.DataFrame(lignes).sort_values(["zone", "mois"])
    dossier = Path(conf["dossier"])
    dossier.mkdir(parents=True, exist_ok=True)
    df.to_csv(dossier / "ndvi_mensuel.csv", index=False, float_format="%.4f")
    log.info("terminé : %d lignes, %.0f unités de traitement Copernicus consommées", len(df), unites)
    return df


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--params", default="params.yaml")
    ingerer(yaml.safe_load(Path(ap.parse_args().params).read_text()))


if __name__ == "__main__":
    main()
