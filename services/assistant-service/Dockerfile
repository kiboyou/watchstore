# Image du service assistant (Python / FastAPI). Copiée par make new-service depuis scripts/templates/python/Dockerfile.
# Même recette que les autres services Python (ex. services/orders-service/Dockerfile).
# Contexte de build = racine du dépôt (pour libs/ et contracts/) ; SERVICE_DIR=services/assistant-service (compose.yaml).
# Entrées : libs/python/*/ (installées si pyproject.toml), <SERVICE_DIR>/requirements.txt, <SERVICE_DIR>/app, contracts/.
# Sortie : uvicorn app.main:app sur le port 8000 (--proxy-headers, derrière Traefik), utilisateur non root app (uid 10001),
#   HEALTHCHECK curl http://localhost:8000/healthz.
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
