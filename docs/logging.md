# Logs de tout le système (ADR-020)

```
 services Python / PHP     Spark, PostgreSQL, Kafka, Traefik...
   JSON au format commun      texte dans leur format propre
            \                        /
             sortie standard de chaque conteneur
                         |   pilote Docker "fluentd"
                   Fluent Bit  (collecteur unique)
       parse : JSON, ou regex Spark / PostgreSQL / Kafka
       normalise : service, language, level, category
       masque : emails, jetons, numéros de carte
            |                                   |  category = audit
          Loki  (7 jours, étiquettes            Kafka watchstore.audit.v1 (1 partition)
          service / language / level)             |                    |
            |                               service Logs          lake (zone raw,
       service Logs : recherche,            journal chaîné         conservation longue)
       trace, statistiques                  PostgreSQL audit.events
            |
   onglet Observabilité (admin) + Grafana
```

| Question | Réponse |
|---|---|
| Où un service écrit-il ses logs ? | Sur la sortie standard, une ligne JSON par événement, format `contracts/logs/log_record.schema.json`. Jamais dans un fichier. |
| Et les composants qu'on ne contrôle pas ? | Fluent Bit les reconnaît (regex Spark, PostgreSQL, Kafka) et les ramène au même format. |
| Comment suivre une requête ? | Le `trace_id` OpenTelemetry est dans chaque ligne : `GET /v1/logs/trace/{trace_id}` ou le bouton « suivre la requête ». |
| Combien de temps ? | Logs applicatifs : 7 jours dans Loki. Audit : sans limite dans PostgreSQL et dans la zone raw du lake. |
| Qui peut lire ? | Rôle admin uniquement, par le service Logs (Grafana pour l'exploitation). |
| Et si le collecteur tombe ? | `fluentd-async` : les services continuent ; alerte Prometheus `LogPipelineStalled`. |
