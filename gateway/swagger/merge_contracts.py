"""Fusionne tous les contrats en UNE documentation OpenAPI (Swagger « Toutes les API »).

Usage : python merge_contracts.py <dossier contracts> <fichier de sortie .json>
- chaque fichier contracts/openapi/*.yaml devient un groupe (tag) nommé d'après son info.title ;
- la sécurité globale d'un contrat est recopiée sur chacune de ses opérations (Auth reste publique) ;
- un composant défini différemment dans deux contrats est préfixé par son service (OrdersUnauthorized…) ;
- l'API GraphQL du catalogue est ajoutée comme POST /catalog/graphql, son schéma SDL en description.
Un contrat ajouté dans contracts/openapi/ apparaît sans configuration.

Appelé à la construction de l'image par gateway/swagger/Dockerfile (étape « merge », Python + PyYAML) :
entrée = copie de contracts/ ; sortie = /out/watchstore.v1.json, copié dans /usr/share/nginx/html/all/ de l'image
swagger-ui, puis listé en premier par gateway/swagger/contracts-entrypoint.sh. Échoue si un chemin est défini deux fois.
"""
import copy
import json
import sys
from collections import defaultdict
from pathlib import Path

import yaml

METHODS = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}


def service_name(doc: dict, path: Path) -> str:
    title = doc.get("info", {}).get("title") or path.stem.split(".")[0]
    return title.removeprefix("WatchStore ").removesuffix(" API").strip()


def rewrite_refs(node, renames: dict[str, str]):
    if isinstance(node, dict):
        return {k: (renames.get(v, v) if k == "$ref" and isinstance(v, str) else rewrite_refs(v, renames)) for k, v in node.items()}
    if isinstance(node, list):
        return [rewrite_refs(v, renames) for v in node]
    return node


def main(contracts: Path, out: Path) -> None:
    files = sorted((contracts / "openapi").glob("*.yaml"))
    docs = [(f, yaml.safe_load(f.read_text(encoding="utf-8"))) for f in files]

    # Composants homonymes mais différents : renommés dans chacun des contrats concernés
    defs = defaultdict(list)
    for _f, d in docs:
        for section, items in (d.get("components") or {}).items():
            for name, value in items.items():
                defs[(section, name)].append(value)
    clash = {k for k, values in defs.items() if any(v != values[0] for v in values[1:])}

    merged = {
        "openapi": "3.1.0",
        "info": {"title": "WatchStore : toutes les API", "version": "1.0.0", "description": ""},
        "servers": [{"url": "http://localhost:8080/v1", "description": "Gateway Traefik"}],
        "tags": [], "paths": {}, "components": {},
    }
    sources = []
    for f, d in docs:
        svc = service_name(d, f)
        prefix = svc.replace(" ", "")
        renames = {f"#/components/{s}/{n}": f"#/components/{s}/{prefix}{n}" for (s, n) in clash
                   if n in (d.get("components") or {}).get(s, {})}
        d = rewrite_refs(d, renames)
        for section, items in (d.get("components") or {}).items():
            target = merged["components"].setdefault(section, {})
            for name, value in items.items():
                target[prefix + name if (section, name) in clash else name] = value

        default_security = d.get("security", [])   # pas de sécurité globale = routes publiques (Auth)
        for route, item in (d.get("paths") or {}).items():
            if route in merged["paths"]:
                sys.exit(f"Chemin {route} défini deux fois ({f.name})")
            item = copy.deepcopy(item)
            for method, op in item.items():
                if method in METHODS:
                    op["tags"] = [svc]
                    op.setdefault("security", default_security)
            merged["paths"][route] = item
        merged["tags"].append({"name": svc, "description": (d.get("info", {}).get("description") or "").strip()})
        sources.append(f"`contracts/openapi/{f.name}`")

    # GraphQL : une seule route, le schéma complet en description
    for sdl in sorted((contracts / "graphql").glob("*.graphql")):
        svc = sdl.stem.split(".")[0].capitalize() + " (GraphQL)"
        merged["tags"].append({"name": svc, "description": f"Schéma GraphQL `contracts/graphql/{sdl.name}`"})
        merged["paths"][f"/{sdl.stem.split('.')[0]}/graphql"] = {"post": {
            "tags": [svc], "summary": "Requêtes et mutations GraphQL", "operationId": f"{sdl.stem.split('.')[0]}GraphQL",
            "security": [{"bearerAuth": []}],
            "description": "Le schéma complet (types, queries, mutations, rôles autorisés) :\n\n```graphql\n" + sdl.read_text(encoding="utf-8") + "\n```",
            "requestBody": {"required": True, "content": {"application/json": {
                "schema": {"type": "object", "required": ["query"], "properties": {
                    "query": {"type": "string"}, "variables": {"type": "object"}, "operationName": {"type": "string"}}},
                "example": {"query": "query($first: Int) { products(first: $first) { edges { node { productId name brand } } } }", "variables": {"first": 5}},
            }}},
            "responses": {"200": {"description": "Réponse GraphQL : `data` et/ou `errors` (extensions.code)",
                                  "content": {"application/json": {"schema": {"type": "object", "properties": {
                                      "data": {"type": "object"}, "errors": {"type": "array", "items": {"type": "object"}}}}}}}},
        }}
        sources.append(f"`contracts/graphql/{sdl.name}`")

    merged["info"]["description"] = (
        "Toutes les routes de tous les services, derrière la gateway (`http://localhost:8080/v1`).\n\n"
        "**Authentification** : `POST /auth/login` renvoie un `access_token` ; cliquez sur *Authorize* et collez-le "
        "(sans le mot « Bearer »). Les routes d'Auth sont publiques.\n\n"
        "Généré à la construction de l'image Swagger depuis : " + ", ".join(sources) + "."
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out} : {len(merged['paths'])} routes, {len(merged['tags'])} groupes")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
