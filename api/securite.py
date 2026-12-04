"""Authentification par jeton JWT (HS256), 3 rôles : agriculteur, conseiller, admin.

- POST /token avec {"utilisateur", "mot_de_passe"} → jeton valable API_JWT_DUREE_MIN minutes (60 par défaut) ;
- chaque appel protégé envoie l'en-tête « Authorization: Bearer <jeton> » ;
- sans jeton, jeton faux ou expiré : 401 ; rôle insuffisant : 403.

Comptes de démonstration : un par rôle (identifiant = nom du rôle). Mots de passe et clé de signature dans .env
(API_MDP_AGRICULTEUR, API_MDP_CONSEILLER, API_MDP_ADMIN, API_JWT_SECRET) : jamais dans le code.
"""
from __future__ import annotations

import hmac
import os
import time
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ROLES = ("agriculteur", "conseiller", "admin")
ALGORITHME = "HS256"
porteur = HTTPBearer(auto_error=False, description="Jeton obtenu par POST /token")


def _secret() -> str:
    s = os.getenv("API_JWT_SECRET", "")
    if len(s) < 32:
        raise HTTPException(503, "authentification non configurée (API_JWT_SECRET, au moins 32 caractères)")
    return s


def duree_s() -> int:
    return int(os.getenv("API_JWT_DUREE_MIN", "60")) * 60


def verifier(utilisateur: str, mot_de_passe: str) -> str | None:
    """Rôle de l'utilisateur si le mot de passe est bon, sinon None (comparaison à temps constant)."""
    if utilisateur not in ROLES:
        return None
    attendu = os.getenv(f"API_MDP_{utilisateur.upper()}", "")
    return utilisateur if attendu and hmac.compare_digest(attendu.encode(), mot_de_passe.encode()) else None


def creer_jeton(utilisateur: str, role: str) -> str:
    maintenant = int(time.time())
    return jwt.encode({"sub": utilisateur, "role": role, "iat": maintenant, "exp": maintenant + duree_s()},
                      _secret(), algorithm=ALGORITHME)


def _refus(message: str) -> HTTPException:
    return HTTPException(401, message, headers={"WWW-Authenticate": "Bearer"})


def utilisateur_courant(cred: Annotated[HTTPAuthorizationCredentials | None, Depends(porteur)]) -> dict:
    if cred is None or cred.scheme.lower() != "bearer":
        raise _refus("jeton manquant : en-tête « Authorization: Bearer <jeton> » (POST /token)")
    try:
        contenu = jwt.decode(cred.credentials, _secret(), algorithms=[ALGORITHME], options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise _refus("jeton expiré : en demander un nouveau (POST /token)") from None
    except jwt.InvalidTokenError:
        raise _refus("jeton invalide") from None
    if contenu.get("role") not in ROLES:
        raise _refus("jeton invalide")
    return contenu


def exiger(*roles: str):
    """Dépendance FastAPI : l'appel n'est permis qu'à ces rôles (403 sinon)."""

    def controle(u: Annotated[dict, Depends(utilisateur_courant)]) -> dict:
        if u["role"] not in roles:
            raise HTTPException(403, f"accès réservé : {', '.join(roles)} (vous êtes « {u['role']} »)")
        return u

    return controle


tous_les_roles = exiger(*ROLES)
