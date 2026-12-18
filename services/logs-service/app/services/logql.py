"""Construction SÛRE des requêtes LogQL envoyées à Loki.

L'utilisateur ne tape jamais de LogQL : il choisit des filtres, que l'on valide un par un.
Sans cela, un champ texte permettrait d'injecter une requête arbitraire (et de lire n'importe quel log).

Entrée : LogFilter (services, niveaux, langage, catégorie, trace_id, texte libre) construit par services/log_search_service.py.
Sortie : chaîne LogQL, ex. {project="watchstore", service=~"orders"} |= "texte" | json | category="audit".
Règles : service = [a-z0-9-] (41 caractères au plus) ; niveaux, langages et catégories dans des listes fermées ;
trace_id = 32 caractères hexadécimaux ; texte de 200 caractères au plus, guillemets et barres obliques inverses échappés,
accents graves supprimés. Tout écart lève InvalidFilter (422 INVALID_FILTER côté API).
"""
import re
from dataclasses import dataclass

SERVICE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
TRACE_RE = re.compile(r"^[0-9a-f]{32}$")
LEVELS = {"debug", "info", "warning", "error", "critical"}
LANGUAGES = {"python", "php", "java", "typescript", "infra"}
CATEGORIES = {"app", "access", "audit", "security"}


class InvalidFilter(ValueError):
    pass


@dataclass
class LogFilter:
    services: list[str] | None = None
    levels: list[str] | None = None
    language: str | None = None
    category: str | None = None
    trace_id: str | None = None
    text: str | None = None


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("`", "")


def build(f: LogFilter) -> str:
    selector = ['project="watchstore"']
    if f.services:
        if not all(SERVICE_RE.match(s) for s in f.services):
            raise InvalidFilter("service invalide")
        selector.append(f'service=~"{"|".join(f.services)}"')
    if f.levels:
        if not set(f.levels) <= LEVELS:
            raise InvalidFilter("niveau invalide")
        selector.append(f'level=~"{"|".join(sorted(f.levels))}"')
    if f.language:
        if f.language not in LANGUAGES:
            raise InvalidFilter("langage invalide")
        selector.append(f'language="{f.language}"')
    query = "{" + ", ".join(selector) + "}"
    if f.text:
        if len(f.text) > 200:
            raise InvalidFilter("texte trop long")
        query += f' |= "{_escape(f.text)}"'
    pipeline = []
    if f.category:
        if f.category not in CATEGORIES:
            raise InvalidFilter("catégorie invalide")
        pipeline.append(f'category="{f.category}"')
    if f.trace_id:
        if not TRACE_RE.match(f.trace_id):
            raise InvalidFilter("trace_id invalide (32 caractères hexadécimaux)")
        pipeline.append(f'trace_id="{f.trace_id}"')
    if pipeline:
        query += " | json | " + " and ".join(pipeline)
    return query
