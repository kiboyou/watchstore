"""Réponse EXTRACTIVE (mode rapide, sans modèle de langue) : les phrases du passage trouvé qui répondent à la question.

Le passage vient de la recherche hybride (pgvector + texte intégral) ; ici on ne fait que choisir, dans les 2 meilleurs
passages, la ou les phrases qui partagent le plus de mots avec la question (mots normalisés : minuscules, sans accents,
5 premières lettres, mots vides retirés). Les phrases de la FAQ sont écrites pour le client : on les rend telles quelles,
donc sans risque d'invention et en quelques millisecondes. Aucune phrase en commun : la question est hors du périmètre
de la boutique (ou mal formulée) -> message de recentrage.
"""
import re
import unicodedata

STOP = set("""le la les un une des de du d l a à au aux et ou en est il elle ils on je j tu vous nous me m te t se s
sa son ses mon ma mes ton ta tes votre vos notre nos leur leurs ce cet cette ces ca ça qui que qu quoi quel quelle quels
quelles comment combien pourquoi quand ou où dans sur pour par avec sans sous plus moins tres très pas ne n y est-ce
estce faut peut peux puis-je avez avoir etre être fait faire bien aussi alors donc mais si oui non svp merci bonjour
chez vers entre the of""".split())
SYN = {"nager": "natat", "natat": "nager", "retou": "renvo", "rembo": "retou", "livre": "livra", "colis": "livra",
       "prix": "tarif", "payer": "paiem", "carte": "paiem", "casse": "garan", "panne": "garan"}


def stems(text: str, synonyms: bool = True) -> set[str]:
    t = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    out = set()
    for w in re.findall(r"[a-z0-9]+", t):
        if w in STOP or (len(w) < 3 and not w.isdigit()):
            continue
        s = w[:5]
        out.add(s)
        if synonyms and s in SYN:
            out.add(SYN[s])
    return out


def sentences(content: str, kind: str) -> list[str]:
    """FAQ : le texte (lignes repliées dans le Markdown) est recollé puis coupé en phrases. Fiche produit : une ligne =
    une information, et la ligne « Caractéristiques » est coupée à chaque « ; »."""
    lines = content.split("\n")[1:]                       # 1re ligne = titre
    if kind == "faq":
        text = " ".join(x.strip() for x in lines)
        return [p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý0-9«])", text) if p.strip()]
    parts = []
    for line in lines:
        if line.startswith("Caractéristiques :"):
            parts += [f.strip() for f in line.removeprefix("Caractéristiques :").split(";") if f.strip()]
        elif line.strip() and not line.startswith("Mots-clés"):
            parts.append(line.strip())
    return parts


def best(question: str, hits: list[dict], limit: int = 2) -> tuple[dict, list[str]] | None:
    """(passage, phrases choisies dans l'ordre du texte) ou None si la question ne recoupe aucun passage.

    Score d'une phrase = mots communs avec la question (+0,5 par mot commun avec le titre du passage, +0,3 pour la
    1re phrase, souvent la réponse générale). Seuil : au moins 1, et au moins 40 % des mots de la question (une
    question hors sujet de 4 mots qui n'en partage qu'un, comme « coupe » / « coupés », est rejetée)."""
    q, words = stems(question), stems(question, synonyms=False)
    need = max(1.0, 0.4 * len(words))
    top = None
    for h in hits[:2]:
        title = q & stems(h["title"])
        scored = [(len(q & stems(s)) + 0.5 * len(title) + (0.3 if i == 0 else 0), i, s)
                  for i, s in enumerate(sentences(h["content"], h["kind"])) if q & stems(s)]
        if not scored:
            continue
        ranked = sorted(scored, key=lambda x: (-x[0], x[1]))
        score = ranked[0][0]
        if score >= need and (top is None or score > top[0]):
            keep = [x for x in ranked[:limit] if x[0] >= score - 0.5]
            top = (score, h, [x[2] for x in sorted(keep, key=lambda x: x[1])])
    return (top[1], top[2]) if top else None
