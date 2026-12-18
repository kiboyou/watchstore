# Image commune à TOUS les services Python (FastAPI). Un nouveau service Python n'a pas besoin de Dockerfile :
# son compose.yaml passe SERVICE_DIR. Contexte de build = racine du dépôt (pour libs/ et contracts/).
# Utilisée par : auth, orders, inventory, payments, dashboard, logs (services/<nom>/compose.yaml) et seed-auth
#   (tools/compose.yaml, même image watchstore/auth:dev, entrypoint python -m app.seed).
# Entrées : libs/python/*/ (installées si pyproject.toml), <SERVICE_DIR>/requirements.txt, <SERVICE_DIR>/app, contracts/.
# Sortie : uvicorn app.main:app sur le port 8000 (--proxy-headers, derrière Traefik), utilisateur non root app (uid 10001),
#   HEALTHCHECK curl http://localhost:8000/healthz. L'uid d'exécution peut être remplacé par compose (user: HOST_UID pour auth).
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

# 1. Bibliothèque commune (installée seulement quand elle existe)
COPY libs/python /libs/python
RUN for lib in /libs/python/*/; do if [ -f "$lib/pyproject.toml" ]; then pip install "$lib"; fi; done

# 2. Dépendances du service (couche mise en cache tant que requirements.txt ne change pas)
ARG SERVICE_DIR
COPY ${SERVICE_DIR}/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# 3. Code du service et contrats (lecture seule)
COPY ${SERVICE_DIR}/app ./app
COPY contracts /contracts
RUN useradd --uid 10001 --no-create-home app
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD curl -sf http://localhost:8000/healthz || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
