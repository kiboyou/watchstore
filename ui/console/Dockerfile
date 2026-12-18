# Front SolidJS : construction avec Node, service par Nginx. Contexte = racine (types générés depuis contracts/).
# Utilisée par : le conteneur frontend (ui/console/compose.yaml), servi par Traefik sur « / » (priorité la plus basse).
# Étape 1 (node:NODE_VERSION-alpine) : contracts/ copié dans /app/contracts, puis npm ci && npm run build
#   (génère les types TypeScript depuis les contrats puis compile) ; sans package.json : placeholder.html.
# Étape 2 (nginx:NGINX_VERSION) : dist/ dans /usr/share/nginx/html ; nginx.conf installé comme GABARIT
#   (/etc/nginx/templates) : les ${*_PORT} sont remplacés au démarrage par les variables d'environnement.
# Santé : HEALTHCHECK wget sur http://127.0.0.1/ (port 80 du conteneur).
ARG NODE_VERSION=22
ARG NGINX_VERSION=1.27-alpine
FROM node:${NODE_VERSION}-alpine AS build
WORKDIR /app/ui/console
COPY contracts /app/contracts
COPY ui/console/ ./
COPY ui/console/placeholder.html /placeholder.html
# Tant que le front n'existe pas encore, une page d'attente est servie : la pile démarre dès le jour 1.
RUN if [ -f package.json ]; then (npm ci || npm install) && npm run build; \
    else mkdir -p dist && cp /placeholder.html dist/index.html; fi

FROM nginx:${NGINX_VERSION}
COPY ui/console/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /app/ui/console/dist /usr/share/nginx/html
HEALTHCHECK --interval=10s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
