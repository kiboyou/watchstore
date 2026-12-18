# Image PostgreSQL du projet = image officielle postgres:<POSTGRES_VERSION> (alpine) + extension pgvector compilée.
# pgvector sert à l'assistant de la boutique (services/assistant-service, schéma assistant) pour la recherche
# vectorielle. Même base alpine que l'image d'origine : un volume pgdata existant est relu tel quel (même PostgreSQL,
# même bibliothèque C, donc mêmes collations). Construite par data/databases/compose.yaml (image watchstore/postgres).
# Compilée sans le bitcode LLVM (with_llvm=no : pas de JIT pour l'extension, inutile ici) ; outils de compilation
# retirés dans la même couche : l'image ne grossit que de l'extension (~1 Mo).
ARG POSTGRES_VERSION=16-alpine
FROM postgres:${POSTGRES_VERSION}
ARG PGVECTOR_VERSION=0.8.0
RUN apk add --no-cache --virtual .build git build-base \
 && git clone --depth 1 --branch v${PGVECTOR_VERSION} https://github.com/pgvector/pgvector.git /tmp/pgvector \
 && make -C /tmp/pgvector OPTFLAGS="" with_llvm=no \
 && make -C /tmp/pgvector install with_llvm=no \
 && rm -rf /tmp/pgvector && apk del .build
