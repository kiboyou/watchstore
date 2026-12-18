# Image du service __NAME__ (PHP, FrankenPHP). Copiée par make new-service depuis scripts/templates/php/Dockerfile.
# Même recette que services/catalog-service/Dockerfile. Contexte de build = racine du dépôt ; SERVICE_DIR=services/__DIR__.
# Tant qu'il n'y a pas de composer.json, FrankenPHP sert public/index.php (/healthz, /metrics).
# Piège connu : install-php-extensions télécharge depuis pecl.php.net ; sous Docker Desktop Linux, utiliser
#   le builder watchstore-dns (détecté par le Makefile, voir docs/FLUX.md section 15).
ARG PHP_FRANKENPHP_VERSION=1-php8.3
FROM dunglas/frankenphp:${PHP_FRANKENPHP_VERSION}
RUN install-php-extensions mongodb redis pdo_pgsql opcache zip intl
COPY --from=composer:2 /usr/bin/composer /usr/bin/composer
ENV SERVER_NAME=:8000 APP_ENV=prod
WORKDIR /app

COPY libs/php /libs/php
ARG SERVICE_DIR
COPY ${SERVICE_DIR}/ ./
# Dépendances Composer seulement quand le service a un composer.json ; le chemin de la bibliothèque
# commune est réécrit vers son emplacement dans l'image.
RUN if [ -f composer.json ]; then \
      sed -i 's#../../libs/php#/libs/php#g' composer.json && \
      composer install --no-dev --prefer-dist --optimize-autoloader --no-interaction; \
    fi
COPY contracts /contracts
EXPOSE 8000
RUN mkdir -p var && chmod -R 777 var
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD php -r "exit(@file_get_contents('http://localhost:8000/healthz') === false ? 1 : 0);"
