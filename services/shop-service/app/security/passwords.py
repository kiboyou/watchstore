"""Mots de passe des comptes clients (scrypt) et empreinte des jetons de session.

Entrées : mot de passe en clair, empreinte stockée « scrypt$<sel hex>$<hash hex> », jeton de session du cookie ws_session.
Sorties : hash_password() > empreinte scrypt (n=2**14, r=8, p=1, sel de 16 octets) ; check_password() > booléen
(comparaison à temps constant, False si le format est inconnu) ; token_hash() > SHA-256 hexadécimal (colonne
shop.sessions.token_hash : le jeton lui-même n'est jamais stocké). Utilisé par services/account_service.py.
"""
import hashlib
import hmac
import secrets


def hash_password(pwd: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(pwd.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


def check_password(pwd: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        return hmac.compare_digest(hashlib.scrypt(pwd.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), digest)
    except ValueError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
