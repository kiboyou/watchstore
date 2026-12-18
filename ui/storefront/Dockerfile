# Boutique SolidJS : construction avec Node, service par Nginx (qui relaie /api vers le service shop).
# Utilisée par : le conteneur storefront (ui/storefront/compose.yaml), port publié STOREFRONT_PORT (8090 par défaut).
# Contexte de build = racine du dépôt ; arguments NODE_VERSION et NGINX_VERSION (mêmes variables que la console).
# Étape 1 (node:NODE_VERSION-alpine) : ui/storefront/package.json (+ package-lock.json s'il existe), npm ci (ou npm install),
#   puis copie de ui/storefront/ et npm run build (tsc --noEmit puis vite build -> dist/). Pas de contracts/ : les types
#   de l'API sont écrits à la main dans ui/storefront/src/api.ts. Pas de page d'attente : le code doit exister.
# Étape 2 (nginx:NGINX_VERSION) : default.conf.template copié dans /etc/nginx/templates/ (envsubst au démarrage :
#   MINIO_PUBLIC_ORIGIN, défaut http://localhost:9000, origine des photos autorisée par la CSP), dist/ dans
#   /usr/share/nginx/html. Santé : HEALTHCHECK wget sur http://127.0.0.1/ (port 80 du conteneur).
ARG NODE_VERSION=22
ARG NGINX_VERSION=1.27-alpine
FROM node:${NODE_VERSION}-alpine AS build
WORKDIR /app/storefront
COPY ui/storefront/package.json ui/storefront/package-lock.json* ./
RUN npm ci || npm install
COPY ui/storefront/ ./
RUN npm run build

FROM nginx:${NGINX_VERSION}
ENV MINIO_PUBLIC_ORIGIN=http://localhost:9000
COPY ui/storefront/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/storefront/dist /usr/share/nginx/html
HEALTHCHECK --interval=10s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
