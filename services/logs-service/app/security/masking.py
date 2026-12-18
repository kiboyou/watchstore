"""Masquage des données sensibles avant affichage (défense en profondeur : le collecteur masque déjà).

Entrée : une chaîne (ligne de log Loki, chemin HTTP d'une entrée d'audit).
Sortie : la même chaîne où sont remplacés les emails (***@***, sauf @watchstore.local), les jetons Bearer, les JWT nus,
les suites de 13 à 19 chiffres (numéros de carte) et les valeurs des clés password, api_key, secret, refresh_token.
Utilisé par services/log_search_service.py (lignes Loki) et services/audit_service.py (append). Le masquage côté collecteur est dans observability/fluent-bit/normalize.lua.
"""
import re

PATTERNS = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "***@***"),                     # emails
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer ***"),                                # jetons
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "***jwt***"),              # JWT nus
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "***carte***"),                                         # numéros de carte
    (re.compile(r'(?i)("?(?:password|api_key|secret|refresh_token)"?\s*[:=]\s*)"[^"]*"'), r'\1"***"'),
]
# Exceptions : un e-mail de compte de démonstration interne n'est pas une donnée client
ALLOWED = re.compile(r"@watchstore\.local$")


def mask(text: str) -> str:
    for pattern, repl in PATTERNS:
        if repl == "***@***":
            text = pattern.sub(lambda m, r=repl: m.group(0) if ALLOWED.search(m.group(0)) else r, text)
        else:
            text = pattern.sub(repl, text)
    return text
