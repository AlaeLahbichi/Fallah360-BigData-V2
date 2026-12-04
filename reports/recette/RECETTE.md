# Phase 10 · Recette du pipeline automatisé Fellah360

Date : 04/12/2026. Environnement : cluster kind `fellah360` (API ×2, port 18000), Prefect (9 déploiements servis),
MLflow, DVC + MinIO, Node-RED → Mailpit (e-mail) + ntfy, téléphone Samsung SM-A576B (application Fellah360 + ntfy).

## Résultat : 9 critères sur 9 acceptés (après 3 corrections)

| # | Critère (feuille de route p. 15) | Résultat | Mesure | Preuves |
|---|---|---|---|---|
| 1 | Nouveau fichier data.gov.ma → ingestion, ré-entraînement, prévisions sans intervention | ✅ | dépôt → prévisions : **1 min 17 s** ; dérive → ré-entraînement M2 complet : 59 min, 0 intervention | `depot_nouveau_fichier.json`, `reentrainement_auto_m2.log`, `promotion_refusee_m2_reentrainement.json` |
| 2 | git clone + dvc pull + dvc repro = mêmes résultats sur une autre machine | ✅ (corrigé) | 18 fichiers produits identiques à l'octet ; après correction, `dvc status` propre sur le clone | `dvc_repro_deux_fois.txt` |
| 3 | dvc repro lancé deux fois : rien ne se relance la 2ᵉ fois | ✅ | 20 étapes ignorées, ~0,9 s | `dvc_repro_deux_fois.txt` |
| 4 | Un challenger qui échoue Fairlearn est refusé et l'équipe alertée | ✅ (corrigé) | M4 v2 refusé (écart entre groupes 0,36 > 0,15) ; e-mail + ntfy équipe en 4,9 s | `promotion_refusee_fairlearn_m4.json` |
| 5 | Nouveau champion → mise à jour Kubernetes sans erreur pour l'utilisateur | ✅ (corrigé) | image construite + déployée en 56 s ; **0 erreur sur 258 requêtes** pendant 3 mises à jour | `nouveau_champion_deploiement.json`, `sonde_apres_correction.json` |
| 6 | p(sèche) > 0,6 → notification sur le téléphone en moins de 5 min | ✅ (écart noté) | API → Node-RED → ntfy → téléphone en **4,5 s** | `predict_flow_telephone.log`, `screens/phase10_recette/1_*.png` |
| 7 | Téléphone hors ligne → dernières prévisions toujours visibles | ✅ | mode avion : Accueil et Saison affichés depuis le cache, bandeau « Hors ligne » | `screens/phase10_recette/3_*.png`, `4_*.png` |
| 8 | Sans jeton / date invalide → 401 / 422 avec message clair | ✅ | 7 cas vérifiés (401 ×3, 422 ×3, 200) | `securite_api.txt` |
| 9 | Retour arrière → modèle précédent remis en moins de 5 min | ✅ | M4 v2 → v1 en **17,7 s** (Kubernetes 12,3 s) | `retour_arriere_modele_m4.json` |

Captures Prefect des flux automatisés de la recette : `screens/phase10_recette/prefect/` (1 déploiements et
planifications, 2 liste des exécutions, 3-4 ingest_flow lancé par le dépôt, 5 predict_flow enchaîné, 6 monitor_flow
qui détecte la dérive de M2, 7 train_flow de ré-entraînement (59 min), 8 porte de qualité : v5 refusée, alerte envoyée).

Tests automatiques : 122 réussis, 4 ignorés (intégration API sans `API_URL`) ; contre le cluster : 4/4 réussis (`pytest.txt`).

## Défauts trouvés pendant la recette

| # | Défaut | Effet | État |
|---|---|---|---|
| 1 | DVC calculait l'empreinte de `src/parse` en incluant `__pycache__/*.pyc` (différent sur chaque machine) | l'étape `parse` se relançait sur une autre machine (résultats identiques malgré tout) | **corrigé** : `.dvcignore` (`__pycache__/`, `*.pyc`), `dvc commit parse` |
| 2 | `promote.py` n'alertait l'équipe que si `NODERED_URL` était défini (absent de `.env`) | un refus de promotion n'arrivait ni par e-mail ni sur ntfy | **corrigé** : même envoi que les flows (`src/flows/commun.envoyer`) + test de non-régression |
| 3 | L'alerte « saison sèche » part sur la classe la plus probable, pas sur p(sèche) > 0,6 | alertes envoyées à 35-41 % (les cas > 0,6 déclenchent bien) | **ouvert** : décision à prendre (changer la règle demande de redéployer l'API) |
| 4 | Pendant une mise à jour, un pod s'arrêtait avant d'être retiré du Service | ~1 % des requêtes perdues (7/516, « connexion fermée sans réponse ») | **corrigé** : `preStop` de 8 s dans `k8s/manifestes/40-api.yaml` → 0/258 |

## Observations

- Aucune version actuelle de M1 à M4 ne passe la porte de qualité (équité pour M1, M3, M4 ; calibration pour M2) :
  un nouveau champion « naturel » est aujourd'hui impossible ; le test 5 a été fait avec un champion posé à la main.
- Après un nouveau fichier, le ré-entraînement n'est pas immédiat : la dérive est contrôlée chaque jour à 07:30
  (ingest_flow ne lance que les prévisions). Délai maximal : 24 h, toujours sans intervention.
- Le journal de `registre_m2` écrit « @champion = v5 » alors qu'il s'agit du candidat proposé ; l'alias réel reste v1.
- Carte « Saison 2024-2025 » encore visible sur l'accueil de l'application mobile.

## État laissé après la recette

- Champions : M4 v1, M2 v1 (inchangés). M2 v5 à v8 enregistrées par le ré-entraînement (v5 = challenger refusé).
- Données : fichier de test retiré, `data/raw/datagov.dvc` d'origine, `dvc status` à jour.
- API du cluster : image `fellah360-api:champ-20261204-123653` (mêmes modèles v1), `preStop` appliqué.
