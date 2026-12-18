"""Contrôle d'accès du service Logs : toutes les routes /v1/logs et /v1/audit sont réservées au rôle admin.

Sortie : ADMIN, dépendance FastAPI (require_role de watchstore_common.security) : 401 sans jeton valide, 403 sans le rôle,
refus journalisé access_denied (category=audit). Utilisé par routers/logs.py et routers/audit.py.
"""
from watchstore_common.security import require_role

ADMIN = require_role("admin")
