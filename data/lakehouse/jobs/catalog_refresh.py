"""Lit conf/catalog.yaml, y ajoute l'état réel de chaque table (version Delta, date, nombre de lignes)
et génère la page /opt/lake/out/catalog.html, c'est-à-dire docs/lake/out/catalog.html sur la machine
(volume du conteneur lake-batch, ADR-006). Le fichier YAML n'est pas modifié. Une table déclarée au
catalogue mais pas encore écrite apparaît sans version ni nombre de lignes.

Entrées : conf/catalog.yaml et l'historique Delta (history(1)) de chaque table sur MinIO.
Sorties : page HTML (nom, zone, responsable, données perso., version, date, lignes) et le JSON complet sur
la sortie standard (visible dans docker compose logs cron). Cron 04:00.
"""
import html
import json

import yaml
from common import LAKE, spark
from delta.tables import DeltaTable


def main() -> None:
    s = spark("catalog-refresh")
    with open("conf/catalog.yaml", encoding="utf-8") as f:
        cat = yaml.safe_load(f)
    rows = []
    for d in cat["datasets"]:
        path = d.get("path") or f"{LAKE}/{d['zone']}/{d['name'].split('.', 1)[1]}"
        info = {"version": None, "last_updated": None, "row_count": None}
        if DeltaTable.isDeltaTable(s, path):
            h = DeltaTable.forPath(s, path).history(1).collect()[0]
            info = {"version": h["version"], "last_updated": str(h["timestamp"]), "row_count": s.read.format("delta").load(path).count()}
        rows.append({**d, **info})
    body = "".join(f"<tr><td>{html.escape(r['name'])}</td><td>{r['zone']}</td><td>{html.escape(str(r.get('owner')))}</td>"
                   f"<td>{'oui' if r.get('pii') else 'non'}</td><td>{r['version']}</td><td>{r['last_updated']}</td><td>{r['row_count']}</td></tr>" for r in rows)
    with open("/opt/lake/out/catalog.html", "w", encoding="utf-8") as f:
        f.write(f"<meta charset=utf-8><h1>Catalogue de données WatchStore</h1><table border=1><tr><th>Jeu</th><th>Zone</th>"
                f"<th>Responsable</th><th>Données perso.</th><th>Version</th><th>Mis à jour</th><th>Lignes</th></tr>{body}</table>")
    print(json.dumps(rows, default=str, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
