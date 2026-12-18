#!/usr/bin/env bash
# Lance un job du lake : ./run-job.sh staging.py orders --date 2026-11-02
# Appelé par : lake-ingest (raw_ingest.py), le cron Ofelia (data/cron/ofelia.ini, dans lake-batch),
#   make lake-job j="..." et make restore-lake VERSION=n (time_travel_demo.py).
# Entrées : nom du fichier dans /opt/lake/jobs (copie de data/lakehouse/jobs), arguments transmis tels quels ;
#   SPARK_PACKAGES (défini dans data/spark/Dockerfile) ; cache Ivy dans /tmp/.ivy2.
# Sortie : exec spark-submit (le code retour est celui du job).
set -euo pipefail
JOB=${1:?nom du job (fichier de data/lakehouse/jobs)}; shift
exec /opt/spark/bin/spark-submit --conf spark.jars.ivy=/tmp/.ivy2 --packages "$SPARK_PACKAGES" "jobs/$JOB" "$@"
