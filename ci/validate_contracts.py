"""CI : tous les contrats doivent être valides avant tout build (contract-first).

Lancé depuis la racine du dépôt par : le job CI contracts-and-secrets (.github/workflows/ci.yml), `make test`
et le hook pre-commit validate-contracts (.pre-commit-config.yaml, seulement si contracts/ change).
Entrées : contracts/openapi/*.yaml (validés par openapi-spec-validator, OpenAPI 3.1) et contracts/graphql/*.graphql
(schéma construit par graphql-core build_schema) et contracts/**/*.json : JSON analysable (json.load) et, s'il déclare
un « $schema », JSON Schema valide pour ce brouillon (jsonschema : validator_for(...).check_schema), soit
contracts/events/event_envelope.schema.json et contracts/logs/log_record.schema.json ; les autres (gabarits
contracts/catalog/attribute_templates.json) sont seulement analysés.
Sortie : une ligne « OK  <fichier> » ou « ERR <fichier> : <erreur> » par contrat ; code retour 1 si au moins une erreur.
Dépendances : pip install openapi-spec-validator graphql-core pyyaml jsonschema.
"""
import glob
import json
import sys

import yaml
from graphql import build_schema
from jsonschema.validators import validator_for
from openapi_spec_validator import validate

ok = True
for f in sorted(glob.glob("contracts/openapi/*.yaml")):
    try:
        validate(yaml.safe_load(open(f, encoding="utf-8")))
        print(f"OK  {f}")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"ERR {f} : {e}")
for f in glob.glob("contracts/graphql/*.graphql"):
    try:
        build_schema(open(f, encoding="utf-8").read())
        print(f"OK  {f}")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"ERR {f} : {e}")
for f in sorted(glob.glob("contracts/**/*.json", recursive=True)):
    try:
        doc = json.load(open(f, encoding="utf-8"))
        if isinstance(doc, dict) and "$schema" in doc:
            validator_for(doc).check_schema(doc)   # brouillon choisi d'après le $schema déclaré (2020-12 ici)
            print(f"OK  {f} (JSON Schema)")
        else:
            print(f"OK  {f} (JSON)")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"ERR {f} : {getattr(e, 'message', e)}")   # SchemaError : message court, sans le méta-schéma
sys.exit(0 if ok else 1)
