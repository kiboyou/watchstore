"""Détection, par règles, de ce qui demande des données EN DIRECT (pas d'appel d'outil par le modèle : un petit modèle
local s'y trompe ; ici le code décide, le modèle ne fait que rédiger).

- Référence de commande (WS-2026-000123) et e-mail dans la question : suivi sans compte (shop /api/orders/lookup).
- Question sur « ma commande », « mon colis », « où en est »... : commandes du client connecté (cookie ws_session).
- Stock et prix actuels : lus pour les fiches produits retrouvées par la recherche (pas d'intention à détecter).
- Budget (« moins de 500 € », « entre 300 et 600 € ») et catégorie (automatique, quartz, connectée, bracelet) :
  filtre EXACT sur le catalogue, fait par le code (un petit modèle compare mal des prix).
"""
import re

ORDER_REF = re.compile(r"\bWS-\d{4}-\d{6}\b", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
ORDER_WORDS = re.compile(
    r"\b(mes|ma|mon|nos|notre)\s+(commandes?|colis|achats?|livraisons?)\b|o[uù] en est|suivi|suivre|statut|"
    r"\bpas (encore )?(re[çc]u|arriv[ée]e?)|quand (vais-je|est-ce que je vais) recevoir", re.I)


def order_ref(text: str) -> str | None:
    m = ORDER_REF.search(text)
    return m.group(0).upper() if m else None


def email(text: str) -> str | None:
    m = EMAIL.search(text)
    return m.group(0).lower() if m else None


def about_orders(text: str) -> bool:
    return bool(ORDER_REF.search(text) or ORDER_WORDS.search(text))


# Budget : « moins de 500 € », « sous 1 000 euros », « max 800 », « jusqu'à 300 », « entre 300 et 600 € », « plus de 2000 »
_NUM = r"(\d{1,3}(?:[ . ]\d{3})+|\d+)\s*(?:€|eur(?:os?)?|e\b)?"
_BETWEEN = re.compile(r"entre\s+" + _NUM + r"\s+et\s+" + _NUM, re.I)
_MAX = re.compile(r"(?:moins de|sous|max(?:imum)?|budget(?: de| max(?:imum)?)?|jusqu'?(?:à|a)|pas plus de|inf[ée]rieur(?:e)? [àa]|<)\s*:?\s*" + _NUM, re.I)
_MIN = re.compile(r"(?:plus de|au[- ]dessus de|minimum|sup[ée]rieur(?:e)? [àa]|>)\s*" + _NUM, re.I)
CATEGORIES = {"AUTOMATIQUE": r"automatique|m[ée]canique", "QUARTZ": r"quartz|[àa] pile",
              "CONNECTEE": r"connect[ée]e|smartwatch|montre intelligente", "BRACELET": r"\bbracelets?\b"}


def _cents(s: str) -> int:
    return int(re.sub(r"[ . ]", "", s)) * 100


def budget(text: str) -> tuple[int, int | None] | None:
    """(minimum, maximum) en centimes, maximum None = pas de plafond ; None si aucun budget dans la question."""
    if m := _BETWEEN.search(text):
        lo, hi = sorted((_cents(m.group(1)), _cents(m.group(2))))
        return lo, hi
    if m := _MAX.search(text):
        return 0, _cents(m.group(1))
    if m := _MIN.search(text):
        return _cents(m.group(1)), None
    return None


def category(text: str) -> str | None:
    """Catégorie du catalogue citée dans la question ; « bracelet » seul seulement s'il n'est pas question de montre."""
    for cat, pattern in CATEGORIES.items():
        if re.search(pattern, text, re.I) and not (cat == "BRACELET" and re.search(r"\bmontres?\b", text, re.I)):
            return cat
    return None


# Politesses : réponse immédiate, sans appel au modèle (rapide, et la consigne « hors sujet » ne les refuse pas).
_HELLO = re.compile(r"^\s*(bonjour|bonsoir|salut|hello|coucou|hey|bjr)\b[\s!.,]*(l[ée]a)?[\s!.,]*$", re.I)
_THANKS = re.compile(r"^\s*(merci|super|parfait|top|ok|d'accord|g[ée]nial)\b[^?]{0,40}$", re.I)
_BYE = re.compile(r"^\s*(au revoir|bonne (journ[ée]e|soir[ée]e)|bye|[àa] bient[ôo]t)\b[^?]{0,30}$", re.I)


def smalltalk(text: str) -> str | None:
    if _HELLO.match(text):
        return ("Bonjour ! Je suis Léa, l'assistante WatchStore. Je peux vous aider à choisir une montre, vérifier un "
                "prix ou un stock, et répondre sur la livraison, les retours ou le suivi de votre commande.")
    if _BYE.match(text):
        return "Au revoir et à bientôt sur WatchStore !"
    if _THANKS.match(text):
        return "Avec plaisir ! Avez-vous une autre question sur nos montres ou votre commande ?"
    return None
