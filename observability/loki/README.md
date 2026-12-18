# observability/loki

## 1. Présentation et rôle

Stockage des logs (rétention). Loki (image `grafana/loki:${LOKI_VERSION}` = 3.2.0, toujours démarré,
`observability/logging.compose.yaml`) reçoit toutes les lignes normalisées par Fluent Bit et répond aux requêtes LogQL de
Grafana et du service Logs.

## 2. Positionnement dans l'architecture

```mermaid
flowchart LR
  FB["fluent-bit"] -->|"push HTTP :3100"| LO[("loki<br/>volume lokidata")]
  GR["Grafana (source Loki)"] -->|LogQL| LO
  LG["services/logs-service<br/>/v1/logs/search, /trace, /stats"] -->|LogQL| LO
```

Montage : `./observability/loki/loki.yml` → `/etc/loki/loki.yml:ro`, volume `lokidata` → `/loki`. Commande :
`-config.file=/etc/loki/loki.yml -config.expand-env=true`. Aucun port publié sur l'hôte ; pas de pilote fluentd
(pas de boucle).

## 3. Structure détaillée

```
observability/loki/
└── loki.yml
```

| Fichier | Rôle |
|---|---|
| `loki.yml` | serveur 3100, sans authentification, stockage local, schéma TSDB v13, rétention `${LOKI_RETENTION}`, compacteur |

## 4. Fonctionnement technique et fonctionnel

- `auth_enabled: false` : un seul locataire, réseau Docker interne seulement.
- `common` : réplication 1, anneau en mémoire, morceaux dans `/loki/chunks`, règles dans `/loki/rules`.
- `schema_config` : depuis `2026-01-01`, index `tsdb` journalier (`index_`, 24 h), stockage `filesystem`.
- `limits_config.retention_period: ${LOKI_RETENTION}` (variable remplacée grâce à `-config.expand-env=true`) ;
  `max_query_length: 25h` (le service Logs limite ses requêtes à 24 h).
- `compactor` : applique la rétention (`retention_enabled: true`), demandes de suppression stockées sur disque.
- Étiquettes indexées (posées par Fluent Bit) : `project`, `service`, `language`, `level` ; le reste est dans le
  corps JSON de la ligne.

## 5. Flux de données et interactions

Entrée : lignes JSON poussées par la sortie `loki` de `observability/fluent-bit/fluent-bit.conf`. Sorties : réponses LogQL
à Grafana et à `services/logs-service` (`logql.py` traduit des filtres validés en LogQL).

## 6. Démarrage et exécution

| Variable | Rôle | Défaut |
|---|---|---|
| `LOKI_VERSION` | version | `3.2.0` |
| `LOKI_RETENTION` | durée de conservation | `168h` (7 jours) |

```bash
make up                       # socle
docker compose restart loki   # après modification de loki.yml ou de LOKI_RETENTION
```

## 7. Exemples pratiques

```bash
# État de Loki depuis un autre conteneur du réseau
docker compose exec grafana wget -qO- http://loki:3100/ready
# Services connus (API Loki)
docker compose exec grafana wget -qO- 'http://loki:3100/loki/api/v1/label/service/values'
# Requête LogQL dans Grafana Explore
#   sum by (level) (count_over_time({project="watchstore"}[5m]))
```

## 8. Guide de navigation et de maintenance

- Changer la rétention : `LOKI_RETENTION` dans `.env`, puis redémarrer `loki`.
- Pièges : trop d'étiquettes (ex. `trace_id` en étiquette) font exploser l'index : filtrer plutôt avec `| json`.
  Une requête de plus de 25 h est refusée.
- Logs de Loki : `docker compose logs loki` (pas dans Loki lui-même).

**Responsable** : P2 (voir `docs/planning/`).

---
Parent : [infra](../README.md)
