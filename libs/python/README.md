# libs/python : bibliothèques Python communes

## 1. Présentation et rôle

Dossier racine des bibliothèques Python partagées par les services. Il ne contient aujourd'hui qu'une bibliothèque,
[`watchstore_common`](watchstore_common/README.md) : création standard d'une application FastAPI, sécurité JWT et RBAC,
format d'erreur, logs JSON, métriques et traces, client HTTP résilient, enveloppe d'événement et outbox, tâches périodiques.

Chaque sous-dossier qui possède un `pyproject.toml` est installé automatiquement dans l'image commune
Dockerfile de chaque service Python : ajouter une bibliothèque ici suffit pour qu'elle soit disponible dans tous les services Python.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  subgraph libs/python
    WC["watchstore_common"]
  end
  IMG["services/<service>/Dockerfile<br/>pip install chaque */pyproject.toml"] --> WC
  WC --> S["services Python<br/>orders, inventory, payments,<br/>auth, dashboard, logs, shop"]
  DEV["pyproject.toml des services<br/>[tool.uv.sources] éditable"] --> WC
  CI["CI : pip install -e, ruff check libs/python"] --> WC
```

Entrant : l'image Python (étape 1 du Dockerfile), les `pyproject.toml` des services (dépendance éditable), la CI.
Sortant : rien (une bibliothèque n'appelle rien par elle-même ; ce sont les services qui utilisent ses briques).

## 3. Structure détaillée

```
libs/python/
├── README.md
└── watchstore_common/
    ├── README.md
    ├── pyproject.toml
    └── src/
        └── watchstore_common/
            ├── README.md
            ├── __init__.py
            ├── app_factory.py
            ├── errors.py
            ├── events.py
            ├── logs.py
            ├── periodic.py
            ├── resilience.py
            ├── security.py
            ├── service_token.py
            └── telemetry.py
```

| Élément | Rôle |
|---|---|
| `watchstore_common/` | Bibliothèque commune (voir son README). |

## 4. Fonctionnement technique et fonctionnel

Installation dans l'image (`services/<service>/Dockerfile`, étape 1) :

```dockerfile
COPY libs/python /libs/python
RUN for lib in /libs/python/*/; do if [ -f "$lib/pyproject.toml" ]; then pip install "$lib"; fi; done
```

La bibliothèque est donc installée **avant** le `requirements.txt` du service : ses dépendances (FastAPI, httpx, asyncpg,
PyJWT, Prometheus, OpenTelemetry) sont fournies à tous les services Python.

## 5. Flux de données et interactions

Code de la bibliothèque > image Docker de chaque service > import `watchstore_common.<module>` dans `services/<svc>/app/`.

## 6. Démarrage et exécution

```bash
pip install -e libs/python/watchstore_common      # depuis la racine
ruff check libs/python                             # lint (ruff.toml : E, F, I, B, 180 caractères)
make build s=orders                                # reconstruire une image après modification
```

| Variable | Rôle | Défaut |
|---|---|---|
| `PYTHON_VERSION` | Version de Python de l'image | `3.12` (`.env.example`) |

## 7. Exemples pratiques

```bash
python -c "import watchstore_common, sys; print(watchstore_common.__file__)"   # vérifier l'installation
```

| Pour… | Ouvrir |
|---|---|
| Ajouter une bibliothèque Python commune | nouveau dossier `libs/python/<nom>/` avec `pyproject.toml` |
| Modifier une brique existante | `watchstore_common/src/watchstore_common/` |

## 8. Guide de navigation et de maintenance

- Une bibliothèque ajoutée ici est installée dans **toutes** les images Python : rester transverse et léger.
- Après une modification, reconstruire les images (`make build`) : le code n'est pas monté en volume.
- `ModuleNotFoundError: watchstore_common` lors des tests locaux : lancer `pip install -e libs/python/watchstore_common`
  ou `PYTHONPATH=libs/python/watchstore_common/src`.

---
Liens : [README parent (libs)](../README.md) · [watchstore_common/](watchstore_common/README.md)
