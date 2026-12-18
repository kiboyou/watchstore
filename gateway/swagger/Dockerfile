# Swagger UI avec, en plus des contrats un par un, une documentation unique « Toutes les API ».
# Contexte de build = racine du dépôt. La fusion est refaite à chaque `make up` (build) si un contrat change.
# Utilisée par : swagger-ui (gateway/compose.yaml, image watchstore/swagger-ui:dev, port SWAGGER_PORT 8083).
# Étape « merge » (python + pyyaml) : gateway/swagger/merge_contracts.py lit contracts/ et écrit /out/watchstore.v1.json.
# Étape finale (swaggerapi/swagger-ui) : ce JSON servi sous /all/watchstore.v1.json ; les fichiers de
#   contracts/openapi sont montés à l'exécution et listés par gateway/swagger/contracts-entrypoint.sh.
ARG SWAGGER_UI_VERSION=v5.17.14
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim AS merge
RUN pip install --no-cache-dir pyyaml==6.0.2
COPY contracts /contracts
COPY gateway/swagger/merge_contracts.py /merge_contracts.py
RUN python /merge_contracts.py /contracts /out/watchstore.v1.json

FROM swaggerapi/swagger-ui:${SWAGGER_UI_VERSION}
COPY --from=merge /out/watchstore.v1.json /usr/share/nginx/html/all/watchstore.v1.json
