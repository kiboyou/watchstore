# secrets/ : clés et secrets générés localement

## 1. Présentation et rôle

Fichiers générés par `make init` (clés JWT, secrets de Kafka Connect). **Ignorés par git** :
seul ce README est versionné. Chaque membre de l'équipe génère les siens.

Ce dossier contient les secrets qui ne peuvent pas passer par une variable d'environnement : la paire de clés
RSA qui signe et vérifie les jetons JWT, et le fichier de mots de passe lu par Debezium. Ils sont montés **en
lecture seule** dans `/run/secrets/` des conteneurs qui en ont besoin (règle 3 du README racine, section 8 : aucun
secret dans une image ni dans un compose).

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  INIT["scripts/init-env.sh<br/>(make init)"] -->|"openssl genpkey"| PRIV["jwt_private.pem"]
  INIT -->|"openssl rsa -pubout"| PUB["jwt_public.pem"]
  INIT -->|"copie depuis .env"| CP["connect.properties"]
  PRIV -->|"montage :ro"| AUTH["auth (signe les JWT RS256)"]
  PUB -->|"montage :ro"| SVC["auth, orders, inventory, payments,<br/>dashboard, logs, catalog (vérifient)"]
  CP -->|"montage :ro"| KC["kafka-connect (Debezium)"]
```

Dépendances entrantes : `scripts/init-env.sh` (écrit). Dépendances sortantes : aucune ; les fichiers sont lus
par les conteneurs via des montages de fichiers déclarés dans les `compose.yaml`.

## 3. Structure détaillée

```
secrets/
├── README.md            seul fichier versionné (exception !secrets/README.md dans .gitignore)
├── jwt_private.pem      généré : clé privée RSA 2048 (chmod 600)
├── jwt_public.pem       généré : clé publique correspondante
└── connect.properties   généré : CDC_DB_PWD et MONGO_CDC_PWD (chmod 600)
```

| Fichier | Rôle | Monté par | Chemin dans le conteneur |
|---|---|---|---|
| `README.md` | Cette documentation | (versionné) | |
| `jwt_private.pem` | Signature des jetons RS256 (`kid=watchstore-key-1`) | `auth` **seul** (`services/auth-service/compose.yaml`) | `/run/secrets/jwt_private.pem` (`JWT_PRIVATE_KEY_PATH`) |
| `jwt_public.pem` | Vérification locale des jetons, sans appel réseau | `auth`, `orders`, `inventory`, `payments`, `dashboard`, `logs`, `catalog` | `/run/secrets/jwt_public.pem` (`JWT_PUBLIC_KEY_PATH`) |
| `connect.properties` | Mots de passe des rôles CDC lus par le `FileConfigProvider` de Kafka Connect | `kafka-connect` (`data/kafka/compose.yaml`, profil `stream`) | `/run/secrets/connect.properties` |

Les trois fichiers sont **générés** : ne jamais les éditer à la main ni les committer (`.gitignore` : `secrets/*`).

## 4. Fonctionnement technique et fonctionnel

- **Clés JWT** : créées une seule fois (`openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048`), puis la
  clé publique en est extraite. Si `jwt_private.pem` existe déjà, rien n'est régénéré.
- **Droits** : `jwt_private.pem` et `connect.properties` sont en `chmod 600`. Avec Docker sous Linux natif, les
  droits de l'hôte sont conservés dans le conteneur : `auth` tourne donc avec `user: "${HOST_UID:-1000}"` pour
  pouvoir lire la clé privée. Si votre uid n'est pas 1000, définissez `HOST_UID` (la CI fait `HOST_UID=$(id -u) make up`).
- **connect.properties** : réécrit à **chaque** `make init` à partir des valeurs `CDC_DB_PWD` et `MONGO_CDC_PWD`
  du `.env`. Les connecteurs (`data/kafka/connect/connectors/*.json`) y font référence par
  `${file:/run/secrets/connect.properties:CDC_DB_PWD}` : aucun mot de passe dans les JSON versionnés.
- Les autres secrets (mots de passe des bases, clés d'API des comptes techniques, `PII_HASH_SECRET`...) sont
  dans `.env`, pas ici.

## 5. Flux de données et interactions

1. `make init` lit `.env.example`, écrit `.env`, puis génère les clés et `connect.properties` dans ce dossier.
2. `docker compose up` monte les fichiers dans les conteneurs (`:ro`).
3. Auth signe un jeton avec la clé privée ; Traefik le fait vérifier par Auth (ForwardAuth) ; chaque service le
   revérifie avec la clé publique (`libs/python/.../security.py`, `libs/php/.../JwtVerifier.php`).
4. Kafka Connect résout les mots de passe CDC au moment où `connect-init` enregistre les connecteurs.

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `HOST_UID` | uid utilisé par le conteneur `auth` pour lire `jwt_private.pem` | `1000` |
| `CDC_DB_PWD` | Mot de passe du rôle PostgreSQL `svc_cdc`, recopié dans `connect.properties` | `CHANGE_ME` (secret aléatoire après `make init`) |
| `MONGO_CDC_PWD` | Mot de passe de l'utilisateur MongoDB `svc_cdc`, recopié dans `connect.properties` | `CHANGE_ME` (idem) |
| `JWT_ACCESS_TTL_SECONDS` | Durée de vie d'un jeton signé avec la clé privée | `900` |

```bash
make init          # crée .env (si absent), les clés (si absentes) et connect.properties
ls -l secrets/     # vérifier la présence et les droits
```

## 7. Exemples pratiques

```bash
# Régénérer la paire de clés (tous les jetons en cours deviennent invalides)
rm secrets/jwt_private.pem secrets/jwt_public.pem && make init && make restart s=auth
# puis relancer chaque service qui monte la clé publique : make restart s=orders, etc.

# Après un changement de CDC_DB_PWD dans .env : réécrire connect.properties et réenregistrer les connecteurs
make init && docker compose --profile stream up connect-init

# Lire l'empreinte de la clé publique
openssl rsa -pubin -in secrets/jwt_public.pem -noout -text | head -1
```

Quel fichier ouvrir pour… : la génération → `scripts/init-env.sh` ; les montages → `services/*/compose.yaml`
et `data/kafka/compose.yaml` ; l'usage des clés → `services/auth-service/app/security/tokens.py`.

## 8. Guide de navigation et de maintenance

- Erreur `Permission denied` sur `/run/secrets/jwt_private.pem` dans `docker compose logs auth` : uid différent de 1000,
  définir `HOST_UID=$(id -u)` dans `.env` ou dans l'environnement.
- Erreur « file not found » au montage : `make init` n'a pas été lancé (ou le dossier a été copié sans fichiers cachés).
- Ne jamais ajouter d'autre fichier versionné ici ; un nouveau secret fichier se génère dans `scripts/init-env.sh`.
- `gitleaks` (CI et pre-commit) et `detect-private-key` (pre-commit, qui exclut ce README) bloquent une clé committée par erreur.

---
Liens : [README racine](../README.md) · [scripts/](../scripts/README.md)
