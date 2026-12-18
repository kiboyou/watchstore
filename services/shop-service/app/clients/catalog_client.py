"""Lecture du catalogue : POST /v1/catalog/graphql du service Catalog (requêtes products et productsByIds).

Entrées : ResilientClient « catalog » (app.state.catalog), requête GraphQL et variables.
Sortie : champ data de la réponse ; réponse non 200 ou champ errors > log catalog_error puis ApiError 502 CATALOG_ERROR.
"""
import logging

from watchstore_common.errors import ApiError
from watchstore_common.logs import log

logger = logging.getLogger("shop")

PRODUCT_FIELDS = """productId name brand collectionName category gender description tags
  price { cents currency } currentPrice { cents currency }
  images { role alt url(width: 1200) }
  attributes { __typename
    ... on AutomaticAttributes { calibre reserveMarcheH etancheiteM diametreMm materiauBoitier verre }
    ... on QuartzAttributes { typePile etancheiteM diametreMm materiauBoitier verre bracelet }
    ... on SmartAttributes { autonomieJours os capteurs compatibilite etancheiteAtm ecran }
    ... on StrapAttributes { largeurMm matiere boucle couleur } }"""
LIST_QUERY = f"""query($filter: ProductFilter, $sort: ProductSort) {{
  products(filter: $filter, sort: $sort, first: 100) {{ totalCount edges {{ node {{ {PRODUCT_FIELDS} }} }} }} }}"""
ONE_QUERY = f"""query($ids: [ID!]!) {{ productsByIds(productIds: $ids) {{ status {PRODUCT_FIELDS} }} }}"""


async def gql(catalog, query: str, variables: dict) -> dict:
    r = await catalog.request("POST", "/v1/catalog/graphql", idempotent=True, json={"query": query, "variables": variables})
    body = r.json()
    if r.status_code != 200 or body.get("errors"):
        log(logger, logging.WARNING, "catalog_error", status=r.status_code, errors=str(body.get("errors"))[:300])
        raise ApiError(502, "CATALOG_ERROR", "Le catalogue est momentanément indisponible")
    return body["data"]
