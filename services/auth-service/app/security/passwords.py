"""Mots de passe et clés d'API hachés en bcrypt, jamais stockés en clair.
Les empreintes $2y$ (format PHP) et $2b$ (Python) sont équivalentes : on accepte les deux.

Entrées : secret en clair (mot de passe, clé d'API d'un compte technique, refresh token).
Sorties : hash_secret() > empreinte bcrypt coût 12 ; verify_secret() > booléen (False si l'empreinte est mal formée) ;
fingerprint() > empreinte SHA-256 hexadécimale d'un refresh token (colonne auth.refresh_tokens.token_hash).
Utilisé par services/auth_service.py, services/admin_service.py et seed.py (comptes de démonstration et comptes techniques)."""
import hashlib

import bcrypt

COST = 12


def hash_secret(secret: str) -> str:
    return bcrypt.hashpw(secret.encode(), bcrypt.gensalt(COST)).decode()


def verify_secret(secret: str, hashed: str) -> bool:
    if hashed.startswith("$2y$"):
        hashed = "$2b$" + hashed[4:]
    try:
        return bcrypt.checkpw(secret.encode(), hashed.encode())
    except ValueError:
        return False


def fingerprint(token: str) -> str:
    """Les refresh tokens sont stockés sous forme d'empreinte SHA-256."""
    return hashlib.sha256(token.encode()).hexdigest()
